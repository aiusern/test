"""Main window."""
from __future__ import annotations

import os
import re
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

from ..config import APP_NAME, APP_VERSION
from ..invoice_pdf import HAVE_REPORTLAB, generate_invoice_pdf
from ..storage import Store
from .inventory import InventoryTab
from .invoices import InvoicesTab
from .sales import SalesTab
from .settings_tab import SettingsTab
from .stock_log import StockLogTab
from .theme import C, setup_theme
from .widgets import open_path


class App(tk.Tk):
    def __init__(self, store: Store):
        super().__init__()
        self.store = store
        self.withdraw()
        self.fonts = setup_theme(self)
        self.geometry("1320x820")
        self.minsize(1120, 700)
        self._status_job = None

        self._build_header()
        self.status = tk.Label(self, anchor="w", bg=C["surface"], fg=C["muted"], font=self.fonts["small"],
                               padx=14, pady=5, highlightthickness=1, highlightbackground=C["border"])
        self.status.pack(fill="x", side="bottom")
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True)
        self.sales = SalesTab(self.nb, self)
        self.inventory = InventoryTab(self.nb, self)
        self.invoices = InvoicesTab(self.nb, self)
        self.stock_log = StockLogTab(self.nb, self)
        self.settings_tab = SettingsTab(self.nb, self)
        for tab, text in ((self.sales, "  Point of Sale  "), (self.inventory, "  Inventory  "),
                          (self.invoices, "  Invoices  "), (self.stock_log, "  Stock History  "),
                          (self.settings_tab, "  Settings  ")):
            self.nb.add(tab, text=text)
        self.tabs = (self.sales, self.inventory, self.invoices, self.stock_log, self.settings_tab)

        self.set_status(f"Data file: {store.path}", "info", clear=False)

        self.bind_all("<F9>", lambda e: self.sales.complete_sale() if self._on_sales() else None)
        self.bind_all("<Control-f>", lambda e: self._focus_search())
        self.bind_all("<F2>", lambda e: self._focus_search())
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.on_data_changed()
        self._tick()
        self.deiconify()

    # ------------------------------------------------------------------ chrome

    def _build_header(self):
        bar = tk.Frame(self, bg=C["header"], padx=18, pady=10)
        bar.pack(fill="x", side="top")
        logo = tk.Label(bar, text="▦", bg=C["accent"], fg=C["header"], font=self.fonts["h1"], padx=8)
        logo.pack(side="left", padx=(0, 12))
        titles = tk.Frame(bar, bg=C["header"])
        titles.pack(side="left")
        self.company_lbl = tk.Label(titles, text="", bg=C["header"], fg=C["header_fg"], font=self.fonts["h1"])
        self.company_lbl.pack(anchor="w")
        tk.Label(titles, text=f"{APP_NAME} · Sales, invoices & stock", bg=C["header"], fg=C["header_muted"],
                 font=self.fonts["small"]).pack(anchor="w")
        self.clock = tk.Label(bar, bg=C["header"], fg=C["header_fg"], font=self.fonts["bold"])
        self.clock.pack(side="right")
        self.alert = tk.Label(bar, bg=C["header"], fg=C["accent"], font=self.fonts["bold"], cursor="hand2")
        self.alert.pack(side="right", padx=20)
        self.alert.bind("<Button-1>", lambda e: self._show_low_stock())

    def _tick(self):
        self.clock.configure(text=datetime.now().strftime("%a %d %b %Y   %H:%M"))
        self.after(15_000, self._tick)

    def _on_sales(self):
        return self.nb.select() == str(self.sales)

    def _focus_search(self):
        if self._on_sales():
            self.sales.focus_search()

    def _show_low_stock(self):
        self.inventory.low_only.set(True)
        self.inventory.refresh()
        self.nb.select(self.inventory)

    def set_status(self, text, kind="info", clear=True):
        colors = {"info": C["muted"], "ok": C["success"], "warn": C["warn"], "error": C["danger"]}
        self.status.configure(text=text, fg=colors.get(kind, C["muted"]))
        if self._status_job:
            self.after_cancel(self._status_job)
            self._status_job = None
        if clear:
            self._status_job = self.after(7000, lambda: self.status.configure(
                text=f"Data file: {self.store.path}", fg=C["muted"]))

    # ------------------------------------------------------------------ shared actions

    def on_data_changed(self):
        name = self.store.settings.get("company_name") or APP_NAME
        self.title(f"{name} — {APP_NAME} {APP_VERSION}")
        self.company_lbl.configure(text=name)
        low = self.store.low_stock_products()
        self.alert.configure(text=f"⚠  {len(low)} item{'s' if len(low) != 1 else ''} low / out of stock" if low else "")
        for tab in self.tabs:
            tab.refresh()

    def make_invoice_pdf(self, inv):
        if not HAVE_REPORTLAB:
            messagebox.showwarning("PDF not available",
                                   "The invoice was saved, but printing needs the 'reportlab' package.\n\n"
                                   "Install it with:  pip install reportlab", parent=self)
            return None
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", inv.number)
        path = os.path.join(self.store.invoice_dir, f"{safe}.pdf")
        try:
            os.makedirs(self.store.invoice_dir, exist_ok=True)
            return generate_invoice_pdf(inv, self.store.settings, path)
        except PermissionError:
            messagebox.showerror("Invoice PDF", f"{path}\n\nis open in another program. Close it and try again.",
                                 parent=self)
        except Exception as e:  # never lose a sale because the PDF failed
            messagebox.showerror("Invoice PDF", f"The invoice is saved, but the PDF could not be created:\n{e}",
                                 parent=self)
        return None

    def open_file(self, path):
        try:
            open_path(path)
        except Exception as e:
            messagebox.showinfo("Open file", f"Could not open automatically. The file is here:\n\n{path}\n\n({e})",
                                parent=self)

    def view_in_excel(self):
        try:
            self.open_file(self.store.view_copy())
        except OSError as e:
            messagebox.showerror("View in Excel", str(e), parent=self)

    def on_close(self):
        if self.sales.cart and not messagebox.askyesno(
                "Exit", "There is an unfinished sale. Exit anyway? (The sale will not be saved.)", parent=self):
            return
        self.destroy()
