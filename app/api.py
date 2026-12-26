"""The 2.0 window's Python side: the only thing the pages in app/web call (docs/2.0-plan.md §4).

pywebview exposes an Api object to the page as window.pywebview.api; web_bridge.py serves the
same object over HTTP for a browser (tests, no WebView2). Every method takes and returns plain
JSON values. Farms run one at a time on a worker thread (Runner); the page asks poll(seq) a few
times a second for what happened since (log lines, status, the queue's progress), never one
call per line.

The queue (the My Day page, 2.5) is a list of tasks saved in ui_settings.json "queue": Daily,
Box events, Ex Genesis, VCR, shop scan, the Shops wish list, a script. It runs unattended
(unattended.py): a task that fails or would wait for the player is marked stopped with its
reason, the game goes home and the queue goes on; each task has a time limit; the daily reset is
waited out. Stop (F9) ends the whole queue.
"""
import base64
import collections
import ctypes
import itertools
import os
import json
import re
import threading
import time
import uuid

import app_config
import box_farm
import chores
import day_report
import genesis_farm
import guard
import item_goal
import live_data
import script_store
import shop_model
import stats
import unattended
import web_models
from web_dev import DevMixin
from web_editor import EditorMixin
from party import KEEP
from web_models import Box, Daily, Settings, fmt_wait, leaf_settings

# The My Day page's task queue (2.5; held out of 2.0-2.4): off hides the page and every
# "Add to queue", and queue_start / queue_retry do nothing.
QUEUE = True
LOG_DIR = app_config.APP_DIR / "logs"
DAY_FILE = app_config.APP_DIR / "my_day.json"   # 2.7.2: how today's tasks went, kept when closed
KEEP_EVENTS = 600
TASK_NAMES = {"daily": "Daily stages", "box": "Box events", "ex": "Ex Genesis",
              "shops": "Shop scan", "wishlist": "Shops wish list",   # 2.5.3: VCR is gone
              "script": "Script", "chore": "Chore"}
GAME_AGAIN = 2       # 2.9: how often one task is taken up again after the game closed in it
DAY_NAME = "My day"
END_ACTIONS = {"idle": "Stay where it is", "home": "Go to the home screen"}
POPUPS = [("Peddler Shop", "View Later"), ("Vision Clear Reward", "OK"),
          ("Login Bonus", "Close"), ("Level Up", "Close")]


STAMPED = re.compile(r"^\d\d:\d\d:\d\d (?=\S)")


def now_hm(ts=None):
    return time.strftime("%H:%M:%S", time.localtime(ts or time.time()))


def tag_of(text):
    low = text.lower()
    if "error" in low or "couldn't" in low or "given up" in low or "stopped" in low:
        return "bad"
    if "paused" in low or "stuck" in low or "covered" in low:
        return "warn"
    if "finished" in low or "cleared" in low or "reached" in low or "done" in low:
        return "good"
    return None


def done_tag(reason):
    """The colour of a job's last line: finished green, finished with trouble yellow."""
    low = str(reason).lower()
    if low.startswith("finished"):
        return "warn" if ("stopped" in low or "gave up" in low or "skipped" in low
                         or "used up" in low) else "good"
    return tag_of(low) or "muted"


def outcome(reason):
    """How a job ended, as a code for the stats file (never its sentence)."""
    text = str(reason)
    return ("leaf_limit" if text.lower().startswith("leaf limit") else
            "lost" if "lost a battle" in text.lower() else
            "you" if text == "Stopped." or text.startswith("Stopped (") else
            "failed" if FAILED_WORDS.search(text) else "done")


def stats_begin(kind, title, day=False):
    """2.9: a job's session in the stats file. A chore's name is the player's own: left out."""
    import gamewin
    stats.begin(kind, job=None if kind == "chore" else title, day=day)
    if stats.REAL:
        gamewin.mod_status()     # (notes the mod's version)


FAILED_WORDS = re.compile(r"\berror\b|given up|couldn't|can't|needs", re.I)


class Failed(Exception):
    """A task that ended without doing its job (the queue marks it stopped and goes on)."""


def keep_awake(on):
    """2.8: Windows doesn't put the PC to sleep while something runs (the screen may still go
    off). Counts for the thread that asks, until it says otherwise or ends."""
    try:
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(
            ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
    except (AttributeError, OSError):
        pass


# ---------- one farm at a time ----------
class Runner:
    """Runs one job on a worker thread. Events (log lines, status, done) go into a numbered
    list the page reads with since(seq)."""

    def __init__(self, on_done=None, on_stats=None):
        self.on_stats = on_stats or (lambda: None)   # 2.9: a session's stats are written: send them
        self.events = collections.deque(maxlen=KEEP_EVENTS)
        self.seq = itertools.count(1)
        self.lock = threading.Lock()
        self.worker = None
        self.stop = threading.Event()
        self.pause = threading.Event()
        self.name, self.kind, self.status = None, None, ""
        self.started = None
        self.runs = 0
        self.on_done = on_done
        self.last = 0

    # events
    def put(self, kind, **data):
        with self.lock:
            n = next(self.seq)
            self.events.append({"seq": n, "kind": kind, "t": time.time(), **data})
            self.last = n

    def log(self, text, tag=None):
        text = STAMPED.sub("", str(text), count=1)   # 2.7.2: the script farm stamps its own lines
        self.put("log", text=text, tag=tag or tag_of(text))
        try:
            LOG_DIR.mkdir(exist_ok=True)
            with (LOG_DIR / f"{time.strftime('%Y-%m-%d')}.txt").open("a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')} {text}\n")
        except OSError:
            pass

    def since(self, seq):
        with self.lock:
            return [e for e in self.events if e["seq"] > seq]

    def messages(self, n=40):
        """The newest log lines worth showing in a page's messages column."""
        with self.lock:
            lines = [e for e in self.events if e["kind"] == "log"]
        return lines[-n:][::-1]

    # state
    def busy(self):
        return self.worker is not None and self.worker.is_alive()

    def state(self):
        if not self.busy():
            return "idle"
        if self.stop.is_set():
            return "stopping"
        return "paused" if self.pause.is_set() else "live"

    def set_status(self, text):
        self.status = str(text)
        self.put("status", text=self.status)

    def start(self, kind, name, work, keys=True):
        """work(ctx) returns why it ended. False if something is running already."""
        if self.busy():
            return False
        self.stop, self.pause = threading.Event(), threading.Event()
        self.kind, self.name, self.started, self.runs = kind, name, time.time(), 0
        self.status = ""
        self.log(f"--- {name} ---", "muted")
        self.put("start", name=name, job=kind)

        def job():
            keep_awake(True)
            how = cause = None
            if kind != "queue":     # (each task of My Day is a session of its own: _q_run)
                stats_begin(kind, name)
            try:
                reason = work(self)
            except Exception as e:
                if type(e).__name__ == "Stop":
                    reason = "Stopped."
                elif isinstance(e, Failed):   # it said why it couldn't: not a crash for errors.log
                    reason, how = str(e), "failed"
                else:
                    how, cause = "error", stats.where(e)
                    saved = app_config.log_error(name)
                    reason = f"{name} error: {e!r}"
                    self.log(reason + (f" (details saved in {saved})" if saved else ""), "bad")
            finally:
                keep_awake(False)
            if kind != "queue":
                stats.end(how or ("you" if self.stop.is_set() else outcome(reason)), cause=cause,
                          runs=self.runs)
            self.on_stats()
            self.log(f"{name}: {reason}", done_tag(reason))
            self.put("done", name=name, reason=str(reason))
            if self.on_done:
                self.on_done(name, str(reason))

        self.worker = threading.Thread(target=job, daemon=True)
        self.worker.start()
        if keys:   # F8 / F9 for farms that don't watch the keys themselves (farm.run does)
            threading.Thread(target=self.watch_keys, args=(self.worker,), daemon=True).start()
        return True

    def watch_keys(self, worker):
        try:
            import gamewin
        except Exception:
            return
        prev = (True, True)   # a key held at Start doesn't count
        while worker.is_alive():
            vk = gamewin.hotkeys()
            keys = (gamewin.key_down(vk[0]), gamewin.key_down(vk[1]))
            if keys[0] and not prev[0]:
                self.toggle_pause()
            if keys[1] and not prev[1]:
                self.halt()
            prev = keys
            time.sleep(0.1)

    def toggle_pause(self):
        if not self.busy():
            return
        if self.pause.is_set():
            self.pause.clear()
            self.log("Continued", "info")
        else:
            self.pause.set()
            self.log("Paused", "warn")
        self.put("state", state=self.state())

    def halt(self):
        if self.busy() and not self.stop.is_set():
            self.stop.set()
            self.pause.clear()
            self.log("Stop pressed", "bad")
            self.put("state", state=self.state())


# ---------- pictures ----------
_pics = {}


def png_url(img, size=None):
    """A numpy picture as a data: URL (PNG), or None."""
    if img is None:
        return None
    try:
        cv2 = app_config.cv2
        if size:
            h, w = img.shape[:2]
            k = min(1.0, size / max(h, w))
            if k < 1:
                img = cv2.resize(img, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".png", img)
        return "data:image/png;base64," + base64.b64encode(buf.tobytes()).decode() if ok else None
    except Exception:
        return None


def file_url(path, size=None):
    """A picture file as a data: URL, shrunk to size px (cached: portraits repeat a lot)."""
    key = f"{path}|{size}"
    if key not in _pics:
        try:
            if size:
                cv2 = app_config.cv2
                img = cv2.imdecode(app_config.np.frombuffer(path.read_bytes(), "uint8"),
                                   cv2.IMREAD_COLOR)
                h, w = img.shape[:2]
                img = cv2.resize(img, (size, int(h * size / w)), interpolation=cv2.INTER_AREA)
                ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 82])
                _pics[key] = ("data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode()
                              if ok else None)
            else:
                _pics[key] = ("data:image/png;base64,"
                              + base64.b64encode(path.read_bytes()).decode())
        except Exception:
            _pics[key] = None
    return _pics[key]


# ---------- the API ----------

def recycle(path):
    """Move a file or folder to the Recycle Bin (Windows' own delete, undoable)."""
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
                    ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                    ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 4, 0x10, 0x40, 0x400
    op = SHFILEOPSTRUCTW(None, FO_DELETE, str(os.path.abspath(path)) + "\0", None,
                         FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI,
                         False, None, None)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc or op.fAnyOperationsAborted or os.path.exists(path):
        raise OSError(f"the Recycle Bin refused it (code {rc})")

