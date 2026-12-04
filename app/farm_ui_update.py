"""Updates: the check against GitHub's latest release, the bar that offers it, the download
(checked against SHA256SUMS.txt) and handing over to the setup.
"""

import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox

import live_data
import updater
from ui_theme import BLUE, DARK, FG, FONT, MUTED, PANEL


class UpdateBar:
    # ---------- updates ----------
    def build_update_bar(self):
        """The 'new version available' strip at the top; packed only when there is one."""
        bar = tk.Frame(self.root, bg=BLUE, padx=14, pady=8)
        self.update_text = tk.Label(bar, bg=BLUE, fg=DARK, font=(FONT, 10, "bold"), anchor="w",
                                    justify="left", wraplength=260)
        self.update_text.pack(side="left", fill="x", expand=True)
        self.update_buttons_ = []
        for text, command in (("Later", self.hide_update), ("What's new", self.update_notes),
                              ("Update", self.do_update)):
            b = tk.Button(bar, text=text, command=command, bg=DARK, fg=FG, activebackground=PANEL,
                          activeforeground=FG, disabledforeground=MUTED, relief="flat", bd=0,
                          font=(FONT, 9, "bold" if text == "Update" else "normal"), padx=8, pady=3,
                          cursor="hand2")
            b.color = DARK
            b.pack(side="right", padx=(6, 0))
            self.update_buttons_.append(b)
        self.update_btn = self.update_buttons_[-1]
        self.update_bar = bar

    def check_for_updates(self, manual=True):
        """Ask GitHub for a newer release on a worker thread; the answer comes back via poll."""
        if self.update_busy:
            return
        if manual:
            self.log("Checking for updates...", "muted")

        def job():
            try:
                self.q.put(("update", updater.latest(), manual))
            except updater.UpdateError as e:
                self.q.put(("update_error", str(e), manual))
            except Exception as e:
                self.q.put(("update_error", f"{e!r}", manual))
            try:   # the box events everyone gets (published from the Dev page)
                self.q.put(("live", live_data.fetch(), manual))
            except Exception as e:
                self.q.put(("live_error", str(e), manual))

        threading.Thread(target=job, daemon=True).start()

    def show_update(self, info):
        self.update_info = info
        self.update_text.config(text=f"TACMonkey {info['version']} is available")
        self.enable(self.update_btn, True)
        if not self.update_bar.winfo_ismapped():
            self.update_bar.pack(fill="x", before=self.body)
        self.log(f"Update available: TACMonkey {info['version']}.", "info")

    def hide_update(self):
        if not self.update_busy:
            self.update_bar.pack_forget()

    def update_notes(self):
        webbrowser.open(self.update_info["page"] if self.update_info else updater.PAGE)

    def do_update(self):
        info = self.update_info
        if not info or self.update_busy:
            return
        if not updater.can_self_update():
            self.log("This copy runs from source - get the new version from the Releases page.",
                     "info")
            webbrowser.open(info["page"])
            return
        if self.running() or self.genesis_running():
            messagebox.showinfo("Update", "Stop the farm first, then press Update.",
                                parent=self.root)
            return
        self.update_busy = True
        self.enable(self.update_btn, False)
        size = info["setup"]["size"] / 1e6
        self.update_text.config(text=f"Downloading TACMonkey {info['version']} ({size:.0f} MB)...")
        self.log(f"Downloading {info['setup']['name']} from GitHub ({size:.0f} MB)...", "muted")
        shown = [-1]

        def progress(done):
            pct = int(done * 100)
            if pct != shown[0]:
                shown[0] = pct
                self.q.put(("update_progress", pct))

        def job():
            try:
                self.q.put(("update_ready", updater.download(info, progress)))
            except updater.UpdateError as e:
                self.q.put(("update_failed", str(e)))
            except Exception as e:
                self.q.put(("update_failed", f"{e!r}"))

        threading.Thread(target=job, daemon=True).start()

    def update_ready(self, setup):
        self.update_busy = False
        self.log("Download checked (SHA-256 matches the release).", "good")
        self.update_text.config(text=f"TACMonkey {self.update_info['version']} is ready to install.")
        self.enable(self.update_btn, True)
        game = ("If the game is open, close it too, so the mod can be updated." if
                updater.mod_changes(self.update_info) else
                "The in-game mod stays the same, so the game can stay open.")
        if not messagebox.askyesno(
                "Update", f"TACMonkey will close and the setup will update it to "
                f"{self.update_info['version']}, then open it again.\n\n{game}\n\nWindows may "
                "say it protected your PC - choose More info > Run anyway.\n\nUpdate now?",
                parent=self.root):
            return
        try:
            updater.launch(setup)
        except OSError as e:
            self.log(f"Couldn't start the setup: {e}", "bad")
            return
        self.close()

    def update_failed(self, text):
        self.update_busy = False
        self.log(f"Update failed: {text}", "bad")
        self.update_text.config(text="The update didn't download. Try again, or use What's new "
                                     "to get it from the Releases page.")
        self.enable(self.update_btn, True)
