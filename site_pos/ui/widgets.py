"""Reusable widgets: scrollable area, sortable tables, modal dialogs."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tkinter as tk
from tkinter import messagebox, ttk

from ..formatting import fmt_qty, parse_number
from ..storage import PAYMENT_METHODS, UNITS, UNPAID_METHOD, StorageError, ValidationError
from .theme import C


def open_path(path: str) -> None:
    """Open a file or folder with the operating system's default program."""
    if sys.platform.startswith("win"):
        os.startfile(path)  # noqa: S606 - local file chosen by the app
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


# --------------------------------------------------------------------------- scroll area

class ScrollableFrame(ttk.Frame):
    """A vertically scrolling container; put children in ``.inner``."""

    def __init__(self, master, bg=C["surface"]):
        super().__init__(master, style="Card.TFrame")
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.vsb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._on_resize)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vsb.pack(side="right", fill="y")
        self.resize_callbacks = []
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind_all(seq, self._on_wheel, add="+")

    def _on_resize(self, event):
        self.canvas.itemconfigure(self._win, width=event.width)
        for cb in self.resize_callbacks:
            cb(event.width)

    def _on_wheel(self, event):
        w = self.winfo_containing(event.x_root, event.y_root)
        if w is None or not str(w).startswith(str(self)):
            return
        if self.inner.winfo_reqheight() <= self.canvas.winfo_height():
            return
        if event.num == 4:
            step = -1
        elif event.num == 5:
            step = 1
        else:
            step = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(step * 3, "units")

    def scroll_top(self):
        self.canvas.yview_moveto(0)


# --------------------------------------------------------------------------- tables

def _sort_key(value: str, numeric: bool):
    if numeric:
        cleaned = re.sub(r"[^0-9.\-]", "", value.split(" ")[0] if value else "")
        try:
            return (0, float(cleaned))
        except ValueError:
            return (1, 0.0)
    return (0, value.lower())


def make_table(parent, columns, height=10, selectmode="browse"):
    """columns = [(id, heading, width, anchor, stretch), ...]. Right-aligned ('e')
    columns sort numerically. Returns (frame, tree)."""
    frame = ttk.Frame(parent, style="Card.TFrame")
    tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings",
                        height=height, selectmode=selectmode)
    vsb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=vsb.set)
    tree.grid(row=0, column=0, sticky="nsew")
    vsb.grid(row=0, column=1, sticky="ns")
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)

    state = {}

    def sort_by(col, numeric):
        reverse = state.get(col, False)
        items = [(tree.set(iid, col), iid) for iid in tree.get_children("")]
        items.sort(key=lambda t: _sort_key(t[0], numeric), reverse=reverse)
        for idx, (_, iid) in enumerate(items):
            tree.move(iid, "", idx)
        state.clear()
        state[col] = not reverse

    for cid, heading, width, anchor, stretch in columns:
        tree.heading(cid, text=heading, anchor=anchor,
                     command=lambda c=cid, n=(anchor == "e"): sort_by(c, n))
        tree.column(cid, width=width, minwidth=40, anchor=anchor, stretch=stretch)

    tree.tag_configure("low", background=C["warn_bg"])
    tree.tag_configure("out", background=C["out_bg"])
    tree.tag_configure("muted", foreground=C["muted"])
    tree.tag_configure("unpaid", foreground=C["warn"])
    tree.tag_configure("void", foreground="#9CA3AF")
    tree.tag_configure("plus", foreground=C["success"])
    tree.tag_configure("minus", foreground=C["danger"])
    return frame, tree


def selected_iid(tree):
    sel = tree.selection()
    return sel[0] if sel else None


# --------------------------------------------------------------------------- dialogs

