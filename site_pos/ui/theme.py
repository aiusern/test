"""Colours, fonts and ttk styles."""
from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

C = {
    "bg": "#F3F4F6",
    "surface": "#FFFFFF",
    "header": "#1F2937",
    "header_fg": "#F9FAFB",
    "header_muted": "#9CA3AF",
    "accent": "#F59E0B",
    "accent_dark": "#B45309",
    "accent_hover": "#D97706",
    "accent_soft": "#FEF3C7",
    "text": "#111827",
    "muted": "#6B7280",
    "border": "#E5E7EB",
    "danger": "#DC2626",
    "success": "#15803D",
    "warn": "#B45309",
    "warn_bg": "#FEF3C7",
    "out_bg": "#FEE2E2",
    "select": "#FDE68A",
    "disabled": "#D1D5DB",
}


def _family(root) -> str:
    available = set(tkfont.families(root))
    for f in ("Segoe UI", "SF Pro Text", "Helvetica Neue", "Inter", "Ubuntu", "Noto Sans",
              "DejaVu Sans", "Arial"):
        if f in available:
            return f
    return tkfont.nametofont("TkDefaultFont").actual("family")


def setup_theme(root: tk.Tk) -> dict:
    fam = _family(root)
    fonts = {
        "base": (fam, 10),
        "bold": (fam, 10, "bold"),
        "small": (fam, 9),
        "small_bold": (fam, 9, "bold"),
        "h1": (fam, 15, "bold"),
        "h2": (fam, 12, "bold"),
        "total": (fam, 22, "bold"),
        "tile_name": (fam, 10, "bold"),
        "tile_price": (fam, 12, "bold"),
        "stat": (fam, 14, "bold"),
    }
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=fam, size=10)
        except tk.TclError:
            pass
    root.option_add("*TCombobox*Listbox.font", fonts["base"])
    root.option_add("*TCombobox*Listbox.selectBackground", C["select"])
    root.option_add("*TCombobox*Listbox.selectForeground", C["text"])
    root.configure(bg=C["bg"])

    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=C["bg"], foreground=C["text"], font=fonts["base"],
                bordercolor=C["border"], lightcolor=C["border"], darkcolor=C["border"],
                focuscolor=C["accent"], troughcolor=C["bg"])
    s.configure("TFrame", background=C["bg"])
    s.configure("Card.TFrame", background=C["surface"])
    s.configure("TLabel", background=C["bg"], foreground=C["text"])
    s.configure("Card.TLabel", background=C["surface"])
    s.configure("CardBold.TLabel", background=C["surface"], font=fonts["bold"])
    s.configure("CardMuted.TLabel", background=C["surface"], foreground=C["muted"], font=fonts["small"])
    s.configure("CardError.TLabel", background=C["surface"], foreground=C["danger"], font=fonts["small"])
    s.configure("Muted.TLabel", foreground=C["muted"])
    s.configure("CardH2.TLabel", background=C["surface"], font=fonts["h2"])
    s.configure("H2.TLabel", font=fonts["h2"])
    s.configure("Total.TLabel", background=C["surface"], font=fonts["total"])
    s.configure("Stat.TLabel", background=C["surface"], font=fonts["stat"])
    s.configure("TCheckbutton", background=C["surface"])
    s.map("TCheckbutton", background=[("active", C["surface"])])

    s.configure("TButton", padding=(12, 6), background=C["bg"], relief="flat",
                bordercolor=C["border"], lightcolor=C["bg"], darkcolor=C["bg"])
    s.map("TButton",
          background=[("disabled", C["bg"]), ("pressed", "#D1D5DB"), ("active", C["border"])],
          lightcolor=[("active", C["border"])], darkcolor=[("active", C["border"])],
          foreground=[("disabled", "#9CA3AF")],
          bordercolor=[("focus", C["accent"])])
    s.configure("Accent.TButton", background=C["accent"], foreground=C["text"], font=fonts["bold"],
                bordercolor=C["accent"], lightcolor=C["accent"], darkcolor=C["accent"])
    s.map("Accent.TButton",
          background=[("disabled", C["disabled"]), ("pressed", C["accent_dark"]), ("active", C["accent_hover"])],
          bordercolor=[("disabled", C["disabled"]), ("active", C["accent_hover"])],
          lightcolor=[("disabled", C["disabled"]), ("active", C["accent_hover"])],
          darkcolor=[("disabled", C["disabled"]), ("active", C["accent_hover"])])
    s.configure("Big.Accent.TButton", font=fonts["h2"], padding=(16, 12))
    s.configure("Danger.TButton", foreground=C["danger"])
    s.configure("Qty.TButton", font=fonts["h2"], padding=(10, 2), width=3)

    s.configure("TEntry", padding=(6, 5), fieldbackground=C["surface"], bordercolor=C["border"])
    s.map("TEntry", bordercolor=[("focus", C["accent"])], lightcolor=[("focus", C["accent"])])
    s.configure("TCombobox", padding=(6, 4), fieldbackground=C["surface"], arrowsize=14)
    s.map("TCombobox", fieldbackground=[("readonly", C["surface"])],
          selectbackground=[("readonly", C["surface"])], selectforeground=[("readonly", C["text"])],
          bordercolor=[("focus", C["accent"])])
    s.configure("TSpinbox", padding=(6, 4), fieldbackground=C["surface"])

    s.configure("TNotebook", background=C["bg"], borderwidth=0, tabmargins=(12, 10, 12, 0))
    s.configure("TNotebook.Tab", padding=(18, 9), font=fonts["bold"], background=C["border"],
                foreground=C["muted"], borderwidth=0)
    s.map("TNotebook.Tab", background=[("selected", C["surface"]), ("active", "#F9FAFB")],
          foreground=[("selected", C["text"])], expand=[("selected", (0, 2, 0, 0))])

    s.configure("Treeview", rowheight=30, background=C["surface"], fieldbackground=C["surface"],
                bordercolor=C["border"], borderwidth=0)
    s.configure("Treeview.Heading", font=fonts["bold"], background="#F9FAFB", foreground=C["muted"],
                relief="flat", padding=(8, 7), bordercolor=C["border"])
    s.map("Treeview.Heading", background=[("active", C["border"])])
    s.map("Treeview", background=[("selected", C["select"])], foreground=[("selected", C["text"])])
    s.configure("Vertical.TScrollbar", background=C["border"], troughcolor=C["surface"],
                bordercolor=C["surface"], arrowcolor=C["muted"], gripcount=0)
    s.configure("TSeparator", background=C["border"])
    return fonts
