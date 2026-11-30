"""Stock History tab: every movement in and out of stock."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ..formatting import fmt_qty
from ..storage import MOVE_TYPES
from .widgets import make_table

ALL = "All movements"
LABELS = {"OPENING": "Opening", "RESTOCK": "Received", "ADJUST": "Adjustment", "SALE": "Sale", "VOID": "Void (returned)"}
MAX_ROWS = 3000


class StockLogTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=12)
        self.app, self.store = app, app.store
        card = ttk.Frame(self, style="Card.TFrame", padding=14)
        card.pack(fill="both", expand=True)
        bar = ttk.Frame(card, style="Card.TFrame")
        bar.pack(fill="x", pady=(0, 12))
        ttk.Label(bar, text="Stock History", style="CardH2.TLabel").pack(side="left")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh())
        ttk.Entry(bar, textvariable=self.search_var, width=26).pack(side="left", padx=(18, 8))
        self.type_var = tk.StringVar(value=ALL)
        cb = ttk.Combobox(bar, textvariable=self.type_var, state="readonly", width=16,
                          values=[ALL] + [LABELS[t] for t in MOVE_TYPES])
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.count_lbl = ttk.Label(bar, text="", style="CardMuted.TLabel")
        self.count_lbl.pack(side="right")

        frame, self.tree = make_table(card, [
            ("date", "Date", 140, "w", False), ("sku", "SKU", 100, "w", False),
            ("item", "Item", 240, "w", True), ("type", "Type", 120, "w", False),
            ("change", "Change", 90, "e", False), ("balance", "Balance", 90, "e", False),
            ("ref", "Reference", 120, "w", False), ("note", "Note", 220, "w", True)], height=18)
        frame.pack(fill="both", expand=True)
        self.refresh()

    def refresh(self):
        term = self.search_var.get().strip().lower()
        wanted = self.type_var.get()
        self.tree.delete(*self.tree.get_children())
        n = 0
        for i, m in enumerate(reversed(self.store.stock_log)):
            if wanted != ALL and LABELS.get(m.type, m.type) != wanted:
                continue
            if term and term not in f"{m.name} {m.sku} {m.reference} {m.note}".lower():
                continue
            n += 1
            if n > MAX_ROWS:
                continue
            sign = "+" if m.change > 0 else ""
            self.tree.insert("", "end", iid=str(i), values=(
                f"{m.date:%Y-%m-%d %H:%M}", m.sku, m.name, LABELS.get(m.type, m.type),
                f"{sign}{fmt_qty(m.change)}", fmt_qty(m.balance), m.reference, m.note))
        shown = min(n, MAX_ROWS)
        self.count_lbl.configure(text=f"{shown} of {n} movements" if n > MAX_ROWS else f"{n} movements")
