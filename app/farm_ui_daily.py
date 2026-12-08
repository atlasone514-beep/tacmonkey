"""Daily page (1.8) and the party picker rows for the TACMonkey window (farm_ui.pyw).

Mixed into farm_ui.App like farm_ui_box: it uses the App's helpers (label, check, small_button,
page_card, style_menu, log, q ...) and the Genesis farm's worker / stop / pause machinery, with
"daily" as one more genesis_mode.

Rows are stage specs (daily_farm.builtin_specs, then the user's own from "+ Add stages"). Since
1.9.1 the picker works from a saved scan of every banner (daily_model, daily_scan.json), and a
banner's stages show as one group that runs back to back. Only drawing lives here: the scan, the
picker's contents and the groups come from daily_model, so a WebView page can replace this.
"""
import threading
import tkinter as tk

import box_farm
import daily_farm
import daily_model
import app_config
from farm_ui_box import scroll_area
from daily_farm import builtin_specs, custom_spec
from party import KEEP
from texts import t
from ui_theme import BG, PANEL, FIELD, FG, MUTED, GREEN, GREY, ACCENT_TEXT, NAV_SEL, FONT

EVENT_BG, EVENT_FG = "#3a2b1a", "#e8b33c"   # the "Event" tags
MINE_BG, MINE_FG = "#1d3857", "#8cc2ff"     # the user's own stages


def fmt_wait(secs):
    h, m = secs // 3600, secs // 60 % 60
    return f"{h} h {m:02d} min" if h else f"{m} min"


def short_stage(title, group):
    """A grouped stage's own part: "激闘クエスト 初級" in the group 激闘クエスト -> "初級"."""
    return daily_model.short_title(title, group)


