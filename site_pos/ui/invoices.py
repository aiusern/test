"""Invoices tab: sales history, reprint, record payment, void."""
from __future__ import annotations

import tkinter as tk
from datetime import datetime, timedelta
from tkinter import messagebox, ttk

from ..formatting import fmt_money, fmt_qty
from ..storage import STATUS_PAID, STATUS_UNPAID, STATUS_VOID, StorageError, ValidationError
from .widgets import PaymentDialog, TextDialog, make_table, selected_iid

PERIODS = ("Today", "Last 7 days", "This month", "All time")
STATUSES = ("All statuses", "Paid", "Unpaid", "Void")


class InvoicesTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=12)
        self.app, self.store = app, app.store

        stats = ttk.Frame(self)
        stats.pack(fill="x", pady=(0, 12))
        self.stat_labels = {}
        for i, key in enumerate(("Sales", "Invoices", "Unpaid", "Average sale")):
            box = ttk.Frame(stats, style="Card.TFrame", padding=(16, 10))
            box.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 12, 0))
            stats.columnconfigure(i, weight=1)
            ttk.Label(box, text=key.upper(), style="CardMuted.TLabel").pack(anchor="w")
            lbl = ttk.Label(box, text="-", style="Stat.TLabel")
            lbl.pack(anchor="w")
            self.stat_labels[key] = lbl

        card = ttk.Frame(self, style="Card.TFrame", padding=14)
        card.pack(fill="both", expand=True)
        bar = ttk.Frame(card, style="Card.TFrame")
        bar.pack(fill="x")
        ttk.Label(bar, text="Invoices", style="CardH2.TLabel").pack(side="left")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh())
        ttk.Entry(bar, textvariable=self.search_var, width=24).pack(side="left", padx=(18, 8))
        self.period = tk.StringVar(value="All time")
        cb = ttk.Combobox(bar, textvariable=self.period, values=PERIODS, state="readonly", width=12)
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.status = tk.StringVar(value=STATUSES[0])
        cb = ttk.Combobox(bar, textvariable=self.status, values=STATUSES, state="readonly", width=12)
        cb.pack(side="left", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: self.refresh())

        ttk.Button(bar, text="Void Invoice", style="Danger.TButton", command=self.void).pack(side="right")
        ttk.Button(bar, text="Mark as Paid", command=self.mark_paid).pack(side="right", padx=8)
        ttk.Button(bar, text="Open / Print", style="Accent.TButton", command=self.open_pdf).pack(side="right")

        panes = ttk.PanedWindow(card, orient="vertical")
        panes.pack(fill="both", expand=True, pady=(12, 0))
        top, self.tree = make_table(panes, [
            ("no", "Invoice", 110, "w", False), ("date", "Date", 140, "w", False),
            ("customer", "Customer", 200, "w", True), ("site", "Site / Project", 160, "w", True),
            ("payment", "Payment", 110, "w", False), ("total", "Total", 110, "e", False),
            ("status", "Status", 80, "center", False)], height=10)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.show_detail())
        self.tree.bind("<Double-1>", lambda e: self.open_pdf())
        panes.add(top, weight=3)

        bottom = ttk.Frame(panes, style="Card.TFrame")
        self.detail_lbl = ttk.Label(bottom, text="Select an invoice to see its items.", style="CardMuted.TLabel")
        self.detail_lbl.pack(anchor="w", pady=(10, 6))
        lines_frame, self.lines = make_table(bottom, [
            ("item", "Item", 280, "w", True), ("qty", "Qty", 90, "e", False),
            ("price", "Unit Price", 110, "e", False), ("total", "Amount", 110, "e", False)], height=5)
        lines_frame.pack(fill="both", expand=True)
        panes.add(bottom, weight=2)
        self.refresh()

    def _in_period(self, d: datetime) -> bool:
        now = datetime.now()
        p = self.period.get()
        if p == "Today":
            return d.date() == now.date()
        if p == "Last 7 days":
            return d >= now - timedelta(days=7)
        if p == "This month":
            return (d.year, d.month) == (now.year, now.month)
        return True

    def refresh(self):
        cur = self.store.currency
        keep = selected_iid(self.tree)
        term = self.search_var.get().strip().lower()
        status = self.status.get().upper()
        self.tree.delete(*self.tree.get_children())
        shown = []
        for inv in reversed(self.store.invoices):
            if not self._in_period(inv.date):
                continue
            if status != "ALL STATUSES" and inv.status != status:
                continue
            if term and term not in f"{inv.number} {inv.customer} {inv.phone} {inv.site} {inv.notes}".lower():
                continue
            shown.append(inv)
            tag = {STATUS_UNPAID: ("unpaid",), STATUS_VOID: ("void",)}.get(inv.status, ())
            self.tree.insert("", "end", iid=inv.number, tags=tag, values=(
                inv.number, f"{inv.date:%Y-%m-%d %H:%M}", inv.customer or "Walk-in", inv.site,
                inv.payment, fmt_money(inv.total, cur), inv.status))
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)
        else:
            self.show_detail()

        valid = [i for i in shown if i.status != STATUS_VOID]
        sales = sum(i.total for i in valid)
        unpaid = sum(i.total for i in valid if i.status == STATUS_UNPAID)
        self.stat_labels["Sales"].configure(text=fmt_money(sales, cur))
        self.stat_labels["Invoices"].configure(text=f"{len(valid)}")
        self.stat_labels["Unpaid"].configure(text=fmt_money(unpaid, cur))
        self.stat_labels["Average sale"].configure(text=fmt_money(sales / len(valid) if valid else 0, cur))

    def _selected(self, quiet=False):
        iid = selected_iid(self.tree)
        if not iid:
            if not quiet:
                messagebox.showinfo("Select an invoice", "Select an invoice in the list first.", parent=self)
            return None
        return self.store.find_invoice(iid)

    def show_detail(self):
        self.lines.delete(*self.lines.get_children())
        inv = self._selected(quiet=True)
        if not inv:
            self.detail_lbl.configure(text="Select an invoice to see its items.")
            return
        cur = self.store.currency
        parts = [f"{inv.number}", inv.customer or "Walk-in customer"]
        if inv.phone:
            parts.append(inv.phone)
        parts.append(f"Subtotal {fmt_money(inv.subtotal, cur)}")
        if inv.discount:
            parts.append(f"Discount -{fmt_money(inv.discount, cur)}")
        if inv.tax:
            parts.append(f"Tax {fmt_money(inv.tax, cur)}")
        parts.append(f"Total {fmt_money(inv.total, cur)}")
        if inv.status == STATUS_PAID and inv.paid_date and inv.paid_date != inv.date:
            parts.append(f"paid {inv.paid_date:%Y-%m-%d}")
        if inv.status == STATUS_VOID:
            parts.append(f"VOID: {inv.void_reason}")
        if inv.notes:
            parts.append(f"Note: {inv.notes}")
        self.detail_lbl.configure(text="   ·   ".join(parts))
        for n, l in enumerate(inv.lines):
            self.lines.insert("", "end", iid=str(n), values=(
                l.name, f"{fmt_qty(l.qty)} {l.unit}", fmt_money(l.unit_price, cur), fmt_money(l.total, cur)))

    def open_pdf(self):
        inv = self._selected()
        if inv:
            path = self.app.make_invoice_pdf(inv)
            if path:
                self.app.open_file(path)

    def mark_paid(self):
        inv = self._selected()
        if not inv:
            return
        if inv.status != STATUS_UNPAID:
            messagebox.showinfo("Mark as paid", f"Invoice {inv.number} is {inv.status.lower()}.", parent=self)
            return
        dlg = PaymentDialog(self, inv.number, fmt_money(inv.total, self.store.currency))
        if not dlg.result:
            return
        try:
            self.store.mark_paid(inv.number, dlg.result)
        except (ValidationError, StorageError) as e:
            messagebox.showerror("Not saved", str(e), parent=self)
            self.app.on_data_changed()
            return
        self.app.on_data_changed()
        self.app.set_status(f"Invoice {inv.number} marked as paid.", "ok")

    def void(self):
        inv = self._selected()
        if not inv:
            return
        if inv.status == STATUS_VOID:
            messagebox.showinfo("Void", f"Invoice {inv.number} is already void.", parent=self)
            return
        dlg = TextDialog(self, "Void Invoice", "Reason",
                         f"{inv.number} — {fmt_money(inv.total, self.store.currency)}. "
                         "Its items go back into stock. This cannot be undone.", ok_text="Void Invoice")
        if dlg.result is None:
            return
        try:
            self.store.void_invoice(inv.number, dlg.result)
        except (ValidationError, StorageError) as e:
            messagebox.showerror("Not saved", str(e), parent=self)
            self.app.on_data_changed()
            return
        self.app.on_data_changed()
        self.app.set_status(f"Invoice {inv.number} voided; stock restored.", "ok")
