"""Excel-backed data store.

Everything the app knows lives in one workbook (``data/site_pos.xlsx``):

* **Summary**       - read-only overview for the owner
* **Products**      - catalogue, prices and current stock
* **Invoices**      - one row per sale
* **Invoice Items** - the lines of every invoice
* **Stock Log**     - every stock movement (opening, restock, adjustment, sale, void)
* **Settings**      - company details, currency, tax rate, invoice numbering

Only the app writes the file. Each sheet is password-protected and the file is
flagged read-only on disk between saves, so it can be opened in Excel to look
at but not changed by accident. Saves go to a temporary file first and are then
swapped in, and a dated backup is kept once per day.
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import stat
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, Optional

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.workbook.protection import WorkbookProtection

from .formatting import fmt_qty, to_money, to_qty

DATA_FILENAME = "site_pos.xlsx"

PAYMENT_METHODS = ("Cash", "Card", "Bank Transfer", "Cheque", "On Account")
UNPAID_METHOD = "On Account"  # sold on credit: invoice stays UNPAID until marked paid
UNITS = ("pcs", "bag", "m", "m²", "m³", "kg", "ton", "liter", "box", "roll",
         "sheet", "bundle", "set", "trip")

STATUS_PAID, STATUS_UNPAID, STATUS_VOID = "PAID", "UNPAID", "VOID"
MOVE_OPENING, MOVE_RESTOCK, MOVE_ADJUST, MOVE_SALE, MOVE_VOID = (
    "OPENING", "RESTOCK", "ADJUST", "SALE", "VOID")
MOVE_TYPES = (MOVE_OPENING, MOVE_RESTOCK, MOVE_ADJUST, MOVE_SALE, MOVE_VOID)

DEFAULT_SETTINGS = {
    "company_name": "My Construction Supplies",
    "company_address": "",
    "company_phone": "",
    "company_email": "",
    "tax_id": "",
    "currency": "$",
    "tax_rate": 0.0,
    "invoice_prefix": "INV-",
    "next_invoice_no": 1,
    "invoice_footer": "Thank you for your business!",
    "allow_negative_stock": False,
}

SETTING_DESCRIPTIONS = {
    "company_name": "Shown on invoices and in the app header",
    "company_address": "Printed on invoices",
    "company_phone": "Printed on invoices",
    "company_email": "Printed on invoices",
    "tax_id": "Tax / VAT registration number printed on invoices",
    "currency": "Currency symbol, e.g. $, €, KES",
    "tax_rate": "Sales tax / VAT in percent, applied after discount",
    "invoice_prefix": "Text placed before the invoice number",
    "next_invoice_no": "Number the next invoice will get",
    "invoice_footer": "Message printed at the bottom of invoices",
    "allow_negative_stock": "Allow selling more than is in stock",
}

LOCKED_MSG = ("The data file could not be saved because another program is using it.\n\n"
              "If the file is open in Excel, close it and try again.")

MONEY_FMT = "#,##0.00"
DATE_FMT = "yyyy-mm-dd hh:mm"
HEADER_FONT = Font(bold=True, color="FFFFFF")
HEADER_FILL = PatternFill("solid", fgColor="1F2937")
TITLE_FONT = Font(bold=True, size=16)


class StorageError(Exception):
    """The data file could not be read or written."""


class ValidationError(Exception):
    """User input was rejected; the message is safe to show to the user."""


# --------------------------------------------------------------------------- models

@dataclass
class Product:
    id: int
    sku: str
    name: str
    category: str = ""
    unit: str = "pcs"
    price: float = 0.0
    stock: float = 0.0
    min_stock: float = 0.0
    active: bool = True
    created: Optional[datetime] = None
    updated: Optional[datetime] = None

    @property
    def stock_value(self) -> float:
        return to_money(max(self.stock, 0) * self.price)

    @property
    def status(self) -> str:
        if self.stock <= 0:
            return "OUT"
        if self.min_stock and self.stock <= self.min_stock:
            return "LOW"
        return "OK"


@dataclass
class InvoiceLine:
    product_id: int
    sku: str
    name: str
    unit: str
    qty: float
    unit_price: float

    @property
    def total(self) -> float:
        return to_money(self.qty * self.unit_price)


@dataclass
class Invoice:
    number: str
    date: datetime
    customer: str = ""
    phone: str = ""
    site: str = ""
    payment: str = "Cash"
    subtotal: float = 0.0
    discount: float = 0.0
    tax_rate: float = 0.0
    tax: float = 0.0
    total: float = 0.0
    status: str = STATUS_PAID
    notes: str = ""
    void_reason: str = ""
    paid_date: Optional[datetime] = None
    lines: list = field(default_factory=list)

    @property
    def item_count(self) -> float:
        return to_qty(sum(l.qty for l in self.lines))


@dataclass
class StockMove:
    date: datetime
    product_id: int
    sku: str
    name: str
    change: float
    balance: float
    type: str
    reference: str = ""
    note: str = ""


# --------------------------------------------------------------------------- sheet layout
# (header, column width, number format)

PRODUCT_COLS = [("ID", 7, "0"), ("SKU", 14, None), ("Name", 36, None), ("Category", 18, None),
                ("Unit", 9, None), ("Price", 13, MONEY_FMT), ("Stock", 11, "General"),
                ("Min Stock", 11, "General"), ("Stock Value", 15, MONEY_FMT), ("Status", 9, None),
                ("Active", 8, None), ("Created", 17, DATE_FMT), ("Updated", 17, DATE_FMT)]
INVOICE_COLS = [("Invoice No", 14, None), ("Date", 17, DATE_FMT), ("Customer", 24, None),
                ("Phone", 15, None), ("Site / Project", 22, None), ("Payment", 14, None),
                ("Subtotal", 13, MONEY_FMT), ("Discount", 12, MONEY_FMT), ("Tax Rate %", 11, "General"),
                ("Tax", 12, MONEY_FMT), ("Total", 14, MONEY_FMT), ("Status", 10, None),
                ("Paid Date", 17, DATE_FMT), ("Notes", 30, None), ("Void Reason", 26, None)]
ITEM_COLS = [("Invoice No", 14, None), ("Line", 6, "0"), ("Product ID", 11, "0"), ("SKU", 14, None),
             ("Item", 36, None), ("Unit", 9, None), ("Qty", 10, "General"),
             ("Unit Price", 13, MONEY_FMT), ("Line Total", 14, MONEY_FMT)]
MOVE_COLS = [("Date", 17, DATE_FMT), ("Product ID", 11, "0"), ("SKU", 14, None), ("Item", 36, None),
             ("Change", 11, "General"), ("Balance", 11, "General"), ("Type", 11, None),
             ("Reference", 16, None), ("Note", 36, None)]
SETTING_COLS = [("Key", 24, None), ("Value", 36, None), ("Description", 52, None)]


# --------------------------------------------------------------------------- value parsing

def _str(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _float(v, default: float = 0.0) -> float:
    if v is None or v == "":
        return default
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return default


def _int(v, default: int = 0) -> int:
    return int(_float(v, default))


def _bool(v) -> bool:
    if isinstance(v, bool):
        return v
    return _str(v).lower() in ("yes", "y", "true", "1")


def _dt(v) -> Optional[datetime]:
    if isinstance(v, datetime):
        return v
    s = _str(v)
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def _rows(ws) -> Iterable[dict]:
    it = ws.iter_rows(values_only=True)
    headers = next(it, None)
    if not headers:
        return
    keys = [_str(h) for h in headers]
    for row in it:
        if row is None or all(v is None or v == "" for v in row):
            continue
        yield dict(zip(keys, row))


def _coerce_setting(key, value):
    default = DEFAULT_SETTINGS[key]
    if isinstance(default, bool):
        return _bool(value)
    if isinstance(default, int):
        return _int(value, default)
    if isinstance(default, float):
        return _float(value, default)
    return _str(value)


def _make_writable(path: str) -> None:
    try:
        os.chmod(path, os.stat(path).st_mode | stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass


def _make_readonly(path: str) -> None:
    try:
        os.chmod(path, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
    except OSError:
        pass


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


# --------------------------------------------------------------------------- store

class Store:
    def __init__(self, data_dir: str, password: str = "", backup_keep: int = 30):
        self.data_dir = os.path.abspath(data_dir)
        self.path = os.path.join(self.data_dir, DATA_FILENAME)
        self.backup_dir = os.path.join(self.data_dir, "backups")
        self.invoice_dir = os.path.join(self.data_dir, "invoices")
        self.password = password
        self.backup_keep = backup_keep

        self.products: dict[int, Product] = {}
        self.invoices: list[Invoice] = []
        self.stock_log: list[StockMove] = []
        self.settings: dict = dict(DEFAULT_SETTINGS)

        try:
            os.makedirs(self.data_dir, exist_ok=True)
            os.makedirs(self.invoice_dir, exist_ok=True)
        except OSError as e:
            raise StorageError(f"Cannot create the data folder {self.data_dir}: {e}") from e

        self.is_new = not os.path.exists(self.path)
        if self.is_new:
            self._save()
        else:
            self._load()

    # ------------------------------------------------------------------ queries

    @property
    def currency(self) -> str:
        return self.settings.get("currency", "$")

    def active_products(self) -> list[Product]:
        return sorted((p for p in self.products.values() if p.active),
                      key=lambda p: (p.category.lower(), p.name.lower()))

    def categories(self) -> list[str]:
        return sorted({p.category for p in self.products.values() if p.active and p.category},
                      key=str.lower)

    def find_invoice(self, number: str) -> Optional[Invoice]:
        for inv in self.invoices:
            if inv.number == number:
                return inv
        return None

    def low_stock_products(self) -> list[Product]:
        return [p for p in self.active_products() if p.status != "OK"]

    def compute_totals(self, pairs, discount: float = 0.0):
        """pairs = [(qty, unit_price), ...] -> (subtotal, discount, tax, total)."""
        subtotal = to_money(sum(to_money(q * p) for q, p in pairs))
        discount = to_money(discount or 0)
        if discount < 0:
            raise ValidationError("Discount cannot be negative.")
        if discount > subtotal:
            raise ValidationError("Discount cannot be larger than the subtotal.")
        rate = float(self.settings.get("tax_rate") or 0)
        tax = to_money((subtotal - discount) * rate / 100)
        total = to_money(subtotal - discount + tax)
        return subtotal, discount, tax, total

    # ------------------------------------------------------------------ products

    def add_product(self, *, name, sku="", category="", unit="pcs", price=0.0,
                    stock=0.0, min_stock=0.0) -> Product:
        with self._transaction():
            return self._add_product(name=name, sku=sku, category=category, unit=unit,
                                     price=price, stock=stock, min_stock=min_stock)

    def _add_product(self, *, name, sku, category, unit, price, stock, min_stock) -> Product:
        name, sku, category, unit = (_str(name), _str(sku), _str(category), _str(unit) or "pcs")
        price, stock, min_stock = to_money(price), to_qty(stock), to_qty(min_stock)
        self._validate_product(None, name, sku, price, min_stock)
        if stock < 0:
            raise ValidationError("Opening stock cannot be negative.")
        pid = max(self.products, default=0) + 1
        now = _now()
        p = Product(id=pid, sku=sku or f"P{pid:04d}", name=name, category=category, unit=unit,
                    price=price, stock=stock, min_stock=min_stock, created=now, updated=now)
        self._validate_product(None, name, p.sku, price, min_stock)
        self.products[pid] = p
        if stock:
            self._log(p, stock, MOVE_OPENING, note="Opening stock")
        return p

    def update_product(self, pid: int, *, name, sku, category, unit, price, min_stock) -> Product:
        p = self._product(pid)
        name, sku, category, unit = _str(name), _str(sku), _str(category), _str(unit) or "pcs"
        price, min_stock = to_money(price), to_qty(min_stock)
        self._validate_product(pid, name, sku, price, min_stock)
        if not sku:
            raise ValidationError("SKU / code cannot be empty.")
        with self._transaction():
            p.name, p.sku, p.category, p.unit = name, sku, category, unit
            p.price, p.min_stock, p.updated = price, min_stock, _now()
        return self.products[pid]

    def delete_product(self, pid: int) -> str:
        """Delete a product. If it has sales or stock history it is archived instead,
        so old invoices and the stock log stay complete. Returns 'deleted' or 'archived'."""
        p = self._product(pid)
        used = (any(l.product_id == pid for inv in self.invoices for l in inv.lines)
                or any(m.product_id == pid for m in self.stock_log))
        with self._transaction():
            if used:
                p.active, p.updated = False, _now()
            else:
                del self.products[pid]
        return "archived" if used else "deleted"

    def restore_product(self, pid: int) -> None:
        p = self._product(pid)
        with self._transaction():
            p.active, p.updated = True, _now()

    def receive_stock(self, pid: int, qty, reference: str = "", note: str = "") -> Product:
        p = self._product(pid)
        qty = to_qty(qty)
        if qty <= 0:
            raise ValidationError("Quantity received must be greater than zero.")
        with self._transaction():
            p.stock = to_qty(p.stock + qty)
            p.updated = _now()
            self._log(p, qty, MOVE_RESTOCK, reference=_str(reference), note=_str(note))
        return self.products[pid]

    def adjust_stock(self, pid: int, counted, note: str = "") -> Product:
        """Set stock to a physically counted quantity (corrections, damage, losses)."""
        p = self._product(pid)
        counted = to_qty(counted)
        if counted < 0:
            raise ValidationError("Counted quantity cannot be negative.")
        change = to_qty(counted - p.stock)
        if change == 0:
            return p
        with self._transaction():
            p.stock = counted
            p.updated = _now()
            self._log(p, change, MOVE_ADJUST, note=_str(note) or "Stock count")
        return self.products[pid]

    def _product(self, pid: int) -> Product:
        p = self.products.get(pid)
        if p is None:
            raise ValidationError("That product no longer exists.")
        return p

    def _validate_product(self, pid, name, sku, price, min_stock):
        if not name:
            raise ValidationError("Product name is required.")
        if price < 0:
            raise ValidationError("Price cannot be negative.")
        if min_stock < 0:
            raise ValidationError("Low-stock level cannot be negative.")
        if sku:
            for other in self.products.values():
                if other.id != pid and other.sku.lower() == sku.lower():
                    raise ValidationError(f"SKU “{sku}” is already used by “{other.name}”.")

    def _log(self, p: Product, change, type_, reference="", note=""):
        self.stock_log.append(StockMove(date=_now(), product_id=p.id, sku=p.sku, name=p.name,
                                        change=to_qty(change), balance=p.stock, type=type_,
                                        reference=reference, note=note))

    # ------------------------------------------------------------------ invoices

    def create_invoice(self, items, *, customer="", phone="", site="", payment="Cash",
                       discount=0.0, notes="") -> Invoice:
        """items = [(product_id, qty, unit_price), ...]. Saves the invoice and takes the
        quantities out of stock in one step."""
        items = list(items)
        if not items:
            raise ValidationError("The sale has no items.")
        if payment not in PAYMENT_METHODS:
            raise ValidationError(f"Unknown payment method “{payment}”.")

        lines, needed = [], {}
        for pid, qty, price in items:
            p = self.products.get(pid)
            if p is None or not p.active:
                raise ValidationError("A product in this sale no longer exists. Remove it and try again.")
            qty, price = to_qty(qty), to_money(price)
            if qty <= 0:
                raise ValidationError(f"Quantity for “{p.name}” must be greater than zero.")
            if price < 0:
                raise ValidationError(f"Price for “{p.name}” cannot be negative.")
            lines.append(InvoiceLine(p.id, p.sku, p.name, p.unit, qty, price))
            needed[pid] = to_qty(needed.get(pid, 0) + qty)

        if not self.settings.get("allow_negative_stock"):
            for pid, qty in needed.items():
                p = self.products[pid]
                if qty > p.stock:
                    raise ValidationError(
                        f"Not enough stock for “{p.name}”: {fmt_qty(p.stock)} {p.unit} available, "
                        f"{fmt_qty(qty)} {p.unit} in this sale.")

        subtotal, discount, tax, total = self.compute_totals(
            [(l.qty, l.unit_price) for l in lines], discount)
        unpaid = payment == UNPAID_METHOD
        now = _now()
        with self._transaction():
            inv = Invoice(number=self._next_invoice_number(), date=now, customer=_str(customer),
                          phone=_str(phone), site=_str(site), payment=payment, subtotal=subtotal,
                          discount=discount, tax_rate=float(self.settings.get("tax_rate") or 0),
                          tax=tax, total=total, status=STATUS_UNPAID if unpaid else STATUS_PAID,
                          notes=_str(notes), paid_date=None if unpaid else now, lines=lines)
            for line in lines:
                p = self.products[line.product_id]
                p.stock = to_qty(p.stock - line.qty)
                p.updated = now
                self._log(p, -line.qty, MOVE_SALE, reference=inv.number, note=inv.customer)
            self.invoices.append(inv)
        return self.find_invoice(inv.number)

    def mark_paid(self, number: str, payment: str) -> Invoice:
        inv = self.find_invoice(number)
        if inv is None:
            raise ValidationError(f"Invoice {number} not found.")
        if inv.status != STATUS_UNPAID:
            raise ValidationError(f"Invoice {number} is {inv.status.lower()}, not unpaid.")
        if payment not in PAYMENT_METHODS or payment == UNPAID_METHOD:
            raise ValidationError("Choose how the invoice was paid.")
        with self._transaction():
            inv.status, inv.payment, inv.paid_date = STATUS_PAID, payment, _now()
        return self.find_invoice(number)

    def void_invoice(self, number: str, reason: str) -> Invoice:
        """Cancel an invoice and put its items back into stock."""
        inv = self.find_invoice(number)
        if inv is None:
            raise ValidationError(f"Invoice {number} not found.")
        if inv.status == STATUS_VOID:
            raise ValidationError(f"Invoice {number} is already void.")
        reason = _str(reason)
        if not reason:
            raise ValidationError("Please give a reason for voiding the invoice.")
        with self._transaction():
            inv.status, inv.void_reason = STATUS_VOID, reason
            for line in inv.lines:
                p = self.products.get(line.product_id)
                if p is None:
                    continue
                p.stock = to_qty(p.stock + line.qty)
                p.updated = _now()
                self._log(p, line.qty, MOVE_VOID, reference=inv.number, note=reason)
        return self.find_invoice(number)

    def _next_invoice_number(self) -> str:
        prefix = self.settings.get("invoice_prefix", "")
        used = {inv.number for inv in self.invoices}
        highest = 0
        for number in used:
            if number.startswith(prefix):
                m = re.search(r"(\d+)$", number)
                if m:
                    highest = max(highest, int(m.group(1)))
        n = max(int(self.settings.get("next_invoice_no") or 1), highest + 1)
        while f"{prefix}{n:06d}" in used:
            n += 1
        self.settings["next_invoice_no"] = n + 1
        return f"{prefix}{n:06d}"

    # ------------------------------------------------------------------ settings

    def update_settings(self, values: dict) -> None:
        new = dict(self.settings)
        for key, value in values.items():
            if key in DEFAULT_SETTINGS:
                new[key] = _coerce_setting(key, value)
        if not new["company_name"]:
            raise ValidationError("Company name is required.")
        if not 0 <= new["tax_rate"] <= 100:
            raise ValidationError("Tax rate must be between 0 and 100.")
        if new["next_invoice_no"] < 1:
            raise ValidationError("Next invoice number must be at least 1.")
        with self._transaction():
            self.settings = new

    # ------------------------------------------------------------------ samples / export

    def load_sample_data(self) -> None:
        samples = [
            ("CEM-50", "Portland Cement 50kg", "Cement & Concrete", "bag", 9.50, 400, 50),
            ("SND-RV", "River Sand", "Aggregates", "m³", 28.00, 60, 10),
            ("GRV-34", "Gravel 3/4\"", "Aggregates", "m³", 35.00, 45, 10),
            ("BLK-6", "Concrete Block 6\"", "Blocks & Bricks", "pcs", 1.20, 3000, 500),
            ("BLK-8", "Concrete Block 8\"", "Blocks & Bricks", "pcs", 1.45, 2200, 500),
            ("BRK-RD", "Red Clay Brick", "Blocks & Bricks", "pcs", 0.55, 8000, 1000),
            ("RBR-10", "Rebar Y10 x 6m", "Steel", "pcs", 6.80, 350, 60),
            ("RBR-12", "Rebar Y12 x 6m", "Steel", "pcs", 9.40, 280, 60),
            ("RBR-16", "Rebar Y16 x 6m", "Steel", "pcs", 16.50, 120, 30),
            ("BWR-20", "Binding Wire 20kg", "Steel", "roll", 32.00, 25, 5),
            ("PLY-18", "Plywood 18mm 4x8", "Timber & Boards", "sheet", 38.00, 70, 15),
            ("TMB-24", "Timber 2x4 x 12ft", "Timber & Boards", "pcs", 7.25, 240, 40),
            ("NAL-3", "Wire Nails 3\"", "Hardware", "kg", 2.40, 150, 25),
            ("RFS-28", "Roofing Sheet G28 x 3m", "Roofing", "sheet", 14.00, 180, 30),
            ("PVC-4", "PVC Pipe 4\" x 6m", "Plumbing", "pcs", 12.50, 90, 20),
            ("PNT-20", "Emulsion Paint White 20L", "Paint", "pcs", 45.00, 8, 10),
            ("TIL-60", "Floor Tiles 60x60 (box)", "Finishes", "box", 22.00, 0, 10),
            ("WBR-01", "Wheelbarrow Heavy Duty", "Tools", "pcs", 75.00, 6, 2),
        ]
        with self._transaction():
            for sku, name, cat, unit, price, stock, min_stock in samples:
                if any(p.sku.lower() == sku.lower() for p in self.products.values()):
                    continue
                self._add_product(name=name, sku=sku, category=cat, unit=unit, price=price,
                                  stock=stock, min_stock=min_stock)

    def export_copy(self, dest: str) -> None:
        """Write an unprotected, editable copy of all data (the master file is untouched)."""
        try:
            self._build_workbook(protect=False).save(dest)
        except OSError as e:
            raise StorageError(f"Could not export to {dest}: {e}") from e

    def view_copy(self) -> str:
        """Copy the master file to a temp folder for viewing, so opening it in Excel
        never locks the real file."""
        folder = os.path.join(tempfile.gettempdir(), "site_pos_view")
        os.makedirs(folder, exist_ok=True)
        dest = os.path.join(folder, f"site_pos_view_{datetime.now():%Y%m%d_%H%M%S}.xlsx")
        shutil.copyfile(self.path, dest)
        _make_readonly(dest)
        return dest

    # ------------------------------------------------------------------ persistence

    @contextmanager
    def _transaction(self):
        """Apply changes in memory, then save. If saving fails, reload from disk so the
        app never shows data that is not in the file."""
        try:
            yield
            self._save()
        except BaseException:
            self._rollback()
            raise

    def _rollback(self):
        if os.path.exists(self.path):
            try:
                self._load()
                return
            except StorageError:
                pass
        self.products, self.invoices, self.stock_log = {}, [], []
        self.settings = dict(DEFAULT_SETTINGS)

    def _load(self) -> None:
        try:
            wb = load_workbook(self.path, data_only=True)
        except Exception as e:  # corrupt / not an xlsx / no access
            raise StorageError(f"Could not open the data file:\n{self.path}\n\n{e}") from e
        try:
            products: dict[int, Product] = {}
            if "Products" in wb.sheetnames:
                for r in _rows(wb["Products"]):
                    pid = _int(r.get("ID"))
                    if pid <= 0:
                        continue
                    products[pid] = Product(
                        id=pid, sku=_str(r.get("SKU")), name=_str(r.get("Name")),
                        category=_str(r.get("Category")), unit=_str(r.get("Unit")) or "pcs",
                        price=to_money(_float(r.get("Price"))), stock=to_qty(_float(r.get("Stock"))),
                        min_stock=to_qty(_float(r.get("Min Stock"))),
                        active=_bool(r.get("Active", "Yes")),
                        created=_dt(r.get("Created")), updated=_dt(r.get("Updated")))

            lines: dict[str, list] = {}
            if "Invoice Items" in wb.sheetnames:
                for r in _rows(wb["Invoice Items"]):
                    num = _str(r.get("Invoice No"))
                    if not num:
                        continue
                    lines.setdefault(num, []).append((_int(r.get("Line")), InvoiceLine(
                        product_id=_int(r.get("Product ID")), sku=_str(r.get("SKU")),
                        name=_str(r.get("Item")), unit=_str(r.get("Unit")),
                        qty=to_qty(_float(r.get("Qty"))), unit_price=to_money(_float(r.get("Unit Price"))))))

            invoices: list[Invoice] = []
            if "Invoices" in wb.sheetnames:
                for r in _rows(wb["Invoices"]):
                    num = _str(r.get("Invoice No"))
                    if not num:
                        continue
                    invoices.append(Invoice(
                        number=num, date=_dt(r.get("Date")) or datetime.min,
                        customer=_str(r.get("Customer")), phone=_str(r.get("Phone")),
                        site=_str(r.get("Site / Project")), payment=_str(r.get("Payment")) or "Cash",
                        subtotal=to_money(_float(r.get("Subtotal"))), discount=to_money(_float(r.get("Discount"))),
                        tax_rate=_float(r.get("Tax Rate %")), tax=to_money(_float(r.get("Tax"))),
                        total=to_money(_float(r.get("Total"))), status=_str(r.get("Status")) or STATUS_PAID,
                        paid_date=_dt(r.get("Paid Date")), notes=_str(r.get("Notes")),
                        void_reason=_str(r.get("Void Reason")),
                        lines=[l for _, l in sorted(lines.get(num, []), key=lambda t: t[0])]))

            moves: list[StockMove] = []
            if "Stock Log" in wb.sheetnames:
                for r in _rows(wb["Stock Log"]):
                    moves.append(StockMove(
                        date=_dt(r.get("Date")) or datetime.min, product_id=_int(r.get("Product ID")),
                        sku=_str(r.get("SKU")), name=_str(r.get("Item")),
                        change=to_qty(_float(r.get("Change"))), balance=to_qty(_float(r.get("Balance"))),
                        type=_str(r.get("Type")), reference=_str(r.get("Reference")),
                        note=_str(r.get("Note"))))

            settings = dict(DEFAULT_SETTINGS)
            if "Settings" in wb.sheetnames:
                for r in _rows(wb["Settings"]):
                    key = _str(r.get("Key"))
                    if key in DEFAULT_SETTINGS:
                        settings[key] = _coerce_setting(key, r.get("Value"))
        finally:
            wb.close()

        self.products, self.invoices, self.stock_log, self.settings = products, invoices, moves, settings

    def _save(self) -> None:
        wb = self._build_workbook(protect=True)
        self._backup_if_due()
        fd, tmp = tempfile.mkstemp(prefix=".~site_pos_", suffix=".xlsx", dir=self.data_dir)
        os.close(fd)
        try:
            wb.save(tmp)
            if os.path.exists(self.path):
                _make_writable(self.path)
            os.replace(tmp, self.path)
        except PermissionError as e:
            raise StorageError(LOCKED_MSG) from e
        except OSError as e:
            raise StorageError(f"Could not save the data file:\n{e}") from e
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            if os.path.exists(self.path):
                _make_readonly(self.path)

    def _backup_if_due(self) -> None:
        """Keep one copy of the file per day (the state before the day's first change)."""
        if not os.path.exists(self.path):
            return
        try:
            os.makedirs(self.backup_dir, exist_ok=True)
            dest = os.path.join(self.backup_dir, f"site_pos_{datetime.now():%Y-%m-%d}.xlsx")
            if not os.path.exists(dest):
                shutil.copy2(self.path, dest)
            backups = sorted(glob.glob(os.path.join(self.backup_dir, "site_pos_*.xlsx")))
            for old in backups[:-self.backup_keep] if self.backup_keep else []:
                _make_writable(old)
                os.remove(old)
        except OSError:
            pass  # a failed backup must never block a sale

    def _build_workbook(self, protect: bool) -> Workbook:
        wb = Workbook()
        wb.remove(wb.active)
        self._write_summary(wb, protect)

        product_rows = [(p.id, p.sku, p.name, p.category, p.unit, p.price, p.stock, p.min_stock,
                         p.stock_value, p.status if p.active else "ARCHIVED",
                         "Yes" if p.active else "No", p.created, p.updated)
                        for p in sorted(self.products.values(), key=lambda p: p.id)]
        self._write_sheet(wb, "Products", PRODUCT_COLS, product_rows, protect)

        self._write_sheet(wb, "Invoices", INVOICE_COLS, [
            (i.number, i.date, i.customer, i.phone, i.site, i.payment, i.subtotal, i.discount,
             i.tax_rate, i.tax, i.total, i.status, i.paid_date, i.notes, i.void_reason)
            for i in self.invoices], protect)

        self._write_sheet(wb, "Invoice Items", ITEM_COLS, [
            (i.number, n, l.product_id, l.sku, l.name, l.unit, l.qty, l.unit_price, l.total)
            for i in self.invoices for n, l in enumerate(i.lines, 1)], protect)

        self._write_sheet(wb, "Stock Log", MOVE_COLS, [
            (m.date, m.product_id, m.sku, m.name, m.change, m.balance, m.type, m.reference, m.note)
            for m in self.stock_log], protect)

        self._write_sheet(wb, "Settings", SETTING_COLS, [
            (k, self.settings.get(k, v), SETTING_DESCRIPTIONS.get(k, ""))
            for k, v in DEFAULT_SETTINGS.items()], protect)

        if protect and self.password:
            wb.security = WorkbookProtection(workbookPassword=self.password, lockStructure=True)
        return wb

    def _write_sheet(self, wb, title, cols, rows, protect):
        ws = wb.create_sheet(title)
        ws.append([c[0] for c in cols])
        for row in rows:
            ws.append(list(row))
        for idx, (header, width, fmt) in enumerate(cols, 1):
            ws.column_dimensions[get_column_letter(idx)].width = width
            cell = ws.cell(row=1, column=idx)
            cell.font, cell.fill = HEADER_FONT, HEADER_FILL
            cell.alignment = Alignment(vertical="center")
            if fmt:
                for (c,) in ws.iter_rows(min_row=2, min_col=idx, max_col=idx):
                    c.number_format = fmt
        ws.row_dimensions[1].height = 22
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{max(ws.max_row, 1)}"
        if protect:
            self._protect(ws)

    def _write_summary(self, wb, protect):
        ws = wb.create_sheet("Summary")
        cur = self.currency
        active = [p for p in self.products.values() if p.active]
        valid = [i for i in self.invoices if i.status != STATUS_VOID]
        ws["A1"] = self.settings.get("company_name", "")
        ws["A1"].font = TITLE_FONT
        ws["A2"] = "This file is maintained by the Site POS app. Open the app to make changes."
        ws["A2"].font = Font(italic=True, color="6B7280")
        rows = [
            ("Last saved", _now(), DATE_FMT),
            ("Active products", len(active), "0"),
            (f"Stock value ({cur})", to_money(sum(p.stock_value for p in active)), MONEY_FMT),
            ("Items low on stock", sum(1 for p in active if p.status == "LOW"), "0"),
            ("Items out of stock", sum(1 for p in active if p.status == "OUT"), "0"),
            ("Invoices (excluding void)", len(valid), "0"),
            (f"Total sales ({cur})", to_money(sum(i.total for i in valid)), MONEY_FMT),
            (f"Unpaid invoices ({cur})",
             to_money(sum(i.total for i in valid if i.status == STATUS_UNPAID)), MONEY_FMT),
        ]
        for n, (label, value, fmt) in enumerate(rows, 4):
            ws.cell(row=n, column=1, value=label).font = Font(bold=True)
            c = ws.cell(row=n, column=2, value=value)
            c.number_format = fmt
            c.alignment = Alignment(horizontal="right")
        ws.column_dimensions["A"].width = 30
        ws.column_dimensions["B"].width = 22
        if protect:
            self._protect(ws)

    def _protect(self, ws):
        ws.protection.sheet = True
        if self.password:
            ws.protection.password = self.password
        ws.protection.autoFilter = False   # filtering is allowed for viewing
        ws.protection.formatColumns = False
