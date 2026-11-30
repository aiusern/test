import os
import stat
import sys

import pytest
from openpyxl import load_workbook

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from site_pos import storage  # noqa: E402
from site_pos.storage import (STATUS_PAID, STATUS_UNPAID, STATUS_VOID, Store,  # noqa: E402
                              StorageError, ValidationError)


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path), password="test-pass")


def make_cement(store, stock=100):
    return store.add_product(name="Cement 50kg", sku="CEM", category="Cement", unit="bag",
                             price=9.5, stock=stock, min_stock=10)


def test_new_store_creates_protected_readonly_file(store):
    assert os.path.exists(store.path)
    assert not os.stat(store.path).st_mode & stat.S_IWUSR
    wb = load_workbook(store.path)
    assert wb.sheetnames == ["Summary", "Products", "Invoices", "Invoice Items", "Stock Log", "Settings"]
    assert all(ws.protection.sheet for ws in wb.worksheets)


def test_product_roundtrip_and_opening_stock_logged(store, tmp_path):
    p = make_cement(store)
    again = Store(str(tmp_path), password="test-pass")
    q = again.products[p.id]
    assert (q.name, q.sku, q.unit, q.price, q.stock, q.min_stock) == ("Cement 50kg", "CEM", "bag", 9.5, 100, 10)
    assert [(m.type, m.change, m.balance) for m in again.stock_log] == [("OPENING", 100, 100)]


def test_duplicate_sku_rejected(store):
    make_cement(store)
    with pytest.raises(ValidationError):
        store.add_product(name="Other", sku="cem", price=1)


def test_sale_reduces_stock_and_persists(store, tmp_path):
    p = make_cement(store)
    inv = store.create_invoice([(p.id, 12, 9.5)], customer="ACME Builders", payment="Cash", discount=4)
    assert inv.number == "INV-000001"
    assert (inv.subtotal, inv.discount, inv.total, inv.status) == (114.0, 4.0, 110.0, STATUS_PAID)
    assert store.products[p.id].stock == 88

    again = Store(str(tmp_path), password="test-pass")
    inv2 = again.find_invoice("INV-000001")
    assert inv2.customer == "ACME Builders" and inv2.total == 110.0
    assert [(l.name, l.qty, l.unit_price) for l in inv2.lines] == [("Cement 50kg", 12, 9.5)]
    assert again.products[p.id].stock == 88
    assert again.settings["next_invoice_no"] == 2


def test_tax_applied_after_discount(store):
    store.update_settings({"tax_rate": 16})
    p = make_cement(store)
    inv = store.create_invoice([(p.id, 10, 10)], discount=10)
    assert (inv.subtotal, inv.discount, inv.tax, inv.total) == (100, 10, 14.4, 104.4)


def test_overselling_blocked_unless_allowed(store):
    p = make_cement(store, stock=5)
    with pytest.raises(ValidationError, match="Not enough stock"):
        store.create_invoice([(p.id, 3, 9.5), (p.id, 3, 9.5)])
    assert store.products[p.id].stock == 5
    store.update_settings({"allow_negative_stock": True})
    store.create_invoice([(p.id, 6, 9.5)])
    assert store.products[p.id].stock == -1


def test_void_restores_stock(store):
    p = make_cement(store)
    inv = store.create_invoice([(p.id, 20, 9.5)])
    store.void_invoice(inv.number, "Customer cancelled")
    assert store.products[p.id].stock == 100
    assert store.find_invoice(inv.number).status == STATUS_VOID
    with pytest.raises(ValidationError):
        store.void_invoice(inv.number, "again")


def test_on_account_then_mark_paid(store):
    p = make_cement(store)
    inv = store.create_invoice([(p.id, 1, 9.5)], payment="On Account")
    assert inv.status == STATUS_UNPAID and inv.paid_date is None
    store.mark_paid(inv.number, "Bank Transfer")
    inv = store.find_invoice(inv.number)
    assert inv.status == STATUS_PAID and inv.payment == "Bank Transfer" and inv.paid_date


def test_receive_and_adjust_stock(store):
    p = make_cement(store)
    store.receive_stock(p.id, 50, reference="DN-77")
    store.adjust_stock(p.id, 145, note="Damaged bags")
    assert store.products[p.id].stock == 145
    assert [(m.type, m.change) for m in store.stock_log] == [("OPENING", 100), ("RESTOCK", 50), ("ADJUST", -5)]
    with pytest.raises(ValidationError):
        store.receive_stock(p.id, 0)


def test_delete_archives_when_history_exists(store):
    used = make_cement(store)
    unused = store.add_product(name="Shovel", price=12)
    assert store.delete_product(unused.id) == "deleted"
    assert unused.id not in store.products
    assert store.delete_product(used.id) == "archived"
    assert not store.products[used.id].active


def test_failed_save_rolls_back(store, monkeypatch):
    p = make_cement(store)

    def boom(*a, **k):
        raise PermissionError("locked by Excel")

    monkeypatch.setattr(storage.os, "replace", boom)
    with pytest.raises(StorageError, match="close it"):
        store.create_invoice([(p.id, 10, 9.5)])
    assert store.products[p.id].stock == 100
    assert store.invoices == []


def test_export_copy_is_unprotected(store, tmp_path):
    make_cement(store)
    dest = str(tmp_path / "export.xlsx")
    store.export_copy(dest)
    wb = load_workbook(dest)
    assert not any(ws.protection.sheet for ws in wb.worksheets)
    assert wb["Products"]["C2"].value == "Cement 50kg"


def test_invoice_pdf(store, tmp_path):
    from site_pos.invoice_pdf import generate_invoice_pdf
    store.load_sample_data()
    ids = [p.id for p in store.active_products() if p.stock > 0][:3]
    inv = store.create_invoice([(i, 2, store.products[i].price) for i in ids], customer="Test & Co")
    out = generate_invoice_pdf(inv, store.settings, str(tmp_path / "inv.pdf"))
    with open(out, "rb") as fh:
        assert fh.read(4) == b"%PDF"
