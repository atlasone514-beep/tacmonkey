"""The item goals on the Scripts page (1.8.4: a list): stop a script once you own N of an item -
each row an item picked from a results screen (or its picture), its number, and its progress.
On each results screen the listed items that drop there must all be reached.
"""

import base64
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import app_config
import gamewin
import item_goal
from texts import t
from ui_theme import BLUE, DARK, FG, FIELD, FONT, GREEN, MUTED
from ui_widgets import scroll_area

BAR_W = 44
ROW_H = 28        # px per goal row
GOAL_ROWS = 5     # rows shown before the list scrolls
NAME_CHARS = 18   # an item name longer than this is cut with "…"


class GoalPanel:
    # ---------- item goals ----------
    def build_goals(self, opts, panel):
        """The Item goals row (Pick from results, Picture...) and the list under it: it grows to
        GOAL_ROWS rows, then scrolls."""
        row = tk.Frame(opts, bg=panel)
        row.pack(fill="x", pady=(6, 0))
        self.label(row, "Item goals", anchor="w").pack(side="left")
        self.goal_pick_btn = self.small_button(row, "Pick from results", self.goal_pick)
        self.goal_pic_btn = self.small_button(row, "Picture...", self.goal_picture_menu)
        self.goal_buttons = [self.goal_pic_btn, self.goal_pick_btn]
        for b in self.goal_buttons:
            b.pack(side="right", padx=(4, 0))
        wrap = tk.Frame(opts, bg=DARK, padx=6, pady=4)
        wrap.pack(fill="x", pady=(4, 0))
        self.goal_box = scroll_area(wrap, DARK, max_height=GOAL_ROWS * ROW_H)
        self.goal_box.holder.pack(fill="x")
        self.goal_widgets, self.goal_vars, self.goal_photos = [], [], []

    def refresh_goal(self, show_id=None):
        """Show the picked script's item goals, one row each (show_id: scroll that one into
        view - a goal just added)."""
        for w in self.goal_box.winfo_children():
            w.destroy()
        self.goal_widgets, self.goal_vars, self.goal_photos = [], [], []
        rows = item_goal.goal_view(item_goal.load_goals(self.script.get()))
        if not rows:
            self.label(self.goal_box, t("ui.goal_empty", "No item goals. Open a results screen "
                                        "and press Pick from results."),
                       size=9, color=MUTED).pack(anchor="w", pady=2)
            return
        shown = None
        for g in rows:
            w = self.goal_row(g)
            if g["id"] == show_id:
                shown = w
        self.goal_states(self.running())
        if shown is not None:
            self.root.after_idle(lambda: self.goal_box.show(shown))

    def goal_states(self, run):
        """The goals are read at Start: while a script runs the list can't be changed."""
        for w in self.goal_widgets:
            if isinstance(w, tk.Spinbox):
                w.config(state="disabled" if run else "normal")
            else:
                self.enable(w, not run)
        for b in self.goal_buttons:
            self.enable(b, not run)

    def goal_row(self, g):
        row = tk.Frame(self.goal_box, bg=DARK, height=ROW_H)
        row.pack(fill="x")
        row.pack_propagate(False)
        name = g["name"] or "(a picture)"
        x = self.small_button(row, "✕", lambda gid=g["id"], n=name: self.goal_remove(gid, n),
                              key=False)
        x.pack(side="right", padx=(0, 2))   # packed first: a long row never pushes it out
        self.goal_widgets.append(x)
        tk.Label(row, text="●" if g["here"] else "", fg=GREEN, bg=DARK, width=2,
                 font=(FONT, 9)).pack(side="left")
        box = tk.Frame(row, bg=DARK, width=32, height=24)   # the same width with or without
        box.pack_propagate(False)                             # a picture: names line up
        box.pack(side="left", padx=(0, 6))
        thumb = tk.Label(box, bg=FIELD, fg=MUTED, font=(FONT, 8))
        if g["img"] is not None:
            h, w = g["img"].shape[:2]
            sc = min(30 / w, 22 / h, 1.0)
            small = app_config.cv2.resize(g["img"], (max(1, int(w * sc)), max(1, int(h * sc))),
                                          interpolation=app_config.cv2.INTER_AREA)
            _, buf = app_config.cv2.imencode(".png", small)
            photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes()))
            self.goal_photos.append(photo)
            thumb.config(image=photo, bg=DARK)
        else:
            thumb.config(bg=DARK)   # found by name: no picture needed
        thumb.pack(fill="both", expand=True)
        self.label(row, name if len(name) <= NAME_CHARS else name[:NAME_CHARS - 1] + "…",
                   size=9, bold=bool(g["name"]), color=FG if g["name"] else MUTED,
                   key=False, width=NAME_CHARS, anchor="w").pack(side="left")
        self.label(row, "stop at", size=9, color=MUTED).pack(side="left")
        var = tk.StringVar(value=str(g["count"]) if g["count"] else "")
        spin = self.spinbox(row, var, from_=0, to=999999, increment=10, width=6)
        var.set(str(g["count"]) if g["count"] else "")
        var.trace_add("write", lambda *_, gid=g["id"], v=var: self.goal_count_changed(gid, v))
        spin.pack(side="left", padx=6)
        self.goal_vars.append(var)
        self.goal_widgets.append(spin)
        self.goal_progress(row, g)
        return row

    def goal_progress(self, row, g):
        """[bar] 742 / 2,000  · +12 · 14:02 - from the last reading (green: reached; +12: the
        last run's drop)."""
        if g["owned_text"] is None:
            self.label(row, t("ui.goal_not_read", "read on the first results screen"),
                       size=9, color=MUTED).pack(side="left")
            return
        if g["share"] is not None:
            bar = tk.Canvas(row, width=BAR_W, height=6, bg=FIELD, highlightthickness=0, bd=0)
            if g["share"] > 0:
                bar.create_rectangle(0, 0, max(2, int(BAR_W * g["share"])), 6, fill=GREEN, width=0)
            bar.pack(side="left", padx=(0, 6))
        self.label(row, g["owned_text"], size=9, color=GREEN if g["reached"] else FG,
                   key=False).pack(side="left")
        if g["more_text"]:
            self.label(row, "  " + g["more_text"], size=9, color=MUTED, key=False).pack(side="left")

    def goal_count_changed(self, gid, var):
        text = var.get().strip()
        try:
            n = max(0, int(text)) if text else 0
        except ValueError:
            return
        item_goal.update_goal(self.script.get(), gid, count=n or None)

    def goal_remove(self, gid, name):
        item_goal.remove_goal(self.script.get(), gid)
        self.log(f"Item goal {name} removed from script '{self.script.get()}' (its picture, if "
                 "any, is in the script's _old folder)", "info")
        self.refresh_goal()

    def goal_pick(self):
        """Read the drops on the results screen showing now and offer them in a menu."""
        self.enable(self.goal_pick_btn, False)

        def job():
            drops = item_goal.results_drops()
            self.q.put(("grab_done", lambda: self.goal_pick_menu(drops)))

        threading.Thread(target=job, daemon=True).start()

    def goal_pick_menu(self, drops):
        self.enable(self.goal_pick_btn, not self.running())
        if drops is None:
            self.log("Item goal: no results screen found. Open a results screen that has the item "
                     "first (this needs the mod).", "warn")
            return
        seen, items = set(), []
        for d in drops:
            if d["name"] not in seen:
                seen.add(d["name"])
                items.append(d)
        if not items:
            self.log("Item goal: the results screen's drops couldn't be read - try again once "
                     "they've all shown.", "warn")
            return
        listed = {g["name"] for g in item_goal.load_goals(self.script.get())}
        menu = tk.Menu(self.root, tearoff=0, bg=FIELD, fg=FG, activebackground=BLUE,
                       activeforeground=DARK, font=(FONT, 10), bd=0)
        for d in items:
            owned = f"   (owned {d['owned']:,})" if d["owned"] is not None else ""
            mark = "✓ " if d["name"] in listed else ""
            menu.add_command(label=mark + d["name"] + owned,
                             command=lambda d=d: self.goal_pick_done(d))
        b = self.goal_pick_btn
        menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def goal_pick_done(self, drop):
        script = self.script.get()

        def job():
            gid = None
            try:
                gid, cut, new = item_goal.pick_goal(script, drop)
                self.q.put(("log", (f"Item goal added to script '{script}': {drop['name']}" if new
                                    else f"Item goal {drop['name']}: read again") +
                            ("" if cut else " - no icon yet: it's only needed without the mod. "
                             "For it, press Pick again once the drops page shows every item."),
                            "good"))
            except Exception as e:
                self.q.put(("log", f"Item goal pick failed: {e!r}", "bad"))
            self.q.put(("grab_done", lambda: self.refresh_goal(show_id=gid)))

        threading.Thread(target=job, daemon=True).start()

    def goal_picture_menu(self):
        """Capture / From file: a new goal from the item's picture, for playing without the mod."""
        menu = tk.Menu(self.root, tearoff=0, bg=FIELD, fg=FG, activebackground=BLUE,
                       activeforeground=DARK, font=(FONT, 10), bd=0)
        menu.add_command(label=t("ui.capture", "Capture"), command=self.goal_capture)
        menu.add_command(label=t("ui.from_file", "From file"), command=self.goal_from_file)
        b = self.goal_pic_btn
        menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def goal_capture(self):
        self.log("Item goal: drag a box round the item's icon on a results screen "
                 "(just the picture, not the x12), then press Enter", "info")
        script = self.script.get()

        def job():
            try:
                item_goal.grab_goal(script)
                self.q.put(("log", f"Added an item goal from its picture to script '{script}' - "
                                   "set its number in the list", "good"))
            except SystemExit as e:
                self.q.put(("log", f"Item goal: {e}", "bad"))
            except Exception as e:
                self.q.put(("log", f"Item goal capture failed: {e!r}", "bad"))
            self.q.put(("grab_done", self.refresh_goal))

        threading.Thread(target=job, daemon=True).start()

    def goal_from_file(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="Picture of the item",
            filetypes=[("Images", "*.png *.jpg *.jpeg *.webp *.bmp")])
        if not path:
            return
        img = app_config.cv2.imread(path, app_config.cv2.IMREAD_UNCHANGED)
        if img is None:
            messagebox.showerror("Item goal", "Couldn't read that image.", parent=self.root)
            return
        _, region = gamewin.find_window()
        width = region[2] if region else 2405  # assume it was cut from the game at its current size
        item_goal.set_goal_image(self.script.get(), img, width)
        self.log(f"Item goal added from {Path(path).name} (window width {width}) - set its number "
                 "in the list", "good")
        self.refresh_goal()
