"""Settings tab: company details for invoices, tax, numbering, data file tools."""
from __future__ import annotations

import os
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

from ..formatting import fmt_qty, parse_number
from ..storage import StorageError, ValidationError
from .widgets import open_path


class SettingsTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=12)
        self.app, self.store = app, app.store
        self.columnconfigure(0, weight=3)
        self.columnconfigure(1, weight=2)

        card = ttk.Frame(self, style="Card.TFrame", padding=20)
        card.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        card.columnconfigure(1, weight=1)
        ttk.Label(card, text="Business & Invoice Settings", style="CardH2.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))

        self.vars = {}
        fields = [
            ("company_name", "Company name *", None),
            ("company_address", "Address", None),
            ("company_phone", "Phone", None),
            ("company_email", "Email", None),
            ("tax_id", "Tax / VAT number", None),
            ("currency", "Currency symbol", "e.g. $  €  £  KES  ₦"),
            ("tax_rate", "Tax / VAT rate (%)", "0 = no tax"),
            ("invoice_prefix", "Invoice prefix", "e.g. INV-"),
            ("next_invoice_no", "Next invoice number", None),
            ("invoice_footer", "Invoice footer", None),
        ]
        for r, (key, label, hint) in enumerate(fields, 1):
            v = tk.StringVar()
            self.vars[key] = v
            ttk.Label(card, text=label, style="Card.TLabel").grid(row=r, column=0, sticky="w", pady=5, padx=(0, 14))
            ttk.Entry(card, textvariable=v, width=40).grid(row=r, column=1, sticky="ew", pady=5)
            if hint:
                ttk.Label(card, text=hint, style="CardMuted.TLabel").grid(row=r, column=2, sticky="w", padx=(10, 0))
        r = len(fields) + 1
        self.allow_neg = tk.BooleanVar()
        ttk.Checkbutton(card, text="Allow selling more than what is in stock (stock can go negative)",
                        variable=self.allow_neg).grid(row=r, column=1, columnspan=2, sticky="w", pady=(8, 0))
        btns = ttk.Frame(card, style="Card.TFrame")
        btns.grid(row=r + 1, column=1, sticky="w", pady=(18, 0))
        ttk.Button(btns, text="Save Settings", style="Accent.TButton", command=self.save).pack(side="left")
        ttk.Button(btns, text="Undo changes", command=self.refresh).pack(side="left", padx=8)

        data = ttk.Frame(self, style="Card.TFrame", padding=20)
        data.grid(row=0, column=1, sticky="nsew")
        ttk.Label(data, text="Data File", style="CardH2.TLabel").pack(anchor="w")
        ttk.Label(data, text=("All data is saved in an Excel workbook. The app is the only thing that "
                              "writes to it: the sheets are locked and the file is read-only, so it can be "
                              "viewed in Excel but not edited by accident. A backup copy is kept each day."),
                  style="CardMuted.TLabel", wraplength=360, justify="left").pack(anchor="w", pady=(6, 10))
        self.path_lbl = ttk.Label(data, text=self.store.path, style="Card.TLabel", wraplength=360, justify="left")
        self.path_lbl.pack(anchor="w", pady=(0, 12))
        for text, cmd in (("View data in Excel (read-only)", self.app.view_in_excel),
                          ("Export editable copy…", self.export),
                          ("Open data folder", lambda: self.app.open_file(self.store.data_dir)),
                          ("Open invoices folder", lambda: self.app.open_file(self.store.invoice_dir)),
                          ("Open backups folder", self.open_backups)):
            ttk.Button(data, text=text, command=cmd).pack(fill="x", pady=3)
        self.refresh()

    def refresh(self):
        s = self.store.settings
        for key, v in self.vars.items():
            val = s.get(key, "")
            if key == "tax_rate":
                val = fmt_qty(val)
            v.set(str(val))
        self.allow_neg.set(bool(s.get("allow_negative_stock")))

    def save(self):
        try:
            values = {k: v.get().strip() for k, v in self.vars.items()}
            values["tax_rate"] = parse_number(values["tax_rate"], allow_empty=True)
            values["next_invoice_no"] = int(parse_number(values["next_invoice_no"]))
            values["allow_negative_stock"] = self.allow_neg.get()
            self.store.update_settings(values)
        except (ValueError, ValidationError, StorageError) as e:
            messagebox.showerror("Settings not saved", str(e), parent=self)
            return
        self.app.on_data_changed()
        self.app.set_status("Settings saved.", "ok")

    def export(self):
        path = filedialog.asksaveasfilename(
            parent=self, title="Export editable copy", defaultextension=".xlsx",
            initialfile=f"site_pos_export_{datetime.now():%Y-%m-%d}.xlsx",
            filetypes=[("Excel workbook", "*.xlsx")])
        if not path:
            return
        try:
            self.store.export_copy(path)
        except StorageError as e:
            messagebox.showerror("Export failed", str(e), parent=self)
            return
        self.app.set_status(f"Exported to {path}", "ok")

    def open_backups(self):
        os.makedirs(self.store.backup_dir, exist_ok=True)
        self.app.open_file(self.store.backup_dir)
