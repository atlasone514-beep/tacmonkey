"""The Customize window (1.9): a script as its priority list. One row per step, checked top to
bottom (drag ⠿ to reorder); click a row to open it in place: its looks (pictures) and what it
does when seen. Every change saves at once, with Undo. Usual order (learned from runs) opens
beside the list, view only. Add button picks a picture from your other scripts or captures one.

Only drawing lives here: the data and every change are customize_model.CustomizeModel, so a
WebView front end can reuse them.
"""
import base64
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog

import app_config
import customize_model
import flow_data
import gamewin
import script_share
import script_store
from customize_model import EXTRA_OPTIONS, WHEN_TEXT, pretty
from script_store import BAD_CHARS
from texts import t
from ui_theme import BG, PANEL, FIELD, FG, MUTED, DARK, GREEN, YELLOW, GREY, BLUE, FONT
from ui_widgets import scroll_area

RUN_BG, RUN_FG = "#1f3a1f", "#5fd35f"   # the "run" tag on the counter step
TOAST_FOR = 5000                         # ms the Saved / Undo note stays


class Customizer:
    PIC_W, PIC_H = 164, 38       # a row's picture
    LOOK_W, LOOK_H = 164, 50     # a look tile in an open row
    TILE_W, TILE_H = 132, 40     # the Add picker's tiles

    def __init__(self, app, script):
        self.app, self.script = app, script
        self.model = customize_model.CustomizeModel(script)
        self.photos = {}           # (id, w, h) -> PhotoImage
        self.open_key = None       # the step shown open
        self.live = None           # step of the button the farm just pressed
        self.rows = {}             # step key -> row frame
        self.side_on = False
        self.toast_job = None
        self.drag = None
        self.win = win = tk.Toplevel(app.root)
        win.title(f"Customize - {script}")
        win.configure(bg=BG)
        win.geometry("940x780")
        win.minsize(780, 560)
        win.bind("<Control-z>", lambda _e: self.undo())

        head = tk.Frame(win, bg=BG)
        head.pack(fill="x", padx=18, pady=(14, 0))
        self.title = app.label(head, script, size=15, bold=True, key=False)
        self.title.pack(side="left")
        self.meta = app.label(head, "", size=9, color=MUTED, key=False)
        self.meta.pack(side="left", padx=(10, 0), pady=(5, 0))
        self.more_btn = app.small_button(head, "⋯", self.more_menu, key=False)
        self.more_btn.pack(side="right")
        self.side_btn = app.small_button(head, "Usual order", self.toggle_side)
        self.side_btn.pack(side="right", padx=(0, 6))
        app.button(head, "+ Add button", BLUE, lambda: self.add_picker()).pack(
            side="right", padx=(0, 6))

        self.runs_band = tk.Frame(win, bg=PANEL, padx=14, pady=9)
        self.runs_band.pack(fill="x", padx=18, pady=(12, 0))

        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=(18, 0), pady=(10, 0))
        self.side = tk.Frame(body, bg=PANEL, width=330)
        self.side.pack_propagate(False)
        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="both", expand=True)
        cols = tk.Frame(left, bg=BG)
        cols.pack(fill="x", padx=(0, 18))
        app.label(cols, "STEPS", size=8, color=MUTED, bold=True).pack(side="left", padx=(66, 0))
        app.label(cols, t("cust.order_note", "top to bottom · the higher one wins"), size=8,
                  color=MUTED, key=False).pack(side="left", padx=(8, 0))
        app.label(cols, "PRESSED", size=8, color=MUTED, bold=True).pack(side="right", padx=(0, 46))
        self.list = scroll_area(left, BG)
        self.marker = tk.Frame(self.list, bg=BLUE, height=2)   # where a dragged row lands

        self.toast = tk.Frame(win, bg="#2e2e2e", padx=12, pady=6,
                              highlightthickness=1, highlightbackground="#3a3a3a")
        self.toast_text = tk.Label(self.toast, text="", bg="#2e2e2e", fg=FG, font=(FONT, 9))
        self.toast_text.pack(side="left")
        self.toast_undo = tk.Label(self.toast, text="Undo", bg="#2e2e2e", fg=BLUE,
                                   font=(FONT, 9, "underline"), cursor="hand2", padx=10)
        self.toast_undo.pack(side="left")
        self.toast_undo.bind("<Button-1>", lambda _e: self.undo())
        self.refresh()

    # ---------- helpers ----------
    def photo(self, b, max_w, max_h):
        key = (b["id"], max_w, max_h)
        if key not in self.photos:
            img = b["img"]
            h, w = img.shape[:2]
            s = min(max_w / w, max_h / h, 1.0)
            small = app_config.cv2.resize(img, (max(1, int(w * s)), max(1, int(h * s))),
                                          interpolation=app_config.cv2.INTER_AREA)
            _, buf = app_config.cv2.imencode(".png", small)
            self.photos[key] = tk.PhotoImage(data=base64.b64encode(buf.tobytes()))
        return self.photos[key]

    def pic(self, parent, b, w, h, bg=DARK):
        box = tk.Frame(parent, bg=bg, width=w, height=h)
        box.pack_propagate(False)
        tk.Label(box, image=self.photo(b, w - 8, h - 6), bg=bg).pack(expand=True)
        return box

    def text(self, parent, s, size=10, color=FG, bold=False, **kw):
        return tk.Label(parent, text=s, bg=parent["bg"], fg=color,
                        font=(FONT, size, "bold" if bold else "normal"), **kw)

    def menu(self):
        return tk.Menu(self.win, tearoff=0, bg=FIELD, fg=FG, activebackground=BLUE,
                       activeforeground=DARK, font=(FONT, 10), bd=0)

    @staticmethod
    def popup(menu, widget):
        menu.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    def clickable(self, widget, command):
        widget.bind("<Button-1>", lambda _e: command())
        widget.configure(cursor="hand2")
        for child in widget.winfo_children():
            if not getattr(child, "own_click", False):
                self.clickable(child, command)

    # ---------- refresh ----------
    def refresh(self, images=False):
        """Redraw from the saved script (images=True: pictures may have changed on disk). The
        list keeps its scroll position."""
        if images:
            self.photos.clear()
        top = self.list.canvas.yview()[0]
        v = self.model.view(fresh=True)
        if self.open_key and not self.model.step(self.open_key):
            self.open_key = None
        n = len(v["steps"])
        self.meta.config(text=f"{n} step{'s' * (n != 1)}")
        self.draw_runs(v)
        self.draw_list(v)
        if self.side_on:
            self.draw_side()
        self.win.after_idle(lambda: self.list.canvas.yview_moveto(top))

    def draw_runs(self, v):
        band = self.runs_band
        for w in band.winfo_children():
            w.destroy()
        self.app.label(band, "RUNS", size=8, color=MUTED, bold=True).pack(side="left")
        self.app.label(band, t("cust.runs", "One results screen = one run"), size=10,
                       key=False).pack(side="left", padx=(10, 0))
        right = tk.Frame(band, bg=PANEL)
        right.pack(side="right")
        steps = v["steps"]
        none = t("cust.no_counter", "nothing")
        labels = {s["title"]: s["key"] for s in steps}
        current = next((s["title"] for s in steps if s["counter"]), none)
        self.app.label(right, "without the mod, count a run when", size=9, color=MUTED).pack(
            side="left")
        var = tk.StringVar(value=current)
        om = tk.OptionMenu(right, var, *(list(labels) + [none]),
                           command=lambda lab: self.change(self.model.set_counter(labels.get(lab))))
        om.config(bg=FIELD, fg=FG, activebackground=GREY, activeforeground=FG, relief="flat", bd=0,
                  highlightthickness=0, font=(FONT, 9), width=12, anchor="w")
        om["menu"].config(bg=FIELD, fg=FG, activebackground=BLUE, activeforeground=DARK,
                          font=(FONT, 9), bd=0)
        om.pack(side="left", padx=6)
        self.app.label(right, "is pressed", size=9, color=MUTED).pack(side="left")

    def draw_list(self, v):
        for w in self.list.winfo_children():
            if w is not self.marker:
                w.destroy()
        self.rows = {}
        if not v["steps"]:
            self.text(self.list, t("cust.empty", "No buttons yet. Press + Add button."), 10,
                      MUTED).pack(anchor="w", padx=12, pady=16)
        for i, s in enumerate(v["steps"]):
            self.rows[s["key"]] = self.step_row(i, s)
        for b in v["builtins"]:
            self.builtin_row(b)
        if v["markers"]:
            self.text(self.list, "MARKERS", 8, MUTED, True).pack(anchor="w", padx=12, pady=(14, 2))
            for b in v["markers"]:
                self.marker_row(b)
        tk.Frame(self.list, bg=BG, height=40).pack()   # room under the last row for the toast

    # ---------- a step row ----------
    def step_row(self, i, s):
        key, is_open = s["key"], s["key"] == self.open_key
        edge = YELLOW if self.live == key else BLUE if is_open else FIELD
        row = tk.Frame(self.list, bg=PANEL, highlightthickness=2 if is_open else 1,
                       highlightbackground=edge, highlightcolor=edge)
        row.pack(fill="x", padx=(0, 14), pady=(0, 4))
        head = tk.Frame(row, bg=PANEL, padx=10, pady=5)
        head.pack(fill="x")
        grip = self.text(head, "⠿", 14, GREY)
        grip.own_click = True
        grip.configure(cursor="fleur")
        grip.pack(side="left")
        grip.bind("<ButtonPress-1>", lambda e, k=key: self.drag_start(k, e))
        grip.bind("<B1-Motion>", self.drag_move)
        grip.bind("<ButtonRelease-1>", self.drag_end)
        self.text(head, str(i + 1), 12, FG, True, width=3).pack(side="left")
        self.text(head, s["title"], 10, FG, True, width=13, anchor="w").pack(side="left")
        self.pic(head, s["looks"][0], self.PIC_W, self.PIC_H).pack(side="left", padx=(4, 12))
        chev = self.text(head, "▴" if is_open else "▾", 10, MUTED, width=2)
        chev.pack(side="right")
        stat = ("never pressed" if s["never"] else f"{s['pressed']:,}×" if s["pressed"] else "")
        self.text(head, stat, 9, YELLOW if s["never"] else MUTED, width=13, anchor="e").pack(
            side="right")
        tags = tk.Frame(head, bg=PANEL)
        tags.pack(side="left", fill="x", expand=True)
        if s["counter"]:
            tk.Label(tags, text="run", bg=RUN_BG, fg=RUN_FG, font=(FONT, 8, "bold"),
                     padx=7).pack(side="left", padx=(0, 6))
        bits = []
        if len(s["looks"]) > 1:
            bits.append(f"{len(s['looks'])} looks")
        if s["when"] != "tap":
            bits.append({"top": "highest one", "other": f"taps {s['target']}",
                         "spot": "fixed spot"}[s["when"]])
        if bits:
            self.text(tags, " · ".join(bits), 9, MUTED).pack(side="left")
        self.clickable(head, lambda k=key: self.toggle(k))
        if is_open:
            self.step_detail(row, s)
        return row

    def toggle(self, key):
        self.open_key = None if self.open_key == key else key
        self.draw_list(self.model.view())
        if self.open_key:
            self.win.after_idle(lambda: self.list.show(self.rows[key]))

    def step_detail(self, row, s):
        d = tk.Frame(row, bg=PANEL, padx=10)
        d.pack(fill="x")
        d.columnconfigure(0, weight=1)
        d.columnconfigure(1, weight=1)
        left = tk.Frame(d, bg=PANEL)
        left.grid(row=0, column=0, sticky="nw", padx=(64, 20), pady=(4, 8))
        self.text(left, "LOOKS", 8, MUTED, True).pack(anchor="w")
        tiles = tk.Frame(left, bg=PANEL)
        tiles.pack(anchor="w", pady=(4, 0))
        for n, b in enumerate(s["looks"]):
            self.look_tile(tiles, b, s).grid(row=n // 2, column=n % 2, padx=(0, 8), pady=(0, 6),
                                              sticky="nw")
        n = len(s["looks"])
        add = tk.Label(tiles, text="+ Add a look", bg=PANEL, fg=MUTED, font=(FONT, 9),
                       width=20, height=3, highlightthickness=1, highlightbackground=GREY,
                       cursor="hand2")
        add.grid(row=n // 2, column=n % 2, padx=(0, 8), pady=(0, 6), sticky="nw")
        add.bind("<Button-1>", lambda _e: self.add_look_menu(add, s))

        right = tk.Frame(d, bg=PANEL)
        right.grid(row=0, column=1, sticky="nw", pady=(4, 8))
        self.text(right, "WHEN SEEN", 8, MUTED, True).pack(anchor="w")
        var = tk.StringVar(value=s["when"])
        for when, label in WHEN_TEXT.items():
            if when == s["when"] and s["target"]:
                label = f"{label.rstrip('…')}: {s['target']}"
            tk.Radiobutton(right, text=label, value=when, variable=var, bg=PANEL, fg=FG,
                           activebackground=PANEL, activeforeground=FG, selectcolor=FIELD,
                           highlightthickness=0, bd=0, font=(FONT, 10), anchor="w",
                           command=lambda w=when, v=var: self.choose_when(s, w, v)).pack(
                anchor="w", pady=1)
        tk.Frame(right, bg=FIELD, height=1).pack(fill="x", pady=6)
        for opt, label in EXTRA_OPTIONS.items():
            ov = tk.BooleanVar(value=opt in s["options"])
            tk.Checkbutton(right, text=label, variable=ov, bg=PANEL, fg=FG, activebackground=PANEL,
                           activeforeground=FG, selectcolor=FIELD, highlightthickness=0, bd=0,
                           font=(FONT, 10), anchor="w",
                           command=lambda o=opt, v=ov: self.change(
                               self.model.set_option(s["key"], o, v.get()))).pack(anchor="w")
        foot = tk.Frame(d, bg=PANEL)
        foot.grid(row=1, column=0, columnspan=2, sticky="ew", padx=(64, 0))
        tk.Frame(foot, bg=FIELD, height=1).pack(fill="x")
        rm = self.app.small_button(foot, "Remove step", lambda: self.change(
            self.model.remove_step(s["key"])))
        rm.configure(bg=PANEL)
        rm.color = PANEL
        rm.pack(side="left", pady=8)

    def look_tile(self, parent, b, s):
        tile = tk.Frame(parent, bg=PANEL)
        box = self.pic(tile, b, self.LOOK_W, self.LOOK_H)
        box.pack()
        dots = tk.Label(box, text="⋯", bg=FIELD, fg=FG, font=(FONT, 10), width=2, cursor="hand2")
        dots.place(relx=1.0, x=-4, y=4, anchor="ne")
        dots.bind("<Button-1>", lambda _e: self.look_menu(dots, b, s))
        self.text(tile, f"captured in {b['home']}", 8, MUTED).pack(anchor="w")
        return tile

    def look_menu(self, widget, b, s):
        m = self.menu()
        m.add_command(label="Re-capture from the game", command=lambda: self.capture(
            b["home"], b["name"], replace=True))
        m.add_command(label="Replace from file…", command=lambda: self.from_file(
            b["home"], b["name"], replace=True))
        move = self.menu()
        for other in self.model.view()["steps"]:
            if other["key"] != s["key"]:
                move.add_command(label=other["title"], command=lambda k=other["key"]: self.change(
                    self.model.move_look(b["name"], k)))
        if len(s["looks"]) > 1:
            move.add_separator()
            move.add_command(label="A step of its own", command=lambda: self.change(
                self.model.move_look(b["name"], None)))
        m.add_cascade(label="Move to another step", menu=move)
        m.add_command(label="Press in every script", command=lambda: self.change(
            self.model.set_every(b["id"], True)))
        m.add_separator()
        m.add_command(label="Remove this look", command=lambda: self.change(
            self.model.remove_look(b["id"])))
        self.popup(m, widget)

    def add_look_menu(self, widget, s):
        m = self.menu()
        m.add_command(label="Capture from the game", command=lambda: self.capture(
            self.script, self.model.next_look_name(s["key"]), step=s["key"]))
        m.add_command(label="From file…", command=lambda: self.from_file(
            self.script, self.model.next_look_name(s["key"]), step=s["key"]))
        m.add_command(label="From your other scripts…", command=lambda: self.add_picker(s["key"]))
        self.popup(m, widget)

    def choose_when(self, s, when, var):
        if when == "other":
            m = self.menu()
            for other in self.model.view()["steps"]:
                if other["key"] != s["key"]:
                    m.add_command(label=other["title"], command=lambda b=other["looks"][0]:
                                  self.change(self.model.set_when(s["key"], "other", b["id"])))
            m.tk_popup(self.win.winfo_pointerx(), self.win.winfo_pointery())
            self.win.after(300, self.refresh_if_open)   # closed without a pick: undo the dot
        elif when == "spot":
            self.pick_spot(s)
        else:
            self.change(self.model.set_when(s["key"], when))

    def pick_spot(self, s):
        if not messagebox.askokcancel(
                "Fixed spot", "Open the screen in the game where it should tap first.\n\n"
                "After OK, a capture opens: drag a small box on the spot, then press Enter "
                "(C cancels).", parent=self.win):
            self.refresh()
            return

        def job():
            spot = None
            try:
                spot = flow_data.pick_spot()
            except SystemExit as e:
                self.app.q.put(("log", f"Fixed spot: {e}", "bad"))
            except Exception as e:
                self.app.q.put(("log", f"Fixed spot failed: {e!r}", "bad"))
            done = (lambda: self.change(self.model.set_when(s["key"], "spot", spot))) if spot \
                else self.refresh_if_open
            self.app.q.put(("grab_done", done))

        threading.Thread(target=job, daemon=True).start()

    def builtin_row(self, b):
        row = tk.Frame(self.list, bg=BG, highlightthickness=1, highlightbackground=GREY)
        row.pack(fill="x", padx=(0, 14), pady=(4, 0))
        head = tk.Frame(row, bg=BG, padx=10, pady=6)
        head.pack(fill="x")
        self.text(head, "", 14, width=2).pack(side="left")
        self.text(head, "-", 12, GREY, True, width=3).pack(side="left")
        self.text(head, pretty(b["name"].split(" - ")[0]), 10, FG, True, width=13,
                  anchor="w").pack(side="left")
        tk.Label(head, text="built-in", bg=DARK, fg="#8cc2ff", font=(FONT, 8), width=22,
                 height=2).pack(side="left", padx=(4, 12))
        self.text(head, t("cust.ap_refill", "when the AP window shows · Leaves page limits"), 9,
                  MUTED).pack(side="left")
        var = tk.BooleanVar(value=b["on"])
        tk.Checkbutton(head, text="On", variable=var, bg=BG, fg=FG, activebackground=BG,
                       activeforeground=FG, selectcolor=FIELD, highlightthickness=0, bd=0,
                       font=(FONT, 10), command=lambda: self.change(
                           self.model.set_builtin(b["id"], var.get()))).pack(side="right")

    def marker_row(self, b):
        row = tk.Frame(self.list, bg=BG)
        row.pack(fill="x", padx=(0, 14), pady=(0, 2))
        self.pic(row, b, 120, 30).pack(side="left", padx=(12, 10))
        self.text(row, b["name"], 9, FG, True).pack(side="left")
        self.text(row, "  only looked at", 9, MUTED).pack(side="left")
        rm = self.app.small_button(row, "Remove", lambda: self.change(
            self.model.remove_look(b["id"])))
        rm.pack(side="right")

    # ---------- drag to reorder ----------
    def drag_start(self, key, e):
        self.drag = {"key": key, "y": e.y_root, "moved": False, "index": None}

    def drag_index(self, y_root):
        """Where a row dropped at y_root goes (0-based, before the row it's over)."""
        keys = list(self.rows)
        for i, k in enumerate(keys):
            r = self.rows[k]
            if y_root < r.winfo_rooty() + r.winfo_height() // 2:
                return i
        return len(keys)

    def drag_move(self, e):
        if not self.drag:
            return
        if abs(e.y_root - self.drag["y"]) > 4:
            self.drag["moved"] = True
        if not self.drag["moved"]:
            return
        keys = list(self.rows)
        i = self.drag_index(e.y_root)
        self.drag["index"] = i
        anchor = self.rows[keys[min(i, len(keys) - 1)]]
        y = anchor.winfo_y() - 3 if i < len(keys) else anchor.winfo_y() + anchor.winfo_height() + 1
        self.marker.place(x=0, y=y, relwidth=1.0, width=-14)
        self.marker.lift()

    def drag_end(self, _e):
        d, self.drag = self.drag, None
        self.marker.place_forget()
        if not d or not d["moved"] or d["index"] is None:
            return
        keys = list(self.rows)
        i = d["index"]
        if i > keys.index(d["key"]):
            i -= 1
        self.change(self.model.move_step(d["key"], i))

    # ---------- changes, toast, undo ----------
    def change(self, what, images=False):
        """After a model change: redraw and show what changed, with Undo."""
        if not what:
            self.refresh(images)
            return
        self.app.log(f"{self.script}: {what}", "info")
        self.refresh(images)
        self.show_toast(what, undo=bool(self.model.undo_stack))

    def show_toast(self, what, undo=True):
        self.toast_text.config(text=what)
        if undo:
            self.toast_undo.pack(side="left")
        else:
            self.toast_undo.pack_forget()
        self.toast.place(relx=0.5, rely=1.0, y=-16, anchor="s")
        self.toast.lift()
        if self.toast_job:
            self.win.after_cancel(self.toast_job)
        self.toast_job = self.win.after(TOAST_FOR, self.toast.place_forget)

    def undo(self):
        what = self.model.undo()
        if what:
            self.app.log(f"{self.script}: undid {what}", "info")
            self.refresh()
            self.show_toast(f"Undid: {what}", undo=bool(self.model.undo_stack))

    def refresh_if_open(self, images=False):
        if self.win.winfo_exists():
            self.refresh(images)

    def highlight(self, name):
        """Light up the step of the button the farm just pressed."""
        key = next((s["key"] for s in self.model.view()["steps"]
                    if any(b["name"] == name for b in s["looks"])), None)
        if key == self.live:
            return
        old, self.live = self.live, key
        for k in (old, key):
            r = self.rows.get(k)
            if r is not None and r.winfo_exists():
                edge = YELLOW if k == key else BLUE if k == self.open_key else FIELD
                r.configure(highlightbackground=edge, highlightcolor=edge)

    # ---------- Usual order (beside the list) ----------
    def toggle_side(self):
        self.side_on = not self.side_on
        if self.side_on:
            if self.win.winfo_width() < 1180:   # room for the panel beside the list
                self.win.geometry(f"{self.win.winfo_width() + 330}x{self.win.winfo_height()}")
            self.side.pack(side="right", fill="y", padx=(0, 0))
            self.side_btn.configure(bg="#1d3857", fg="#8cc2ff")
            self.side_btn.color = "#1d3857"
            self.draw_side()
        else:
            self.side.pack_forget()
            self.side_btn.configure(bg=FIELD, fg=FG)
            self.side_btn.color = FIELD

    def draw_side(self):
        p = self.side
        for w in p.winfo_children():
            w.destroy()
        u = self.model.usual_order()
        top = tk.Frame(p, bg=PANEL, padx=14, pady=10)
        top.pack(fill="x")
        self.text(top, "Usual order", 12, FG, True).pack(side="left")
        if u["runs"]:
            self.text(top, f"  from {u['runs']:,} runs", 9, MUTED).pack(side="left", pady=(3, 0))
        x = self.text(top, "✕", 11, MUTED)
        x.pack(side="right")
        self.clickable(x, self.toggle_side)
        body = tk.Frame(p, bg=PANEL, padx=14)
        body.pack(fill="both", expand=True)
        if not u["chain"]:
            self.text(body, t("cust.order_empty", "Shows up after the script has run."), 9,
                      MUTED).pack(anchor="w", pady=8)
        for i, node in enumerate(u["chain"]):
            if i:
                self.arrow(body, node["share"])
            n = tk.Frame(body, bg=DARK, padx=8, pady=6)
            n.pack(fill="x")
            self.pic(n, node["look"], 110, 28).pack(side="left")
            self.text(n, node["title"], 10, FG, True).pack(side="left", padx=(10, 0))
        if len(u["chain"]) > 1:
            self.text(body, f"↻  back to {u['chain'][0]['title']} · {u['loop']:.0%}", 9,
                      "#8cc2ff").pack(anchor="w", pady=(4, 0))
        if u["side"] or u["never"]:
            tk.Frame(body, bg=FIELD, height=1).pack(fill="x", pady=(12, 8))
            self.text(body, "SOMETIMES", 8, MUTED, True).pack(anchor="w")
            for sp in u["side"]:
                r = tk.Frame(body, bg=PANEL)
                r.pack(fill="x", pady=2)
                self.pic(r, sp["look"], 64, 24).pack(side="left")
                self.text(r, f"  {sp['title']} after {sp['after']}", 9, FG).pack(side="left")
                self.text(r, f"{sp['share']:.0%}", 9, MUTED).pack(side="right")
            for title in u["never"]:
                r = tk.Frame(body, bg=PANEL)
                r.pack(fill="x", pady=2)
                self.text(r, f"{title} - never seen", 9, YELLOW).pack(side="left")
        foot = tk.Frame(p, bg=PANEL, padx=14, pady=10)
        foot.pack(fill="x", side="bottom")
        self.text(foot, "Learned while the script runs", 8, MUTED).pack(side="left")
        if u["chain"]:
            self.app.small_button(foot, "Reset", self.reset_flow).pack(side="right")

    def arrow(self, parent, share):
        c = tk.Canvas(parent, bg=PANEL, height=26, highlightthickness=0, bd=0)
        c.pack(fill="x")
        c.create_line(63, 2, 63, 24, fill=BLUE, width=2, arrow="last", arrowshape=(7, 8, 4))
        c.create_text(76, 13, anchor="w", text=f"{share:.0%}", fill="#8cc2ff", font=(FONT, 9))

    def reset_flow(self):
        if messagebox.askyesno("Usual order", "Forget the order learned from runs?",
                               parent=self.win):
            flow_data.reset_flow(self.script)
            self.refresh()

    # ---------- ⋯ menu ----------
    def more_menu(self):
        m = self.menu()
        m.add_command(label="Export script…", command=self.export_script)
        m.add_command(label="Import script…", command=lambda: self.app.import_script(self.win))
        m.add_command(label="Import buttons…", command=self.import_buttons)
        m.add_separator()
        m.add_command(label="Buttons pressed in every script…", command=self.every_dialog)
        m.add_command(label="Button library…", command=self.library_dialog)
        if script_store.priority_order(self.script):
            m.add_separator()
            m.add_command(label="Steps back in the default order",
                          command=lambda: self.change(self.model.reset_order()))
        self.popup(m, self.more_btn)

    def dialog(self, title, w=620, h=520):
        top = tk.Toplevel(self.win)
        top.title(title)
        top.configure(bg=PANEL)
        top.geometry(f"{w}x{h}+{self.win.winfo_rootx() + 160}+{self.win.winfo_rooty() + 80}")
        top.transient(self.win)
        top.bind("<Escape>", lambda _e: top.destroy())
        return top

    def every_dialog(self):
        top = self.dialog("Buttons pressed in every script", 560, 420)
        area = scroll_area(top, PANEL)
        items = self.model.every_entries()
        if not items:
            self.text(area, "None. Use a look's ⋯ menu > Press in every script.", 10,
                      MUTED).pack(anchor="w", padx=14, pady=14)
        for b in items:
            r = tk.Frame(area, bg=PANEL, padx=14, pady=4)
            r.pack(fill="x")
            self.pic(r, b, 130, 34).pack(side="left")
            self.text(r, f"  {b['name']}", 10, FG, True).pack(side="left")
            self.text(r, f"  {b['home']}", 9, MUTED).pack(side="left")
            self.app.small_button(r, "Stop", lambda b=b: (
                top.destroy(), self.change(self.model.set_every(b["id"], False)))).pack(side="right")

    def library_dialog(self):
        top = self.dialog("Button library", 660, 560)
        area = scroll_area(top, PANEL)
        for b in sorted((b for b in flow_data.describe_library(self.script) if not b["action"]),
                        key=lambda b: (b["name"].lower(), b["home"])):
            r = tk.Frame(area, bg=PANEL, padx=14, pady=3)
            r.pack(fill="x")
            self.pic(r, b, 120, 32).pack(side="left")
            self.text(r, f"  {b['name']}", 10, FG, True, width=18, anchor="w").pack(side="left")
            users = self.model.users(b["id"])
            self.text(r, ", ".join(users) or "no script", 9, MUTED).pack(side="left")
            self.app.small_button(r, "Delete", lambda b=b: (top.destroy(), self.delete(b))).pack(
                side="right")

    def delete(self, b):
        users = self.model.users(b["id"])
        if not messagebox.askyesno(
                "Delete button", f"Delete {b['name']} (captured in {b['home']})?\n\n"
                f"Used by: {', '.join(users) or 'no script'}\n\nThe file is moved to the "
                f"{b['home']} folder's _old folder.", parent=self.win):
            return
        self.change(self.model.delete_picture(b), images=True)

    # ---------- Add button ----------
    def add_picker(self, step=None):
        """The picker: capture a new button, or pick one from your other scripts (into `step`
        as another look, if given)."""
        title = "Add a look to " + self.model.step_title(step) if step else "Add a button"
        top = self.dialog(title, 640, 560)
        head = tk.Frame(top, bg=PANEL, padx=16, pady=12)
        head.pack(fill="x")
        self.text(head, title, 12, FG, True).pack(anchor="w")
        search = tk.StringVar()
        entry = tk.Entry(head, textvariable=search, bg=FIELD, fg=FG, insertbackground=FG,
                         relief="flat", font=(FONT, 10), highlightthickness=1,
                         highlightbackground=BLUE, highlightcolor=BLUE)
        entry.pack(fill="x", pady=(10, 0), ipady=5)
        entry.focus_set()
        row = tk.Frame(head, bg=PANEL)
        row.pack(fill="x", pady=(10, 0))
        name = (lambda: self.model.next_look_name(step)) if step else (lambda: self.ask_name())

        def capture():
            n = name()
            if n:
                top.destroy()
                self.capture(self.script, n, step=step)

        def from_file():
            n = name()
            if n:
                top.destroy()
                self.from_file(self.script, n, step=step)

        self.app.button(row, "Capture from the game", BLUE, capture).pack(side="left")
        self.app.small_button(row, "From file…", from_file).pack(side="left", padx=(6, 0))
        self.text(top, "  FROM YOUR OTHER SCRIPTS", 8, MUTED, True).pack(anchor="w", padx=8,
                                                                         pady=(6, 4))
        holder = tk.Frame(top, bg=PANEL)
        holder.pack(fill="both", expand=True, padx=(16, 4), pady=(0, 12))
        area = scroll_area(holder, PANEL)

        def draw(*_):
            for w in area.winfo_children():
                w.destroy()
            items = self.model.addable(search.get())
            if not items:
                self.text(area, "Nothing matches." if search.get().strip() else
                          "Every captured button is in this script.", 10, MUTED).grid(
                    row=0, column=0, sticky="w", pady=8)
            for i, b in enumerate(items):
                tile = tk.Frame(area, bg=DARK, padx=6, pady=5, cursor="hand2")
                tile.grid(row=i // 4, column=i % 4, padx=(0, 8), pady=(0, 8), sticky="nw")
                self.pic(tile, b, self.TILE_W, self.TILE_H).pack()
                self.text(tile, b["name"][:18], 9, FG, True, anchor="w").pack(fill="x", pady=(3, 0))
                used = ", ".join(b["used_in"]) if b["used_in"] else b["home"]
                self.text(tile, ("used in " + used if b["used_in"] else used)[:24], 8, MUTED,
                          anchor="w").pack(fill="x")
                self.clickable(tile, lambda b=b: pick(b))

        def pick(b):
            top.destroy()
            what = self.model.add(b["id"], step)
            self.open_key = step or script_store.group_key(
                b["name"], script_store.step_map(self.script))
            self.change(what)
            if self.open_key in self.rows:
                self.win.after_idle(lambda: self.list.show(self.rows[self.open_key]))

        search.trace_add("write", draw)
        draw()

    def ask_name(self):
        name = simpledialog.askstring(
            "New button", "Name for the new button (e.g. go, confirm, try again):",
            parent=self.win)
        name = (name or "").strip()
        if name and (BAD_CHARS & set(name) or name.startswith(".")):
            messagebox.showerror("New button", 'A name can\'t contain \\ / : * ? " < > |',
                                 parent=self.win)
            return None
        if name and (script_store.script_dir(self.script) / f"{name}.png").exists():
            messagebox.showerror("New button", f"{name} is already in this script's folder - "
                                 "pick another name.", parent=self.win)
            return None
        return name or None

    # ---------- pictures: capture / from file ----------
    def confirm_replace(self, home, name):
        users = self.model.users(f"{home}/{name}")
        return messagebox.askyesno(
            "Replace picture", f"Replace the picture of {name}?\n\nUsed by: "
            f"{', '.join(users) or 'no script'}", parent=self.win)

    def capture(self, home, name, step=None, replace=False):
        if replace and not self.confirm_replace(home, name):
            return
        if not messagebox.askokcancel(
                "Capture from the game", "Open the screen with this button in the game first.\n\n"
                "After OK, a capture opens: drag a box around the button, then press Enter "
                "(C cancels).", parent=self.win):
            return

        def done():
            if not self.win.winfo_exists():
                return
            saved = (script_store.script_dir(home) / f"{name}.png").exists()
            if replace or not saved:
                self.refresh(images=True)
                return
            self.open_key = step or script_store.group_key(name, script_store.step_map(self.script))
            self.change(self.model.picked(home, name, step), images=True)

        self.app.grab_image(home, name, done)

    def from_file(self, home, name, step=None, replace=False):
        path = filedialog.askopenfilename(
            parent=self.win, title=f"Picture for {name}",
            filetypes=[("Images", "*.png *.jpg *.jpeg *.webp *.bmp")])
        if not path or (replace and not self.confirm_replace(home, name)):
            return
        img = app_config.cv2.imread(path, app_config.cv2.IMREAD_UNCHANGED)
        if img is None:
            messagebox.showerror("From file", "Couldn't read that image.", parent=self.win)
            return
        _, region = gamewin.find_window()
        width = region[2] if region else 2405   # assume it was cut at the game's current size
        script_store.save_image(home, name, img, width)
        self.app.log(f"Saved {name}.png (from {Path(path).name}, window width {width})", "good")
        if replace:
            self.refresh(images=True)
            return
        self.open_key = step or script_store.group_key(name, script_store.step_map(self.script))
        self.change(self.model.picked(home, name, step), images=True)

    # ---------- sharing ----------
    def export_script(self):
        path = filedialog.asksaveasfilename(
            parent=self.win, title="Export script", defaultextension=script_share.SHARE_EXT,
            initialfile=f"{self.script}{script_share.SHARE_EXT}",
            filetypes=[("TACMonkey script", f"*{script_share.SHARE_EXT}")])
        if not path:
            return
        try:
            count, renamed, missing = script_share.export_script(self.script, path)
        except (script_share.ShareError, OSError) as e:
            messagebox.showerror("Export script", str(e), parent=self.win)
            return
        notes = [f"{count} button images"]
        if renamed:
            notes.append("renamed (same name in two folders): " +
                         ", ".join(f"{a} -> {b}" for a, b in renamed.items()))
        if missing:
            notes.append("missing on disk, left out: " + ", ".join(missing))
        self.app.log(f"Exported '{self.script}' to {Path(path).name}: " + "; ".join(notes), "good")
        messagebox.showinfo("Export script", f"Saved {Path(path).name}.\n\n" + "\n".join(notes) +
                            "\n\nSend that one file. Your friend opens it with Import script.",
                            parent=self.win)

    def import_buttons(self):
        if self.app.import_from(self.win):
            self.refresh(images=True)
