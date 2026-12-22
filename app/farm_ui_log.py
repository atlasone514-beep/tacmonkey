"""The log panel: the window's log (coloured lines), its pop-out window, copy / save / folder,
and the day files in logs/ (what the window showed, timed).
"""

import os
import re
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog

import app_config
from texts import t
from ui_theme import BG, DARK, FG, FIELD, FONT, MUTED

LOG_DIR = app_config.APP_DIR / "logs"   # the log, one file a day (what the window showed, timed)
LOG_KEEP_DAYS = 14
LOG_LINES = 2000                  # kept in the window (older lines drop off; the files keep them)


class LogPanel:
    def build_log(self, parent):
        wrap = tk.Frame(parent, bg=BG)
        wrap.pack(side="bottom", fill="x")
        head = tk.Frame(wrap, bg=BG)
        head.pack(fill="x", padx=14, pady=(10, 4))
        self.label(head, "LOG", size=8, color=MUTED).pack(side="left")
        clear = self.label(head, "clear", size=8, color=MUTED, cursor="hand2")
        clear.pack(side="right")
        clear.bind("<Button-1>", lambda _: self.log_clear())
        self.log_clear_link = clear
        self.log_sep = self.label(head, "·", size=8, color=MUTED, key=False)
        self.log_sep.pack(side="right", padx=6)
        self.log_pop_link = self.label(head, "pop out", size=8, color=MUTED, cursor="hand2")
        self.log_pop_link.pack(side="right")
        self.log_pop_link.bind("<Button-1>", lambda _: self.log_pop_out())
        self.log_away = self.label(head, "in its own window", size=8, color=MUTED)
        self.log_dock_link = self.label(head, "dock", size=8, color=MUTED, cursor="hand2")
        self.log_dock_link.bind("<Button-1>", lambda _: self.log_dock())
        box = tk.Frame(wrap, bg=DARK)
        box.pack(fill="x", padx=12)
        self.log_body = box
        scroll = tk.Scrollbar(box)
        scroll.pack(side="right", fill="y")
        self.log_box = tk.Text(box, bg=DARK, fg=FG, relief="flat", bd=0, wrap="word",
                               font=("Consolas", 9), padx=10, pady=8, height=8,
                               yscrollcommand=scroll.set, insertbackground=FG)
        self.log_box.pack(side="left", fill="both", expand=True)
        scroll.config(command=self.log_box.yview)
        self.log_tags(self.log_box)
        self.log_win = None        # the popped-out log window, while it's open
        self.log_win_text = None
        self.log_on_top = tk.BooleanVar(value=True)
        self.log_geom = None       # its size and place, remembered
        self.log_tidy()

    def log_tags(self, box):
        for tag, color in self.LOG_COLORS:
            box.tag_config(tag, foreground=color)

    def log_boxes(self):
        return [b for b in (self.log_box, self.log_win_text) if b is not None]

    def log_clear(self):
        for b in self.log_boxes():
            b.delete("1.0", "end")

    def log_pop_out(self):
        """The log in a window of its own (resizable, can stay on top of the game). The docked
        log keeps filling underneath, hidden, and comes back when the window is closed."""
        if self.log_win is not None:
            self.log_win.lift()
            return
        win = tk.Toplevel(self.root, bg=BG)
        win.title("TACMonkey log")
        win.minsize(420, 220)
        win.geometry(self.log_geom or "640x520")
        win.attributes("-topmost", self.log_on_top.get())
        bar = tk.Frame(win, bg=BG)
        bar.pack(fill="x", padx=10, pady=(8, 6))
        tk.Checkbutton(bar, text=t(self.auto_key("On top"), "On top"), variable=self.log_on_top,
                       command=lambda: win.attributes("-topmost", self.log_on_top.get()),
                       bg=BG, fg=FG, selectcolor=FIELD, activebackground=BG, activeforeground=FG,
                       font=(FONT, 9), highlightthickness=0, bd=0).pack(side="left")
        for text, cmd in (("Copy all", self.log_copy), ("Save...", self.log_save),
                          ("Clear", self.log_clear), ("Logs folder", self.log_folder)):
            self.small_button(bar, text, cmd).pack(side="left", padx=(8, 0))
        box = tk.Frame(win, bg=DARK)
        box.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        scroll = tk.Scrollbar(box)
        scroll.pack(side="right", fill="y")
        text = tk.Text(box, bg=DARK, fg=FG, relief="flat", bd=0, wrap="word",
                       font=("Consolas", 9), padx=10, pady=8, yscrollcommand=scroll.set,
                       insertbackground=FG)
        text.pack(side="left", fill="both", expand=True)
        scroll.config(command=text.yview)
        self.log_tags(text)
        # what the log already says, with its colours
        tags = []
        for kind, value, _ in self.log_box.dump("1.0", "end-1c", text=True, tag=True):
            if kind == "tagon":
                tags.append(value)
            elif kind == "tagoff" and value in tags:
                tags.remove(value)
            elif kind == "text":
                text.insert("end", value, tuple(x for x in tags if x != "sel"))
        text.see("end")
        text.bind("<Key>", self.log_read_only)
        self.log_win, self.log_win_text = win, text
        win.protocol("WM_DELETE_WINDOW", self.log_dock)
        self.log_body.pack_forget()
        for w in (self.log_pop_link, self.log_sep, self.log_clear_link):
            w.pack_forget()
        self.log_dock_link.pack(side="right")
        self.log_sep.pack(side="right", padx=6)
        self.log_away.pack(side="right")

    def log_dock(self):
        if self.log_win is None:
            return
        try:
            self.log_geom = self.log_win.geometry()
            self.log_win.destroy()
        except tk.TclError:
            pass
        self.log_win = self.log_win_text = None
        for w in (self.log_dock_link, self.log_sep, self.log_away):
            w.pack_forget()
        self.log_clear_link.pack(side="right")
        self.log_sep.pack(side="right", padx=6)
        self.log_pop_link.pack(side="right")
        self.log_body.pack(fill="x", padx=12)
        self.log_box.see("end")

    @staticmethod
    def log_read_only(e):
        # selecting, copying and moving around work; typing doesn't change the log
        key = e.keysym.lower()
        if e.state & 0x4 and key == "a":
            e.widget.tag_add("sel", "1.0", "end-1c")
            return "break"
        if e.state & 0x4 and key == "c":
            return None
        if e.keysym in ("Up", "Down", "Left", "Right", "Prior", "Next", "Home", "End"):
            return None
        return "break"

    def log_copy(self):
        box = self.log_win_text or self.log_box
        self.root.clipboard_clear()
        self.root.clipboard_append(box.get("1.0", "end-1c"))
        self.log("Log copied to the clipboard", "muted")

    def log_save(self):
        box = self.log_win_text or self.log_box
        path = filedialog.asksaveasfilename(
            parent=self.log_win or self.root, defaultextension=".txt",
            initialfile=f"TACMonkey log {time.strftime('%Y-%m-%d %H%M')}.txt",
            filetypes=[("Text", "*.txt")])
        if not path:
            return
        try:
            Path(path).write_text(box.get("1.0", "end-1c"), encoding="utf-8")
            self.log(f"Log saved to {Path(path).name}", "good")
        except OSError as e:
            self.log(f"Couldn't save the log: {e}", "bad")

    def log_folder(self):
        try:
            LOG_DIR.mkdir(exist_ok=True)
            os.startfile(LOG_DIR)
        except OSError as e:
            self.log(f"Couldn't open the logs folder: {e}", "bad")

    @staticmethod
    def log_tidy():
        """Day files older than LOG_KEEP_DAYS removed."""
        try:
            cutoff = time.time() - LOG_KEEP_DAYS * 86400
            for f in LOG_DIR.glob("*.txt"):
                if f.stat().st_mtime < cutoff:
                    f.unlink()
        except OSError:
            pass

    @staticmethod
    def log_file(text):
        try:
            LOG_DIR.mkdir(exist_ok=True)
            with (LOG_DIR / f"{time.strftime('%Y-%m-%d')}.txt").open("a", encoding="utf-8") as f:
                own = re.match(r"\d\d:\d\d:\d\d \S", str(text))   # a farm's line has its time already
                f.write(f"{text}\n" if own else f"{time.strftime('%H:%M:%S')} {text}\n")
        except OSError:
            pass

    # ---------- helpers ----------
    def log(self, text, tag=None):
        if tag is None:
            low = text.lower()
            tag = ("warn" if "covered" in low or "nothing recognised" in low or "paused" in low
                   or "stuck" in low
                   else "good" if "runs completed" in low or "reached" in low
                   else "info" if "act finished" in low else None)
        m = re.search(r"\((\d+) Alchemy Drops used this session(?:, (\d+) left)?\)", text)
        if m and hasattr(self, "leaf_session"):
            self.leaf_session.config(text=f"{m.group(1)} used" +
                                     (f" · {m.group(2)} left" if m.group(2) else ""))
        self.log_file(text)
        for box in self.log_boxes():
            # follows the newest line unless it's been scrolled up to read something
            at_end = box.yview()[1] >= 0.999
            box.insert("end", text + "\n", tag or ())
            if int(box.index("end-1c").split(".")[0]) > LOG_LINES:
                box.delete("1.0", f"{LOG_LINES // 4}.0")
            if at_end:
                box.see("end")
