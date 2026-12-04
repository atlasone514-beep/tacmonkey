"""The item goal on the Scripts page: stop a script once you own N of an item - pick the item
from a results screen, its picture, the count, and the progress bar.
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


class GoalPanel:
    # ---------- item goal ----------
    def refresh_goal(self):
        """Show the picked script's item goal (picture, count, item name)."""
        goal = item_goal.load_goal(self.script.get())
        self.goal_loading = True
        self.goal_count.set(str(goal["count"]) if goal and goal["count"] else "")
        self.goal_loading = False
        img = goal["img"] if goal else None
        if img is None:
            self.goal_photo = None
            self.goal_thumb.config(image="", text="none", width=6, height=1)
        else:
            h, w = img.shape[:2]
            sc = min(56 / w, 30 / h, 1.0)
            small = app_config.cv2.resize(img, (max(1, int(w * sc)), max(1, int(h * sc))),
                                    interpolation=app_config.cv2.INTER_AREA)
            _, buf = app_config.cv2.imencode(".png", small)
            self.goal_photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes()))
            self.goal_thumb.config(image=self.goal_photo, text="", width=0, height=0)
        name = goal["name"] if goal else None
        if img is None and name:
            self.goal_thumb.config(text="name", width=6, height=1)
        self.goal_name.config(text=name or "", fg=FG if name else MUTED,
                              font=(FONT, 9, "bold" if name else "normal"))
        self.show_goal_progress(goal)

    def show_goal_progress(self, goal):
        """The line under the Item row: a bar and "Owned 742 / 1000 - 258 to go - last run +12 -
        read 14:02" from the last reading; hidden while there's no goal item."""
        if not goal or not (goal["name"] or goal["img"] is not None):
            self.goal_prog.pack_forget()
            return
        if not self.goal_prog.winfo_ismapped():
            self.goal_prog.pack(anchor="w", padx=(52, 0), pady=(4, 0), before=self.goal_hint)
        count, owned = goal["count"], goal["owned"]
        self.goal_bar.delete("all")
        if owned is None:
            self.goal_owned.config(text="", fg=FG)
            self.goal_more.config(text=t("ui.goal_not_read", "Owned: read on the first results "
                                                            "screen"))
            return
        owned = int(owned)
        if count:
            share = min(1.0, owned / count)
            if share > 0:
                self.goal_bar.create_rectangle(0, 0, max(2, int(160 * share)), 6, fill=GREEN,
                                               width=0)
        self.goal_owned.config(text=f"Owned {owned:,} / {count:,}" if count else
                               f"Owned {owned:,}", fg=GREEN if count and owned >= count else FG)
        more = []
        if count:
            more.append(f"{count - owned:,} to go" if owned < count else "reached")
        if goal["got"]:
            more.append(f"last run +{int(goal['got']):,}")
        if goal["seen"]:
            when = time.localtime(goal["seen"])
            more.append("read " + time.strftime(
                "%H:%M" if time.strftime("%Y%m%d", when) == time.strftime("%Y%m%d") else
                "%d %b %H:%M", when))
        self.goal_more.config(text="".join(f"  ·  {m}" for m in more))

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
        menu = tk.Menu(self.root, tearoff=0, bg=FIELD, fg=FG, activebackground=BLUE,
                       activeforeground=DARK, font=(FONT, 10), bd=0)
        for d in items:
            owned = f"   (owned {d['owned']:,})" if d["owned"] is not None else ""
            menu.add_command(label=d["name"] + owned, command=lambda d=d: self.goal_pick_done(d))
        b = self.goal_pick_btn
        menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def goal_pick_done(self, drop):
        script = self.script.get()

        def job():
            try:
                cut = item_goal.pick_goal(script, drop)
                self.q.put(("log", f"Item goal for script '{script}': {drop['name']}" +
                            ("" if cut else " - no icon yet: it's only needed without the mod. For it, press Pick "
                             "again once the drops page shows every item."),
                            "good"))
            except Exception as e:
                self.q.put(("log", f"Item goal pick failed: {e!r}", "bad"))
            self.q.put(("grab_done", self.refresh_goal))

        threading.Thread(target=job, daemon=True).start()

    def goal_picture_menu(self):
        """Capture / From file: the item's picture, for playing without the mod."""
        menu = tk.Menu(self.root, tearoff=0, bg=FIELD, fg=FG, activebackground=BLUE,
                       activeforeground=DARK, font=(FONT, 10), bd=0)
        menu.add_command(label=t("ui.capture", "Capture"), command=self.goal_capture)
        menu.add_command(label=t("ui.from_file", "From file"), command=self.goal_from_file)
        b = self.goal_pic_btn
        menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def goal_count_changed(self):
        if self.goal_loading:
            return
        text = self.goal_count.get().strip()
        try:
            n = max(0, int(text)) if text else 0
        except ValueError:
            return
        item_goal.set_goal(self.script.get(), count=n or None)

    def goal_capture(self):
        self.log("Item goal: drag a box round the item's icon on a results screen "
                 "(just the picture, not the x12), then press Enter", "info")
        script = self.script.get()

        def job():
            try:
                item_goal.grab_goal(script)
                self.q.put(("log", f"Saved the item goal's picture for script '{script}'", "good"))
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
        self.log(f"Item goal picture from {Path(path).name} (window width {width})", "good")
        self.refresh_goal()

    def goal_clear(self):
        goal = item_goal.load_goal(self.script.get())
        if not goal:
            return
        if not messagebox.askyesno("Item goal", "Remove this script's item goal?\n\nIts picture "
                                   "goes to the script's _old folder.", parent=self.root):
            return
        item_goal.clear_goal(self.script.get())
        self.log(f"Item goal removed from script '{self.script.get()}'", "info")
        self.refresh_goal()