class Dialog(tk.Toplevel):
    """Modal dialog. Subclasses implement build(body) and apply() -> result.
    apply() may raise ValidationError / ValueError / StorageError to keep it open."""

    ok_text = "Save"

    def __init__(self, parent, title, subtitle=""):
        super().__init__(parent)
        self.withdraw()
        self.title(title)
        self.transient(parent.winfo_toplevel())
        self.resizable(False, False)
        self.configure(bg=C["surface"])
        self.result = None
        self.first_field = None

        outer = ttk.Frame(self, style="Card.TFrame", padding=(22, 18, 22, 8))
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text=title, style="CardH2.TLabel").pack(anchor="w")
        if subtitle:
            ttk.Label(outer, text=subtitle, style="CardMuted.TLabel").pack(anchor="w", pady=(2, 0))
        body = ttk.Frame(outer, style="Card.TFrame")
        body.pack(fill="both", expand=True, pady=(12, 0))
        body.columnconfigure(1, weight=1)
        self.build(body)

        bar = ttk.Frame(self, style="Card.TFrame", padding=(22, 10, 22, 18))
        bar.pack(fill="x")
        ttk.Button(bar, text="Cancel", command=self.cancel).pack(side="right")
        ttk.Button(bar, text=self.ok_text, style="Accent.TButton", command=self.ok).pack(side="right", padx=(0, 8))

        self.bind("<Return>", lambda e: self.ok())
        self.bind("<KP_Enter>", lambda e: self.ok())
        self.bind("<Escape>", lambda e: self.cancel())
        self.protocol("WM_DELETE_WINDOW", self.cancel)

        self.update_idletasks()
        top = parent.winfo_toplevel()
        x = top.winfo_rootx() + (top.winfo_width() - self.winfo_reqwidth()) // 2
        y = top.winfo_rooty() + (top.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.deiconify()
        self.grab_set()
        if self.first_field is not None:
            self.first_field.focus_set()
            if isinstance(self.first_field, ttk.Entry):
                self.first_field.select_range(0, "end")
        self.wait_window()

    def row(self, body, r, label, widget, hint=None):
        ttk.Label(body, text=label, style="Card.TLabel").grid(row=r, column=0, sticky="w", pady=5, padx=(0, 14))
        widget.grid(row=r, column=1, sticky="ew", pady=5)
        if hint:
            ttk.Label(body, text=hint, style="CardMuted.TLabel").grid(row=r, column=2, sticky="w", padx=(10, 0))
        if self.first_field is None:
            self.first_field = widget
        return widget

    def build(self, body):
        raise NotImplementedError

    def apply(self):
        raise NotImplementedError

    def ok(self):
        try:
            self.result = self.apply()
        except (ValidationError, ValueError, StorageError) as e:
            messagebox.showerror("Please check", str(e), parent=self)
            return
        self.destroy()

    def cancel(self):
        self.result = None
        self.destroy()


class ProductDialog(Dialog):
    def __init__(self, parent, store, product=None):
        self.store, self.product = store, product
        super().__init__(parent, "Edit Product" if product else "New Product",
                         "Prices are per unit. Stock is changed with Receive Stock / Adjust Count."
                         if product else "Add an item you sell. Opening stock is optional.")

    def build(self, body):
        p = self.product
        self.v_name = tk.StringVar(value=p.name if p else "")
        self.v_sku = tk.StringVar(value=p.sku if p else "")
        self.v_cat = tk.StringVar(value=p.category if p else "")
        self.v_unit = tk.StringVar(value=p.unit if p else "pcs")
        self.v_price = tk.StringVar(value=f"{p.price:.2f}" if p else "")
        self.v_stock = tk.StringVar(value="0")
        self.v_min = tk.StringVar(value=fmt_qty(p.min_stock) if p else "0")
        self.row(body, 0, "Name *", ttk.Entry(body, textvariable=self.v_name, width=36))
        self.row(body, 1, "SKU / Code", ttk.Entry(body, textvariable=self.v_sku),
                 None if p else "blank = automatic")
        self.row(body, 2, "Category", ttk.Combobox(body, textvariable=self.v_cat, values=self.store.categories()))
        self.row(body, 3, "Unit", ttk.Combobox(body, textvariable=self.v_unit, values=UNITS))
        self.row(body, 4, f"Price ({self.store.currency}) *", ttk.Entry(body, textvariable=self.v_price))
        r = 5
        if not p:
            self.row(body, r, "Opening stock", ttk.Entry(body, textvariable=self.v_stock))
            r += 1
        self.row(body, r, "Low-stock alert at", ttk.Entry(body, textvariable=self.v_min), "0 = no alert")

    def apply(self):
        price = parse_number(self.v_price.get())
        min_stock = parse_number(self.v_min.get(), allow_empty=True)
        fields = dict(name=self.v_name.get(), sku=self.v_sku.get(), category=self.v_cat.get(),
                      unit=self.v_unit.get(), price=price, min_stock=min_stock)
        if self.product:
            return self.store.update_product(self.product.id, **fields)
        return self.store.add_product(stock=parse_number(self.v_stock.get(), allow_empty=True), **fields)


class StockDialog(Dialog):
    """mode 'receive' adds stock; mode 'adjust' sets the counted quantity."""

    def __init__(self, parent, store, product, mode="receive"):
        self.store, self.product, self.mode = store, product, mode
        self.ok_text = "Add to Stock" if mode == "receive" else "Save Count"
        title = "Receive Stock" if mode == "receive" else "Adjust Stock Count"
        super().__init__(parent, title,
                         f"{product.name} — currently {fmt_qty(product.stock)} {product.unit} in stock")

    def build(self, body):
        self.v_qty = tk.StringVar(value="" if self.mode == "receive" else fmt_qty(self.product.stock))
        self.v_ref = tk.StringVar()
        self.v_note = tk.StringVar()
        if self.mode == "receive":
            self.row(body, 0, "Quantity received *", ttk.Entry(body, textvariable=self.v_qty, width=30),
                     self.product.unit)
            self.row(body, 1, "Supplier / delivery note", ttk.Entry(body, textvariable=self.v_ref))
            self.row(body, 2, "Note", ttk.Entry(body, textvariable=self.v_note))
        else:
            self.row(body, 0, "Counted quantity *", ttk.Entry(body, textvariable=self.v_qty, width=30),
                     self.product.unit)
            self.row(body, 1, "Reason", ttk.Entry(body, textvariable=self.v_note), "e.g. damaged, stock take")

    def apply(self):
        qty = parse_number(self.v_qty.get())
        if self.mode == "receive":
            return self.store.receive_stock(self.product.id, qty, self.v_ref.get(), self.v_note.get())
        return self.store.adjust_stock(self.product.id, qty, self.v_note.get())


class LineDialog(Dialog):
    """Edit a cart line's quantity and unit price."""

    ok_text = "Update"

    def __init__(self, parent, product, qty, price, currency):
        self.product, self.qty, self.price, self.currency = product, qty, price, currency
        super().__init__(parent, "Edit Line", f"{product.name} — {fmt_qty(product.stock)} {product.unit} in stock")

    def build(self, body):
        self.v_qty = tk.StringVar(value=fmt_qty(self.qty))
        self.v_price = tk.StringVar(value=f"{self.price:.2f}")
        self.row(body, 0, "Quantity", ttk.Entry(body, textvariable=self.v_qty, width=24), self.product.unit)
        self.row(body, 1, f"Unit price ({self.currency})", ttk.Entry(body, textvariable=self.v_price),
                 f"list price {self.product.price:,.2f}")

    def apply(self):
        qty, price = parse_number(self.v_qty.get()), parse_number(self.v_price.get())
        if qty <= 0:
            raise ValidationError("Quantity must be greater than zero.")
        if price < 0:
            raise ValidationError("Price cannot be negative.")
        return qty, price


class TextDialog(Dialog):
    def __init__(self, parent, title, label, subtitle="", ok_text="OK", required=True):
        self.label, self.required, self.ok_text = label, required, ok_text
        super().__init__(parent, title, subtitle)

    def build(self, body):
        self.v = tk.StringVar()
        self.row(body, 0, self.label, ttk.Entry(body, textvariable=self.v, width=40))

    def apply(self):
        text = self.v.get().strip()
        if self.required and not text:
            raise ValidationError(f"{self.label} is required.")
        return text


class PaymentDialog(Dialog):
    ok_text = "Mark as Paid"

    def __init__(self, parent, invoice_no, total_text):
        self.invoice_no = invoice_no
        super().__init__(parent, "Record Payment", f"Invoice {invoice_no} — {total_text}")

    def build(self, body):
        methods = [m for m in PAYMENT_METHODS if m != UNPAID_METHOD]
        self.v = tk.StringVar(value=methods[0])
        self.row(body, 0, "Paid by", ttk.Combobox(body, textvariable=self.v, values=methods, state="readonly", width=24))

    def apply(self):
        return self.v.get()