class Api(EditorMixin, DevMixin):
    def __init__(self, settings=None):
        self._s = settings or Settings()
        self._box = Box(self._s)
        self._daily = Daily(self._s)
        self._shops = shop_model.load()
        self._runner = Runner(on_done=self._job_done, on_stats=self._send_stats)
        self._q_state = {}       # task id -> {"st", "start", "end", "note", "runs"}
        self._q_running = False
        self._q_started = None
        self._q_day = box_farm.game_day()   # the game day _q_state is about
        self._day_load()
        self._q_report = None    # 2.5: the last end report (day_report), read from disk once
        self._rec = None         # 2.5: the chore being recorded (chores.Recording), till saved
        self._rec_live = False   # still recording (the player is playing)
        self._rec_here = False   # the recording started on the screen showing, not on home
        self._rec_into = None    # Record more: the chore the new steps go on the end of
        self._ask = None         # a chore's first try: the press it's asking about, or None
        self._ask_got = threading.Event()
        self._ask_yes = False
        self._ask_choices = None  # a failed step: what may be done (Retry / Skip / Stop), or None
        self._window = None      # the pywebview window, when there is one
        self._lib = None
        self._queue_defaults()
        if not self._s.get("finish_asked"):   # 2.8: off unless you turn it on (the old window's
            self._s["finish_asked"] = True    # default was on, and it came along)
            self._s["finish_home"] = False
        # updates: {"version", "page", "pct", "busy", "ready", "error"} once a newer release is found
        self._update = None
        self._update_info = None
        self._update_setup = None
        self._launch_after = None   # a program to start once the window has closed
        if settings is None:   # the real window (not tests): GitHub's latest release + box events
            threading.Thread(target=self._startup_checks, daemon=True).start()
            self._send_stats(wait=stats.FIRST_UPLOAD)    # what an earlier day couldn't send

    # ----- shared -----
    def _send_stats(self, wait=0):
        """2.9: upload the farm stats, unless Settings says no."""
        stats.upload_soon(lambda: self._s.flag("share_stats", True), self._runner.log, wait)

    def _job_done(self, name, reason):
        if self._s.flag("notify_done", True) and not self._q_running:
            try:
                import notify
                notify.notify(f"{name} finished", reason)
            except Exception:
                pass

    def poll(self, seq=0):
        """What happened since seq, and the runner's state, for the page (a few times a second)."""
        r = self._runner
        return {"events": r.since(int(seq or 0)), "seq": r.last, "state": r.state(),
                "job": r.name if r.busy() else None, "kind": r.kind if r.busy() else None,
                "status": r.status, "runs": r.runs,
                "elapsed": int(time.time() - r.started) if r.busy() and r.started else 0,
                "queue": self._q_running, "foot": self._foot(), "task": self._task_now(),
                "update": self._update, "keys": self._keys()}

    @staticmethod
    def _keys():
        try:
            import gamewin
            return list(gamewin.hotkey_names())
        except Exception:
            return ["F8", "F9"]

    # ----- updates and the old window -----
    def _startup_checks(self):
        time.sleep(1.5)
        if self._s.flag("check_updates", True):
            self.update_check(manual=False)
        try:   # the box events everyone gets (published from the Dev page), as the 1.9 window does
            data = live_data.fetch()
            self._box.reload(data)
            self._runner.put("box", events=len(data.get("events", {})))
        except Exception:
            pass

    def update_check(self, manual=True):
        """Ask GitHub for a newer release. Returns {"version"...} or {"none": True} / {"error"}."""
        import updater
        try:
            info = updater.latest()
        except Exception as e:
            if manual:
                self._runner.log(f"Update check failed: {e}", "bad")
            return {"error": str(e)}
        if not info:
            if manual:
                self._runner.log(f"TACMonkey {app_config.VERSION} is the latest version.", "good")
            return {"none": True}
        self._update_info = info
        if not (self._update and self._update.get("version") == info["version"]):
            self._update = {"version": info["version"], "page": info["page"], "pct": None,
                            "busy": False, "ready": False, "error": None}
            self._runner.log(f"Update available: TACMonkey {info['version']}.", "info")
        return dict(self._update)

    def update_start(self):
        """Download the new setup (checked against the release's SHA256SUMS.txt)."""
        import updater
        info, u = self._update_info, self._update
        if not info or not u or u["busy"]:
            return False
        if not updater.can_self_update():
            self.open_url(info["page"])
            self._runner.log("This copy runs from source - get the new version from the "
                             "Releases page.", "info")
            return False
        if self._runner.busy():
            return "busy"
        u.update(busy=True, pct=0, error=None)
        size = info["setup"]["size"] / 1e6
        self._runner.log(f"Downloading {info['setup']['name']} from GitHub ({size:.0f} MB)...")

        def progress(done):
            u["pct"] = int(done * 100)

        def job():
            try:
                self._update_setup = updater.download(info, progress)
                u.update(busy=False, ready=True, pct=100)
                self._runner.log("Download checked (SHA-256 matches the release).", "good")
            except Exception as e:
                u.update(busy=False, error=str(e))
                self._runner.log(f"Update failed: {e}", "bad")
        threading.Thread(target=job, daemon=True).start()
        return True

    def update_install(self):
        """Close TACMonkey and run the downloaded setup (it opens TACMonkey again)."""
        import updater
        if not self._update_setup or self._runner.busy():
            return False
        self._launch_after = ("setup", self._update_setup)
        self._close_window()
        return True

    def update_mod_changes(self):
        import updater
        return bool(self._update_info and updater.mod_changes(self._update_info))

    def open_url(self, url):
        import webbrowser
        if isinstance(url, str) and url.startswith("https://"):
            webbrowser.open(url)
        return True

    def open_classic(self):
        """Close this window and open the 1.9 window (TACMonkey.exe --classic)."""
        if self._runner.busy():
            return False
        self._launch_after = ("classic", None)
        self._close_window()
        return True

    def _close_window(self):
        if self._window is not None:
            threading.Timer(0.3, self._window.destroy).start()

    def _after_close(self):
        """After the window closed: start the setup or the old window, if asked for."""
        import subprocess
        import sys
        what, arg = self._launch_after or (None, None)
        if what == "setup":
            import updater
            updater.launch(arg)
        elif what == "classic":
            try:
                if getattr(sys, "frozen", False):
                    subprocess.Popen([sys.executable, "--classic"], cwd=str(app_config.APP_DIR))
                else:
                    exe = sys.executable.replace("python.exe", "pythonw.exe")
                    subprocess.Popen([exe, str(app_config.RES_DIR / "farm_ui.pyw"), "--classic"],
                                     cwd=str(app_config.RES_DIR))
            except OSError:   # (blocked by an antivirus, say)
                app_config.log_error("TACMonkey, starting the old window")
                raise

    def _task_now(self):
        """The queue task running now and how long it has run, for the Today page's clock."""
        for tid, st in self._q_state.items():
            if st.get("st") == "run" and st.get("start"):
                return {"id": tid, "elapsed": int(time.time() - st["start"])}
        return None

    def pause(self):
        self._runner.toggle_pause()
        return self._runner.state()

    def stop(self):
        self._runner.halt()
        return self._runner.state()

    def info(self):
        return {"version": app_config.VERSION, "mod": app_config.MOD_VERSION,
                "dev": live_data.DEV_FILE.exists(),
                "icon": file_url(app_config.RES_DIR / "icon.png"),
                "queue": QUEUE, "page": self._s.get("web_page") or ("today" if QUEUE else "scripts"),
                "day": self._day_name()}

    def set_page(self, page):
        self._s["web_page"] = page
        self._s.save()
        return True

    def _foot(self):
        st = [v["st"] for v in self._q_state.values()]
        return {"done": st.count("done"), "out": st.count("out"), "run": st.count("run"),
                "later": len([t for t in self.queue_tasks() if t.get("on")]) - len(st)
                + st.count("later")}

    # 2.7.2: My Day's progress stays for the game's day, also when TACMonkey is opened again
    def _day_load(self):
        try:
            d = json.loads(DAY_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(d, dict) or d.get("day") != self._q_day or \
                not isinstance(d.get("tasks"), dict):
            return
        num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        for tid, st in d["tasks"].items():
            if not isinstance(st, dict) or st.get("st") not in ("run", "done", "out", "stopped"):
                continue                     # still to go: as the page shows any task
            st = {**st, "start": num(st.get("start")), "end": num(st.get("end"))}
            if st["st"] == "run":            # closed in the middle of it
                st.update(st="stopped", why="you", note="TACMonkey was closed",
                          end=num(d.get("at")) or st["start"])
            self._q_state[tid] = st
        self._q_started = num(d.get("started"))

    def _day_save(self):
        self._q_day = box_farm.game_day()
        tmp = DAY_FILE.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps({"day": self._q_day, "at": time.time(),
                                       "started": self._q_started, "tasks": self._q_state},
                                      ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(DAY_FILE)
        except (OSError, TypeError, ValueError):
            pass

    def _day_roll(self):
        """A new game day with nothing running: today hasn't been started."""
        if self._q_day != box_farm.game_day() and not self._q_running and not self._runner.busy():
            self._q_day, self._q_state, self._q_started = box_farm.game_day(), {}, None

    # ----- queue (Today) -----
    def _queue_defaults(self):
        q = self._s.get("queue")
        if isinstance(q, dict) and isinstance(q.get("tasks"), list):
            if q.get("v", 1) < 2:
                # 2.5: a queue saved while the page was still hidden (2.0-2.4) gets the new
                # defaults: the new name, the wish list (off), and home when it's all done
                if q.get("name") in (None, "", "Morning routine"):
                    q["name"] = DAY_NAME
                if q.get("end", "idle") == "idle":
                    q["end"] = "home"
                ts = q["tasks"]
                if not any(isinstance(t, dict) and t.get("kind") == "wishlist" for t in ts):
                    at = next((n + 1 for n, t in enumerate(ts)
                               if isinstance(t, dict) and t.get("kind") == "shops"), len(ts))
                    ts.insert(at, {"id": "wishlist", "kind": "wishlist", "on": False})
                q["v"] = 2
            if q.get("v", 1) < 3:
                # 2.5.1: Daily lives in My Day (its own page is gone): the task is always there
                if not any(isinstance(t, dict) and t.get("kind") == "daily" for t in q["tasks"]):
                    q["tasks"].insert(0, {"id": "daily", "kind": "daily", "on": False})
                q["v"] = 3
            if q.get("v", 1) < 4:
                # 2.5.3: the VCR farm is gone from this window, and from My Day with it
                q["tasks"] = [t for t in q["tasks"]
                              if not (isinstance(t, dict) and t.get("kind") == "vcr")]
                q["v"] = 4
                self._s.save()
            return
        tasks = [{"id": "daily", "kind": "daily", "on": bool(self._daily.rows())},
                 {"id": "box", "kind": "box", "on": bool(self._box.jobs())},
                 {"id": "ex", "kind": "ex", "on": False},
                 {"id": "shops", "kind": "shops", "on": False},
                 {"id": "wishlist", "kind": "wishlist", "on": False}]
        self._s["queue"] = {"v": 4, "name": DAY_NAME, "end": "home", "tasks": tasks}
        self._s.save()

    def queue_tasks(self):
        return [t for t in self._s["queue"]["tasks"] if isinstance(t, dict) and t.get("kind")
                in TASK_NAMES]

    def _task_title(self, t):
        if t["kind"] == "script":
            return f"Script: {t.get('script')}"
        if t["kind"] == "chore":
            c = self._chore_info(t.get("chore"))
            return c["name"] if c else "A deleted chore"
        return TASK_NAMES[t["kind"]]

    def _task_detail(self, t):
        k = t["kind"]
        if k == "daily":
            v = self._daily.view()
            return f"{v['ticked']} stages · {v['ap']} AP a day"
        if k == "box":
            jobs = self._box.jobs()
            return (f"{len(jobs)} events · {self._box.order_text()}"
                    + (" · played on auto" if self._s.flag("box_play") else "")) if jobs \
                else "nothing ticked"
        if k == "ex":
            n = len(self._s.get("ex_units") or [])
            return f"{n} chapters ticked" if n else "nothing ticked"
        if k == "shops":
            return "reads only · never buys"
        if k == "chore":
            c = self._chore_info(t.get("chore"))
            if not c:
                return "its recording is gone"
            return f"{c['steps']} step{'' if c['steps'] == 1 else 's'}" + \
                (" · starts where you are" if c["here"] else "") + \
                ("" if c["tried"] else " · try it once first (Try)")
        if k == "wishlist":
            if not self._s.flag("shop_buy"):
                return "buying is off on the Shops page"
            n = len(self._wish_shops())
            return f"buys the ticked items in {n} shop{'' if n == 1 else 's'}" if n \
                else "nothing ticked to buy"
        return f"{t.get('runs')} runs" if t.get("runs") else \
            f"up to {round(self._q_limit(t) / 60)} min"

    def today(self):
        self._day_roll()
        tasks = []
        for t in self.queue_tasks():
            q = self._q_state.get(t["id"], {})
            tasks.append({**t, "title": self._task_title(t), "detail": self._task_detail(t),
                          "st": q.get("st") or ("later" if t.get("on") else "off"),
                          "start": now_hm(q["start"]) if q.get("start") else "",
                          "took": (int((q.get("end") or time.time()) - q["start"])
                                   if q.get("start") else None),
                          "note": q.get("note", ""), "why": q.get("why"),
                          "part": q.get("st") == "done" and   # 2.7.3: done, with something left out
                          str(q.get("note", "")).startswith("Finished, but"),
                          "mins": round(self._q_limit(t) / 60), "own_mins": bool(t.get("mins"))})
        q = self._s["queue"]
        return {"name": q.get("name") or DAY_NAME, "end": q.get("end", "idle"),
                "ends": END_ACTIONS, "tasks": tasks, "running": self._q_running,
                "started": now_hm(self._q_started) if self._q_started else None,
                "messages": self._runner.messages(), "scripts": script_store.list_scripts(),
                "reset": fmt_wait(box_farm.until_reset()), "leaves": leaf_settings(self._s),
                "kinds": TASK_NAMES, "chores": chores.all_chores(), "rec": self._rec_view(),
                "report": self.report(),
                "ask": self._ask, "ask_choices": self._ask_choices}

    def queue_set(self, tid, field, value):
        for t in self.queue_tasks():
            if t["id"] == tid:
                if field == "on":
                    c = self._chore_info(t.get("chore")) if t["kind"] == "chore" else None
                    t["on"] = bool(value) and not (c and c["here"])   # 2.7: only its ▶ plays it
                elif field == "runs":
                    t["runs"] = max(0, int(value or 0))
                elif field == "mins":   # 2.5: the task's time limit; 0 = the default
                    t["mins"] = max(0, min(24 * 60, int(value or 0)))
                    if not t["mins"]:
                        t.pop("mins")
                elif field == "script" and value in script_store.list_scripts():
                    t["script"] = value
        self._s.save()
        return self.today()

    def queue_move(self, tid, step):
        ts = self._s["queue"]["tasks"]
        i = next((n for n, t in enumerate(ts) if t.get("id") == tid), None)
        j = None if i is None else i + int(step)
        if i is not None and 0 <= j < len(ts) and not self._q_running:
            ts[i], ts[j] = ts[j], ts[i]
            self._s.save()
        return self.today()

    def queue_add(self, kind, script=None, runs=0):
        if kind not in TASK_NAMES or self._q_running:
            return self.today()
        if kind == "chore":   # script = the chore's id
            if self._chore_info(script) and not any(t.get("chore") == script
                                                    for t in self.queue_tasks()):
                self._s["queue"]["tasks"].append({"id": uuid.uuid4().hex[:8], "kind": "chore",
                                                  "chore": script,
                                                  "on": not self._chore_info(script)["here"]})
                self._s.save()
            return self.today()
        if kind != "script" and any(t["kind"] == kind for t in self.queue_tasks()):
            for t in self.queue_tasks():
                if t["kind"] == kind:
                    t["on"] = True
        else:
            self._s["queue"]["tasks"].append(
                {"id": uuid.uuid4().hex[:8], "kind": kind, "on": True,
                 **({"script": script or self._s.get("script") or app_config.DEFAULT_SCRIPT,
                     "runs": int(runs or 0)} if kind == "script" else {})})
        self._s.save()
        return self.today()

    def queue_remove(self, tid):
        if not self._q_running:
            self._s["queue"]["tasks"] = [t for t in self._s["queue"]["tasks"]
                                        if t.get("id") != tid
                                        or t.get("kind") not in ("script", "chore")]
            for t in self.queue_tasks():
                if t["id"] == tid:
                    t["on"] = False
            self._s.save()
        return self.today()

    def _day_name(self):
        q = self._s.get("queue")
        return (q.get("name") if isinstance(q, dict) else None) or DAY_NAME

    def queue_rename(self, name):
        """2.5.1: My Day under the player's own name (blank: back to My day)."""
        self._s["queue"]["name"] = guard.clean(name)[:30] or DAY_NAME
        self._s.save()
        return self.today()

    def queue_end(self, action):
        if action in END_ACTIONS:
            self._s["queue"]["end"] = action
            self._s.save()
        return self.today()

    def queue_start(self):
        tasks = [t for t in self.queue_tasks() if t.get("on")]
        if not QUEUE or not tasks or self._runner.busy():
            return False
        self._q_state = {t["id"]: {"st": "later"} for t in tasks}
        self._q_running, self._q_started = True, time.time()
        self._day_save()
        name = self._s["queue"].get("name") or DAY_NAME

        def work(r):
            done = out = 0
            unattended.start()   # 2.5: farms give up on a task instead of waiting for you
            try:
                for t in tasks:
                    if r.stop.is_set():
                        break
                    self._q_reset_pause(r)
                    if r.stop.is_set():
                        break
                    st = self._q_state[t["id"]]
                    cant = self._q_game(r)
                    if r.stop.is_set():
                        break
                    if cant:      # 2.9: without the game nothing after it can run either
                        st.update(st="out", start=time.time(), end=time.time(), note=cant,
                                  why="game", runs=0)
                        self._day_save()
                        out += 1
                        r.put("task", id=t["id"], st="out", note=cant, why="game")
                        r.log(f"{cant}. The rest of {name} is left.", "bad")
                        break
                    st.update(st="run", start=time.time())
                    self._day_save()
                    r.put("task", id=t["id"], st="run")
                    r.log(f"=== Task: {self._task_title(t)} ===", "info")
                    r.runs = 0   # each task's own runs, for the report (and _q_left)
                    reason, why = self._q_run(r, t)
                    if why == "reset" and not r.stop.is_set():
                        # cut short by the daily reset: once the game is back, run it again
                        self._q_reset_pause(r)
                        if not r.stop.is_set():
                            r.log(f"Carrying on with {self._task_title(t)} after the reset.",
                                  "info")
                            if t.get("kind") == "script":   # 2.8: first back to its quest
                                self._script_way(r, t.get("script"))
                            reason, why = self._q_run(r, self._q_left(r, t))
                    for _ in range(GAME_AGAIN):   # 2.9: the game closed (crashed) in the middle
                        if why != "game" or r.stop.is_set():
                            break
                        r.log(f"The game closed during {self._task_title(t)}.", "bad")
                        cant = self._q_game(r)
                        if cant or r.stop.is_set():
                            reason = cant or reason
                            break
                        r.log(f"Carrying on with {self._task_title(t)}.", "info")
                        if t.get("kind") == "script":
                            self._script_way(r, t.get("script"))
                        reason, why = self._q_run(r, self._q_left(r, t))
                    st.update(end=time.time(), note=str(reason), why=why,
                              runs=int(r.runs or 0) if t.get("kind") == "script" else 0,
                              st="done" if why == "done" else
                              "stopped" if why == "you" else "out")
                    self._day_save()
                    done += st["st"] == "done"
                    out += st["st"] == "out"
                    r.put("task", id=t["id"], st=st["st"], note=str(reason), why=why)
                    if st["st"] == "out":
                        r.log(f"{self._task_title(t)} stopped: {reason}. Going on with the "
                              "next task.", "bad")
                        if t is not tasks[-1]:
                            self._q_home(r)   # the next task starts from home, not mid-way
                if not r.stop.is_set() and self._s["queue"].get("end") == "home":
                    r.log("Going to the home screen...")
                    self._q_home(r)
            finally:
                unattended.end()
                self._q_end_report(r, name, tasks)
                self._q_running = False
            if r.stop.is_set():
                return f"Stopped by you after {done} tasks."
            return f"Finished: {done} done" + (f", {out} stopped" if out else "") + "."

        if not self._runner.start("queue", name, work):
            self._q_running = False
            return False
        return True

    def _q_end_report(self, r, name, tasks):
        """The end report: every queued task, how it went; saved to the reports folder."""
        try:
            rows = []
            for t in tasks:
                st = dict(self._q_state.get(t["id"], {}))
                if st.get("st") == "run":     # ended mid-task (Stop, or TACMonkey failed)
                    st.update(st="stopped", end=time.time(), why=st.get("why") or "you")
                rows.append({**st, "title": self._task_title(t)})
            rep = day_report.build(name, self._q_started, time.time(), rows,
                                   stopped=r.stop.is_set())
            self._q_report = rep
            day_report.save(rep)
            r.log(f"Report: {rep['summary']} (in the reports folder)", "muted")
            r.put("report")
        except Exception:
            app_config.log_error("end report")

    def report(self):
        """The last end report, or None."""
        if self._q_report is None:
            self._q_report = day_report.latest() or False
        return self._q_report or None

    def open_reports(self):
        try:
            day_report.FOLDER.mkdir(parents=True, exist_ok=True)
            os.startfile(day_report.FOLDER)
            return True
        except OSError:
            return False

    # ----- 2.5: the routine runs on its own -----
    Q_SCRIPT_MINS = 60    # a script task with no run count stops after this long
    Q_TASK_MINS = 180     # any other task: a safety limit, so one stuck task can't hold the day
    FAILED_WORDS = FAILED_WORDS

    def _q_limit(self, t):
        """A task's time limit in seconds: its own "mins", else the defaults above."""
        try:
            mins = float(t.get("mins") or 0)
        except (TypeError, ValueError):
            mins = 0
        if mins <= 0:
            mins = (self.Q_SCRIPT_MINS if t.get("kind") == "script" and not t.get("runs")
                    else self.Q_TASK_MINS)
        return mins * 60

    def _q_run(self, r, t):
        """One task with its own Stop and watch. Returns (reason, why): why is "done", "you"
        (Stop pressed), "time", "reset", "popup" / "server" (needed you - unattended.GiveUp),
        "failed" (it said it couldn't) or "error"."""
        tr = unattended.TaskRun(r)
        limit = self._q_limit(t)
        watch = unattended.Watch(r.stop, tr, limit, gone=self._game_closed)
        why = cause = None
        stats_begin(t.get("kind"), self._task_title(t), day=True)
        try:
            reason = self._task_work(t)(tr)
        except unattended.GiveUp as e:
            reason, why = str(e), e.kind
        except Failed as e:
            reason, why = str(e), "failed"
        except Exception as e:
            if type(e).__name__ == "Stop":
                reason = "Stopped."
            else:
                app_config.log_error(f"queue {t.get('kind')}")
                cause = stats.where(e)
                reason, why = f"error: {e!r}", "error"
        finally:
            watch.done()
        if why is None:
            if watch.why == "you":
                why = "you"
            elif watch.why == "time":
                why, reason = "time", f"its time limit ({round(limit / 60)} min) was up"
            elif watch.why == "game":
                why, reason = "game", "the game closed"
            elif watch.why == "reset":
                why, reason = "reset", "stopped for the daily reset"
            elif self.FAILED_WORDS.search(str(reason)):
                why = "failed"   # the farms end with a sentence; these words mean it didn't work
            else:
                why = "done"
        stats.end(outcome(reason) if why == "done" else why, cause=cause, runs=r.runs)
        r.on_stats()
        return reason, why

    def _q_left(self, r, t):
        """The task again after the reset: a script with a run count does only the runs left."""
        if t.get("kind") == "script" and t.get("runs"):
            return dict(t, runs=max(1, int(t["runs"]) - int(r.runs or 0)))
        return t

    def _q_reset_pause(self, r):
        """Near the daily reset: wait it out, then bring the game back to its home screen (it is
        on the title by then)."""
        if not unattended.reset_window():
            return
        r.log("The game's day changes at 00:00 GMT - waiting for the reset before going on.",
              "info")
        r.set_status("Waiting for the daily reset")
        unattended.wait_reset(r.stop)
        if not r.stop.is_set():
            self._q_home(r)

    # ----- 2.9: starting the game, the health check, the report -----
    @staticmethod
    def _game_closed():
        import start_game
        return start_game.allowed() and start_game.closed()

    def _q_game(self, r):
        """My Day needs the game: start it when it isn't open. None, or why it couldn't."""
        if not self._game_closed():
            return None
        import start_game
        r.log("The game isn't open - starting it.", "info")
        cant = start_game.start(r.log, r.stop, r.set_status)
        return f"Couldn't start the game: {cant}" if cant else None

    def start_game(self):
        """Health check > Start the game: open it (when closed) and go to its home screen."""
        def work(r):
            import start_game
            cant = start_game.start(r.log, r.stop, r.set_status)
            if r.stop.is_set():
                return "Stopped."
            if cant:
                raise Failed(cant)
            return "Finished: the game is on its home screen."
        return self._runner.start("game", "Start the game" if self._game_closed() else
                                  "Go to the home screen", work)

    def health(self):
        """The health check's rows (health.check), looked up now."""
        import health
        up = self._update and self._update.get("version")
        return {"rows": health.check(self._script_now(), up), "at": now_hm(time.time()),
                "idle": not self._runner.busy()}

    def _script_now(self):
        s = self._s.get("script")
        return s if isinstance(s, str) and s in script_store.list_scripts() else None

    def send_report(self):
        """Make the report zip and show it in its folder. {"name", "what"} or {"error"}."""
        import send_report
        try:
            path, what = send_report.build(self.health()["rows"], script=self._script_now())
        except Exception as e:
            app_config.log_error("send report")
            return {"error": f"Couldn't make the report: {e}"}
        self._runner.log(f"Report saved: reports\\{path.name} ({what})", "info")
        self._show_file(path)
        return {"name": path.name, "what": what}

    @staticmethod
    def _show_file(path):
        import subprocess
        try:
            subprocess.Popen(f'explorer /select,"{path}"')
        except OSError:
            pass

    def _q_home(self, r):
        """Walk the game to its home screen (from the title too). False if it couldn't."""
        import gamewin
        try:
            return gamewin.go_home(log=r.log, stop=r.stop)
        except Exception as e:
            r.log(f"Couldn't go to the home screen: {e}", "bad")
            return False

    def queue_run_one(self, tid):
        """One task on its own (its ▶, or Retry after the day): as if started from its own
        page - you're there, so it isn't unattended and has no time limit."""
        t = next((t for t in self.queue_tasks() if t["id"] == tid), None)
        if not QUEUE or t is None or self._runner.busy() or self._q_running:
            return False
        st = self._q_state.setdefault(tid, {})
        st.update(st="run", start=time.time(), end=None, note="", why=None)
        self._day_save()
        work = self._task_work(t)
        if t["kind"] == "chore":   # 2.6: you're there - an untried one asks before each press,
            cid = t.get("chore")   # and a failed step asks what to do
            tried = (self._chore_info(cid) or {}).get("tried")
            work = lambda r: self._chore_work(   # noqa: E731
                r, cid, ask=None if tried else self._ask_page(r), on_fail=self._choose_page(r))

        def one(r):
            r.runs = 0
            why = "done"
            try:
                reason = work(r)
            except Failed as e:
                reason, why = str(e), "failed"
            except Exception as e:
                stop = type(e).__name__ == "Stop"
                st.update(end=time.time(), note="Stopped." if stop else f"error: {e!r}",
                          why="you" if stop else "error", st="stopped" if stop else "out")
                self._day_save()
                r.put("task", id=tid, st=st["st"])
                raise
            if r.stop.is_set():
                why = "you"
            elif why == "done" and self.FAILED_WORDS.search(str(reason)):
                why = "failed"
            st.update(end=time.time(), note=str(reason), why=why,
                      st="done" if why == "done" else "stopped" if why == "you" else "out")
            self._day_save()
            r.put("task", id=tid, st=st["st"])
            return reason

        if not self._runner.start(t["kind"], self._task_title(t), one,
                                  keys=t["kind"] != "script"):
            st.update(st="later" if t.get("on") else "off")
            self._day_save()
            return False
        return True

    queue_retry = queue_run_one   # 2.0-2.5 name (the Retry button)

    def _task_work(self, t):
        k = t["kind"]
        if k == "daily":
            return self._daily_work
        if k == "box":
            return self._box_work
        if k == "ex":
            return self._ex_work
        if k == "shops":
            return self._shops_work
        if k == "wishlist":
            return self._wishlist_work
        if k == "chore":
            return lambda r: self._chore_work(r, t.get("chore"), day=True)
        script, runs = t.get("script"), t.get("runs") or None
        return lambda r: self._script_work(r, script, runs)

    # ----- chores (2.5): recorded from the player's own presses, played by the step engine -----
    @staticmethod
    def _chore_info(cid):
        return next((c for c in chores.all_chores() if c["id"] == cid), None)

    @staticmethod
    def _step_view(s):
        """A step for the page: its words, its settings, and which settings fit it."""
        press = s.get("do") in ("press", "hold")
        plain = press and not s.get("answer") and not s.get("spends")
        return {"text": chores.describe(s), "opts": chores.options_text(s), "do": s.get("do"),
                "own": bool(s.get("name")), "answer": bool(s.get("answer")),
                "spends": bool(s.get("spends")), "allow": bool(s.get("allow")),
                "find": s.get("find") or "auto", "pick": s.get("pick") or "",
                "optional": bool(s.get("optional")), "repeat": int(s.get("repeat") or 0),
                "fail": s.get("fail") or "stop", "n": s.get("_n"), "delay": s.get("delay") or 0,
                "can": {"find": press, "id": bool(s.get("rowid")),
                        "spot": press and not s.get("answer") and not s.get("spends"),
                        "pick": plain and bool(s.get("row") or s.get("list")),
                        "repeat": plain}}

    def _rec_view(self):
        if not self._rec:
            return None
        into = self._chore_info(self._rec_into) if self._rec_into else None
        return {"live": self._rec_live, "here": self._rec_here,
                "steps": [self._step_view(s) for s in self._rec.steps(keep_n=True)],
                "skipped": self._rec.skipped_text(), "into": into["name"] if into else None}

    def chore_rec_edit(self, op, n=None, value=None, key=None):
        """2.6: change what's being recorded, live: undo (the last step), remove / label /
        set (a setting, as on the steps window) the step noted as n. Returns My Day."""
        if not self._rec:
            return {"error": "nothing is being recorded"}
        try:
            if op == "undo":
                self._rec.undo()
            elif op == "remove":
                self._rec.remove(int(n))
            elif op == "label":
                self._rec.label(int(n), value)
            elif op == "set" and key in chores.SETTABLE:
                self._rec.set(int(n), key, value)
            else:
                return {"error": f"unknown edit {op!r}"}
        except (TypeError, ValueError) as e:
            return {"error": str(e)}
        return self.today()

    def chore_record(self, into=None, here=False):
        """Start recording: the game goes to the home screen, then every press the player makes
        is noted (mod 1.3.3) until chore_record_stop. into: a chore's id - Record more, the new
        steps go on its end (record from where its last step leaves the game: home first all
        the same, so play the start again if it needs it). here (2.7): record from the screen the
        game is on, for a chore that starts where you are."""
        if self._runner.busy():
            return {"error": "something is running: stop it first"}
        if into and not self._chore_info(into):
            return {"error": "that chore is gone"}
        here = bool(here) or bool(into and self._chore_info(into)["here"])
        self._rec, self._rec_live, self._rec_into = self._new_recording(), True, into or None
        self._rec_here = here

        def work(r):
            try:
                self._rec.start()   # NoMod before going anywhere
                if not here:
                    r.set_status("going to the home screen")
                    self._go_home(r)
                self._rec.start()   # presses made on the way home aren't part of it
                r.log("Recording: do the chore in the game now, then press Stop recording.")
                r.set_status("recording your presses")
                r.put("rec")
                seen = (0, 0)
                while not r.stop.wait(0.4):
                    steps = self._rec.poll()
                    if steps is None:
                        return "the game stopped answering: recording ended"
                    if (len(steps), len(self._rec.skipped)) != seen:   # the page redraws on "rec"
                        seen = (len(steps), len(self._rec.skipped))
                        seen_n = seen[0]
                        r.set_status(f"recording: {seen_n} step{'' if seen_n == 1 else 's'}")
                        r.put("rec")
                self._rec.poll()
                return f"Recorded {len(self._rec.steps())} steps."
            except chores.NoMod as e:
                self._rec = None
                raise Failed(str(e))
            finally:
                self._rec_live = False
                r.put("rec")
        if not self._runner.start("chore", "Recording a chore", work):
            self._rec, self._rec_live = None, False
            return {"error": "something is running: stop it first"}
        return self.today()

    @staticmethod
    def _new_recording():
        return chores.Recording(screen=chores.read_screen)

    def _go_home(self, r):
        genesis_farm.GenesisFarm(**self._common(r)).navigator.go("home")

    def _here_problem(self, d, r):
        """Why the chore can't start on the screen showing, or "" (looked at for a few s: the
        game may be between two screens)."""
        f = genesis_farm.GenesisFarm(**self._common(r))
        for n in range(4):
            why = chores.here_problem(d, f.elements())
            if not why:
                return ""
            if n < 3:
                f.sleep(1.0)
        return why

    def _chore_play(self, d, r, ask, on_fail=None):
        chores.play(d, genesis_farm.GenesisFarm(**self._common(r)), ask=ask, on_fail=on_fail)

    def chore_record_stop(self):
        if self._rec_live and self._runner.kind == "chore":
            self._runner.stop.set()
        return self.today()

    def chore_save(self, name=None):
        """Save what was recorded; it goes on My Day (ticked), to be tried once. After Record
        more, the steps go on the end of that chore instead (name unused)."""
        if not self._rec or self._rec_live:
            return {"error": "nothing recorded to save"}
        steps = self._rec.steps()
        if not steps:
            return {"error": "no presses were recorded"}
        if self._rec_into:
            cid = self._rec_into
            try:
                chores.edit(cid, "append", value=steps)
            except (OSError, ValueError) as e:
                return {"error": str(e)}
            self._rec = self._rec_into = None
            return {**self.today(), "saved": cid, "chore": self.chore_steps(cid)}
        cid = chores.save(name, steps, start="here" if self._rec_here else None)
        self._rec = None
        self.queue_add("chore", cid)
        return {**self.today(), "saved": cid}

    def chore_discard(self):
        if not self._rec_live:
            self._rec = self._rec_into = None
        return self.today()

    def chore_steps(self, cid):
        try:
            d = chores.load(cid)
        except (OSError, ValueError):
            return {"error": "that chore is gone"}
        return {"id": cid, "name": d["name"], "tried": bool(d.get("tried")),
                "here": d.get("start") == "here", "from": chores.start_screen(d),
                "steps": [self._step_view(s) for s in d["steps"]]}

    def chore_edit(self, cid, op, i=None, value=None, key=None):
        """Edit a saved chore (chores.edit): rename, label, remove, move, set (a step's own
        setting: key in chores.SETTABLE). Returns the chore's steps view and My Day."""
        if op not in ("rename", "label", "remove", "move", "set", "start"):
            return {"error": f"unknown edit {op!r}"}
        if self._q_running or (self._runner.busy() and self._runner.kind == "chore"):
            return {"error": "wait until it has finished running"}
        try:
            chores.edit(cid, op, i, value, key=key)
        except FileNotFoundError:
            return {"error": "that chore is gone"}
        except (OSError, ValueError) as e:
            return {"error": str(e)}
        if op == "start" and value == "here":
            self._untick_chore(cid)
        return {"chore": self.chore_steps(cid), "today": self.today()}

    def _untick_chore(self, cid):
        """A chore that starts where you are isn't part of the whole day's run: its ▶ plays it."""
        for t in self.queue_tasks():
            if t["kind"] == "chore" and t.get("chore") == cid:
                t["on"] = False
        self._s.save()

    def chore_delete(self, cid):
        if self._q_running:
            return self.today()
        chores.delete(cid)
        self._s["queue"]["tasks"] = [t for t in self._s["queue"]["tasks"]
                                    if not (t.get("kind") == "chore" and t.get("chore") == cid)]
        self._s.save()
        return self.today()

    def chore_export(self, cid):
        """2.5.1: the chore as a .tacchore file, to send to a friend. {ok, path} / {cancel} /
        {error}."""
        c = self._chore_info(cid)
        if not c:
            return {"error": "that chore is gone"}
        try:
            paths = self._cz_dialog("save", save_filename=chores.file_name(c["name"]),
                                    file_types=(f"TACMonkey chore (*{chores.EXT})",))
        except Exception as e:
            return {"error": f"couldn't open the file dialog ({e})"}
        if paths is None:
            return {"error": "Saving a file needs the TACMonkey window"}
        if not paths:
            return {"cancel": True}
        path = str(paths[0])
        if not path.lower().endswith(chores.EXT):
            path += chores.EXT
        try:
            chores.export(cid, path)
        except (OSError, ValueError) as e:
            return {"error": f"couldn't save it ({e})"}
        self._runner.log(f"Exported the chore '{c['name']}' to {path}", "good")
        return {"ok": True, "path": path, "file": os.path.basename(path)}

    def chore_import(self):
        """2.5.1: a chore from a .tacchore file a friend sent. It joins My Day untried: Try it
        once before My Day plays it."""
        if self._q_running:
            return {"error": "wait for My Day to end"}
        try:
            paths = self._cz_dialog("open", file_types=(f"TACMonkey chore (*{chores.EXT})",
                                                        "All files (*.*)"))
        except Exception as e:
            return {"error": f"couldn't open the file dialog ({e})"}
        if paths is None:
            return {"error": "Picking a file needs the TACMonkey window"}
        if not paths:
            return {"cancel": True}
        return self._chore_import_file(str(paths[0]))

    def _chore_import_file(self, path):
        try:
            cid, name, left = chores.import_file(path)
        except chores.ChoreFileError as e:
            return {"error": str(e)}
        self.queue_add("chore", cid)
        self._runner.log(f"Imported the chore '{name}' from {os.path.basename(path)}"
                         + (f" (left out: {', '.join(left)})" if left else ""), "good")
        v = self.today()
        v["imported"] = {"id": cid, "name": name, "left": left}
        return v

    def chore_try(self, cid):
        """Play a chore once, asking on the page before every press (chore_answer). Once it has
        gone through with a yes each time, the routine may play it on its own."""
        if not self._chore_info(cid):
            return {"error": "that chore is gone"}
        ok = self._runner.start("chore", "Trying a chore", lambda r: self._chore_work(
            r, cid, ask=self._ask_page(r), on_fail=self._choose_page(r)))
        return self.today() if ok else {"error": "something is running: stop it first"}

    def _ask_page(self, r):
        def ask(what, step):
            self._ask, self._ask_yes = what, False
            self._ask_got.clear()
            r.put("ask")
            try:
                while not self._ask_got.wait(0.3):
                    if r.stop.is_set():
                        return False
                return self._ask_yes is True
            finally:
                self._ask = None
                r.put("ask")
        return ask

    def _choose_page(self, r):
        """2.6: a step failed while you're there: Retry / Skip / Stop, asked on the page."""
        def choose(why, step):
            self._ask, self._ask_yes = why, "stop"
            self._ask_choices = ["retry", "skip", "stop"]
            self._ask_got.clear()
            r.put("ask")
            try:
                while not self._ask_got.wait(0.3):
                    if r.stop.is_set():
                        return "stop"
                return self._ask_yes if self._ask_yes in ("retry", "skip") else "stop"
            finally:
                self._ask, self._ask_choices = None, None
                r.put("ask")
        return choose

    def chore_answer(self, yes):
        """Yes / no to the press asked about, or retry / skip / stop for a failed step."""
        self._ask_yes = yes if yes in ("retry", "skip", "stop") else bool(yes)
        self._ask_got.set()
        return True

    def _chore_work(self, r, cid, ask=None, on_fail=None, day=False):
        """Play a chore from the home screen, or from the one showing for a chore that starts
        where you are (never in the whole day's run: day). Without ask (the routine), only a chore
        that has been tried once. on_fail: a failed step is asked about on the page (you're there)."""
        import flow
        try:
            d = chores.load(cid)
        except (OSError, ValueError):
            raise Failed("its recording is gone")
        if ask is None and not d.get("tried"):
            raise Failed(f"{d['name']} hasn't been tried yet: press Try on My Day first")
        if d.get("start") == "here":
            if day:
                raise Failed(f"{d['name']} starts where you are: play it with its ▶")
            why = self._here_problem(d, r)
            if why:
                raise Failed(f"{d['name']}: {why}")
        else:
            r.set_status("going to the home screen")
            self._go_home(r)
        r.set_status(d["name"])
        skipped = []
        if on_fail:
            ask_fail = on_fail

            def on_fail(why, st):
                got = ask_fail(why, st)
                if got == "skip":
                    skipped.append(why)
                return got
        try:
            self._chore_play(d, r, ask, on_fail)
        except flow.FlowError as e:
            raise Failed(str(e))   # "<chore>: didn't ... because ..."
        if skipped:
            return (f"Done, {len(skipped)} step{'s' * (len(skipped) != 1)} skipped" +
                    (" - try it again once it goes through" if ask is not None else "") + ".")
        if ask is not None:
            chores.mark_tried(cid)
            r.put("rec")
            return f"Done: {len(d['steps'])} steps, each one said yes to. My Day may now play it."
        return f"Done: {len(d['steps'])} steps."

    # ----- the farms (each returns why it ended) -----
    def _common(self, r):
        return dict(log=lambda m, tag=None: r.log(m, tag), stop=r.stop, pause=r.pause,
                    leaves=leaf_settings(self._s), status=r.set_status)

    def _script_work(self, r, script, runs=None):
        import farm
        if script not in script_store.list_scripts():
            raise Failed(f"no script called {script}")
        try:
            app_config.THRESHOLD = min(0.99, max(0.5, float(self._s.get("threshold") or 0.85)))
        except (TypeError, ValueError):
            pass
        skip = threading.Event()
        if self._s.flag("skip_merc"):
            skip.set()
        stats.event("setup", script=script, limit=runs, skip_merc=skip.is_set(),
                    act_switch=self._s.flag("act_switch", True),
                    way_back=bool(script_store.way_back(script)))

        def status(state, runs_now, last):
            r.runs = runs_now
            r.set_status(f"{state} · last press {last}" if last else state)
        try:
            return farm.run(runs, log=r.log, stop=r.stop, pause=r.pause, on_status=status,
                            act_switch=self._s.flag("act_switch", True), skip_merc=skip,
                            script=script, leaves=leaf_settings(self._s),
                            finish_last=self._s.flag("finish_home"),
                            on_goal=lambda: r.put("goal"),
                            way=lambda: self._script_way(r, script))
        except SystemExit as e:
            raise Failed(str(e))

    def _script_way(self, r, script):
        """2.8: the script's way back to its quest: its chore, from the home screen. False if it
        has none or it didn't work."""
        cid = script_store.way_back(script)
        if not cid:
            return False
        try:
            r.log(f"Going back to the quest with the chore {(self._chore_info(cid) or {}).get('name', '?')}",
                  "info")
            self._chore_work(r, cid)
            return True
        except Failed as e:
            r.log(f"The way back didn't work: {e}", "bad")
        except RuntimeError as e:
            r.log(f"The way back didn't work: {e}", "bad")
        return False

    def script_way(self, cid):
        """Pick the shown script's way back (a chore's id; blank: none, it goes home and stops)."""
        cur = self._s.get("script")
        if not cid or self._chore_info(cid):
            script_store.set_way_back(cur, cid or None)
        return self.scripts()

    def _box_work(self, r):
        """Every ticked box event, then Genesis Hard, in the clearing order (as run_queue)."""
        jobs = self._box.jobs()
        if not jobs:
            return "Nothing ticked on Box events."
        live = self._box.live
        counts, gcounts = self._box.counts("box"), self._box.counts("hard")
        ex, own, memo = set(self._box.picks("boxex")), self._box.own(), {}
        common = self._common(r)
        used, failed = 0, []
        play = self._s.flag("box_play")
        stats.event("setup", events=len(jobs), play=play, engine=self._s.flag("engine", True),
                    leaves=leaf_settings(self._s))
        # 2.2: box events and Genesis Hard are one pass with the same switches: play on auto,
        # one party for all of them, today's shards recorded for the Shards popup
        extra = dict(play=play, party=self._box.party_for, on_parties=self._got_parties)
        known = [p for p in self._s.get("parties") or [] if isinstance(p, str)]
        if play:
            r.log("Playing on auto: " + self._box.party_text()
                  + (", except the events and stages with a team of their own"
                     if self._box.teams() else ""), "info")
        mini = 0
        for kind, eid, units in jobs:
            if r.stop.is_set():
                return "Stopped."
            title = (live["events"][eid].get("name") or eid) if kind == "box" else "Genesis"
            who = ["your own stages"] if eid in own else \
                list(units) + (["EX stages"] if kind == "box" and eid in ex else [])
            r.log(f"=== {title}: {', '.join(who)} ===", "info")
            r.put("box", eid=eid or "genesis", st="run")
            f = None
            try:
                if kind == "box":
                    data = {"format": 1, "events": {eid: live["events"][eid]}}
                    f = box_farm.BoxFarm(data=data, counter=box_farm.DayCounter(),
                                         **extra, **common)
                    f.leaves_used, f.mini_used, f.parties_known = used, mini, known
                    f.party_memo = memo
                    f.mapper.free_unlock = self._s.flag("archive_unlock", True)
                    f.mapper.spend = self._archive_spend()
                    reason = f.run(units, counts, self._box.solo_now(),
                                   ex={eid} if eid in ex and eid not in own else (),
                                   own={eid: own[eid]} if eid in own else None)
                else:
                    f = genesis_farm.GenesisFarm(mode="hard", counter=box_farm.DayCounter(),
                                                 record=True, **extra, **common)
                    f.leaves_used, f.mini_used, f.parties_known = used, mini, known
                    f.party_memo = memo
                    reason = f.run(units, gcounts, self._s.flag("genesis_solo"))
            except RuntimeError as e:
                failed.append(title)
                r.log(f"{title}: given up ({e}) - going on with the next one", "warn")
                used, mini = (f.leaves_used, f.mini_used) if f is not None else (used, mini)
                continue
            used, mini = f.leaves_used, f.mini_used
            r.put("box", eid=eid or "genesis", st="done")
            if reason != "Finished.":
                return reason
        return f"Finished, but gave up on {', '.join(failed)}." if failed else "Finished."

    def _ex_work(self, r):
        picks = [p for p in self._s.get("ex_units") or []]
        if not picks:
            return "Nothing ticked for Ex Genesis."
        stats.event("setup", picks=len(picks), leaves=leaf_settings(self._s))
        return genesis_farm.GenesisFarm(mode="extra", **self._common(r)).run(picks, None, False)

    def _daily_farm(self, r, rows, **kw):
        import daily_farm
        d = self._daily._d()
        return daily_farm.DailyFarm(rows=rows, go_home=d.get("home", True),
                                    restore_party=d.get("restore", True),
                                    use_leaves=d.get("leaves", False),
                                    on_counts=lambda c: (self._daily.set_counts(c),
                                                         r.put("daily")),
                                    on_parties=self._got_parties,
                                    parties=list(self._s.get("parties") or []), **kw,
                                    **self._common(r))

    def _daily_work(self, r):
        rows = self._daily.rows()
        if not rows:
            return "No stages ticked on Daily."
        stats.event("setup", stages=len(rows), engine=self._s.flag("engine", True))
        return self._daily_farm(r, rows).run()

    def _shops_work(self, r):
        import shop_scan
        if not shop_scan.mod_ready():
            raise Failed("the shop scan needs TAC Auto Tap 1.3.2")

        def got(shop):
            shop_model.put_shop(self._shops, shop)
            shop_model.save(self._shops)
            r.put("shop", key=shop.get("key"))

        def coins(found):
            shop_model.name_coins(self._shops, found)
            shop_model.save(self._shops)
        c = self._common(r)
        return shop_scan.ShopScanner(log=c["log"], stop=r.stop, status=r.set_status,
                                     on_shop=got, on_coins=coins).scan()

    def _shop_buy_work(self, r, key):
        import shop_scan
        if not shop_scan.mod_ready():
            raise Failed("buying needs TAC Auto Tap 1.3.2")
        shop = shop_model.find(self._shops, key)
        plan = shop_model.buy_plan(self._shops, key)
        if not shop or not plan or not plan["rows"]:
            return "Nothing ticked to buy."

        def got(fresh):   # the shop as it reads after buying
            shop_model.put_shop(self._shops, fresh)
            shop_model.save(self._shops)
            r.put("shop", key=fresh.get("key"))
        c = self._common(r)
        return shop_scan.ShopBuyer(log=c["log"], stop=r.stop, status=r.set_status,
                                   on_shop=got).buy(shop, plan["rows"])

    def _wish_shops(self):
        """The shops with something ticked to buy, in the Shops page's order."""
        hidden = set(self._shops.get("hidden") or [])
        return [s["key"] for s in self._shops["shops"]
                if s["key"] not in hidden and (shop_model.buy_plan(self._shops, s["key"]) or {})
                .get("rows")]

    def _wishlist_work(self, r):
        """2.5: the Shops wish list in the routine - every shop with ticked items, one after the
        other, each through the shop buyer (shop_scan.ShopBuyer, its own checks before each
        press). Only with Buy switched on on the Shops page: that's where you agreed to it."""
        if not self._s.flag("shop_buy"):
            raise Failed("buying is switched off on the Shops page")
        keys = self._wish_shops()
        if not keys:
            return "Nothing ticked to buy."
        said = []
        for key in keys:
            if r.stop.is_set():
                break
            name = shop_model.buy_plan(self._shops, key)["name"]
            r.log(f"Wish list: {name}", "info")
            said.append(f"{name}: {self._shop_buy_work(r, key)}")
        return " · ".join(said) or "Stopped."

    def _got_parties(self, names):
        if names:
            self._s["parties"] = [n for n in names if isinstance(n, str)]
            self._s.save()

    # ----- run one thing now -----
    def run(self, kind, script=None, runs=0):
        """Start one farm on its own (a page's yellow button)."""
        if kind == "daily_read":
            rows = [dict(s) for s in self._daily.specs()]
            return self._runner.start("daily", "Daily: reading",
                                     lambda r: self._daily_farm(r, rows).read_all())
        if kind == "daily_scan":   # "+ Add stages": read the banners (no runs); script = one banner id
            import daily_model
            store = daily_model.load()
            b = daily_model.find(store, script) if script else None
            only = (b["id"], b["list"]) if b else None

            def got(banner, r):
                daily_model.put_banner(store, banner)
                try:
                    daily_model.save(store)
                except OSError as e:
                    r.log(f"Daily: couldn't save the scan ({e})", "bad")
                r.put("daily")
            return self._runner.start(
                "daily_scan", "Daily: reading banners",
                lambda r: self._daily_farm(r, [], on_scan=lambda bn: got(bn, r)).scan_banners(only))
        if kind == "shop_buy":   # script = the shop's key; only with buying switched on
            if not self._s.flag("shop_buy"):
                return False
            plan = shop_model.buy_plan(self._shops, script)
            if not plan or not plan["rows"]:
                return False
            return self._runner.start("shop_buy", f"Shops: buying in {plan['name']}",
                                     lambda r: self._shop_buy_work(r, script))
        if kind == "script":
            script = script or self._s.get("script")
            return self._runner.start(
                "script", f"Script: {script}",
                lambda r: self._script_work(r, script, int(runs or 0) or None), keys=False)
        t = {"kind": kind, "id": kind}
        if kind not in TASK_NAMES:
            return False
        return self._runner.start(kind, TASK_NAMES[kind], self._task_work(t))

    # ----- Scripts -----
    def _library(self):
        if self._lib is None:
            self._lib = {i: (name, home, tpl) for i, name, home, tpl, _ in script_store.library()}
        return self._lib

    def scripts(self, pick=None):
        names = script_store.list_scripts()
        cur = pick if pick in names else self._s.get("script")
        if cur not in names:
            cur = names[0] if names else app_config.DEFAULT_SCRIPT
        if cur != self._s.get("script"):
            self._s["script"] = cur
            self._s.save()
        rows = []
        for n in names:
            try:
                steps = script_store.script_steps(n)
            except Exception:
                steps = []
            goals = item_goal.load_goals(n) if n == cur else []
            rows.append({"name": n, "steps": len(steps),
                         "goal": (item_goal.load_goals(n) or [{}])[0].get("name")
                         if n != cur else (goals[0]["name"] if goals else None)})
        return {"scripts": rows, "cur": cur, "buttons": self._buttons(cur),
                "goals": self._goals(cur), "messages": self._runner.messages(),
                "runs": int(self._s.get("web_runs") or 0),
                "act_switch": self._s.flag("act_switch", True),
                "way": script_store.way_back(cur) or "",
                "ways": [{"id": c["id"], "name": c["name"], "tried": bool(c.get("tried"))}
                         for c in chores.all_chores() if not c.get("here")],
                "leaves": leaf_settings(self._s)}

    def _buttons(self, script):
        lib = self._library()
        try:
            order = script_store.priority_order(script) or script_store.script_steps(script)
            steps = script_store.step_map(script)
            counter = script_store.counter_step(script)
            opts = script_store.step_options(script)
            used = script_store.used_ids(script)
        except Exception:
            return []
        out = []
        for i in used:
            if i in script_store.ACTIONS:
                out.append({"key": "ap_refill", "name": "AP refill", "from": "Built-in",
                            "pic": None, "counts": False, "rank": -1, "opts": []})
                continue
            home, name = i.split("/", 1)
            if name.startswith("x_"):
                continue
            key = script_store.group_key(name, steps)
            entry = lib.get(i)
            out.append({"key": key, "name": name, "from": home,
                        "pic": png_url(entry[2], 120) if entry else None,
                        "counts": key == counter,
                        "rank": order.index(key) if key in order else 99,
                        "opts": list(opts.get(key, []))})
        out.sort(key=lambda b: b["rank"])
        return out

    def _goals(self, script):
        try:
            goals = item_goal.load_goals(script)
            view = item_goal.goal_view(goals)
        except Exception:
            return []
        return [{**{k: v for k, v in g.items() if k != "img"}, "pic": png_url(g["img"], 64)}
                for g in view]

    def goal_count(self, gid, n):
        """An item goal's stop-at number (0 or blank: no number, it only shows what's owned)."""
        try:
            n = max(0, int(n or 0))
        except (TypeError, ValueError):
            n = 0
        if not self._runner.busy() or self._runner.state() == "paused":   # 2.8: also while paused
            item_goal.update_goal(self._s.get("script"), gid, count=n or None)
        return self.scripts()

    def goal_remove(self, gid):
        if not self._runner.busy():
            item_goal.remove_goal(self._s.get("script"), gid)
        return self.scripts()

    # adding goals (the 1.9 window's Pick from results, Picture..., Copy / move)
    def goal_drops(self):
        """The drops on the results screen showing now (read through the mod), for Pick from
        results: [{"name", "owned", "listed"}] or {"error": why}."""
        if self._runner.busy():
            return {"error": "Stop the farm first"}
        try:
            drops = item_goal.results_drops()
        except Exception as e:
            return {"error": f"couldn't read the results screen ({e})"}
        if drops is None:
            return {"error": "No results screen found. Open a results screen that has the item "
                             "first (this needs the mod)."}
        listed = {g.get("name") for g in item_goal.load_goals(self._s.get("script"))}
        self._drops, out = {}, []
        for d in drops:
            if d["name"] not in self._drops:
                self._drops[d["name"]] = d
                out.append({"name": d["name"], "owned": d["owned"], "listed": d["name"] in listed})
        if not out:
            return {"error": "The results screen's drops couldn't be read - try again once "
                             "they've all shown."}
        return out

    def goal_pick(self, name):
        """Add a drop from goal_drops() as an item goal of the picked script."""
        drop = (getattr(self, "_drops", None) or {}).get(name)
        script = self._s.get("script")
        if drop is None or self._runner.busy():
            return self.scripts()
        try:
            _gid, cut, new = item_goal.pick_goal(script, drop)
            self._runner.log((f"Item goal added to script '{script}': {name}" if new
                              else f"Item goal {name}: read again") +
                             ("" if cut else " - no icon yet: it's only needed without the mod. "
                              "For it, press Pick again once the drops page shows every item."),
                             "good")
        except Exception as e:
            self._runner.log(f"Item goal pick failed: {e!r}", "bad")
        return self.scripts()

    def goal_capture(self):
        """A goal from the item's picture: drag a box round its icon on a capture of the game
        (a window of its own opens); the list redraws when it's saved."""
        if self._runner.busy() or getattr(self, "_grabbing", False):
            return False
        script, log = self._s.get("script"), self._runner.log
        self._grabbing = True
        log("Item goal: drag a box round the item's icon on a results screen (just the picture, "
            "not the x12), then press Enter", "info")

        def job():
            try:
                item_goal.grab_goal(script)
                log(f"Added an item goal from its picture to script '{script}' - set its number "
                    "in the list", "good")
            except SystemExit as e:
                log(f"Item goal: {e}", "bad")
            except Exception as e:
                log(f"Item goal capture failed: {e!r}", "bad")
            finally:
                self._grabbing = False
                self._runner.put("goal")
        threading.Thread(target=job, daemon=True).start()
        return True

    def goal_file(self):
        """A goal from a picture file of the item (the window's own file dialog)."""
        if self._window is None or self._runner.busy():
            return {"error": "Picking a file needs the TACMonkey window"}
        import webview
        kind = webview.FileDialog.OPEN if hasattr(webview, "FileDialog") else webview.OPEN_DIALOG
        try:
            paths = self._window.create_file_dialog(
                kind, file_types=("Images (*.png;*.jpg;*.jpeg;*.webp;*.bmp)",))
        except Exception as e:
            return {"error": f"couldn't open the file dialog ({e})"}
        if not paths:
            return self.scripts()
        path = paths[0] if isinstance(paths, (list, tuple)) else paths
        img = app_config.cv2.imread(str(path), app_config.cv2.IMREAD_UNCHANGED)
        if img is None:
            return {"error": "Couldn't read that image"}
        try:
            import gamewin
            _, region = gamewin.find_window()
        except Exception:
            region = None
        width = region[2] if region else 2405   # as if cut from the game at its size now
        item_goal.set_goal_image(self._s.get("script"), img, width)
        self._runner.log(f"Item goal added from {os.path.basename(str(path))} (window width "
                         f"{width}) - set its number in the list", "good")
        return self.scripts()

    def goal_transfer(self, gids, to, move=False):
        """Copy (or move) goals of the picked script to another script."""
        src = self._s.get("script")
        if self._runner.busy() or to == src or to not in script_store.list_scripts():
            return self.scripts()
        added, updated = item_goal.transfer_goals(src, to, list(gids or []), move=bool(move))
        parts = ([f"{added} added"] if added else []) + \
            ([f"{updated} already there (number updated)"] if updated else [])
        self._runner.log(f"{'Moved' if move else 'Copied'} {len(gids or [])} item goal(s) to "
                         f"'{to}': {', '.join(parts) or 'nothing new'}", "good")
        return self.scripts()

    def check_buttons(self):
        """Score every button picture of the script on the game's screen now, into the log
        (the 1.9 window's Test buttons on screen)."""
        if self._runner.busy() or getattr(self, "_checking", False):
            return False
        script, log = self._s.get("script"), self._runner.log
        self._checking = True

        def job():
            import farm
            try:
                (w, h), scores, action = farm.check(script)
                log(f"--- Check buttons: {script} (window {w}x{h}, threshold "
                    f"{app_config.THRESHOLD:.2f}) ---", "muted")
                for name, score, diff in scores:
                    note = farm.check_note(score, diff)
                    log(f"  {name}  {score:.2f}{'  ' + note if note else ''}",
                        "good" if note == "<- seen" else "warn" if note else "muted")
                log(action, "info")
            except SystemExit as e:
                log(str(e), "bad")
            except Exception as e:
                log(f"Check failed: {e!r}", "bad")
            finally:
                self._checking = False
                self._runner.put("checked")
        try:
            app_config.THRESHOLD = min(0.99, max(0.5, float(self._s.get("threshold") or 0.85)))
        except (TypeError, ValueError):
            pass
        threading.Thread(target=job, daemon=True).start()
        return True

    def set_runs(self, n):
        self._s["web_runs"] = max(0, int(n or 0))
        self._s.save()
        return self._s["web_runs"]

    def open_folder(self, script=None):
        try:
            os.startfile(script_store.script_dir(script) if script else app_config.BUTTON_DIR)
            return True
        except OSError:
            return False

    def customize(self, script=None):
        """The old window's editor (2.2 has its own Customize page; this stays for the old window)."""
        import subprocess
        import sys
        try:
            if getattr(sys, "frozen", False):   # the same TACMonkey.exe, as the old window
                tk_exe = app_config.APP_DIR / "TACMonkey.exe"
                subprocess.Popen([str(tk_exe if tk_exe.exists() else sys.executable), "--classic"],
                                 cwd=str(app_config.APP_DIR))
                return True
            exe = sys.executable.replace("python.exe", "pythonw.exe")
            subprocess.Popen([exe, str(app_config.RES_DIR / "farm_ui.pyw"), "--classic"],
                             cwd=str(app_config.RES_DIR))
            return True
        except OSError:
            return False

    # ----- New / Import / Delete script (2.1.3) -----
    BAD_NAME = set('\\/:*?"<>|')

    def script_new(self, name):
        """An empty script (nothing picked yet), then Customize opens on it."""
        name = (name or "").strip()
        if not name:
            return {"error": "Give the new script a name"}
        if self.BAD_NAME & set(name) or name.startswith(".") or name.endswith("."):
            return {"error": 'A name can\'t contain \\ / : * ? " < > |'}
        if name.lower() in {n.lower() for n in script_store.list_scripts()}:
            return {"error": f"'{name}' already exists"}
        try:
            script_store.script_dir(name).mkdir(parents=True)
            script_store.new_script_settings(name)
        except OSError as e:
            return {"error": f"Couldn't make the script ({e})"}
        self._runner.log(f"New script '{name}': add its buttons in Customize.", "good")
        return self.scripts(name)

    def script_import(self):
        """A new script from a .tacscript file someone sent (the window's own file dialog)."""
        if self._window is None:
            return {"error": "Picking a file needs the TACMonkey window"}
        import script_share
        import webview
        kind = webview.FileDialog.OPEN if hasattr(webview, "FileDialog") else webview.OPEN_DIALOG
        try:
            paths = self._window.create_file_dialog(
                kind, file_types=(f"TACMonkey script (*{script_share.SHARE_EXT})", "All files (*.*)"))
        except Exception as e:
            return {"error": f"couldn't open the file dialog ({e})"}
        if not paths:
            return {"cancel": True}
        path = paths[0] if isinstance(paths, (list, tuple)) else paths
        try:
            name, images, notes = script_share.import_script(path)
        except (script_share.ShareError, OSError) as e:
            return {"error": str(e)}
        self._runner.log(f"Imported script '{name}' from {os.path.basename(str(path))}: {images} "
                         "button images" + (f" ({'; '.join(notes)})" if notes else ""), "good")
        v = self.scripts(name)
        v["imported"] = {"name": name, "images": images, "notes": notes}
        return v

    def script_delete(self, name):
        """The script's folder goes to the Recycle Bin (its pictures, goals and settings with
        it); queued runs of it come off the queue."""
        if name == app_config.DEFAULT_SCRIPT:
            return {"error": "The Default script can't be deleted"}
        if name not in script_store.list_scripts():
            return {"error": f"There's no script '{name}'"}
        if self._runner.busy() and self._runner.name == f"Script: {name}":
            return {"error": f"'{name}' is running: stop it first"}
        if self._q_running and any(t.get("script") == name for t in self.queue_tasks()):
            return {"error": f"'{name}' is in the running queue: stop it first"}
        try:
            recycle(script_store.script_dir(name))
        except OSError as e:
            return {"error": f"Couldn't delete it ({e})"}
        q = self._s.get("queue")
        if isinstance(q, dict) and isinstance(q.get("tasks"), list):
            q["tasks"] = [t for t in q["tasks"]
                          if not (t.get("kind") == "script" and t.get("script") == name)]
        if self._s.get("script") == name:
            self._s["script"] = app_config.DEFAULT_SCRIPT
        self._s.save()
        self._runner.log(f"Deleted the script '{name}' (it's in the Recycle Bin).", "muted")
        return self.scripts()

    # ----- Box events -----
    def box_view(self):
        v = self._box.view()
        v["messages"] = self._runner.messages()
        v["orders"] = [{"key": "", "text": "Developer's order: "
                        + self._box.order_text(live_data.clear_order(self._box.live))}] + [
            {"key": ",".join(o), "text": self._box.order_text(list(o))}
            for o in itertools.permutations(live_data.KINDS)]
        return v

    def box_pics(self):
        """{portrait code: picture} for the Box page's tiles (asked once; rows name the code)."""
        codes = {c for c in self._box.pics.values() if c} | \
            {c for c in self._box.gpics.values() if c}
        return {c: file_url(live_data.PORTRAITS / f"{c}.png", 92) for c in codes}

    def box_tick(self, mode, unit, on):
        """Tick a unit ("box"), a Genesis unit ("hard") or an event's EX stages ("boxex", unit =
        the event id)."""
        self._box.set_pick(mode if mode in ("box", "boxex") else "hard", unit, bool(on))
        return self.box_view()

    def box_tick_all(self, on):
        """2.8: every Genesis Hard unit ticked, or none."""
        if not self._runner.busy():
            self._box.set_hard_all(bool(on))
        return self.box_view()

    def box_pic_size(self, size):
        """2.8: the unit tiles' pictures: "big", "small" or "off"."""
        self._s["box_pics"] = size if size in ("big", "small", "off") else "big"
        self._s.save()
        return self.box_view()

    def box_count(self, mode, unit, n):
        """Trim a unit: only its first n quests / stages (2.2, as the 1.9 window's boxes)."""
        if not self._runner.busy():
            self._box.set_count("box" if mode == "box" else "hard", unit, n)
        return self.box_view()

    def box_party(self, name):
        """The one party played with on auto, for every box event and Genesis stage."""
        self._box.set_party(name)
        return self.box_view()

    def box_shards(self):
        """Today's box farm shards (shard_day), by the event / Genesis chapter they came from:
        {"day", "total", "sources": [{"name", "total", "units": [{"unit", "n", "pic"}]}]}."""
        import shard_day
        d = shard_day.load()
        pics = {**self._box.gpics, **self._box.pics}
        out = []
        for name, units in d["rows"].items():
            us = sorted(({"unit": u, "n": n, "pic": pics.get(u)} for u, n in units.items()),
                        key=lambda x: (-x["n"], x["unit"].lower()))
            g = name.startswith("Genesis · ")
            out.append({"name": "Genesis · " + web_models.chapter_title(name[10:]) if g else name,
                        "total": sum(units.values()), "units": us, "genesis": g})
        out.sort(key=lambda x: (x["genesis"], -x["total"]))
        return {"day": d["day"], "total": sum(x["total"] for x in out), "sources": out,
                "pics": {c: file_url(live_data.PORTRAITS / f"{c}.png", 92)
                         for c in {u["pic"] for x in out for u in x["units"] if u["pic"]}}}

    def box_solo(self, eid, on):
        """Solo stages only: every event ("*") or one event's switch."""
        if not self._runner.busy():
            self._box.set_solo(str(eid), bool(on))
        return self.box_view()

    def box_event(self, eid, on):
        """2.7: an event's box in the clear order list ("genesis": Genesis Hard)."""
        if not self._runner.busy():
            self._box.tick_event(str(eid), bool(on))
        return self.box_view()

    def box_stage(self, eid, key, on):
        """2.7: one stage of an event ("*": all). The event then farms its own picks."""
        if not self._runner.busy():
            self._box.tick_stage(str(eid), str(key), bool(on))
        return self.box_view()

    def box_follow(self, eid):
        """2.7: the event goes back to the stages its ticked units need."""
        if not self._runner.busy():
            self._box.follow_units(str(eid))
        return self.box_view()

    def box_team(self, key, name):
        """2.7: the party for one stage (its key) or a whole event (its id); "" = as the rest."""
        if not self._runner.busy():
            self._box.set_team(key, name)
        return self.box_view()

    def box_order(self, key):
        if not self._runner.busy():
            o = key.split(",") if key else []
            self._s["box_order"] = o if live_data.good_order(o) else []
            self._s.save()
        return self.box_view()

    def box_refresh(self):
        try:
            data = live_data.fetch()
            self._box.reload(data)
            return {"ok": True, "events": len(data.get("events", {}))}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ----- Ex Genesis -----
    def ex_view(self):
        v = self._box.ex_view()
        v["messages"] = self._runner.messages()
        v["leaves"] = leaf_settings(self._s)
        return v

    def ex_tick(self, key, on):
        if not self._runner.busy():
            self._box.set_ex(key, bool(on))
        return self.ex_view()

    # ----- Daily -----
    def daily_view(self):
        v = self._daily.view()
        v["messages"] = self._runner.messages()
        return v

    def daily_tick(self, key, on):
        self._daily.set_tick(key, bool(on))
        return self.daily_view()

    def daily_party(self, key, name):
        self._daily.set_party(key, name)
        return self.daily_view()

    def daily_runs(self, key, n):
        """Runs a day for one stage (blank / 0 = the game's count); never past the game's limit."""
        self._daily.set_runs(key, n)
        return self.daily_view()

    def daily_picker(self, bid=None):
        """The "+ Add stages" picker: the saved banner scan per list (already-added banners
        marked), and the picked banner's stages."""
        import daily_farm
        import daily_model
        store = daily_model.load()
        have = {s["key"] for s in self._daily.specs()}
        builtin = {s["id"] for s in daily_farm.builtin_specs()}
        view = daily_model.picker_view(store, have, builtin, True)
        one = daily_model.banner_view(store, bid, have, builtin) if bid else None
        if one:
            for st in one["stages"]:
                st["bits"] = daily_model.stage_bits(st)
        view["banner"] = one
        view["scanning"] = self._runner.busy() and self._runner.kind == "daily_scan"
        view["empty"] = not store["banners"]
        return view

    def daily_add(self, keys):
        import daily_farm
        import daily_model
        keys, have = set(keys or []), {s["key"] for s in self._daily.specs()}
        new = [daily_farm.custom_spec(daily_model.stage_spec(b, st))
               for b in daily_model.load()["banners"] for st in b["stages"]
               if daily_model.stage_key(b["id"], st["title"], st.get("nth", 1)) in keys - have]
        if new:
            self._daily.add(new)
            self._runner.log("Daily: added " + ", ".join(s["name"] for s in new), "good")
        return self.daily_view()

    def daily_remove(self, keys):
        if not (self._runner.busy() and self._runner.kind == "daily"):
            gone = self._daily.remove(keys or [])
            if gone:
                self._runner.log("Daily: removed " + ", ".join(s["name"] for s in gone), "muted")
        return self.daily_view()

    def daily_opt(self, key, value):
        if key in ("home", "restore", "leaves"):
            self._daily._d()[key] = bool(value)
            self._s.save()
        return self.daily_view()

    # ----- Shops -----
    def shops_view(self, key=None, show="all"):
        if shop_model.restock(self._shops):   # a new game day / month since the scan
            shop_model.save(self._shops)
        self._shop_show = show   # a tick / rename redraws the same filter
        sort = self._s.get("shop_sort") or "left"
        script = self._s.get("script") or app_config.DEFAULT_SCRIPT
        goals = {g["name"]: g for g in item_goal.load_goals(script) if g.get("name")}
        rows = shop_model.shops_view(self._shops, sort, self._s.get("shop_desc", True), goals)
        key = key or self._s.get("web_shop")
        if rows and not shop_model.find(self._shops, key):   # none open yet, or it was deleted
            key = next((r for r in rows if not r["hidden"]), rows[0])["key"]
        one = shop_model.shop_view(self._shops, key, show) if key else None
        if key and one:
            self._s["web_shop"] = key
        for r in rows:   # what the page's search looks in: each shop's item names
            shop = shop_model.find(self._shops, r["key"]) or {}
            r["items"] = [str(i.get("name") or "") for i in shop.get("items") or []]
        return {"shops": rows, "key": key, "shop": one,
                "scanned": shop_model.scanned_text(self._shops),
                "sort": sort, "desc": bool(self._s.get("shop_desc", True)),
                "sorts": [[k, f"Goal on {script}" if k == "goal" else label]
                          for k, label, _ in shop_model.SORTS],
                "buy_on": self._s.flag("shop_buy"),
                "goals": len(shop_model.goals_all(self._shops)),
                "script": self._s.get("script"), "messages": self._runner.messages()}

    def _shops_saved(self, key):
        shop_model.save(self._shops)
        return self.shops_view(key, getattr(self, "_shop_show", "all"))

    def shop_tick(self, key, iname):
        shop_model.toggle_tick(self._shops, key, iname)
        return self._shops_saved(key)

    def shop_tick_all(self, key, iname):
        """Tick an item in every shop that sells it (untick everywhere when it already is)."""
        shop_model.tick_everywhere(self._shops, iname)
        return self._shops_saved(key)

    def shop_want(self, key, iname, n):
        """Stop after n of a ticked item (blank: all that's left)."""
        shop_model.set_want(self._shops, key, iname, None if n in (None, "") else n)
        return self._shops_saved(key)

    def shop_sort(self, sort, desc=None):
        keys = [k for k, _, _ in shop_model.SORTS]
        if sort in keys:
            if desc is None:   # a new order starts in its natural direction
                desc = dict((k, d) for k, _, d in shop_model.SORTS)[sort]
            self._s["shop_sort"], self._s["shop_desc"] = sort, bool(desc)
            self._s.save()
        return self.shops_view(None, getattr(self, "_shop_show", "all"))

    def shop_rename(self, key, name):
        shop_model.rename(self._shops, key, name)
        return self._shops_saved(key)

    def shop_hide(self, key, on):
        shop_model.hide(self._shops, key, bool(on))
        return self._shops_saved(key)

    def shop_fav(self, key, on):
        """2.7.2: a shop in the Favourites at the top of the list."""
        shop_model.favourite(self._shops, key, bool(on))
        return self._shops_saved(self._s.get("web_shop"))   # the open shop stays open

    def shop_remove(self, key):
        """2.7: delete a shop from the page (a read that went wrong, a shop that's gone)."""
        if self._runner.busy():
            return {"error": "something is running: stop it first"}
        shop_model.remove(self._shops, key)
        return self._shops_saved(None)

    def shop_goal_all(self):
        """One item goal per shop with something ticked, on the current script."""
        script = self._s.get("script") or app_config.DEFAULT_SCRIPT
        made = []
        for g in shop_model.goals_all(self._shops):
            gid = item_goal.add_goal(script, name=g["coin_name"], owned=g["coins"])
            item_goal.update_goal(script, gid, count=g["cost"])
            made.append(g["coin_name"])
        return {"ok": bool(made), "script": script, "n": len(made)}

    def shop_buy_plan(self, key):
        """What Buy would get in this shop (the page shows it before anything is bought)."""
        return shop_model.buy_plan(self._shops, key)

    def shop_goal(self, key):
        view = shop_model.shop_view(self._shops, key)
        if not view or not view["ticked_cost"]:
            return {"ok": False}
        script = self._s.get("script") or app_config.DEFAULT_SCRIPT
        gid = item_goal.add_goal(script, name=view["coin_name"], owned=view["coins"])
        item_goal.update_goal(script, gid, count=view["ticked_cost"])
        return {"ok": True, "script": script, "name": view["coin_name"],
                "count": view["ticked_cost"]}

    def _archive_spend(self):
        """The Dev page's "spend owned Archive Accesses" switch for the box farm, or None (off; the
        default, and always on a PC without the Dev page)."""
        if not self._s.flag("archive_spend") or not live_data.DEV_FILE.exists():
            return None
        return box_farm.ArchiveSpend(self._s.get("archive_spend_max", 1))

    # ----- small pages -----
    def settings_view(self):
        s = self._s
        return {"threshold": float(s.get("threshold") or 0.85), "on_top": s.flag("on_top"),
                "notify_done": s.flag("notify_done", True),
                "check_updates": s.flag("check_updates", True),
                "share_stats": s.flag("share_stats", True),
                "finish_home": s.flag("finish_home"), "skip_merc": s.flag("skip_merc"),
                "act_switch": s.flag("act_switch", True),
                "archive_unlock": s.flag("archive_unlock", True),
                "parties": [KEEP] + [p for p in s.get("parties") or [] if isinstance(p, str)],
                "box_solo": s.flag("box_solo"), "genesis_solo": s.flag("genesis_solo"),
                "box_play": s.flag("box_play"), "shop_buy": s.flag("shop_buy"),
                "leaf_per": s.get("leaf_per") or genesis_farm.AP_PCS,
                "leaf_most": s.get("leaf_most"), "leaf_floor": s.get("leaf_floor"),
                "leaf_item": s.get("leaf_item") if s.get("leaf_item") in genesis_farm.LEAF_ITEMS else "drops",
                "classic_window": s.flag("classic_window"), "engine": s.flag("engine", True),
                "keys": self._keys(), "key_names": list(self._key_names()),
                "version": app_config.VERSION, "mod": app_config.MOD_VERSION,
                "messages": self._runner.messages()}

    SETTABLE = {"threshold", "on_top", "notify_done", "check_updates", "finish_home", "classic_window", "engine", "share_stats",
                "skip_merc", "act_switch", "archive_unlock", "archive_spend", "archive_spend_max",
                "box_solo", "genesis_solo", "box_play", "box_main_only", "shop_buy", "leaf_per", "leaf_most", "leaf_floor",
                "leaf_item",
                "key_pause", "key_stop"}

    @staticmethod
    def _key_names():
        try:
            import gamewin
            return gamewin.HOTKEYS
        except Exception:
            return ()

    def set(self, key, value):
        if key not in self.SETTABLE:
            return False
        if key == "threshold":
            value = round(min(0.99, max(0.5, float(value))), 2)
        elif key in ("leaf_per", "leaf_most", "leaf_floor"):
            try:
                value = int(value) if value not in (None, "") and int(value) > 0 else None
            except (TypeError, ValueError):
                value = None
            if key == "leaf_per":
                value = value or genesis_farm.AP_PCS
        elif key == "archive_spend_max":
            try:
                value = max(0, min(box_farm.SPEND_MAX, int(value)))
            except (TypeError, ValueError):
                value = 1
        elif key == "leaf_item":
            value = value if value in genesis_farm.LEAF_ITEMS else "drops"
        elif key in ("key_pause", "key_stop"):
            if value not in self._key_names():
                return self.settings_view()
            mine, other = (0, 1) if key == "key_pause" else (1, 0)
            now = self._keys()
            if now[other] == value:   # never the same key for both: they swap
                self._s["key_stop" if other else "key_pause"] = now[mine]
        if key == "share_stats" and value and not self._s.flag("share_stats", True):
            stats.skip_unsent()      # what was written while it was off stays here
        self._s[key] = value
        self._s.save()
        if key == "on_top" and self._window is not None:
            try:
                self._window.on_top = bool(value)
            except Exception:
                pass
        return self.settings_view()

    def buttons_view(self):
        lib = self._library()
        homes = collections.Counter(home for _, home, _ in lib.values())
        every = script_store.every_script_ids()
        shown = list(lib.items())[:10]
        return {"count": len(lib), "scripts": len(script_store.list_scripts()),
                "homes": dict(homes), "popups": POPUPS,
                "every": [lib[i][0] for i in every if i in lib],
                "pics": [{"name": name, "from": home, "pic": png_url(tpl, 120)}
                         for _, (name, home, tpl) in shown],
                "threshold": float(self._s.get("threshold") or 0.85)}

    def log_lines(self, n=400):
        with self._runner.lock:
            return [{"t": now_hm(e["t"]), "text": e["text"], "tag": e.get("tag")}
                    for e in self._runner.events if e["kind"] == "log"][-n:]

    def open_logs(self):
        try:
            LOG_DIR.mkdir(exist_ok=True)
            os.startfile(LOG_DIR)
            return True
        except OSError:
            return False


__all__ = ["Api", "Runner", "Failed", "TASK_NAMES"]
