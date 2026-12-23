"""Control window for farm.py: start / pause / stop, run limit, live status and log.

Start it by double-clicking this file, or:  python farm_ui.pyw
"""
import json
import os
import queue
import re
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog
from tkinter import font as tkfont

try:
    import app_config
    import farm
    import flow_data
    import gamewin
    import item_goal
    import script_share
    import script_store
except Exception as e:  # e.g. opencv missing - pythonw has no console to show it
    tk.Tk().withdraw()
    messagebox.showerror("TACMonkey",
                         f"Couldn't load farm.py:\n{e}\n\nSetup: pip install opencv-python numpy")
    raise SystemExit(1)
import customizer
import farm_ui_box
import farm_ui_daily
import farm_ui_genesis
import farm_ui_goal
import farm_ui_log
import farm_ui_shop
import shop_model
import farm_ui_update
import live_data
import notify
import texts
from script_store import BAD_CHARS
from texts import t
from ui_theme import (
    BG, PANEL, FIELD, FG, MUTED, DARK, GREEN, YELLOW, ORANGE, RED, GREY, BLUE, ACCENT_TEXT, FONT,
    state_color)

SETTINGS = app_config.APP_DIR / "ui_settings.json"  # remembers script and checkboxes



class App(farm_ui_box.BoxTab, farm_ui_box.ScriptOffers, farm_ui_box.DevPage,
          farm_ui_box.VcrPage, farm_ui_daily.DailyPage, farm_ui_shop.ShopPage,
          farm_ui_genesis.GenesisPage,
          farm_ui_goal.GoalPanel, farm_ui_log.LogPanel, farm_ui_update.UpdateBar):
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.worker = None
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.skip_merc_event = threading.Event()  # kept across runs; flipped live by the checkbox
        self.state = "Idle"
        self.runs = 0
        self.run_time = 0.0
        self.tick_from = time.time()
        self.import_asked = False  # first-run "use your existing buttons?" was shown
        self.update_info = None    # the newer release found by the update check
        self.update_busy = False   # downloading it
        self.editor_view = "flow"  # Customize opens as "flow" (flowchart) or "list" (priority)
        self.tidy_asked = False    # the one-time "rename numbered buttons?" offer was shown
        self.live = live_data.load()   # box events everyone gets (refreshed with the update check)
        texts.set_live(self.live.get("texts"))
        self.text_widgets = []         # (widget, key, built-in, how to show it) for live wording
        self.scripts_seen = {}         # pushed script id -> version answered, or "never"

        root.title(f"TACMonkey {app_config.VERSION}")
        root.configure(bg=BG)
        root.minsize(720, 660)
        root.geometry("820x800")
        self.build()
        self.load_settings()
        self.refresh_goal()
        self.set_state("Idle", "Open the game on its quest map, then press Start.")
        self.update_buttons()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)
        root.after(1000, self.tick)
        root.after(400, self.first_run)
        root.after(1200, self.offer_tidy)
        root.after(2000, self.scripts_offer)
        root.bind_all("<Control-Shift-D>", self.dev_toggle)
        root.bind_all("<Control-Shift-d>", self.dev_toggle)
        if self.check_updates.get():
            root.after(1500, lambda: self.check_for_updates(manual=False))
        threading.Thread(target=self.check_mod, daemon=True).start()

    def check_mod(self):
        """If the game is open with a different mod version than this app expects, say so."""
        problem = gamewin.mod_mismatch(gamewin.mod_status())
        if problem:
            self.q.put(("log", problem, "warn"))

    def live_changed(self, data, manual=False):
        """A fresh copy of the live box events arrived (download or a Dev page publish)."""
        old = set(self.live.get("events", {}))
        self.live = data
        texts.set_live(data.get("texts"))
        self.refresh_texts()
        new = [ev.get("name") or eid for eid, ev in data.get("events", {}).items() if eid not in old]
        if new:
            self.log(f"New box event{'s' if len(new) > 1 else ''}: {', '.join(new)}", "info")
        elif manual:
            n = len(data.get("events", {}))
            self.log(f"Box events: {n} live" if n else "Box events: none live right now", "muted")
        for hook in getattr(self, "live_hooks", []):
            hook()
        self.scripts_offer()

    # ---------- wording that can be changed from the Dev page (texts.py) ----------
    def text_widget(self, widget, key, default, show=lambda x: x):
        self.text_widgets.append([widget, key, default, show, widget.cget("text")])
        return widget

    def refresh_texts(self):
        """Put the live wording on every text widget - unless the program has changed that
        widget's text since (a status line, a count): the program's text wins."""
        for entry in self.text_widgets:
            w, key, default, show, shown = entry
            try:
                if w.cget("text") != shown:
                    continue
                entry[4] = show(t(key, default))
                w.config(text=entry[4])
            except tk.TclError:
                pass   # the widget is gone
        self.update_buttons()

    @staticmethod
    def auto_key(text):
        """A text name for fixed wording made without one ("ui.check_screen"), or None for
        text that has numbers in it or is empty (counts, versions: made by the program)."""
        if not text or not isinstance(text, str) or re.search(r"\d", text):
            return None
        slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:48]
        return f"ui.{slug}" if slug else None

    def notify_end(self, title, reason, extra=""):
        """A Windows notification when a script or farm ends by itself (finished, a goal, a
        limit, an error) - not when Stop or F9 was pressed."""
        if not self.notify_done.get() or str(reason).startswith("Stopped"):
            return
        notify.notify(title, " ".join(x for x in (str(reason), extra) if x))

    def first_run(self):
        """No buttons captured yet (a fresh copy): offer to bring in existing ones, once."""
        if script_store.library() or self.import_asked:
            return
        self.import_asked = True
        self.save_settings()
        if messagebox.askyesno(
                "No buttons yet", "This copy has no button images yet.\n\nDo you want to use "
                "buttons you already have? Pick the folder of your other copy (the one with a "
                "buttons and/or scripts folder in it).\n\nNo = start empty and capture your own "
                "in Customize. You can import later from Customize too.", parent=self.root):
            self.import_from(self.root)

    def offer_tidy(self):
        """Old numbered button names (06_go): offer once to rename them to plain names."""
        if not self.tidy_asked and script_share.numbered_images():
            self.tidy_names(first=True)

    def tidy_names(self, first=False):
        ids = script_share.numbered_images()
        if not ids:
            if not first:
                messagebox.showinfo("Tidy button names", "No numbered button names left.",
                                    parent=self.root)
            return
        if self.running() or self.genesis_running():
            messagebox.showinfo("Tidy button names", "Stop the farm first.", parent=self.root)
            return
        ok = messagebox.askyesno(
            "Tidy button names", f"{len(ids)} button images still have old number names (like "
            "06_go or 09_endquest).\n\nRename them to plain names (go, end quest, ...)?\n\n"
            "Every script keeps running exactly as before: its priority order and run counter "
            "are kept, and what the numbers 01, 08 and 10 did becomes ticks on the step's card "
            "in Customize.\n\nA backup zip of your buttons and scripts is saved first."
            + ("\n\nYou can also do this later from the Buttons page." if first else ""),
            parent=self.root)
        if first:
            self.tidy_asked = True
            self.save_settings()
        if not ok:
            return
        try:
            count, backup = script_share.tidy_buttons()
        except Exception as e:
            self.log(f"Tidy button names failed: {e!r}", "bad")
            messagebox.showerror("Tidy button names", f"Something went wrong:\n{e}\n\nYour "
                                 "backup zip (if one was made) is in the TACMonkey folder.",
                                 parent=self.root)
            return
        self.log(f"Renamed {count} button images to plain names (backup: "
                 f"{backup.name if backup else '-'})", "good")
        self.refresh_scripts()
        if self.customizer and self.customizer.win.winfo_exists():
            self.customizer.refresh()
        self.refresh_buttons_page()

    def import_from(self, parent):
        """Ask for a folder and copy its buttons and scripts in. True if anything came in."""
        folder = filedialog.askdirectory(parent=parent, title="Folder with your buttons / scripts")
        if not folder:
            return False
        images, scripts, skipped = script_store.import_buttons(folder)
        if not images and not scripts:
            messagebox.showinfo("Import buttons", (
                f"Everything there is already here ({skipped} files)." if skipped else
                "No button images found there. Pick the folder that holds the buttons and/or "
                "scripts folders."), parent=parent)
            return False
        self.log(f"Imported {images} button images ({', '.join(scripts)})"
                 + (f", kept {skipped} files that were already here" if skipped else ""), "good")
        self.refresh_scripts()
        return True

    # ---------- layout ----------
    def card(self, parent, **pack):
        frame = tk.Frame(parent, bg=PANEL, padx=16, pady=12)
        frame.pack(fill="x", padx=12, **pack)
        return frame

    def button(self, parent, text, color, command, key=None):
        key = self.auto_key(text) if key is None else (key or None)   # False: data, not wording
        b = tk.Button(parent, text=t(key, text) if key else text, command=command, bg=color, fg=DARK,
                      activebackground=color, activeforeground=DARK, relief="flat", bd=0,
                      font=(FONT, 10, "bold"), padx=14, pady=7, cursor="hand2")
        b.color = color
        return self.text_widget(b, key, text) if key else b

    def small_button(self, parent, text, command, key=None):
        key = self.auto_key(text) if key is None else (key or None)   # False: data, not wording
        b = tk.Button(parent, text=t(key, text) if key else text, command=command, bg=FIELD,
                      fg=FG, activebackground=GREY,
                      activeforeground=FG, disabledforeground=MUTED, relief="flat", bd=0,
                      font=(FONT, 9), padx=8, pady=3, cursor="hand2")
        b.color = FIELD
        return self.text_widget(b, key, text) if key else b

    def label(self, parent, text="", size=10, color=FG, bold=False, key=None, **kw):
        key = self.auto_key(text) if key is None else (key or None)   # False: data, not wording
        w = tk.Label(parent, text=t(key, text) if key else text, bg=parent["bg"], fg=color,
                     font=(FONT, size, "bold" if bold else "normal"), **kw)
        return self.text_widget(w, key, text) if key else w

    def spinbox(self, parent, var, width=6, **kw):
        return tk.Spinbox(parent, textvariable=var, width=width, bg=FIELD, fg=FG, relief="flat",
                          buttonbackground=FIELD, insertbackground=FG, justify="center",
                          disabledbackground=PANEL, disabledforeground=MUTED,
                          font=(FONT, 10), **kw)

    def check(self, parent, text, var, command=None, key=None):
        key = self.auto_key(text) if key is None else (key or None)   # False: data, not wording
        w = tk.Checkbutton(parent, text=t(key, text) if key else text, variable=var,
                           command=command, bg=PANEL, fg=FG,
                              selectcolor=FIELD, activebackground=PANEL, activeforeground=FG,
                              disabledforeground=MUTED, font=(FONT, 10), anchor="w",
                              highlightthickness=0, bd=0)
        return self.text_widget(w, key, text) if key else w

    # ---------- layout: sidebar + pages ----------
    PAGES = (  # key, icon (Segoe Fluent Icons / MDL2 Assets glyph), label
        ("story", "", "Scripts"),
        ("farms", "", "Box events"),
        ("daily", "\ue787", "Daily"),
        ("shops", "\ue719", "Shops"),
        ("vcr", "", "VCR"),
        ("leaves", "", "Leaves"),
        ("buttons", "", "Buttons"),
        ("dev", "\ue90f", "Dev"),
        ("settings", "", "Settings"),
    )
    PAGE_MODE = {"box": "box", "ex": "extra"}   # tabs that run a farm (box: box events + Genesis)
    FARM_TABS = (("box", "Box events"), ("ex", "Genesis Ex"))   # tabs on top
    NAV_SEL, NAV_HOVER = "#1d3857", "#2c2c2c"

    def build(self):
        root = self.root
        self.build_update_bar()
        families = set(tkfont.families(root))
        self.icon_font = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets")
                               if f in families), None)
        self.page = "story"
        body = tk.Frame(root, bg=BG)
        body.pack(fill="both", expand=True)
        self.body = body
        self.build_sidebar(body)

        main = tk.Frame(body, bg=BG)
        main.pack(side="left", fill="both", expand=True)
        self.build_status(main)
        # bottom part first, so the page in the middle is what shrinks
        tk.Frame(main, bg=BG, height=8).pack(side="bottom")
        self.build_log(main)
        self.build_controls(main)

        self.page_box = tk.Frame(main, bg=BG)
        self.page_box.pack(fill="both", expand=True)
        self.pages = {}
        for key, _, _ in self.PAGES:
            self.pages[key] = tk.Frame(self.page_box, bg=BG)
        self.build_farm_tabs(self.pages["farms"])
        self.build_story(self.pages["story"])
        self.build_genesis()
        self.build_vcr(self.pages["vcr"])
        self.build_leaves(self.pages["leaves"])
        self.build_buttons_page(self.pages["buttons"])
        self.build_settings(self.pages["settings"])
        self.build_box(self.pages["box"])     # after the others: it updates their buttons
        self.build_daily(self.pages["daily"])
        self.build_shops(self.pages["shops"])
        self.build_dev(self.pages["dev"])
        self.show_page("story")

    def build_farm_tabs(self, page):
        """Box events | Genesis | Ex along the top of the Box events page."""
        bar = tk.Frame(page, bg=BG)
        bar.pack(fill="x", padx=12, pady=(10, 0))
        self.farm_tab = "box"
        self.tabs = {}
        for key, text in self.FARM_TABS:
            cell = tk.Frame(bar, bg=BG, cursor="hand2")
            cell.pack(side="left", padx=(0, 4))
            name = tk.Label(cell, text=t(f"tab.{key}", text), bg=BG, fg=MUTED, font=(FONT, 10),
                            padx=12, pady=6, cursor="hand2")
            name.pack(side="left")
            self.text_widget(name, f"tab.{key}", text)
            badge = tk.Label(cell, text="", bg=FIELD, fg=MUTED, font=(FONT, 8, "bold"), padx=5)
            line = tk.Frame(cell, bg=BG, height=2)
            line.place(relx=0, rely=1.0, relwidth=1, anchor="sw")
            for w in (cell, name, badge):
                w.bind("<Button-1>", lambda _e, k=key: self.show_page(k))
            self.tabs[key] = {"name": name, "badge": badge, "line": line}
            self.pages[key] = tk.Frame(page, bg=BG)
        tk.Frame(page, bg=FIELD, height=1).pack(fill="x", padx=12)

    def paint_tabs(self):
        for key, w in self.tabs.items():
            on = key == self.farm_tab
            w["name"].config(fg=ACCENT_TEXT if on else MUTED,
                             font=(FONT, 10, "bold" if on else "normal"))
            w["line"].config(bg=BLUE if on else BG)

    def build_sidebar(self, parent):
        side = tk.Frame(parent, bg=PANEL, width=170)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        head = tk.Frame(side, bg=PANEL)
        head.pack(fill="x", padx=14, pady=(16, 14))
        self.logo = None
        try:
            img = tk.PhotoImage(file=str(app_config.RES_DIR / "icon.png"))
            self.logo = img.subsample(max(1, img.width() // 26))
            tk.Label(head, image=self.logo, bg=PANEL).pack(side="left", padx=(0, 8))
        except tk.TclError:
            pass
        self.label(head, "TACMonkey", size=11, bold=True).pack(side="left")
        self.nav = {}
        for key, glyph, text in self.PAGES:
            if key == "settings":
                self.nav_spacer = tk.Frame(side, bg=PANEL)
                self.nav_spacer.pack(fill="both", expand=True)
            self.nav_item(side, key, glyph, text)
        self.dev_show_nav()
        self.version_label = self.label(side, f"v{app_config.VERSION}", size=8, color=MUTED, anchor="w")
        self.version_label.pack(fill="x", padx=18, pady=(4, 12))

    def nav_item(self, parent, key, glyph, text):
        row = tk.Frame(parent, bg=PANEL, cursor="hand2", padx=10, pady=7)
        row.pack(fill="x", padx=8, pady=1)
        icon = tk.Label(row, text=glyph if self.icon_font else "•", bg=PANEL, fg=MUTED,
                        font=(self.icon_font or FONT, 12), width=2, cursor="hand2")
        icon.pack(side="left")
        name = tk.Label(row, text=t(f"nav.{key}", text), bg=PANEL, fg=FG, font=(FONT, 10),
                        anchor="w", cursor="hand2")
        self.text_widget(name, f"nav.{key}", text)
        name.pack(side="left", padx=(6, 0))
        badge = tk.Label(row, text="", bg=FIELD, fg=MUTED, font=(FONT, 8, "bold"), padx=6,
                         cursor="hand2")
        for w in (row, icon, name, badge):
            w.bind("<Button-1>", lambda _e, k=key: self.show_page(k))
            w.bind("<Enter>", lambda _e, k=key: self.nav_paint(k))
            w.bind("<Leave>", lambda _e, k=key: self.root.after(10, self.nav_paint, k))
        self.nav[key] = {"row": row, "icon": icon, "name": name, "badge": badge}

    def nav_paint(self, key):
        n = self.nav[key]
        under = self.root.winfo_containing(*self.root.winfo_pointerxy())
        hover = under is not None and (under is n["row"] or under.master is n["row"])
        on = key == self.page or (key == "farms" and self.page in self.PAGE_MODE)
        bg = self.NAV_SEL if on else self.NAV_HOVER if hover else PANEL
        for part in ("row", "icon", "name"):
            n[part].config(bg=bg)
        n["icon"].config(fg=ACCENT_TEXT if on else MUTED)
        n["name"].config(font=(FONT, 10, "bold" if on else "normal"),
                         fg=ACCENT_TEXT if on else FG)

    def set_badge(self, key, text):
        if key in getattr(self, "tabs", {}):   # a farm tab: its badge sits on the tab
            badge = self.tabs[key]["badge"]
            text = str(text) if text not in (None, "", 0) else ""
            badge.config(text=text)
            if text and not badge.winfo_manager():
                badge.pack(side="left", padx=(0, 6))
            elif not text and badge.winfo_manager():
                badge.pack_forget()
            total = sum(len(self.genesis_selected(m)) for m in ("box", "hard", "extra")
                        if self.genesis_vars.get(m))
            key, text = "farms", total
        badge = self.nav[key]["badge"]
        text = str(text) if text not in (None, "", 0) else ""
        badge.config(text=text)
        if text and not badge.winfo_manager():
            badge.pack(side="right")
        elif not text and badge.winfo_manager():
            badge.pack_forget()

    def show_page(self, key):
        if key == "farms":
            key = self.farm_tab
        if key not in self.pages or (key == "dev" and not self.dev_on()) or \
                (key == "daily" and not self.daily_on()):
            key = "story"
        for frame in self.pages.values():
            frame.pack_forget()
        if key in self.PAGE_MODE:   # a farm tab inside the Box events page
            self.pages["farms"].pack(fill="both", expand=True)
            self.farm_tab = key
            self.paint_tabs()
        self.pages[key].pack(fill="both", expand=True)
        self.page = key
        if key in self.PAGE_MODE and not self.genesis_running():
            self.genesis_mode = self.PAGE_MODE[key]
        if key == "buttons":
            self.refresh_buttons_page()
        for k in self.nav:
            self.nav_paint(k)
        self.update_buttons()

    def build_status(self, parent):
        status = tk.Frame(parent, bg=PANEL, padx=16, pady=10)
        status.pack(fill="x", padx=12, pady=(12, 0))
        self.status_card = status
        left = tk.Frame(status, bg=PANEL)
        left.pack(side="left", fill="x", expand=True)
        top = tk.Frame(left, bg=PANEL)
        top.pack(fill="x")
        self.dot = tk.Canvas(top, width=14, height=14, bg=PANEL, highlightthickness=0)
        self.dot_id = self.dot.create_oval(2, 2, 13, 13, fill=GREY, outline="")
        self.dot.pack(side="left", padx=(0, 8))
        self.status_label = self.label(top, size=13, bold=True, anchor="w")
        self.status_label.pack(side="left", fill="x", expand=True)
        self.detail_label = self.label(left, size=9, color=MUTED, anchor="w", justify="left",
                                       wraplength=300)
        self.detail_label.pack(fill="x", pady=(2, 0))
        self.stat_values = {}
        for name in ("Runs / hour", "Time", "Runs"):   # packed right to left
            box = tk.Frame(status, bg=PANEL)
            box.pack(side="right", padx=(16, 0))
            self.label(box, name.upper(), size=8, color=MUTED, anchor="w").pack(anchor="w")
            value = self.label(box, "0" if name == "Runs" else "-", size=15, bold=True)
            value.pack(anchor="w")
            self.stat_values[name] = value

    def build_controls(self, parent):
        controls = tk.Frame(parent, bg=BG)
        controls.pack(side="bottom", fill="x", padx=12, pady=(8, 0))
        self.start_btn = self.button(controls, "Start script", GREEN, self.start_any,
                                     key="start.script")
        self.pause_btn = self.button(controls, "Pause  (F8)", FIELD, self.pause_any,
                                     key="ctl.pause")
        self.stop_btn = self.button(controls, "Stop  (F9)", FIELD, self.stop_any, key="ctl.stop")
        self.stop_btn.config(text=f"Stop  ({gamewin.hotkey_names()[1]})")
        for b in (self.pause_btn, self.stop_btn):   # quiet grey buttons, like Claude's
            b.config(fg=FG, activeforeground=FG, activebackground=GREY, disabledforeground=GREY)
        self.start_btn.grid(row=0, column=0, sticky="ew")
        self.pause_btn.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        self.stop_btn.grid(row=0, column=2, sticky="ew", padx=(6, 0))
        controls.columnconfigure(0, weight=2, uniform="ctl")   # widths stay put when the
        controls.columnconfigure(1, weight=1, uniform="ctl")   # Start label changes
        controls.columnconfigure(2, weight=1, uniform="ctl")

    LOG_COLORS = (("good", GREEN), ("muted", MUTED), ("warn", ORANGE), ("bad", RED),
                  ("info", BLUE))

    def page_card(self, page, title, key=None, **pack):
        key = self.auto_key(title) if key is None else (key or None)
        card = self.card(page, pady=(10, 0), **pack)
        lab = tk.Label(card, text=(t(key, title) if key else title).upper(), bg=PANEL, fg=MUTED,
                       font=(FONT, 8))
        lab.pack(anchor="w", pady=(0, 6))
        if key:
            self.text_widget(lab, key, title, str.upper)
        return card

    def section(self, parent, text, key=None):
        key = self.auto_key(text) if key is None else (key or None)   # False: data, not wording
        lab = tk.Label(parent, text=(t(key, text) if key else text).upper(), bg=parent["bg"],
                       fg=MUTED, font=(FONT, 8))
        lab.pack(anchor="w", pady=(10, 2))
        if key:
            self.text_widget(lab, key, text, str.upper)

    def wip_team_row(self, parent):
        """The team switch (to-do point 7) is a work in progress: shown, but not usable yet."""
        row = tk.Frame(parent, bg=PANEL)
        row.pack(fill="x", pady=(8, 0))
        self.label(row, "Team", color=MUTED).pack(side="left")
        tk.Entry(row, width=12, state="disabled", disabledbackground=FIELD, relief="flat",
                 font=(FONT, 10)).pack(side="left", padx=6)
        tk.Label(row, text="WIP", bg=YELLOW, fg=DARK, font=(FONT, 7, "bold"), padx=5).pack(
            side="left")
        self.label(row, "switch to a team by name - not built yet", size=8, color=MUTED).pack(
            side="left", padx=6)

    # ---------- pages ----------
    def build_story(self, page):
        opts = self.page_card(page, "Scripts", key="scripts.title")
        self.script = tk.StringVar(value=app_config.DEFAULT_SCRIPT)
        row = tk.Frame(opts, bg=PANEL)
        row.pack(fill="x")
        self.label(row, "Script").pack(side="left")
        self.script_menu = tk.OptionMenu(row, self.script, app_config.DEFAULT_SCRIPT)
        self.script_menu.config(bg=FIELD, fg=FG, activebackground=GREY, activeforeground=FG,
                                relief="flat", bd=0, highlightthickness=0, font=(FONT, 10),
                                width=16, anchor="w", disabledforeground=MUTED)
        self.script_menu["menu"].config(bg=FIELD, fg=FG, activebackground=BLUE,
                                        activeforeground=DARK, font=(FONT, 10), bd=0)
        self.script_menu.pack(side="left", padx=6)
        self.customizer = None
        self.grab_btn = self.small_button(row, "Customize", self.customize)
        self.new_btn = self.small_button(row, "New", self.new_script)
        self.import_btn = self.small_button(row, "Import", lambda: self.import_script(self.root))
        self.folder_btn = self.small_button(row, "Folder", self.open_folder)
        for b in (self.grab_btn, self.new_btn, self.import_btn, self.folder_btn):
            b.pack(side="left", padx=(0, 4))
        self.refresh_scripts()
        self.max_runs = tk.StringVar(value="0")
        self.threshold = tk.StringVar(value=f"{app_config.THRESHOLD:.2f}")
        self.act_switch = tk.BooleanVar(value=True)
        self.on_top = tk.BooleanVar(value=False)
        self.skip_merc = tk.BooleanVar(value=False)
        self.section(opts, "Stop when")
        row = tk.Frame(opts, bg=PANEL)
        row.pack(fill="x")
        self.label(row, "Runs", width=5, anchor="w").pack(side="left")
        self.max_spin = self.spinbox(row, self.max_runs, from_=0, to=9999, increment=1)
        self.max_spin.pack(side="left", padx=6)
        self.label(row, "0 = never", color=MUTED).pack(side="left")
        self.finish_home = tk.BooleanVar(value=False)
        home = self.check(opts, "Then finish the last quest and go to the home screen",
                          self.finish_home, self.save_settings)
        home.pack(anchor="w", padx=(52, 0), pady=(4, 0))
        # item goals: a list, one row per item (farm_ui_goal)
        self.build_goals(opts, PANEL)
        self.section(opts, "While running")
        self.act_check = self.check(opts, "Go to the next act when one is finished",
                                    self.act_switch)
        self.act_check.pack(fill="x")
        self.check(opts, "Skip the mercenary",
                   self.skip_merc, self.toggle_merc).pack(fill="x")
        row = tk.Frame(opts, bg=PANEL)
        row.pack(fill="x", pady=(12, 0))
        self.check_btn = self.button(row, "Test buttons on screen", BLUE, self.check_screen,
                                     key="scripts.test")
        self.check_btn.pack(side="left")

    def build_leaves(self, page):
        card = self.page_card(page, "Leaves", key="leaves.title2")
        self.label(card, "Alchemy Drops used for AP refills", size=10, key="leaves.sub").pack(
            anchor="w")
        self.leaf_per, self.leaf_most, self.leaf_floor = (tk.StringVar(value="7"),
                                                          tk.StringVar(), tk.StringVar())
        self.leaf_spins = []
        for var, lo, text, hint in ((self.leaf_per, 1, "Per refill", "Alchemy Drops"),
                                    (self.leaf_most, 0, "Max / session",
                                     "blank = no limit · then the farm stops"),
                                    (self.leaf_floor, 0, "Stop below",
                                     "owned · then the farm stops")):
            row = tk.Frame(card, bg=PANEL)
            row.pack(fill="x", pady=(8, 0))
            self.label(row, text, width=13, anchor="w").pack(side="left")
            sp = self.spinbox(row, var, from_=lo, to=9999, increment=1, width=5)
            sp.pack(side="left", padx=(0, 8))
            self.label(row, hint, size=9, color=MUTED).pack(side="left")
            self.leaf_spins.append(sp)
        self.leaf_most.set("")   # a spinbox fills a blank variable with its lowest value
        self.leaf_floor.set("")
        self.leaf_per.trace_add("write", lambda *_: self.set_badge("leaves", self.leaf_per.get()))
        self.root.after_idle(lambda: self.set_badge("leaves", self.leaf_per.get()))
        self.section(card, "This session")
        self.leaf_session = self.label(card, "No refills yet.", size=10, anchor="w")
        self.leaf_session.pack(anchor="w")

    def build_buttons_page(self, page):
        card = self.page_card(page, "Buttons", key="buttons.title")
        self.buttons_summary = self.label(card, "", size=10, anchor="w")
        self.buttons_summary.pack(anchor="w")
        row = tk.Frame(card, bg=PANEL)
        row.pack(fill="x", pady=(8, 0))
        for text, command in (("Customize script", self.customize),
                              ("Import buttons", lambda: self.import_from(self.root)),
                              ("Import script", lambda: self.import_script(self.root)),
                              ("Open folder", self.open_folder)):
            self.small_button(row, text, command).pack(side="left", padx=(0, 4))
        self.tidy_row = tk.Frame(card, bg=PANEL)
        self.tidy_label = self.label(self.tidy_row, "", size=9, color=ORANGE)
        self.tidy_label.pack(side="left")
        self.small_button(self.tidy_row, "Tidy names", self.tidy_names).pack(side="left", padx=8)
        self.tidy_anchor = tk.Frame(card, bg=PANEL)   # the tidy row is packed before this
        self.tidy_anchor.pack(fill="x")
        self.section(card, "Pressed in every script")
        self.every_label = self.label(card, "", size=9, color=FG, anchor="w", justify="left",
                                      wraplength=520)
        self.every_label.pack(anchor="w")
        self.section(card, "Popups")
        self.label(card, ", ".join(f"{name} -> {answer}" for name, _, _, answer in
                                   gamewin.KNOWN_POPUPS) + ": automatic while the mod is running.",
                   size=9, anchor="w", justify="left", wraplength=520).pack(anchor="w")

    def refresh_buttons_page(self):
        try:
            lib = script_store.library()
            every = sorted(i.split("/", 1)[-1] for i in script_store.every_script_ids())
        except Exception:
            lib, every = [], []
        scripts = script_store.list_scripts()
        self.buttons_summary.config(text=f"{len(lib)} button images · {len(scripts)} "
                                         f"script{'' if len(scripts) == 1 else 's'} "
                                         f"(this one: {self.script.get()})")
        self.every_label.config(text=", ".join(every) if every else
                                "None. Click a button's card in Customize and tick "
                                "'Press in every script'.")
        self.set_badge("buttons", len(lib))
        numbered = sum(1 for _, name, _, _, _ in lib if script_store.NUMBERED.match(name))
        self.tidy_label.config(text=f"{numbered} images still have number names (like 06_go)")
        if numbered and not self.tidy_row.winfo_manager():
            self.tidy_row.pack(fill="x", pady=(8, 0), before=self.tidy_anchor)
        elif not numbered and self.tidy_row.winfo_manager():
            self.tidy_row.pack_forget()

    def build_settings(self, page):
        card = self.page_card(page, "Settings", key="settings.title")
        row = tk.Frame(card, bg=PANEL)
        row.pack(fill="x")
        self.label(row, "Match threshold").pack(side="left")
        self.thr_spin = self.spinbox(row, self.threshold, from_=0.70, to=0.99, increment=0.01,
                                     format="%.2f")
        self.thr_spin.pack(side="left", padx=6)
        self.label(row, "lower it if a button is missed", color=MUTED).pack(side="left")
        self.check(card, "Keep this window on top", self.on_top,
                   lambda: self.root.attributes("-topmost", self.on_top.get())).pack(
            fill="x", pady=(8, 0))
        self.notify_done = tk.BooleanVar(value=True)
        self.archive_unlock = tk.BooleanVar(value=True)  # Dev page: use the day's free unlocks
        self.check(card, "Windows notification when a script or farm finishes", self.notify_done,
                   self.save_settings).pack(fill="x", pady=(4, 0))
        self.check_updates = tk.BooleanVar(value=True)
        row = tk.Frame(card, bg=PANEL)
        row.pack(fill="x")
        self.check(row, "Check for updates when TACMonkey starts", self.check_updates,
                   self.save_settings).pack(side="left")
        self.small_button(row, "Check now", self.check_for_updates).pack(side="right")
        self.engine_on = tk.BooleanVar(value=True)
        self.check(card, "Step engine: find the way around the game by steps that look at the "
                   "screen first (off: the old way)", self.engine_on,
                   self.save_settings).pack(fill="x", pady=(4, 0))
        # the keys that pause / stop from any window (gamewin.hotkeys)
        self.key_pause, self.key_stop = tk.StringVar(value="F8"), tk.StringVar(value="F9")
        row = tk.Frame(card, bg=PANEL)
        row.pack(fill="x", pady=(6, 0))
        for text, var in (("Pause key", self.key_pause), ("Stop key", self.key_stop)):
            self.label(row, text, size=10).pack(side="left", padx=(0, 6))
            menu = tk.OptionMenu(row, var, *gamewin.HOTKEYS, command=lambda _v: self.keys_changed())
            self.style_menu(menu)
            menu.config(width=9)
            menu.pack(side="left", padx=(0, 16))
        self.section(card, "About")
        self.label(card, f"TACMonkey {app_config.VERSION} · mod TAC Auto Tap {app_config.MOD_VERSION}",
                   size=9, color=MUTED, anchor="w").pack(anchor="w")

    def keys_changed(self):
        """Pause and stop can't be the same key: picking one's key for the other swaps them."""
        was = getattr(self, "keys_prev", ("F8", "F9"))
        p, q = self.key_pause.get(), self.key_stop.get()
        if p == q:
            if p != was[0]:
                self.key_stop.set(was[0])
            else:
                self.key_pause.set(was[1])
        self.keys_prev = (self.key_pause.get(), self.key_stop.get())
        self.save_settings()
        self.stop_btn.config(text=f"Stop  ({self.key_stop.get()})")
        self.update_buttons()

    # ---------- shared Start / Pause / Stop ----------
    def start_any(self):
        if self.page == "daily":
            self.daily_go()
        elif self.page == "shops":
            self.shop_scan_go()
        elif self.page == "vcr":
            self.vcr_go()
        elif self.page in self.PAGE_MODE:
            self.genesis_go(self.PAGE_MODE[self.page])
        else:
            self.start()

    def pause_any(self):
        if self.running():
            self.toggle_pause()
        elif self.genesis_running():
            self.genesis_toggle_pause()

    def stop_any(self):
        if self.running():
            self.stop()
        elif self.genesis_running():
            self.genesis_halt()

    # ---------- Genesis unit farm / Ex Genesis farm ----------
    GENESIS_MODES = {  # mode -> (page, data file, what a pick is)
        "hard": ("genesis", "genesis_shards.json", "units"),
        "extra": ("ex", "genesis_extra.json", "chapters"),
    }

    def set_state(self, state, detail=None):
        self.state = state
        self.status_label.config(text=state)
        self.dot.itemconfig(self.dot_id, fill=state_color(state))
        if detail is not None:
            self.detail_label.config(text=detail)

    def running(self):
        return self.worker is not None and self.worker.is_alive()

    def enable(self, button, on):
        button.config(state="normal" if on else "disabled", bg=button.color if on else FIELD,
                      cursor="hand2" if on else "arrow")

    def update_buttons(self):
        if not hasattr(self, "pages"):
            return
        run, grun = self.running(), self.genesis_running()
        busy = run or grun
        mode = self.PAGE_MODE.get(self.page)
        if mode:
            text = {"hard": t("start.genesis", "Start Genesis farm"),
                    "extra": t("start.ex", "Start Ex farm"),
                    "box": t("start.box", "Start box farm")}[mode]
            if mode == "box" and self.genesis_vars.get("hard"):
                b, g = bool(self.genesis_selected("box")), bool(self.genesis_selected("hard"))
                text = (t("start.box_genesis", "Start box + Genesis farm") if b and g else
                        t("start.genesis", "Start Genesis farm") if g else text)
            ticked = self.genesis_selected(mode) or (mode == "box" and self.genesis_selected("hard"))
            can = not busy and bool(ticked) and not getattr(self, "dev_busy", False)
        elif self.page == "vcr":
            text, can = t("start.vcr", "Start VCR farm"), not busy
        elif self.page == "daily":
            text, can = t("start.daily", "Start daily run"), not busy and bool(self.daily_rows())
        elif self.page == "shops":
            text, can = t("start.shops", "Scan shops"), not busy
        else:
            text, can = t("start.script", "Start script"), not busy
        self.start_btn.config(text=text)
        self.enable(self.start_btn, can)
        self.enable(self.pause_btn, busy)
        self.enable(self.stop_btn, busy)
        paused = (run and self.state == "Paused") or (grun and self.genesis_pause.is_set())
        kp = gamewin.hotkey_names()[0]
        self.pause_btn.config(text=f"Continue  ({kp})" if paused else f"Pause  ({kp})")
        for w in (self.max_spin, self.thr_spin, self.act_check, self.script_menu):
            w.config(state="disabled" if run else "normal")
        self.goal_states(run)   # the goals are read at Start
        self.enable(self.new_btn, not run)
        self.enable(self.import_btn, not run)  # importing switches to the new script
        for sp in self.leaf_spins:   # leaf limits are read at Start
            sp.config(state="disabled" if busy else "normal")

    def show_stats(self):
        self.stat_values["Runs"].config(text=str(self.runs))
        self.set_badge("story", self.runs)
        secs = int(self.run_time)
        self.stat_values["Time"].config(text=f"{secs // 3600}:{secs // 60 % 60:02d}:{secs % 60:02d}")
        per_hour = self.runs * 3600 / self.run_time if self.run_time >= 60 and self.runs else None
        self.stat_values["Runs / hour"].config(text=f"{per_hour:.1f}" if per_hour else "-")

    # ---------- actions ----------
    def start(self):
        if self.running():
            return
        try:
            max_runs = max(0, int(self.max_runs.get()))
        except ValueError:
            max_runs = 0
            self.max_runs.set("0")
        try:
            app_config.THRESHOLD = min(0.99, max(0.5, float(self.threshold.get())))
        except ValueError:
            pass
        self.threshold.set(f"{app_config.THRESHOLD:.2f}")
        self.stop_event, self.pause_event = threading.Event(), threading.Event()
        self.runs, self.run_time, self.tick_from = 0, 0.0, time.time()
        self.show_stats()
        limit = f"stops after {max_runs} runs" if max_runs else "runs until you stop it"
        self.set_state("Starting...", f"Farming - {limit}.")
        self.log(f"--- Start: script '{self.script.get()}', {limit}, "
                 f"threshold {app_config.THRESHOLD:.2f} ---", "muted")
        self.worker = threading.Thread(target=self.work, daemon=True,
                                       args=(max_runs or None, self.act_switch.get(),
                                             self.script.get(), self.leaf_settings()))
        self.worker.start()
        self.update_buttons()

    def work(self, max_runs, act_switch, script, leaves=None):
        try:
            reason = farm.run(max_runs, log=lambda m: self.q.put(("log", m)),
                              stop=self.stop_event, pause=self.pause_event,
                              on_status=lambda s, r, l: self.q.put(("status", s, r, l)),
                              act_switch=act_switch, skip_merc=self.skip_merc_event,
                              script=script, leaves=leaves,
                              finish_last=self.finish_home.get(),
                              on_goal=lambda: self.q.put(("goal_read",)))
            if self.finish_home.get() and max_runs and str(reason).startswith(
                    f"Reached {max_runs} runs") and not self.stop_event.is_set():
                self.q.put(("log", "Going to the home screen..."))
                gamewin.go_home(log=lambda m: self.q.put(("log", m)), stop=self.stop_event)
        except SystemExit as e:
            reason = str(e)
            self.q.put(("log", reason, "bad"))
        except Exception as e:
            if type(e).__name__ == "Stop":   # Stop pressed inside a refill / popup step
                self.q.put(("done", "Stopped."))
                return
            saved = app_config.log_error(f"script {script}")
            reason = f"Error: {e!r}"
            self.q.put(("log", reason + (f" (details saved in {saved})" if saved else ""),
                        "bad"))
        self.q.put(("done", reason))

    def toggle_merc(self):
        if self.skip_merc.get():
            self.skip_merc_event.set()
        else:
            self.skip_merc_event.clear()
        if self.running():
            self.log(f"{time.strftime('%H:%M:%S')} "
                     f"{'Skipping' if self.skip_merc.get() else 'Hiring'} the mercenary from now on",
                     "info")

    def toggle_pause(self):
        if not self.running():
            return
        if self.pause_event.is_set():
            self.pause_event.clear()
            self.log(f"{time.strftime('%H:%M:%S')} RESUMED")
            self.set_state("Running")
        else:
            self.pause_event.set()
            self.log(f"{time.strftime('%H:%M:%S')} PAUSED")
            self.set_state("Paused")
        self.update_buttons()

    def stop(self):
        if self.running():
            self.stop_event.set()
            self.set_state("Stopping...")

    # ---------- scripts ----------
    def refresh_scripts(self):
        menu = self.script_menu["menu"]
        menu.delete(0, "end")
        for name in script_store.list_scripts():
            menu.add_command(label=name, command=lambda n=name: self.pick_script(n))
        if self.script.get() not in script_store.list_scripts():
            self.script.set(app_config.DEFAULT_SCRIPT)

    def pick_script(self, name):
        self.script.set(name)
        self.refresh_goal()
        used = sorted(i.split("/", 1)[1] for i in script_store.used_ids(name))
        self.log(f"Script: {name} - {len(used)} buttons: {', '.join(used) or 'none picked yet'}",
                 "info")
        self.save_settings()

    def ask_name(self, title, prompt):
        name = simpledialog.askstring(title, prompt, parent=self.root)
        name = (name or "").strip()
        if name and (BAD_CHARS & set(name) or name.startswith(".")):
            messagebox.showerror(title, 'A name can\'t contain \\ / : * ? " < > |', parent=self.root)
            return None
        return name or None

    def new_script(self):
        name = self.ask_name("New script", "Name for the new script (e.g. Fire merc):")
        if not name:
            return
        if name in script_store.list_scripts():
            messagebox.showerror("New script", f"'{name}' already exists.", parent=self.root)
            return
        script_store.script_dir(name).mkdir(parents=True)
        script_store.new_script_settings(name)  # starts empty (no picks = not "all of Default")
        self.refresh_scripts()
        self.pick_script(name)
        self.log("Add its buttons in the window that opened: click them in the list at the "
                 "bottom, or capture new ones.", "muted")
        self.customize()

    def import_script(self, parent):
        """Make a new script from a .tacscript file someone sent."""
        path = filedialog.askopenfilename(
            parent=parent, title="Import script",
            filetypes=[("TACMonkey script", f"*{script_share.SHARE_EXT}"), ("All files", "*.*")])
        if not path:
            return
        try:
            name, images, notes = script_share.import_script(path)
        except (script_share.ShareError, OSError) as e:
            messagebox.showerror("Import script", str(e), parent=parent)
            return
        self.refresh_scripts()
        self.pick_script(name)
        self.log(f"Imported script '{name}' from {Path(path).name}: {images} button images"
                 + (f" ({'; '.join(notes)})" if notes else ""), "good")
        messagebox.showinfo(
            "Import script", f"Added the script '{name}' with {images} button images.\n\n"
            "Its images were captured on another PC. Open the game on a screen the script "
            "uses and press Test buttons on screen: if a button scores low, re-capture it in Customize."
            + ("\n\nNote: " + "; ".join(notes) if notes else ""), parent=parent)
        self.customize()

    def open_folder(self):
        self.open_folder_of(self.script.get())()

    def open_folder_of(self, script):
        def go():
            folder = script_store.script_dir(script)
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(folder)
        return go

    def grab_image(self, script, name, on_done=None):
        """Capture the game, let the user drag a box, save it as <name>.png into the script."""
        def job():
            try:
                out = script_store.grab(name, script)
                self.q.put(("log", f"Saved {out.name} into script '{script}'", "good"))
            except SystemExit as e:
                self.q.put(("log", f"Grab: {e}", "bad"))
            except Exception as e:
                self.q.put(("log", f"Grab failed: {e!r}", "bad"))
            self.q.put(("grab_done", on_done))

        threading.Thread(target=job, daemon=True).start()

    def customize(self):
        if self.customizer and self.customizer.win.winfo_exists():
            self.customizer.win.destroy()
        self.customizer = customizer.Customizer(self, self.script.get())

    # ---------- settings ----------
    def load_settings(self):
        try:
            s = json.loads(SETTINGS.read_text())
        except (OSError, ValueError):
            return
        if s.get("script") in script_store.list_scripts():
            self.script.set(s["script"])
        self.act_switch.set(s.get("act_switch", True))
        self.skip_merc.set(s.get("skip_merc", False))
        self.import_asked = s.get("import_asked", False)
        self.tidy_asked = s.get("tidy_asked", False)
        self.check_updates.set(s.get("check_updates", True))
        self.engine_on.set(s.get("engine", True))
        self.key_pause.set(s.get("key_pause") if s.get("key_pause") in gamewin.HOTKEYS else "F8")
        self.key_stop.set(s.get("key_stop") if s.get("key_stop") in gamewin.HOTKEYS else "F9")
        self.keys_prev = (self.key_pause.get(), self.key_stop.get())
        self.notify_done.set(s.get("notify_done", True))
        self.finish_home.set(s.get("finish_home", False))
        self.archive_unlock.set(s.get("archive_unlock", True))
        self.vcr_leaves.set(s.get("vcr_leaves", True))
        self.goal_open = bool(s.get("goal_open", False))
        if s.get("shop_sort") in {k for k, _, _ in shop_model.SORTS}:
            self.shop_sort, self.shop_desc = s["shop_sort"], bool(s.get("shop_desc", True))
            self.shop_paint_sort()
            self.shop_draw()
        if isinstance(s.get("parties"), list):
            self.parties = [p for p in s["parties"] if isinstance(p, str)]
        self.daily_load(s.get("daily"))
        self.editor_view = s.get("editor_view", "flow")
        lw = s.get("log_window") if isinstance(s.get("log_window"), dict) else {}
        self.log_on_top.set(bool(lw.get("on_top", True)))
        self.log_geom = lw.get("geometry") if isinstance(lw.get("geometry"), str) else None
        if lw.get("open"):
            self.root.after(300, self.log_pop_out)
        self.toggle_merc()
        for mode, prefix in (("hard", "genesis"), ("extra", "ex")):
            for k in s.get(f"{prefix}_units", []):
                if k in self.genesis_vars[mode]:
                    self.genesis_vars[mode][k].set(True)
            for k, n in (s.get(f"{prefix}_counts") or {}).items():
                if k in self.genesis_counts[mode] and isinstance(n, int):
                    self.genesis_counts[mode][k].set(
                        min(max(n, 1), len(self.genesis_data[mode][k]["stages"])))
        self.genesis_solo.set(bool(s.get("genesis_solo", False)))
        self.box_solo.set(bool(s.get("box_solo", False)))
        self.box_play.set(bool(s.get("box_play", False)))
        self.box_main_only.set(bool(s.get("box_main_only", False)))
        evs = s.get("box_solo_events")
        self.box_solo_events = {e for e in evs if isinstance(e, str)} if isinstance(evs, list) \
            else set()
        self.box_solo_sync()
        self.box_order = s.get("box_order") if live_data.good_order(s.get("box_order")) else []
        if self.box_order:
            self.box_rebuild()   # the events listed in the player's order
        else:
            self.box_order_menu()
        for k in s.get("box_units", []):
            if k in self.genesis_vars["box"]:
                self.genesis_vars["box"][k].set(True)
        for k, n in (s.get("box_counts") or {}).items():
            if k in self.genesis_counts["box"] and isinstance(n, int):
                self.genesis_counts["box"][k].set(min(max(n, 1), len(self.box_units[k])))
        seen = s.get("scripts_seen")
        self.scripts_seen = seen if isinstance(seen, dict) else {}
        self.leaf_per.set(str(s.get("leaf_per") or 7))
        self.leaf_most.set(str(s.get("leaf_most") or ""))
        self.leaf_floor.set(str(s.get("leaf_floor") or ""))
        page = s.get("page") or {"extra": "ex", "hard": "genesis"}.get(s.get("genesis_mode"))
        self.farm_tab = s.get("farm_tab") if s.get("farm_tab") in self.PAGE_MODE else "box"
        if page == "genesis":   # 1.7.0 had a Genesis tab: it's part of Box events now
            page = "box"
        self.show_page(page if page in self.pages else "story")
        self.genesis_changed()

    def log_window_settings(self):
        if self.log_win is not None:
            try:
                self.log_geom = self.log_win.geometry()
            except tk.TclError:
                pass
        return {"open": self.log_win is not None, "on_top": self.log_on_top.get(),
                "geometry": self.log_geom}

    def save_settings(self):
        try:
            try:   # keys this window doesn't own (the 2.0 window's) are kept
                keep = json.loads(SETTINGS.read_text(encoding="utf-8"))
                keep = keep if isinstance(keep, dict) else {}
            except (OSError, ValueError):
                keep = {}
            SETTINGS.write_text(json.dumps({**keep, "script": self.script.get(),
                                            "act_switch": self.act_switch.get(),
                                            "skip_merc": self.skip_merc.get(),
                                            "import_asked": self.import_asked,
                                            "tidy_asked": self.tidy_asked,
                                            "check_updates": self.check_updates.get(),
                                            "engine": self.engine_on.get(),
                                            "key_pause": self.key_pause.get(),
                                            "key_stop": self.key_stop.get(),
                                            "notify_done": self.notify_done.get(),
                                            "finish_home": self.finish_home.get(),
                                            "archive_unlock": self.archive_unlock.get(),
                                            "vcr_leaves": self.vcr_leaves.get(),
                                            "goal_open": getattr(self, "goal_open", False),
                                            "shop_sort": getattr(self, "shop_sort", "left"),
                                            "shop_desc": getattr(self, "shop_desc", True),
                                            "parties": self.parties,
                                            "daily": self.daily_settings(),
                                            "editor_view": self.editor_view,
                                            "log_window": self.log_window_settings(),
                                            "genesis_units": self.genesis_selected("hard"),
                                            "genesis_counts": self.genesis_count_map("hard"),
                                            "ex_units": self.genesis_selected("extra"),
                                            "page": self.page,
                                            "genesis_mode": self.genesis_mode,
                                            "genesis_solo": self.genesis_solo.get(),
                                            "box_solo": self.box_solo.get(),
                                            "box_play": self.box_play.get(),
                                            "box_main_only": self.box_main_only.get(),
                                            "box_solo_events": sorted(self.box_solo_events),
                                            "box_order": self.box_order,
                                            "box_units": self.genesis_selected("box"),
                                            "box_counts": self.genesis_count_map("box"),
                                            "farm_tab": self.farm_tab,
                                            "scripts_seen": self.scripts_seen,
                                            **{f"leaf_{k}": v for k, v in
                                               self.leaf_settings().items()}}, indent=2))
        except OSError:
            pass

    def check_screen(self):
        script = self.script.get()
        self.enable(self.check_btn, False)

        def job():
            try:
                self.q.put(("check",) + farm.check(script))
            except SystemExit as e:
                self.q.put(("log", str(e), "bad"))
            except Exception as e:
                self.q.put(("log", f"Check failed: {e!r}", "bad"))
            self.q.put(("check_done",))

        threading.Thread(target=job, daemon=True).start()

    # ---------- loop ----------
    def poll(self):
        while True:
            try:
                msg = self.q.get_nowait()
            except queue.Empty:
                break
            kind = msg[0]
            if kind == "log":
                self.log(*msg[1:])
            elif kind == "status":
                _, state, runs, last = msg
                self.runs = runs
                self.set_state(state, f"Last click: {last}" if last else "Watching the game...")
                self.show_stats()
                self.update_buttons()
                c = self.customizer
                if last and c and c.win.winfo_exists() and c.script == self.script.get():
                    c.highlight(last.rsplit(" (", 1)[0])
            elif kind == "done":
                self.worker = None
                self.refresh_goal()
                self.set_state("Stopped", msg[1])
                self.notify_end(t("notify.script", "{script} finished", script=self.script.get()),
                                msg[1], "" if "run" in str(msg[1]).lower() else f"{self.runs} runs")
                self.update_buttons()
            elif kind == "check":
                _, (w, h), scores, action = msg
                self.log(f"--- Test buttons on screen (window {w}x{h}, threshold {app_config.THRESHOLD:.2f}) ---",
                         "muted")
                for name, score, diff in scores:
                    note = farm.check_note(score, diff)
                    self.log(f"  {name:<16} {score:.2f}{'  ' + note if note else ''}",
                             "good" if note == "<- seen" else "warn" if note else "muted")
                self.log(action, "info")
            elif kind == "check_done":
                self.enable(self.check_btn, True)
            elif kind in ("grab_done", "call"):   # run this on the window's thread
                if msg[1]:
                    msg[1]()
            elif kind == "goal_read":
                self.refresh_goal()
            elif kind == "live":
                self.live_changed(msg[1], msg[2])
            elif kind == "live_error":
                if msg[2]:
                    self.log(f"Box events: {msg[1]}", "warn")
            elif kind == "update":
                _, info, manual = msg
                if info:
                    self.show_update(info)
                elif manual:
                    self.log(f"TACMonkey {app_config.VERSION} is the latest version.", "good")
            elif kind == "update_error":
                _, text, manual = msg
                self.log(f"Update check: {text}", "bad" if manual else "muted")
            elif kind == "update_progress":
                self.update_text.config(text=f"Downloading TACMonkey "
                                             f"{self.update_info['version']}... {msg[1]}%")
            elif kind == "update_ready":
                self.update_ready(msg[1])
            elif kind == "update_failed":
                self.update_failed(msg[1])
            elif kind == "gshards":
                self.last_shards = dict(msg[1])
                if self.genesis_mode == "extra":
                    self.show_elemental(msg[1])
                elif self.genesis_mode == "box":
                    self.box_counter = __import__("box_farm").DayCounter()
                    self.box_counts_refresh()
            elif kind == "daily_counts":
                self.daily_set_counts(msg[1])
            elif kind == "parties":
                self.set_parties(msg[1])
            elif kind == "daily_found":
                self.daily_found = msg[1]
            elif kind == "gstatus":
                if not self.genesis_running():
                    pass
                elif msg[1] == "Paused":
                    self.set_state("Paused", f"{self.genesis_name} paused - press Continue or {gamewin.hotkey_names()[0]}")
                elif msg[1] == "Running":
                    self.set_state(self.genesis_name, "Resumed")
                else:
                    self.detail_label.config(text=msg[1])
                self.update_buttons()
            elif kind == "gdone":
                if self.genesis_mode == "box":
                    self.box_counter = __import__("box_farm").DayCounter()
                    self.box_counts_refresh()
                self.genesis_worker = None
                self.genesis_pause.clear()
                self.set_state("Stopped", msg[1])
                got = ", ".join(f"{u} x{n}" for u, n in getattr(self, "last_shards", {}).items())
                self.notify_end(t("notify.farm", "{farm} finished", farm=self.genesis_name),
                                msg[1], t("notify.shards", "Shards: {got}", got=got) if got else "")
                self.update_buttons()
                self.job_done(msg[1])
        if self.genesis_running():   # F8 pause / resume and F9 stop work for the Genesis farm too
            vk = gamewin.hotkeys()
            keys = (gamewin.key_down(vk[0]), gamewin.key_down(vk[1]))
            if keys[0] and not self.genesis_keys_prev[0]:
                self.genesis_toggle_pause()
            if keys[1] and not self.genesis_keys_prev[1]:
                self.genesis_halt()
            self.genesis_keys_prev = keys
        self.root.after(100, self.poll)

    def tick(self):
        now = time.time()
        if self.running() and self.state != "Paused":
            self.run_time += now - self.tick_from
            self.show_stats()
        self.tick_from = now
        self.root.after(1000, self.tick)

    def close(self):
        self.save_settings()
        if self.genesis_running():
            self.genesis_stop.set()
        if self.running():
            self.stop_event.set()
            self.worker.join(timeout=2)
        self.root.destroy()


if __name__ == "__main__":
    import sys
    import web_main
    ok, why = web_main.can_run()
    if ok:   # TACMonkey 2.0: the new window; this Tk window stays as the fallback (--classic)
        try:
            web_main.main()
            sys.exit(0)
        except SystemExit:
            raise
        except Exception:
            app_config.log_error("TACMonkey 2.0 window (opened the old window instead)")
    elif why:
        app_config.log_error(f"TACMonkey 2.0 window: {why} - opened the old window instead")
    try:
        root = tk.Tk()
        try:   # the TACMonkey icon, for this window and every window it opens
            root.iconphoto(True, tk.PhotoImage(file=str(app_config.RES_DIR / "icon.png")))
        except tk.TclError:
            pass
        app = App(root)
    except Exception as e:   # 2.7: a friend's old window never opened, and nothing said why
        app_config.log_error("TACMonkey, opening the old window")
        web_main.old_window_failed(e)
        sys.exit(1)
    if why:   # 2.0 couldn't open here: say why in this window's log
        app.log(f"The new 2.0 window can't open on this PC: {why}. This is the old window - "
                "everything works the same here.", "warn")
    root.mainloop()
