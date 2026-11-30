"""Daily page (1.8) and the party picker rows for the TACMonkey window (farm_ui.pyw).

Mixed into farm_ui.App like farm_ui_box: it uses the App's helpers (label, check, small_button,
page_card, style_menu, log, q ...) and the Genesis farm's worker / stop / pause machinery, with
"daily" as one more genesis_mode.

Rows are stage specs (daily_farm.builtin_specs, then the user's own from "Add the open stage",
which reads the stage list open in the game - picked from when its banner has several).
"""
import threading
import tkinter as tk

import box_farm
import daily_farm
import farm
from farm_ui_box import scroll_area
from daily_farm import builtin_specs, custom_spec
from party import KEEP
from texts import t

BG = PANEL = FIELD = FG = MUTED = DARK = GREY = BLUE = GREEN = ORANGE = RED = YELLOW = ""
ACCENT_TEXT = NAV_SEL = TILE = ""
FONT = "Segoe UI"
EVENT_BG, EVENT_FG = "#3a2b1a", "#e8b33c"   # the "Event" tags
MINE_BG, MINE_FG = "#1d3857", "#8cc2ff"     # the user's own stages


def use_theme(**colors):
    globals().update(colors)


def fmt_wait(secs):
    h, m = secs // 3600, secs // 60 % 60
    return f"{h} h {m:02d} min" if h else f"{m} min"


