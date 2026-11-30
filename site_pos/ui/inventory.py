"""Inventory tab: product list, prices, stock levels, receiving and stock counts."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from ..formatting import fmt_money, fmt_qty
from ..storage import StorageError, ValidationError
from .widgets import ProductDialog, StockDialog, make_table, selected_iid

ALL = "All categories"


class InventoryTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=12)
        self.app, self.store = app, app.store
        card = ttk.Frame(self, style="Card.TFrame", padding=14)
        card.pack(fill="both", expand=True)

        bar = ttk.Frame(card, style="Card.TFrame")
        bar.pack(fill="x")
        ttk.Label(bar, text="Inventory", style="CardH2.TLabel").pack(side="left")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh())
        ttk.Entry(bar, textvariable=self.search_var, width=24).pack(side="left", padx=(18, 8))
        self.cat_var = tk.StringVar(value=ALL)
        self.cat_combo = ttk.Combobox(bar, textvariable=self.cat_var, state="readonly", width=20)
        self.cat_combo.pack(side="left")
        self.cat_combo.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.low_only = tk.BooleanVar()
        ttk.Checkbutton(bar, text="Low / out only", variable=self.low_only, command=self.refresh).pack(side="left", padx=10)
        self.show_archived = tk.BooleanVar()
        ttk.Checkbutton(bar, text="Show archived", variable=self.show_archived, command=self.refresh).pack(side="left")

        actions = ttk.Frame(card, style="Card.TFrame")
        actions.pack(fill="x", pady=(12, 10))
        ttk.Button(actions, text="+  New Product", style="Accent.TButton", command=self.new_product).pack(side="left")
        ttk.Button(actions, text="Edit", command=self.edit_product).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Receive Stock", command=lambda: self.stock("receive")).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Adjust Count", command=lambda: self.stock("adjust")).pack(side="left", padx=(8, 0))
        self.del_btn = ttk.Button(actions, text="Delete", style="Danger.TButton", command=self.delete_or_restore)
        self.del_btn.pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="View in Excel", command=self.app.view_in_excel).pack(side="right")

        frame, self.tree = make_table(card, [
            ("sku", "SKU", 100, "w", False), ("name", "Product", 260, "w", True),
            ("cat", "Category", 150, "w", False), ("unit", "Unit", 70, "w", False),
            ("price", "Price", 100, "e", False), ("stock", "In Stock", 90, "e", False),
            ("min", "Alert At", 80, "e", False), ("value", "Stock Value", 120, "e", False),
            ("status", "Status", 90, "center", False)], height=16)
        frame.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.edit_product())
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._update_buttons())

        self.summary = ttk.Label(card, text="", style="CardMuted.TLabel")
        self.summary.pack(anchor="w", pady=(10, 0))
        self.refresh()

    def refresh(self):
        cur = self.store.currency
        cats = [ALL] + self.store.categories()
        self.cat_combo.configure(values=cats)
        if self.cat_var.get() not in cats:
            self.cat_var.set(ALL)
        keep = selected_iid(self.tree)
        term = self.search_var.get().strip().lower()
        cat = self.cat_var.get()
        self.tree.delete(*self.tree.get_children())
        products = sorted(self.store.products.values(), key=lambda p: (not p.active, p.category.lower(), p.name.lower()))
        for p in products:
            if not p.active and not self.show_archived.get():
                continue
            if cat != ALL and p.category != cat:
                continue
            if term and term not in f"{p.name} {p.sku} {p.category}".lower():
                continue
            if self.low_only.get() and (p.status == "OK" or not p.active):
                continue
            status = {"OK": "OK", "LOW": "LOW", "OUT": "OUT"}[p.status] if p.active else "ARCHIVED"
            tag = ("muted",) if not p.active else {"LOW": ("low",), "OUT": ("out",)}.get(p.status, ())
            self.tree.insert("", "end", iid=str(p.id), tags=tag, values=(
                p.sku, p.name, p.category, p.unit, fmt_money(p.price, cur),
                fmt_qty(p.stock), fmt_qty(p.min_stock) if p.min_stock else "-",
                fmt_money(p.stock_value, cur), status))
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)

        active = self.store.active_products()
        low = sum(1 for p in active if p.status == "LOW")
        out = sum(1 for p in active if p.status == "OUT")
        value = sum(p.stock_value for p in active)
        self.summary.configure(text=f"{len(active)} products   ·   Stock value {fmt_money(value, cur)}   ·   "
                                    f"{low} low on stock   ·   {out} out of stock")
        self._update_buttons()

    def _selected(self):
        iid = selected_iid(self.tree)
        if not iid:
            messagebox.showinfo("Select a product", "Select a product in the list first.", parent=self)
            return None
        return self.store.products.get(int(iid))

    def _update_buttons(self):
        iid = selected_iid(self.tree)
        p = self.store.products.get(int(iid)) if iid else None
        self.del_btn.configure(text="Restore" if p and not p.active else "Delete")

    def new_product(self):
        dlg = ProductDialog(self, self.store)
        if dlg.result:
            self.app.on_data_changed()
            self.tree.selection_set(str(dlg.result.id))
            self.tree.see(str(dlg.result.id))
            self.app.set_status(f"Added “{dlg.result.name}”.", "ok")

    def edit_product(self):
        p = self._selected()
        if p and ProductDialog(self, self.store, p).result:
            self.app.on_data_changed()
            self.app.set_status(f"Saved “{p.name}”.", "ok")

    def stock(self, mode):
        p = self._selected()
        if not p:
            return
        if not p.active:
            messagebox.showinfo("Archived", "Restore this product before changing its stock.", parent=self)
            return
        dlg = StockDialog(self, self.store, p, mode)
        if dlg.result:
            self.app.on_data_changed()
            q = self.store.products[p.id]
            self.app.set_status(f"“{q.name}” now has {fmt_qty(q.stock)} {q.unit} in stock.", "ok")

    def delete_or_restore(self):
        p = self._selected()
        if not p:
            return
        try:
            if not p.active:
                self.store.restore_product(p.id)
                self.app.set_status(f"Restored “{p.name}”.", "ok")
            else:
                if not messagebox.askyesno("Delete product",
                                           f"Delete “{p.name}”?\n\nProducts that have sales or stock history are "
                                           "archived instead, so past invoices stay complete.", parent=self):
                    return
                result = self.store.delete_product(p.id)
                self.app.set_status(f"“{p.name}” {result}.", "ok")
        except (ValidationError, StorageError) as e:
            messagebox.showerror("Not saved", str(e), parent=self)
        self.app.on_data_changed()
