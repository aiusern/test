"""Start Site POS:  python main.py"""
from __future__ import annotations

import sys


def _dpi_aware():
    """Sharp text on high-resolution Windows screens."""
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


def main():
    import tkinter as tk
    from tkinter import messagebox

    from site_pos.config import DATA_DIR, SHEET_PASSWORD
    from site_pos.storage import StorageError, Store

    _dpi_aware()
    try:
        store = Store(DATA_DIR, password=SHEET_PASSWORD)
    except StorageError as e:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Site POS - cannot start", str(e))
        root.destroy()
        return 1

    from site_pos.ui.app import App

    app = App(store)
    if store.is_new and not store.products:
        if messagebox.askyesno("Welcome to Site POS",
                               "This is the first start, and the product list is empty.\n\n"
                               "Load some sample construction products so you can try the app?\n"
                               "(You can edit or delete them later.)", parent=app):
            store.load_sample_data()
            app.on_data_changed()
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