class DailyPage:
    # ---------- layout ----------
    def build_daily(self, page):
        self.daily_custom = []                 # the user's own stage specs
        self.daily_ticks, self.daily_party = {}, {}
        self.daily_home = tk.BooleanVar(value=True)
        self.daily_restore = tk.BooleanVar(value=True)
        self.daily_leaves = tk.BooleanVar(value=False)
        self.daily_counts = {"day": None, "c": {}}
        self.daily_found = []                  # the last "Add stages..." scan
        self.parties = getattr(self, "parties", [])
        self.party_menus = getattr(self, "party_menus", [])
        self.daily_today_lbl, self.daily_name_lbl = {}, {}

        page = scroll_area(page, BG)   # grows with the user's own stages
        card = self.page_card(page, "Daily run", key="daily.title")
        head = tk.Frame(card, bg=PANEL)
        head.pack(fill="x")
        self.label(head, "Each ticked stage runs until today's attempts are used, top to bottom, "
                         "with its party.", size=9, color=MUTED, anchor="w", justify="left",
                   wraplength=300, key="daily.help").pack(side="left")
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
        self.daily_add_btn = self.small_button(add, "+ Add the open stage", self.daily_add,
                                               key="daily.add")
        self.daily_add_btn.pack(side="left")
        self.label(add, "open the stage's list in the game first (Quest > Event > Daily Quests "
                        "or Event Quest > its banner)", size=8, color=MUTED, wraplength=380,
                   justify="left", key="daily.add_help").pack(side="left", padx=(8, 0))

        opts = tk.Frame(card, bg=PANEL)
        opts.pack(fill="x", pady=(10, 0))
        self.check(opts, "Go home when done", self.daily_home, self.save_settings,
                   key="daily.home").pack(anchor="w")
        self.check(opts, "Put my party back when done", self.daily_restore, self.save_settings,
                   key="daily.restore").pack(anchor="w")
        self.label(opts, "The game keeps one party for every stage, so picking one here changes "
                         "it for your own play too. On: the run picks yours again at the end.",
                   size=8, color=MUTED, anchor="w", justify="left", wraplength=500,
                   key="daily.restore_help").pack(anchor="w", padx=(24, 0))
        self.check(opts, "Use leaves when AP runs out", self.daily_leaves, self.save_settings,
                   key="daily.leaves").pack(anchor="w", pady=(4, 0))
        tk.Frame(card, bg=GREY, height=1).pack(fill="x", pady=(10, 6))
        self.daily_summary = self.label(card, "", size=9, color=MUTED, anchor="w", key=False)
        self.daily_summary.pack(anchor="w")
        self.label(card, "Auto battle must be on in the game. Party names come from the game: "
                         "they're read on the first team screen of a run. A stage of your own "
                         "with no daily limit runs once per Daily run.",
                   size=8, color=MUTED, anchor="w", justify="left", wraplength=520,
                   key="daily.foot").pack(anchor="w", pady=(4, 0))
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
        """(Re)build the stage rows."""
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
        for i, spec in enumerate(self.daily_specs()):
            r, k = 2 + i, spec["key"]
            tick, party = self.daily_vars(spec)
            tk.Checkbutton(grid, variable=tick, command=self.daily_changed, bg=PANEL,
                           fg="#ffffff", activeforeground="#ffffff",   # the check: white
                           selectcolor=FIELD, activebackground=PANEL, bd=0,
                           highlightthickness=0).grid(row=r, column=0, sticky="w", pady=1)
            cell = tk.Frame(grid, bg=PANEL)
            cell.grid(row=r, column=1, sticky="w", padx=4)
            note = f"  ·  {spec['note']}" if spec.get("note") else ""
            self.daily_name_lbl[k] = self.label(cell, spec["name"] + note, size=10, anchor="w",
                                                key=False)
            self.daily_name_lbl[k].pack(anchor="w")
            sub = "  ·  ".join(x for x in (spec.get("jp"),
                                            f"{spec['ap']} AP" if spec.get("ap") else "",
                                            "" if spec.get("per_day") else
                                            t("daily.no_limit", "no daily limit")) if x)
            if sub:
                self.label(cell, sub, size=8, color=MUTED, anchor="w", key=False).pack(anchor="w")
            if spec.get("custom"):
                tag = (t("daily.mine", "Mine"), MINE_BG, MINE_FG)
            elif spec.get("list") == "event":
                tag = (t("daily.event", "Event"), EVENT_BG, EVENT_FG)
            else:
                tag = (t("daily.daily", "Daily"), FIELD, MUTED)
            tk.Label(grid, text=tag[0], bg=tag[1], fg=tag[2], font=(FONT, 8), padx=6).grid(
                row=r, column=2, sticky="w", padx=4)
            self.daily_today_lbl[k] = self.label(grid, "", size=10, anchor="w", width=9,
                                                 key=False)
            self.daily_today_lbl[k].grid(row=r, column=3, sticky="w", padx=4)
            self.party_menu(grid, party).grid(row=r, column=4, sticky="ew", padx=4)
            if spec.get("custom"):
                x = tk.Label(grid, text="✕", bg=PANEL, fg=MUTED, font=(FONT, 9), cursor="hand2",
                             padx=4)
                x.grid(row=r, column=5, sticky="w")
                x.bind("<Button-1>", lambda _e, key=k: self.daily_remove(key))
        self.daily_paint()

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
            text = t("daily.summary_none", "Today's counts not read yet · ticked: up to {ap} AP",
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
                "custom": [{x: s.get(x) for x in ("id", "list", "title", "ap", "per_day")}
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

    # ---------- adding / removing stages ----------
    def daily_remove(self, key):
        spec = next((s for s in self.daily_custom if s["key"] == key), None)
        if not spec or self.genesis_running():
            return
        self.daily_custom.remove(spec)
        self.daily_ticks.pop(key, None)
        self.daily_party.pop(key, None)
        self.log(f"Daily: removed {spec['name']}", "muted")
        self.daily_draw()
        self.save_settings()
        self.update_buttons()

    def daily_add(self):
        """Read the stage list open in the game (no runs), then add it (or pick, if several)."""
        self.daily_found = []
        self.daily_start(t("daily.scan_name", "Daily: reading the open stage"),
                         t("daily.scan_state", "no runs"),
                         lambda: self.daily_farm(on_scan=lambda f: self.q.put(("daily_found",
                                                                                 f))).add_open(),
                         then=self.daily_pick)

    def daily_pick(self):
        have = {s["key"] for s in self.daily_specs()}
        builtin_ids = {s["id"] for s in builtin_specs()}
        offer = [f for f in self.daily_found
                 if custom_spec(f)["key"] not in have and f["id"] not in builtin_ids]
        if not offer:
            self.log("Daily: that stage is already on the list.", "muted")
            return
        if len(offer) == 1:
            self.daily_add_specs([custom_spec(offer[0])])
            return
        win = tk.Toplevel(self.root, bg=PANEL, padx=16, pady=12)
        win.title(t("daily.pick_title", "Add stages"))
        win.transient(self.root)
        win.geometry("560x420")
        self.label(win, t("daily.pick_head", "This banner has several stages: tick the ones to add"), size=11,
                   bold=True, anchor="w", key=False).pack(anchor="w")
        box = tk.Frame(win, bg=PANEL)
        box.pack(fill="both", expand=True, pady=(8, 8))
        canvas = tk.Canvas(box, bg=PANEL, highlightthickness=0)
        bar = tk.Scrollbar(box, command=canvas.yview)
        inner = tk.Frame(canvas, bg=PANEL)
        canvas.create_window(0, 0, window=inner, anchor="nw")
        canvas.configure(yscrollcommand=bar.set)
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-e.delta // 120, "units"))
        canvas.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        picks = []
        for f in offer:
            v = tk.BooleanVar(value=False)
            bits = [f"{f['ap']} AP" if f.get("ap") else "",
                    f"{f['per_day']}/day" if f.get("per_day") else
                    t("daily.no_limit", "no daily limit")]
            self.check(inner, f"{f['title']}   ({'  ·  '.join(b for b in bits if b)})", v,
                       key=False).pack(anchor="w")
            picks.append((v, f))
        row = tk.Frame(win, bg=PANEL)
        row.pack(fill="x")

        def add():
            new = [custom_spec(f) for v, f in picks if v.get()]
            win.destroy()
            self.daily_add_specs(new)
        self.button(row, t("daily.pick_add", "Add ticked"), GREEN, add, key=False).pack(
            side="left")
        self.small_button(row, t("daily.pick_cancel", "Cancel"), win.destroy, key=False).pack(
            side="left", padx=(8, 0))

    def daily_add_specs(self, new):
        if not new:
            return
        self.daily_custom.extend(new)
        self.log("Daily: added " + ", ".join(s["name"] for s in new), "good")
        self.daily_draw()
        self.save_settings()
        self.update_buttons()

    # ---------- running ----------
    def daily_farm(self, **kw):
        put = self.q.put
        return daily_farm.DailyFarm(
            log=lambda m, tag=None: put(("log", m, tag)), stop=self.genesis_stop, pause=self.genesis_pause,
            leaves=self.leaf_settings(), status=lambda s: put(("gstatus", s)),
            on_counts=lambda c: put(("daily_counts", c)),
            on_parties=lambda p: put(("parties", p)), parties=list(self.parties), **kw)

    def daily_start(self, name, state, work, then=None):
        if self.running() or self.genesis_running():
            return
        self.genesis_mode = "daily"
        self.daily_then = then   # called (on the window's thread) once it's done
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
                saved = farm.log_error(name)
                reason = f"{name}: {e}"
                put(("log", reason + (f" (details saved in {saved})" if saved else ""), "bad"))
            put(("gdone", reason))

        self.genesis_worker = threading.Thread(target=job, daemon=True)
        self.genesis_worker.start()
        self.update_buttons()

    def daily_done(self, reason):
        """From the gdone message: run what was waiting for this job (the stage picker)."""
        then, self.daily_then = getattr(self, "daily_then", None), None
        if then and reason in ("Read.",):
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
        self.label(row, "Picked on the team screen before the first run.", size=8, color=MUTED,
                   key="party.vcr_help").pack(side="left", padx=(8, 0))


__all__ = ["DailyPage", "use_theme"]