class DailyPage:
    # ---------- layout ----------
    def build_daily(self, page):
        self.daily_custom = []                 # the user's own stage specs
        self.daily_ticks, self.daily_party = {}, {}
        self.daily_home = tk.BooleanVar(value=True)
        self.daily_restore = tk.BooleanVar(value=True)
        self.daily_leaves = tk.BooleanVar(value=False)
        self.daily_counts = {"day": None, "c": {}}
        self.daily_scan = daily_model.load()   # the saved banner scan behind "+ Add stages"
        self.picker = None                     # the "+ Add stages" window, while it's open
        self.parties = getattr(self, "parties", [])
        self.party_menus = getattr(self, "party_menus", [])
        self.daily_today_lbl, self.daily_name_lbl = {}, {}

        page = scroll_area(page, BG)   # grows with the user's own stages
        card = self.page_card(page, "Daily run", key="daily.title")
        head = tk.Frame(card, bg=PANEL)
        head.pack(fill="x")
        self.label(head, "Ticked stages run top to bottom.", size=9, color=MUTED, anchor="w",
                   key="daily.help3").pack(side="left")
        self.daily_read_btn = self.small_button(head, "Read from game", self.daily_read,
                                                key="daily.read")
        self.daily_read_btn.pack(side="right")
        self.daily_clock = tk.Label(head, text="", bg=NAV_SEL, fg=ACCENT_TEXT, font=(FONT, 8),
                                    padx=8, pady=2)
        self.daily_clock.pack(side="right", padx=(0, 6))

        self.daily_grid = tk.Frame(card, bg=PANEL)
        self.daily_grid.pack(fill="x", pady=(10, 0))
        add = tk.Frame(card, bg=PANEL)
        add.pack(fill="x", pady=(6, 0))
        self.daily_add_btn = self.small_button(add, "+ Add stages", self.daily_add,
                                               key="daily.add_stages")
        self.daily_add_btn.pack(side="left")

        opts = tk.Frame(card, bg=PANEL)
        opts.pack(fill="x", pady=(10, 0))
        self.check(opts, "Go home when done", self.daily_home, self.save_settings,
                   key="daily.home").pack(anchor="w")
        self.check(opts, "Put my party back when done", self.daily_restore, self.save_settings,
                   key="daily.restore").pack(anchor="w")
        self.check(opts, "Use leaves when AP runs out", self.daily_leaves, self.save_settings,
                   key="daily.leaves").pack(anchor="w", pady=(4, 0))
        tk.Frame(card, bg=GREY, height=1).pack(fill="x", pady=(10, 6))
        self.daily_summary = self.label(card, "", size=9, color=MUTED, anchor="w", key=False)
        self.daily_summary.pack(anchor="w")
        self.daily_draw()
        self.daily_tick_clock()

    def daily_specs(self):
        return builtin_specs() + self.daily_custom

    def daily_vars(self, spec):
        k = spec["key"]
        if k not in self.daily_ticks:
            self.daily_ticks[k] = tk.BooleanVar(value=True)
            self.daily_party[k] = tk.StringVar(value=KEEP)
        return self.daily_ticks[k], self.daily_party[k]

    def daily_draw(self):
        """(Re)build the stage rows: one row per stage, and a banner with several stages as a
        group (its name, then its stages indented)."""
        grid = self.daily_grid
        for w in grid.winfo_children():
            w.destroy()
        self.party_menus = [(m, v) for m, v in self.party_menus if m.winfo_exists()]
        self.daily_today_lbl, self.daily_name_lbl = {}, {}
        grid.columnconfigure(1, weight=1)
        for col, (text, key) in enumerate((("", None), ("Stage", "daily.col_stage"),
                                           ("From", "daily.col_from"),
                                           ("Today", "daily.col_today"),
                                           ("Party", "daily.col_party"))):
            if text:
                self.label(grid, text.upper(), size=7, color=MUTED, anchor="w",
                           key=key).grid(row=0, column=col, sticky="w", padx=4)
        tk.Frame(grid, bg=FIELD, height=1).grid(row=1, column=0, columnspan=6, sticky="ew",
                                                pady=(2, 4))
        r = 2
        for g in daily_model.group_specs(self.daily_specs()):
            if g["group"]:
                self.daily_group_row(grid, r, g)
                r += 1
                for spec in g["specs"]:
                    self.daily_stage_row(grid, r, spec, group=g["name"])
                    r += 1
            else:
                self.daily_stage_row(grid, r, g["specs"][0])
                r += 1
        self.daily_paint()

    def daily_tag(self, spec):
        if spec.get("custom"):
            return t("daily.mine", "Mine"), MINE_BG, MINE_FG
        if spec.get("list") == "event":
            return t("daily.event", "Event"), EVENT_BG, EVENT_FG
        return t("daily.daily", "Daily"), FIELD, MUTED

    def daily_group_row(self, grid, r, g):
        """A banner's header: one tick for all its stages, its name, remove-all."""
        specs = g["specs"]
        var = tk.BooleanVar(value=all(self.daily_vars(s)[0].get() for s in specs))

        def tick_all():
            for s in specs:
                self.daily_vars(s)[0].set(var.get())
            self.daily_changed()
        tk.Checkbutton(grid, variable=var, command=tick_all, bg=PANEL, fg="#ffffff",
                       activeforeground="#ffffff", selectcolor=FIELD, activebackground=PANEL,
                       bd=0, highlightthickness=0).grid(row=r, column=0, sticky="w", pady=(6, 1))
        cell = tk.Frame(grid, bg=PANEL)
        cell.grid(row=r, column=1, sticky="w", padx=4, pady=(6, 0))
        self.label(cell, g["name"], size=10, bold=True, anchor="w", key=False).pack(anchor="w")
        self.label(cell, t("daily.group_sub", "{n} stages · run back to back", n=len(specs)),
                   size=8, color=MUTED, anchor="w", key=False).pack(anchor="w")
        text, bg, fg = self.daily_tag(specs[0])
        tk.Label(grid, text=text, bg=bg, fg=fg, font=(FONT, 8), padx=6).grid(
            row=r, column=2, sticky="w", padx=4, pady=(6, 0))
        if specs[0].get("custom"):
            x = tk.Label(grid, text="✕", bg=PANEL, fg=MUTED, font=(FONT, 9), cursor="hand2",
                         padx=4)
            x.grid(row=r, column=5, sticky="w", pady=(6, 0))
            x.bind("<Button-1>", lambda _e: self.daily_remove([s["key"] for s in specs]))

    def daily_stage_row(self, grid, r, spec, group=None):
        k = spec["key"]
        tick, party = self.daily_vars(spec)
        cell = tk.Frame(grid, bg=PANEL)
        cell.grid(row=r, column=1, sticky="w", padx=(24 if group else 4, 4))
        box = tk.Checkbutton(cell if group else grid, variable=tick, command=self.daily_changed,
                             bg=PANEL, fg="#ffffff", activeforeground="#ffffff",   # check: white
                             selectcolor=FIELD, activebackground=PANEL, bd=0,
                             highlightthickness=0)
        if group:
            box.pack(side="left", anchor="n", padx=(0, 4))
        else:
            box.grid(row=r, column=0, sticky="w", pady=1)
        names = tk.Frame(cell, bg=PANEL)
        names.pack(side="left")
        note = f"  ·  {spec['note']}" if spec.get("note") else ""
        self.daily_name_lbl[k] = self.label(names, short_stage(spec["name"], group) + note,
                                            size=10, anchor="w", key=False)
        self.daily_name_lbl[k].pack(anchor="w")
        sub = "  ·  ".join(x for x in (spec.get("jp"),
                                        f"{spec['ap']} AP" if spec.get("ap") else "",
                                        "" if spec.get("per_day") else
                                        t("daily.no_limit", "no daily limit")) if x)
        if sub:
            self.label(names, sub, size=8, color=MUTED, anchor="w", key=False).pack(anchor="w")
        if not group:
            text, bg, fg = self.daily_tag(spec)
            tk.Label(grid, text=text, bg=bg, fg=fg, font=(FONT, 8), padx=6).grid(
                row=r, column=2, sticky="w", padx=4)
        self.daily_today_lbl[k] = self.label(grid, "", size=10, anchor="w", width=9, key=False)
        self.daily_today_lbl[k].grid(row=r, column=3, sticky="w", padx=4)
        self.party_menu(grid, party).grid(row=r, column=4, sticky="ew", padx=4)
        if spec.get("custom"):
            x = tk.Label(grid, text="✕", bg=PANEL, fg=MUTED, font=(FONT, 9), cursor="hand2",
                         padx=4)
            x.grid(row=r, column=5, sticky="w")
            x.bind("<Button-1>", lambda _e, key=k: self.daily_remove([key]))

    def party_menu(self, parent, var):
        """A party pulldown: Keep current + the game's parties (filled as they're read)."""
        menu = tk.OptionMenu(parent, var, KEEP)
        self.style_menu(menu)
        menu.config(width=14)
        self.party_menus.append((menu, var))
        self.fill_party_menu(menu, var)
        return menu

    def fill_party_menu(self, menu, var):
        names = [KEEP] + [p for p in self.parties if p != KEEP]
        if var.get() not in names:
            names.append(var.get())   # picked before; kept until the game's list says otherwise
        m = menu["menu"]
        m.delete(0, "end")
        for n in names:
            m.add_command(label=n, command=lambda v=n: (var.set(v), self.save_settings()))

    def set_parties(self, names):
        if not names or names == self.parties:
            return
        self.parties = list(names)
        self.party_menus = [(m, v) for m, v in self.party_menus if m.winfo_exists()]
        for menu, var in self.party_menus:
            self.fill_party_menu(menu, var)
        self.log(f"Parties from the game: {', '.join(names)}", "muted")
        self.save_settings()

    # ---------- state ----------
    def daily_rows(self):
        return [{**spec, "party": self.daily_party[spec["key"]].get()}
                for spec in self.daily_specs() if self.daily_vars(spec)[0].get()]

    def daily_changed(self):
        self.daily_paint()
        self.save_settings()
        self.update_buttons()

    def daily_set_counts(self, counts):
        day = box_farm.game_day()
        if self.daily_counts.get("day") != day:
            self.daily_counts = {"day": day, "c": {}}
        self.daily_counts["c"].update({k: list(v) for k, v in counts.items()})
        self.daily_paint()
        self.save_settings()

    def daily_paint(self):
        if not getattr(self, "daily_today_lbl", None):
            return
        c = self.daily_counts.get("c", {}) if self.daily_counts.get("day") == box_farm.game_day() \
            else {}
        specs = self.daily_specs()
        done = ap_left = 0
        for spec in specs:
            k, ap = spec["key"], spec.get("ap") or 0
            lbl = self.daily_today_lbl.get(k)
            if lbl is None:
                continue
            used, limit = c.get(k, (None, spec.get("per_day")))
            if not limit:
                lbl.config(text=t("daily.once", "1 run"), fg=MUTED)
                full = False
            elif used is None:
                lbl.config(text=f"-/{limit}", fg=MUTED)
                full = False
            elif used >= limit:
                lbl.config(text=t("daily.done", "Done {used}/{limit}", used=used, limit=limit),
                           fg=GREEN)
                full = True
            else:
                lbl.config(text=f"{used}/{limit}", fg=FG)
                full = False
            done += full
            self.daily_name_lbl[k].config(fg=MUTED if full else FG)
            if self.daily_vars(spec)[0].get() and not full:
                ap_left += ap * ((limit - (used or 0)) if limit else 1)
        if c:
            text = t("daily.summary", "Today: {done} of {n} done · ticked ones left: {ap} AP",
                     done=done, n=len(specs), ap=ap_left)
        else:
            text = t("daily.summary_none", "ticked: up to {ap} AP",
                     ap=ap_left)
        self.daily_summary.config(text=text)

    def daily_tick_clock(self):
        if self.daily_counts.get("day") not in (None, box_farm.game_day()):
            self.daily_counts = {"day": None, "c": {}}
            self.daily_paint()
        self.daily_clock.config(text=t("box.reset", "Resets in {wait} (00:00 GMT)",
                                       wait=fmt_wait(box_farm.until_reset())))
        self.root.after(30_000, self.daily_tick_clock)

    def daily_settings(self):
        keys = [s["key"] for s in self.daily_specs()]
        return {"ticked": [k for k in keys if self.daily_ticks[k].get()],
                "known": keys,
                "party": {k: self.daily_party[k].get() for k in keys
                          if self.daily_party[k].get() != KEEP},
                "custom": [{x: s.get(x) for x in ("id", "list", "title", "ap", "per_day", "nth",
                                                  "banner")}
                           for s in self.daily_custom],
                "home": self.daily_home.get(), "restore": self.daily_restore.get(),
                "leaves": self.daily_leaves.get(), "counts": self.daily_counts}

    def daily_load(self, d):
        if not isinstance(d, dict):
            return
        self.daily_custom = [custom_spec(c) for c in d.get("custom") or []
                             if isinstance(c, dict) and c.get("id") and c.get("title")]
        known = d.get("known") if isinstance(d.get("known"), list) else None
        for spec in self.daily_specs():
            self.daily_vars(spec)
        if isinstance(d.get("ticked"), list):
            for spec in self.daily_specs():
                tick, _ = self.daily_vars(spec)
                if known is None or spec["key"] in known:   # a new built-in stage starts ticked
                    tick.set(spec["key"] in d["ticked"])
        for k, name in (d.get("party") or {}).items():
            if k in self.daily_party and isinstance(name, str):
                self.daily_party[k].set(name)
        self.daily_home.set(bool(d.get("home", True)))
        self.daily_restore.set(bool(d.get("restore", True)))
        self.daily_leaves.set(bool(d.get("leaves", False)))
        c = d.get("counts")
        if isinstance(c, dict) and isinstance(c.get("c"), dict):
            self.daily_counts = {"day": c.get("day"), "c": c["c"]}
        self.daily_draw()

    # ---------- removing stages ----------
    def daily_remove(self, keys):
        gone = [s for s in self.daily_custom if s["key"] in keys]
        if not gone or self.genesis_running():
            return
        for spec in gone:
            self.daily_custom.remove(spec)
            self.daily_ticks.pop(spec["key"], None)
            self.daily_party.pop(spec["key"], None)
        self.log("Daily: removed " + ", ".join(s["name"] for s in gone), "muted")
        self.daily_draw()
        self.save_settings()
        self.update_buttons()
        self.picker_draw()

    # ---------- "+ Add stages": the picker ----------
    def picker_have(self):
        return {s["key"] for s in self.daily_specs()}

    def picker_builtin(self):
        return {s["id"] for s in builtin_specs()}

    def daily_add(self):
        """Open the picker on the saved banner scan; with no scan yet, start one."""
        if self.picker and self.picker.winfo_exists():
            self.picker.lift()
            return
        win = tk.Toplevel(self.root, bg=PANEL, padx=18, pady=14)
        win.title(t("daily.pick_title", "Add daily stages"))
        win.transient(self.root)
        win.geometry("780x500")
        win.protocol("WM_DELETE_WINDOW", self.picker_close)
        self.picker = win
        self.picker_pick = None                 # the banner shown on the right
        self.picker_show_added = set()          # lists whose already-added banners are shown
        self.picker_ticks = {}                  # stage key -> BooleanVar (kept across banners)
        self.picker_build()
        if not self.daily_scan["banners"] and not self.genesis_running():
            self.picker_scan()

    def picker_close(self):
        if self.picker and self.picker.winfo_exists():
            self.picker.destroy()
        self.picker = None

    def picker_build(self):
        win = self.picker
        head = tk.Frame(win, bg=PANEL)
        head.pack(fill="x")
        self.label(head, t("daily.pick_title", "Add daily stages"), size=13, bold=True,
                   key=False).pack(side="left")
        self.picker_scan_btn = self.small_button(head, "", self.picker_scan_toggle, key=False)
        self.picker_scan_btn.pack(side="right")
        self.picker_sub = self.label(win, "", size=9, color=MUTED, anchor="w", key=False)
        self.picker_sub.pack(anchor="w", pady=(2, 10))
        body = tk.Frame(win, bg=PANEL)
        body.pack(fill="both", expand=True)
        left = tk.Frame(body, bg=PANEL, width=330)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        self.picker_left = scroll_area(left, PANEL)
        tk.Frame(body, bg=GREY, width=1).pack(side="left", fill="y", padx=(0, 14))
        right = tk.Frame(body, bg=PANEL)
        right.pack(side="left", fill="both", expand=True)
        self.picker_right = scroll_area(right, PANEL)
        foot = tk.Frame(win, bg=PANEL)
        foot.pack(fill="x", pady=(12, 0))
        self.picker_add_btn = self.button(foot, "", GREEN, self.picker_add, key=False)
        self.picker_add_btn.pack(side="right")
        self.small_button(foot, t("daily.pick_cancel", "Cancel"), self.picker_close,
                          key=False).pack(side="right", padx=(0, 8))
        self.picker_draw()

    def picker_scanning(self):
        return self.genesis_running() and self.genesis_mode == "daily_scan"

    def picker_draw(self):
        """Redraw the picker from the saved scan (nothing happens when it's closed)."""
        if not (self.picker and self.picker.winfo_exists()):
            return
        scanning = self.picker_scanning()
        self.picker_scan_btn.config(text=t("daily.stop_scan", "Stop scan") if scanning
                                    else t("daily.rescan", "↻  Rescan"))
        self.enable(self.picker_scan_btn, scanning or not self.genesis_running())
        self.picker_sub.config(text=t("daily.scanning", "Reading the game (no runs)…")
                               if scanning else daily_model.scanned_text(self.daily_scan))
        have, builtin = self.picker_have(), self.picker_builtin()
        view = daily_model.picker_view(self.daily_scan, have, builtin)
        left = self.picker_left
        for w in left.winfo_children():
            w.destroy()
        for sec in view["sections"]:
            self.label(left, sec["label"].upper(), size=8, color=MUTED, anchor="w",
                       key=False).pack(anchor="w", padx=10, pady=(10, 3))
            shown = sec["list"] in self.picker_show_added
            banners = daily_model.picker_view(self.daily_scan, have, builtin, True)["sections"] \
                if shown else None
            rows = next(s for s in banners if s["list"] == sec["list"])["banners"] if shown \
                else sec["banners"]
            for b in rows:
                self.picker_banner_row(left, b)
            if not rows and not sec["added"] and not sec["other"]:
                self.label(left, t("daily.pick_none", "nothing read yet") if not scanning
                           else "…", size=9, color=MUTED, anchor="w",
                           key=False).pack(anchor="w", padx=10)
            if sec["added"] and not shown:
                row = tk.Frame(left, bg=PANEL, padx=10, pady=4)
                row.pack(fill="x")
                self.label(row, t("daily.pick_added", "{n} already on your list", n=sec["added"]),
                           size=9, color=MUTED, key=False).pack(side="left")
                show = self.label(row, t("daily.pick_show", "show"), size=9, color=ACCENT_TEXT,
                                  key=False, cursor="hand2")
                show.pack(side="left", padx=(6, 0))
                show.bind("<Button-1>", lambda _e, k=sec["list"]: self.picker_show(k))
            if sec["other"]:
                self.label(left, t("daily.pick_other_n", "{n} open their own screen", n=sec["other"]),
                           size=9, color=MUTED, anchor="w", key=False).pack(anchor="w", padx=10,
                                                                           pady=(2, 0))
        self.picker_draw_banner()

    def picker_banner_row(self, parent, b):
        on = b["id"] == self.picker_pick
        bg = NAV_SEL if on else PANEL
        dim = b["state"] in ("added", "empty")
        row = tk.Frame(parent, bg=bg, padx=10, pady=5, cursor="hand2")
        row.pack(fill="x")
        left = tk.Frame(row, bg=bg)
        left.pack(side="left", fill="x", expand=True)
        name = tk.Label(left, text=b["name"], bg=bg, font=(FONT, 10), anchor="w",
                        fg=MUTED if dim else ACCENT_TEXT if on else FG)
        name.pack(anchor="w")
        widgets = [row, left, name]
        arrow = tk.Label(row, text="›", bg=bg, fg=ACCENT_TEXT if on else MUTED, font=(FONT, 12))
        arrow.pack(side="right")
        widgets.append(arrow)
        for w in widgets:
            w.bind("<Button-1>", lambda _e, bid=b["id"]: self.picker_open(bid))

    def picker_draw_banner(self):
        right = self.picker_right
        for w in right.winfo_children():
            w.destroy()
        have = self.picker_have()
        view = daily_model.banner_view(self.daily_scan, self.picker_pick, have,
                                       self.picker_builtin()) if self.picker_pick else None
        if not view:
            self.label(right, t("daily.pick_hint", "Pick a banner to see its stages."), size=10,
                       color=MUTED, anchor="w", key=False).pack(anchor="w", pady=(28, 0))
            self.picker_paint_add()
            return
        self.label(right, view["name"], size=12, bold=True, anchor="w",
                   key=False).pack(anchor="w", pady=(8, 0))
        info = tk.Frame(right, bg=PANEL)
        info.pack(fill="x", pady=(0, 10))
        self.label(info, view["info"], size=9, color=MUTED, anchor="w",
                   key=False).pack(side="left")
        again = self.label(info, t("daily.rescan_one", "Rescan this banner"), size=9,
                           color=ACCENT_TEXT, key=False, cursor="hand2")
        again.pack(side="right")
        again.bind("<Button-1>", lambda _e: self.picker_scan((view["id"], view["list"])))
        for s in view["stages"]:
            r = tk.Frame(right, bg=PANEL)
            r.pack(fill="x", pady=2)
            var = self.picker_ticks.setdefault(s["key"], tk.BooleanVar(value=False))
            if s["on_list"]:
                var = tk.BooleanVar(value=True)
            box = self.check(r, s["short"], var, self.picker_paint_add, key=False)
            box.pack(side="left")
            if s["on_list"]:
                box.config(state="disabled")
            self.label(r, t("daily.pick_on_list", "on your list") if s["on_list"]
                       else daily_model.stage_bits(s), size=9, color=MUTED,
                       key=False).pack(side="right")
        self.picker_paint_add()

    def picker_new(self):
        """The ticked stages that aren't on the list yet, as Daily specs."""
        have, out = self.picker_have(), []
        for b in self.daily_scan["banners"]:
            for s in b["stages"]:
                key = daily_model.stage_key(b["id"], s["title"], s.get("nth", 1))
                var = self.picker_ticks.get(key)
                if var is not None and var.get() and key not in have:
                    out.append(custom_spec(daily_model.stage_spec(b, s)))
        return out

    def picker_paint_add(self):
        if not (self.picker and self.picker.winfo_exists()):
            return
        n = len(self.picker_new())
        self.picker_add_btn.config(text=t("daily.pick_add_n", "Add {n} stages", n=n) if n != 1
                                   else t("daily.pick_add_1", "Add 1 stage"))
        self.enable(self.picker_add_btn, n > 0)

    def picker_open(self, bid):
        self.picker_pick = bid
        self.picker_draw()

    def picker_show(self, kind):
        self.picker_show_added.add(kind)
        self.picker_draw()

    def picker_add(self):
        new = self.picker_new()
        if not new:
            return
        self.daily_custom = daily_model.insert_specs(self.daily_custom, new)
        self.log("Daily: added " + ", ".join(s["name"] for s in new), "good")
        self.daily_draw()
        self.save_settings()
        self.update_buttons()
        self.picker_close()

    # ---------- the banner scan ----------
    def picker_scan_toggle(self):
        if self.picker_scanning():
            self.genesis_halt()
        else:
            self.picker_scan()

    def picker_scan(self, only=None):
        """Read the banners in the game (no runs): all of them, or only=(id, list)."""
        put = self.q.put

        def got(banner):
            put(("call", lambda: self.daily_scan_got(banner)))

        self.job_start("daily_scan", t("daily.scan_name", "Daily: reading banners"),
                       t("daily.scan_state", "no runs"),
                       lambda: self.daily_farm(on_scan=got).scan_banners(only),
                       then=self.picker_draw)
        self.picker_draw()

    def daily_scan_got(self, banner):
        daily_model.put_banner(self.daily_scan, banner)
        try:
            daily_model.save(self.daily_scan)
        except OSError as e:
            self.log(f"Daily: couldn't save the scan ({e})", "bad")
        self.picker_draw()

    # ---------- running ----------
    def daily_farm(self, **kw):
        put = self.q.put
        return daily_farm.DailyFarm(
            log=lambda m, tag=None: put(("log", m, tag)), stop=self.genesis_stop, pause=self.genesis_pause,
            leaves=self.leaf_settings(), status=lambda s: put(("gstatus", s)),
            on_counts=lambda c: put(("daily_counts", c)),
            on_parties=lambda p: put(("parties", p)), parties=list(self.parties), **kw)

    def daily_start(self, name, state, work, then=None):
        self.job_start("daily", name, state, work, then)

    def job_start(self, mode, name, state, work, then=None):
        """A job on the farm worker (Stop / Pause / F9 work on it): work() returns the reason it
        ended. then() runs on the window's thread once it has ended, whatever the reason."""
        if self.running() or self.genesis_running():
            return
        self.genesis_mode = mode
        self.job_then = then
        self.save_settings()
        self.genesis_stop, self.genesis_pause = threading.Event(), threading.Event()
        self.genesis_name = name
        self.last_shards = {}
        self.set_state(name, state)
        self.log(f"--- {name} ---", "muted")
        put = self.q.put

        def job():
            try:
                reason = work()
            except Exception as e:
                saved = app_config.log_error(name)
                reason = f"{name}: {e}"
                put(("log", reason + (f" (details saved in {saved})" if saved else ""), "bad"))
            put(("gdone", reason))

        self.genesis_worker = threading.Thread(target=job, daemon=True)
        self.genesis_worker.start()
        self.update_buttons()

    def job_done(self, reason):
        """From the gdone message: run what was waiting for this job (the picker's redraw)."""
        then, self.job_then = getattr(self, "job_then", None), None
        if then:
            then()

    def daily_go(self):
        rows = self.daily_rows()
        if not rows:
            return
        kw = dict(rows=rows, go_home=self.daily_home.get(),
                  restore_party=self.daily_restore.get(), use_leaves=self.daily_leaves.get())
        self.daily_start(t("daily.name", "Daily run"),
                         t("daily.state", "{n} stages", n=len(rows)),
                         lambda: self.daily_farm(**kw).run())

    def daily_read(self):
        rows = [dict(s) for s in self.daily_specs()]
        self.daily_start(t("daily.read_name", "Daily: reading"),
                         t("daily.read_state", "today's counts (no runs)"),
                         lambda: self.daily_farm(rows=rows).read_all())

    def vcr_party_row(self, card):
        """The VCR page's party row (built by build_vcr)."""
        self.vcr_party = tk.StringVar(value=KEEP)
        self.parties = getattr(self, "parties", [])
        self.party_menus = getattr(self, "party_menus", [])
        row = tk.Frame(card, bg=PANEL)
        row.pack(fill="x", pady=(10, 0))
        self.label(row, "Party", key="party.label").pack(side="left")
        self.party_menu(row, self.vcr_party).pack(side="left", padx=(8, 0))


__all__ = ["DailyPage", "short_stage"]
