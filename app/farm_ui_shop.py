"""Shops page (1.9.1): the coin shops from the last scan - what's left, bought and sold out - tick
what you want and turn it into an item goal.

Only drawing lives here. The numbers come from shop_model (shops_view / shop_view, plain dicts),
the reading from shop_scan.ShopScanner, so a WebView page can replace this file as it is.
Mixed into farm_ui.App like the other pages (label, small_button, button, job_start, log ...).
"""
import tkinter as tk

import item_goal
import shop_model
import shop_scan
from shop_model import fmt
from texts import t
from ui_theme import PANEL, FIELD, FG, MUTED, GREEN, GREY, NAV_SEL, ACCENT_TEXT, FONT
from ui_widgets import scroll_area

SHOW_LABELS = (("not_bought", "Not bought"), ("sold_out", "Sold out"), ("all", "All"))
COLS = (("COST", 6), ("LEFT", 5), ("BOUGHT", 6), ("FOR THE REST", 8))


def short_title(title):
    for cut in (" Coin Exchange Shop", " Exchange Shop"):
        if title.endswith(cut):
            return title[:-len(cut)]
    return title


class ShopPage:
    # ---------- layout ----------
    def build_shops(self, page):
        self.shop_store = shop_model.load()
        self.shop_key = None
        self.shop_show = "all"
        self.shop_ticks = {}
        self.shop_sort = getattr(self, "shop_sort", "left")   # load_settings may set these
        self.shop_desc = getattr(self, "shop_desc", True)

        card = tk.Frame(page, bg=PANEL, padx=16, pady=12)
        card.pack(fill="both", expand=True, padx=12, pady=(10, 0))
        head = tk.Frame(card, bg=PANEL)
        head.pack(fill="x")
        self.label(head, t("shops.title", "Coin shops").upper(), size=8, color=MUTED,
                   key=False).pack(side="left")
        self.shop_scanned = self.label(head, "", size=9, color=MUTED, key=False)
        self.shop_scanned.pack(side="right")

        # Sort by [order v] [High first / Low first] (shop_model.SORTS)
        srow = tk.Frame(card, bg=PANEL)
        srow.pack(fill="x", pady=(8, 0))
        self.label(srow, t("shops.sort", "Sort by"), size=9, color=MUTED,
                   key=False).pack(side="left")
        labels = {k: t(f"shops.sort_{k}", text) for k, text, _ in shop_model.SORTS}
        self.shop_sort_var = tk.StringVar(value=labels.get(self.shop_sort, labels["left"]))
        menu = tk.OptionMenu(srow, self.shop_sort_var, *labels.values(),
                             command=lambda text: self.shop_set_sort(
                                 next(k for k, v in labels.items() if v == text)))
        self.style_menu(menu)
        menu.config(width=18)
        menu.pack(side="left", padx=(6, 4))
        self.shop_dir_btn = self.small_button(srow, "", self.shop_flip_sort, key=False)
        self.shop_dir_btn.pack(side="left")
        self.shop_paint_sort()

        body = tk.Frame(card, bg=PANEL)
        body.pack(fill="both", expand=True, pady=(8, 0))
        left = tk.Frame(body, bg=PANEL, width=200)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        self.shop_list = scroll_area(left, PANEL)
        tk.Frame(body, bg=GREY, width=1).pack(side="left", fill="y", padx=(8, 12))
        self.shop_right = tk.Frame(body, bg=PANEL)
        self.shop_right.pack(side="left", fill="both", expand=True)

        tk.Frame(card, bg=GREY, height=1).pack(fill="x", pady=(8, 6))
        foot = tk.Frame(card, bg=PANEL)
        foot.pack(fill="x")
        self.shop_total = self.label(foot, "", size=9, anchor="w", key=False)
        self.shop_total.pack(side="left")
        self.shop_goal_btn = self.small_button(foot, "", self.shop_set_goal, key=False)
        self.shop_goal_btn.pack(side="right")
        self.shop_draw()

    # ---------- drawing ----------
    def shop_draw(self):
        self.shop_scanned.config(text=shop_model.scanned_text(self.shop_store))
        rows = shop_model.shops_view(self.shop_store, self.shop_sort, self.shop_desc)
        if self.shop_key not in {r["key"] for r in rows}:
            self.shop_key = rows[0]["key"] if rows else None
        for w in self.shop_list.winfo_children():
            w.destroy()
        if not rows:
            self.label(self.shop_list, t("shops.empty", "No scan yet: press Scan shops."),
                       size=9, color=MUTED, anchor="w", key=False,
                       wraplength=180, justify="left").pack(anchor="w", pady=6)
        for r in rows:
            self.shop_list_row(r)
        self.shop_draw_items()

    def shop_list_row(self, r):
        on = r["key"] == self.shop_key
        bg = NAV_SEL if on else PANEL
        row = tk.Frame(self.shop_list, bg=bg, padx=8, pady=5, cursor="hand2")
        row.pack(fill="x")
        top = tk.Frame(row, bg=bg)
        top.pack(fill="x")
        name = tk.Label(top, text=short_title(r["title"]), bg=bg, fg=ACCENT_TEXT if on else FG,
                        font=(FONT, 10), anchor="w")
        name.pack(side="left")
        coins = tk.Label(top, text=fmt(r["coins"]), bg=bg, fg=FG, font=(FONT, 9))
        coins.pack(side="right")
        sub = tk.Frame(row, bg=bg)
        sub.pack(fill="x", pady=(2, 0))
        bar = tk.Canvas(sub, width=40, height=4, bg=FIELD, highlightthickness=0, bd=0)
        bar.create_rectangle(0, 0, max(2, int(40 * r["share"])), 4, fill=GREEN, width=0)
        bar.pack(side="left", padx=(0, 6))
        left = tk.Label(sub, text=t("shops.left_total", "{n} for all left",
                                    n=fmt(r["left_total"])), bg=bg, fg=MUTED, font=(FONT, 8))
        left.pack(side="left")
        for w in (row, top, name, coins, sub, bar, left):
            w.bind("<Button-1>", lambda _e, k=r["key"]: self.shop_pick(k))

    def shop_draw_items(self):
        for w in self.shop_right.winfo_children():
            w.destroy()
        self.shop_ticks = {}
        view = shop_model.shop_view(self.shop_store, self.shop_key, self.shop_show) \
            if self.shop_key else None
        if not view:
            self.shop_paint_total(None)
            return
        tot = view["totals"]
        self.label(self.shop_right, view["title"], size=11, bold=True, anchor="w",
                   key=False).pack(anchor="w")
        self.label(self.shop_right, t("shops.sub", "{coins} coins · {nb} of {n} not bought · "
                                      "{so} sold out", coins=fmt(view["coins"]), n=tot["items"],
                                      nb=tot["not_bought"], so=tot["sold_out"]),
                   size=9, color=MUTED, anchor="w", key=False).pack(anchor="w")
        chips = tk.Frame(self.shop_right, bg=PANEL)
        chips.pack(fill="x", pady=(8, 4))
        for key, text in SHOW_LABELS:
            on = key == self.shop_show
            b = tk.Label(chips, text=t(f"shops.show_{key}", text), bg=NAV_SEL if on else FIELD,
                         fg=ACCENT_TEXT if on else FG, font=(FONT, 9), padx=10, pady=3,
                         cursor="hand2")
            b.pack(side="left", padx=(0, 4))
            b.bind("<Button-1>", lambda _e, k=key: self.shop_set_show(k))

        table = scroll_area(self.shop_right, PANEL)
        table.columnconfigure(1, weight=1)
        for col, (text, _w) in enumerate(COLS, start=2):
            tk.Label(table, text=t(f"shops.col_{text.lower().replace(' ', '_')}", text),
                     bg=PANEL, fg=MUTED, font=(FONT, 7), anchor="e").grid(
                row=0, column=col, sticky="e", padx=(6, 0))
        tk.Label(table, text=t("shops.col_item", "ITEM"), bg=PANEL, fg=MUTED, font=(FONT, 7),
                 anchor="w").grid(row=0, column=1, sticky="w")
        for r, item in enumerate(view["rows"], start=1):
            self.shop_item_row(table, r, item)
        if not view["rows"]:
            tk.Label(table, text=t("shops.none_here", "Nothing here."), bg=PANEL, fg=MUTED,
                     font=(FONT, 9)).grid(row=1, column=1, sticky="w", pady=6)
        self.shop_paint_total(view)

    def shop_item_row(self, table, r, item):
        dim = item["sold_out"]
        fg = MUTED if dim else FG
        var = tk.BooleanVar(value=item["ticked"])
        self.shop_ticks[item["iname"]] = var
        tk.Checkbutton(table, variable=var, bg=PANEL, fg="#ffffff", activeforeground="#ffffff",
                       selectcolor=FIELD, activebackground=PANEL, bd=0, highlightthickness=0,
                       state="disabled" if dim else "normal",
                       command=lambda i=item["iname"]: self.shop_tick(i)).grid(
            row=r, column=0, sticky="w")
        name = item["name"] + (f"  ×{item['num']}" if item["num"] > 1 else "")
        # the name takes what the numbers leave, and wraps there instead of being cut off
        lab = tk.Label(table, text=name, bg=PANEL, fg=fg, font=(FONT, 9), anchor="w", width=1,
                       justify="left")
        lab.grid(row=r, column=1, sticky="we")
        lab.bind("<Configure>", lambda e: e.widget.config(wraplength=max(40, e.width - 4)))
        if item["unlimited"]:
            left, bought, rest = "∞", fmt(item["bought"]), "-"
        elif item["price"] is not None and item["price"] >= shop_model.NOT_FOR_SALE:
            left, bought, rest = fmt(item["left"]), fmt(item["bought"]), "-"
        elif item["sold_out"]:
            left, bought, rest = t("shops.sold_out", "sold out"), t("shops.all", "all"), ""
        else:
            left, bought, rest = fmt(item["left"]), fmt(item["bought"]), fmt(item["rest"])
        for col, (text, color) in enumerate(((fmt(item["price"]), fg), (left, fg),
                                             (bought, GREEN if dim else MUTED), (rest, fg)),
                                            start=2):
            tk.Label(table, text=text, bg=PANEL, fg=color, font=(FONT, 9), anchor="e",
                     width=COLS[col - 2][1]).grid(row=r, column=col, sticky="ne")

    def shop_paint_total(self, view):
        if not view or not view["ticked_cost"]:
            self.shop_total.config(text=t("shops.tick_hint", "Tick what you want to buy."),
                                   fg=MUTED)
            self.shop_goal_btn.config(text=t("shops.goal", "Set goal"))
            self.enable(self.shop_goal_btn, False)
            return
        self.shop_total.config(fg=FG, text=t(
            "shops.total", "Ticked: {cost} coins · you have {have} · {farm} to farm",
            cost=fmt(view["ticked_cost"]), have=fmt(view["coins"]), farm=fmt(view["to_farm"])))
        self.shop_goal_btn.config(text=t("shops.goal_for", "Set {coin} goal",
                                         coin=view["coin_name"]))
        self.enable(self.shop_goal_btn, bool(view["coin_name"]))

    # ---------- actions ----------
    def shop_pick(self, key):
        self.shop_key = key
        self.shop_draw()

    def shop_paint_sort(self):
        """The direction button: "High first" / "Low first" (A-Z / Z-A, newest / oldest)."""
        words = {"name": ("Z-A", "A-Z"), "read": ("Newest first", "Oldest first")}.get(
            self.shop_sort, ("High first", "Low first"))
        text = words[0] if self.shop_desc else words[1]
        self.shop_dir_btn.config(text=("↓ " if self.shop_desc else "↑ ") + t(
            "shops.dir_" + text.lower().replace(" ", "_").replace("-", ""), text))
        labels = {k: t(f"shops.sort_{k}", text) for k, text, _ in shop_model.SORTS}
        self.shop_sort_var.set(labels.get(self.shop_sort, labels["left"]))

    def shop_set_sort(self, key):
        """A new order starts in its natural direction (biggest first; names A-Z)."""
        self.shop_sort = key
        self.shop_desc = next(d for k, _, d in shop_model.SORTS if k == key)
        self.shop_paint_sort()
        self.save_settings()
        self.shop_draw()

    def shop_flip_sort(self):
        self.shop_desc = not self.shop_desc
        self.shop_paint_sort()
        self.save_settings()
        self.shop_draw()

    def shop_set_show(self, show):
        self.shop_show = show
        self.shop_draw_items()

    def shop_tick(self, iname):
        shop_model.toggle_tick(self.shop_store, self.shop_key, iname)
        self.shop_save()
        self.shop_paint_total(shop_model.shop_view(self.shop_store, self.shop_key,
                                                   self.shop_show))

    def shop_save(self):
        try:
            shop_model.save(self.shop_store)
        except OSError as e:
            self.log(f"Shops: couldn't save the scan ({e})", "bad")

    def shop_set_goal(self):
        """The ticked items' cost as an item goal on the script picked on the Scripts page."""
        view = shop_model.shop_view(self.shop_store, self.shop_key, self.shop_show)
        if not view or not view["ticked_cost"]:
            return
        script = self.script.get()
        name, count = view["coin_name"], view["ticked_cost"]
        gid = item_goal.add_goal(script, name=name, owned=view["coins"])
        item_goal.update_goal(script, gid, count=count)
        self.log(t("shops.goal_set", "Item goal on script '{script}': {name} x{count}",
                   script=script, name=name, count=fmt(count)), "good")
        self.refresh_goal(show_id=gid)

    # ---------- scanning ----------
    def shop_scan_go(self):
        if not shop_scan.mod_ready():
            self.log(t("shops.need_mod", "The shop scan needs TAC Auto Tap 1.3.2: close the game "
                       "and run the TACMonkey update."), "warn")
            return
        put = self.q.put

        def got(shop):
            put(("call", lambda: self.shop_got(shop)))

        def coins(found):
            put(("call", lambda: self.shop_coins(found)))

        def work():
            return shop_scan.ShopScanner(
                log=lambda m, tag=None: put(("log", m, tag)), stop=self.genesis_stop,
                status=lambda s: put(("gstatus", s)), on_shop=got, on_coins=coins).scan()

        self.job_start("shops", t("shops.scan_name", "Shop scan"),
                       t("shops.scan_state", "reading only"), work)

    def shop_coins(self, coins):
        shop_model.name_coins(self.shop_store, coins)   # and put_shop names each new shop from it
        self.shop_save()

    def shop_got(self, shop):
        shop_model.put_shop(self.shop_store, shop)
        self.shop_save()
        self.shop_draw()


__all__ = ["ShopPage", "short_title"]
