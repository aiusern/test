"""Point of Sale tab: product tiles on the left, the current sale on the right."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from ..formatting import fmt_money, fmt_qty, parse_number, to_money
from ..storage import PAYMENT_METHODS, UNPAID_METHOD, StorageError, ValidationError
from .theme import C
from .widgets import LineDialog, ScrollableFrame, make_table, selected_iid

ALL = "All categories"
TILE_MIN_W, TILE_H, GAP = 180, 126, 10


class ProductTile(tk.Frame):
    def __init__(self, master, tab, product):
        super().__init__(master, bg=C["surface"], highlightthickness=1, highlightbackground=C["border"],
                         width=TILE_MIN_W, height=TILE_H, cursor="hand2")
        self.pack_propagate(False)
        self.tab, self.pid = tab, product.id
        f = tab.app.fonts
        bg = C["surface"]
        self.stripe = tk.Frame(self, height=4, bg=C["accent"])
        self.stripe.pack(fill="x", side="top")
        self.stock_lbl = tk.Label(self, bg=bg, font=f["small"], anchor="w")
        self.stock_lbl.pack(side="bottom", fill="x", padx=10, pady=(0, 8))
        self.price_lbl = tk.Label(self, bg=bg, fg=C["accent_dark"], font=f["tile_price"], anchor="w")
        self.price_lbl.pack(side="bottom", fill="x", padx=10)
        self.name_lbl = tk.Label(self, bg=bg, fg=C["text"], font=f["tile_name"], anchor="nw", justify="left",
                                 wraplength=TILE_MIN_W - 24)
        self.name_lbl.pack(fill="x", padx=10, pady=(8, 0))
        self.meta_lbl = tk.Label(self, bg=bg, fg=C["muted"], font=f["small"], anchor="w")
        self.meta_lbl.pack(fill="x", padx=10)
        self.badge = tk.Label(self, bg=C["header"], fg="white", font=f["small_bold"], padx=7, pady=1)

        for w in (self, self.stripe, self.stock_lbl, self.price_lbl, self.name_lbl, self.meta_lbl, self.badge):
            w.bind("<Button-1>", self._click)
        self.bind("<Enter>", lambda e: self.configure(highlightbackground=C["accent"]))
        self.bind("<Leave>", self._leave)
        self.update_view(product, 0, False)

    def _click(self, _event):
        self.tab.add_to_cart(self.pid)

    def _leave(self, event):
        w = self.winfo_containing(event.x_root, event.y_root)
        if w is not None and str(w).startswith(str(self)):
            return
        self.configure(highlightbackground=C["border"])

    def set_width(self, width):
        self.configure(width=width)
        self.name_lbl.configure(wraplength=width - 24)

    def update_view(self, p, in_cart, allow_negative):
        cur = self.tab.store.currency
        self.name_lbl.configure(text=p.name)
        self.meta_lbl.configure(text=f"{p.sku}  ·  per {p.unit}")
        self.price_lbl.configure(text=fmt_money(p.price, cur))
        left = p.stock - in_cart
        if p.stock <= 0:
            text, color, stripe = "Out of stock", C["danger"], C["disabled"]
        elif left <= 0 and not allow_negative:
            text, color, stripe = "All in cart", C["muted"], C["disabled"]
        elif p.status == "LOW":
            text, color, stripe = f"Low · {fmt_qty(p.stock)} {p.unit} left", C["warn"], C["accent"]
        else:
            text, color, stripe = f"In stock · {fmt_qty(p.stock)} {p.unit}", C["success"], C["accent"]
        self.stock_lbl.configure(text=text, fg=color)
        self.stripe.configure(bg=stripe)
        if in_cart:
            self.badge.configure(text=f"× {fmt_qty(in_cart)}")
            self.badge.place(relx=1.0, x=-8, y=12, anchor="ne")
        else:
            self.badge.place_forget()


class SalesTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=12)
        self.app, self.store = app, app.store
        self.cart: dict[int, dict] = {}   # product id -> {"qty": float, "price": float}
        self.tiles: dict[int, ProductTile] = {}
        self.visible: list[int] = []
        self._cols = 0

        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=0, minsize=440)
        self.rowconfigure(0, weight=1)
        self._build_products()
        self._build_cart()
        self.refresh()

    # ------------------------------------------------------------------ layout

    def _build_products(self):
        left = ttk.Frame(self, style="Card.TFrame", padding=14)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))

        top = ttk.Frame(left, style="Card.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text="Products", style="CardH2.TLabel").pack(side="left")
        self.count_lbl = ttk.Label(top, text="", style="CardMuted.TLabel")
        self.count_lbl.pack(side="left", padx=(8, 0), pady=(3, 0))

        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.apply_filter())
        self.search = ttk.Entry(top, textvariable=self.search_var, width=26)
        self.search.pack(side="right")
        self.search.bind("<Return>", self._search_enter)
        ttk.Label(top, text="Search / SKU", style="CardMuted.TLabel").pack(side="right", padx=(12, 6))
        self.cat_var = tk.StringVar(value=ALL)
        self.cat_combo = ttk.Combobox(top, textvariable=self.cat_var, state="readonly", width=20)
        self.cat_combo.pack(side="right")
        self.cat_combo.bind("<<ComboboxSelected>>", lambda e: self.apply_filter())

        self.scroll = ScrollableFrame(left)
        self.scroll.pack(fill="both", expand=True, pady=(12, 0))
        self.scroll.resize_callbacks.append(self._layout)
        self.empty_lbl = tk.Label(self.scroll.inner, bg=C["surface"], fg=C["muted"], font=self.app.fonts["base"],
                                  text="")

    def _build_cart(self):
        right = ttk.Frame(self, style="Card.TFrame", padding=14)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)

        head = ttk.Frame(right, style="Card.TFrame")
        head.grid(row=0, column=0, sticky="ew")
        ttk.Label(head, text="Current Sale", style="CardH2.TLabel").pack(side="left")
        ttk.Button(head, text="Clear", command=self.clear_cart).pack(side="right")

        frame, self.tree = make_table(right, [
            ("item", "Item", 170, "w", True), ("qty", "Qty", 80, "e", False),
            ("price", "Price", 80, "e", False), ("total", "Total", 90, "e", False)], height=8)
        frame.grid(row=1, column=0, sticky="nsew", pady=(10, 6))
        self.tree.bind("<Double-1>", lambda e: self.edit_line())
        self.tree.bind("<Delete>", lambda e: self.remove_line())
        self.tree.bind("<BackSpace>", lambda e: self.remove_line())
        for key in ("<plus>", "<KP_Add>"):
            self.tree.bind(key, lambda e: self.change_qty(1))
        for key in ("<minus>", "<KP_Subtract>"):
            self.tree.bind(key, lambda e: self.change_qty(-1))

        btns = ttk.Frame(right, style="Card.TFrame")
        btns.grid(row=2, column=0, sticky="ew")
        ttk.Button(btns, text="−", style="Qty.TButton", command=lambda: self.change_qty(-1)).pack(side="left")
        ttk.Button(btns, text="+", style="Qty.TButton", command=lambda: self.change_qty(1)).pack(side="left", padx=4)
        ttk.Button(btns, text="Edit qty / price…", command=self.edit_line).pack(side="left", padx=4)
        ttk.Button(btns, text="Remove", style="Danger.TButton", command=self.remove_line).pack(side="right")

        ttk.Separator(right).grid(row=3, column=0, sticky="ew", pady=12)

        form = ttk.Frame(right, style="Card.TFrame")
        form.grid(row=4, column=0, sticky="ew")
        form.columnconfigure(1, weight=1)
        form.columnconfigure(3, weight=1)
        self.v_customer, self.v_phone, self.v_site = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.v_payment, self.v_discount, self.v_notes = tk.StringVar(value=PAYMENT_METHODS[0]), tk.StringVar(), tk.StringVar()

        def field(r, c, label, widget):
            ttk.Label(form, text=label, style="CardMuted.TLabel").grid(row=r, column=c, sticky="w", padx=(0 if c == 0 else 10, 6), pady=3)
            widget.grid(row=r, column=c + 1, sticky="ew", pady=3)

        field(0, 0, "Customer", ttk.Entry(form, textvariable=self.v_customer, width=16))
        field(0, 2, "Phone", ttk.Entry(form, textvariable=self.v_phone, width=12))
        field(1, 0, "Site / Project", ttk.Entry(form, textvariable=self.v_site, width=16))
        field(1, 2, "Payment", ttk.Combobox(form, textvariable=self.v_payment, values=PAYMENT_METHODS,
                                            state="readonly", width=12))
        field(2, 0, "Discount", ttk.Entry(form, textvariable=self.v_discount, width=16))
        field(2, 2, "Notes", ttk.Entry(form, textvariable=self.v_notes, width=12))
        self.disc_hint = ttk.Label(form, text="amount, or percent like 5%", style="CardMuted.TLabel")
        self.disc_hint.grid(row=3, column=1, columnspan=3, sticky="w")
        self.v_discount.trace_add("write", lambda *_: self.update_totals())

        totals = ttk.Frame(right, style="Card.TFrame")
        totals.grid(row=5, column=0, sticky="ew", pady=(10, 0))
        totals.columnconfigure(1, weight=1)
        self.lbl_sub = self._total_row(totals, 0, "Subtotal")
        self.lbl_disc = self._total_row(totals, 1, "Discount")
        self.tax_title = ttk.Label(totals, text="Tax", style="Card.TLabel")
        self.tax_title.grid(row=2, column=0, sticky="w")
        self.lbl_tax = ttk.Label(totals, text="", style="Card.TLabel")
        self.lbl_tax.grid(row=2, column=1, sticky="e")
        ttk.Label(totals, text="TOTAL", style="CardBold.TLabel").grid(row=3, column=0, sticky="sw", pady=(6, 0))
        self.lbl_total = ttk.Label(totals, text="", style="Total.TLabel")
        self.lbl_total.grid(row=3, column=1, sticky="e", pady=(6, 0))

        self.pay_btn = ttk.Button(right, text="Complete Sale  (F9)", style="Big.Accent.TButton",
                                  command=self.complete_sale)
        self.pay_btn.grid(row=6, column=0, sticky="ew", pady=(12, 0))

    def _total_row(self, parent, r, text):
        ttk.Label(parent, text=text, style="Card.TLabel").grid(row=r, column=0, sticky="w")
        lbl = ttk.Label(parent, text="", style="Card.TLabel")
        lbl.grid(row=r, column=1, sticky="e")
        return lbl

    # ------------------------------------------------------------------ products grid

    def refresh(self):
        """Rebuild tiles from the store (after products or stock changed)."""
        products = {p.id: p for p in self.store.active_products()}
        for pid in list(self.cart):
            if pid not in products:
                del self.cart[pid]
        for pid in list(self.tiles):
            if pid not in products:
                self.tiles.pop(pid).destroy()
        for pid, p in products.items():
            if pid not in self.tiles:
                self.tiles[pid] = ProductTile(self.scroll.inner, self, p)
        self._order = list(products)  # already sorted by category, name
        cats = [ALL] + self.store.categories()
        self.cat_combo.configure(values=cats)
        if self.cat_var.get() not in cats:
            self.cat_var.set(ALL)
        self.update_tiles()
        self.apply_filter()
        self.refresh_cart()

    def update_tiles(self, only=None):
        allow = bool(self.store.settings.get("allow_negative_stock"))
        for pid in ([only] if only else self.tiles):
            p = self.store.products.get(pid)
            if p and pid in self.tiles:
                self.tiles[pid].update_view(p, self.cart.get(pid, {}).get("qty", 0), allow)

    def apply_filter(self):
        term = self.search_var.get().strip().lower()
        cat = self.cat_var.get()
        visible = []
        for pid in self._order:
            p = self.store.products[pid]
            if cat != ALL and p.category != cat:
                continue
            if term and term not in f"{p.name} {p.sku} {p.category}".lower():
                continue
            visible.append(pid)
        self.visible = visible
        self.count_lbl.configure(text=f"{len(visible)} shown")
        self._cols = 0
        self._layout()
        self.scroll.scroll_top()

    def _layout(self, width=None):
        width = width or self.scroll.canvas.winfo_width()
        if width <= 1:
            width = 700
        cols = max(1, (width - GAP) // (TILE_MIN_W + GAP))
        tile_w = (width - GAP * (cols + 1)) // cols
        for tile in self.tiles.values():
            tile.grid_forget()
        self.empty_lbl.grid_forget()
        for i, pid in enumerate(self.visible):
            t = self.tiles[pid]
            t.set_width(tile_w)
            t.grid(row=i // cols, column=i % cols, padx=(GAP, 0), pady=(0, GAP), sticky="nw")
        if not self.visible:
            msg = ("No products yet — add some in the Inventory tab." if not self.tiles
                   else "No products match your search.")
            self.empty_lbl.configure(text=msg)
            self.empty_lbl.grid(row=0, column=0, padx=20, pady=30, sticky="w")
        self._cols = cols

    def _search_enter(self, _event):
        term = self.search_var.get().strip().lower()
        if not term:
            return
        exact = [pid for pid in self.visible if self.store.products[pid].sku.lower() == term]
        target = exact or (self.visible if len(self.visible) == 1 else [])
        if target:
            self.add_to_cart(target[0])
            self.search_var.set("")

    def focus_search(self):
        self.search.focus_set()
        self.search.select_range(0, "end")

    # ------------------------------------------------------------------ cart

    def add_to_cart(self, pid, qty=1.0):
        p = self.store.products.get(pid)
        if not p or not p.active:
            return
        line = self.cart.get(pid)
        current = line["qty"] if line else 0
        if not self.store.settings.get("allow_negative_stock") and current + qty > p.stock + 1e-9:
            self.bell()
            self.app.set_status(f"Only {fmt_qty(p.stock)} {p.unit} of “{p.name}” in stock.", "warn")
            return
        if line:
            line["qty"] = current + qty
        else:
            self.cart[pid] = {"qty": qty, "price": p.price}
        self.refresh_cart(select=pid)
        self.update_tiles(only=pid)

    def change_qty(self, delta):
        iid = selected_iid(self.tree)
        if not iid:
            return
        pid = int(iid)
        if delta > 0:
            self.add_to_cart(pid, delta)
            return
        line = self.cart[pid]
        line["qty"] = line["qty"] + delta
        if line["qty"] <= 1e-9:
            del self.cart[pid]
            pid = None
        self.refresh_cart(select=pid)
        self.update_tiles(only=int(iid))

    def edit_line(self):
        iid = selected_iid(self.tree)
        if not iid:
            return
        pid = int(iid)
        p, line = self.store.products[pid], self.cart[pid]
        dlg = LineDialog(self, p, line["qty"], line["price"], self.store.currency)
        if not dlg.result:
            return
        qty, price = dlg.result
        if not self.store.settings.get("allow_negative_stock") and qty > p.stock + 1e-9:
            messagebox.showwarning("Not enough stock",
                                   f"Only {fmt_qty(p.stock)} {p.unit} of “{p.name}” in stock.", parent=self)
            return
        line["qty"], line["price"] = qty, to_money(price)
        self.refresh_cart(select=pid)
        self.update_tiles(only=pid)

    def remove_line(self):
        iid = selected_iid(self.tree)
        if not iid:
            return
        del self.cart[int(iid)]
        self.refresh_cart()
        self.update_tiles(only=int(iid))

    def clear_cart(self, ask=True):
        if ask and self.cart and not messagebox.askyesno("Clear sale", "Remove all items from the current sale?",
                                                         parent=self):
            return
        self.cart.clear()
        for v in (self.v_customer, self.v_phone, self.v_site, self.v_discount, self.v_notes):
            v.set("")
        self.v_payment.set(PAYMENT_METHODS[0])
        self.refresh_cart()
        self.update_tiles()

    def refresh_cart(self, select=None):
        cur = self.store.currency
        keep = select if select is not None else (int(selected_iid(self.tree)) if selected_iid(self.tree) else None)
        self.tree.delete(*self.tree.get_children())
        for pid, line in self.cart.items():
            p = self.store.products[pid]
            self.tree.insert("", "end", iid=str(pid), values=(
                p.name, f"{fmt_qty(line['qty'])} {p.unit}", fmt_money(line["price"], cur),
                fmt_money(line["qty"] * line["price"], cur)))
        if keep is not None and keep in self.cart:
            self.tree.selection_set(str(keep))
            self.tree.see(str(keep))
        elif self.tree.get_children():
            last = self.tree.get_children()[-1]
            self.tree.selection_set(last)
        self.update_totals()

    def _discount_amount(self, subtotal):
        text = self.v_discount.get().strip()
        if not text:
            return 0.0
        if text.endswith("%"):
            pct = parse_number(text[:-1])
            if not 0 <= pct <= 100:
                raise ValueError("Percent must be between 0 and 100.")
            return to_money(subtotal * pct / 100)
        return parse_number(text)

    def _totals(self):
        pairs = [(l["qty"], l["price"]) for l in self.cart.values()]
        subtotal = to_money(sum(to_money(q * p) for q, p in pairs))
        discount = self._discount_amount(subtotal)
        return self.store.compute_totals(pairs, discount)

    def update_totals(self):
        cur = self.store.currency
        try:
            sub, disc, tax, total = self._totals()
            self.disc_hint.configure(text="amount, or percent like 5%", style="CardMuted.TLabel")
        except (ValueError, ValidationError) as e:
            self.disc_hint.configure(text=str(e), style="CardError.TLabel")
            pairs = [(l["qty"], l["price"]) for l in self.cart.values()]
            sub, disc, tax, total = self.store.compute_totals(pairs, 0)
        rate = self.store.settings.get("tax_rate") or 0
        self.tax_title.configure(text=f"Tax ({fmt_qty(rate)}%)")
        self.lbl_sub.configure(text=fmt_money(sub, cur))
        self.lbl_disc.configure(text=("-" + fmt_money(disc, cur)) if disc else fmt_money(0, cur))
        self.lbl_tax.configure(text=fmt_money(tax, cur))
        self.lbl_total.configure(text=fmt_money(total, cur))
        self.pay_btn.state(["!disabled"] if self.cart else ["disabled"])

    # ------------------------------------------------------------------ checkout

    def complete_sale(self):
        if not self.cart:
            return
        cur = self.store.currency
        try:
            sub, disc, tax, total = self._totals()
        except (ValueError, ValidationError) as e:
            messagebox.showerror("Discount", str(e), parent=self)
            return
        payment = self.v_payment.get()
        customer = self.v_customer.get().strip()
        lines = len(self.cart)
        summary = (f"Total:  {fmt_money(total, cur)}\n"
                   f"Items:  {lines} line{'s' if lines != 1 else ''}\n"
                   f"Payment:  {payment}" + (" (invoice stays UNPAID)" if payment == UNPAID_METHOD else "") +
                   (f"\nCustomer:  {customer}" if customer else ""))
        if payment == UNPAID_METHOD and not customer:
            messagebox.showwarning("Customer required", "Enter the customer's name for a sale on account.", parent=self)
            return
        if not messagebox.askyesno("Complete sale?", summary, parent=self):
            return
        try:
            inv = self.store.create_invoice(
                [(pid, l["qty"], l["price"]) for pid, l in self.cart.items()],
                customer=customer, phone=self.v_phone.get(), site=self.v_site.get(),
                payment=payment, discount=disc, notes=self.v_notes.get())
        except (ValidationError, StorageError) as e:
            messagebox.showerror("Sale not saved", str(e), parent=self)
            self.app.on_data_changed()
            return
        self.clear_cart(ask=False)
        self.app.on_data_changed()
        self.app.set_status(f"Invoice {inv.number} saved — {fmt_money(inv.total, cur)}", "ok")
        path = self.app.make_invoice_pdf(inv)
        if path and messagebox.askyesno("Sale completed",
                                        f"Invoice {inv.number} saved.\n\nOpen the invoice to print it?",
                                        parent=self):
            self.app.open_file(path)
