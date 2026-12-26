"""Tests of 2.9's health check, Send report and Start the game, on a throwaway data folder: the
real launcher and game are never touched.

    python tests/health_test.py
"""
import json
import os
import pathlib
import sys
import tempfile
import threading
import time
import traceback
import types
import zipfile

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
DATA = pathlib.Path(tempfile.mkdtemp(prefix="tacmonkey_health_"))
os.environ["TACMONKEY_DATA"] = str(DATA)   # before app_config is imported
os.environ.pop("TACMONKEY_GAME", None)
sys.path.insert(0, str(APP))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import api  # noqa: E402
import app_config  # noqa: E402
import gamewin  # noqa: E402
import health  # noqa: E402
import send_report  # noqa: E402
import start_game  # noqa: E402
import unattended  # noqa: E402
import web_models  # noqa: E402


class swap:
    """with swap(module, name=value): put back afterwards."""

    def __init__(self, mod, **kw):
        self.mod, self.kw = mod, kw

    def __enter__(self):
        self.old = {k: getattr(self.mod, k) for k in self.kw}
        for k, v in self.kw.items():
            setattr(self.mod, k, v)

    def __exit__(self, *a):
        for k, v in self.old.items():
            setattr(self.mod, k, v)


# ---------- the health check ----------
def by(rows):
    return {r["key"]: r for r in rows}


def t_health_without_the_game():
    with swap(gamewin, find_window=lambda: (None, None), window_state=lambda: "not found",
              mod_status=lambda: None, mod_error=lambda: "down"):
        rows = by(health.check())
    assert rows["game"]["st"] == "bad" and rows["game"]["fix"] == "start", rows
    assert rows["mod"]["st"] == "warn" and "picture" not in rows, rows
    assert rows["folder"]["st"] == "ok" and rows["errors"]["st"] == "ok", rows


def t_health_with_everything_there():
    win = lambda: (1, (0, 0, 1280, 720))
    with swap(gamewin, find_window=win, hung=lambda h: False,
              capture=lambda *a: np.ones((9, 9, 3), np.uint8),
              mod_status=lambda: f"pong {app_config.MOD_VERSION} 1280x720"):
        rows = by(health.check())
        assert [rows[k]["st"] for k in ("game", "mod", "picture")] == ["ok"] * 3, rows
        with swap(gamewin, mod_status=lambda: "pong 1.2.0 1x1"):
            r = by(health.check())["mod"]
            assert r["st"] == "warn" and "1.2.0" in r["text"], r
        with swap(gamewin, capture=lambda *a: None, game_frame=lambda r: None):
            assert by(health.check())["picture"]["st"] == "bad"
        with swap(gamewin, hung=lambda h: True):
            r = by(health.check())
            assert r["game"]["st"] == "bad" and "stopped answering" in r["game"]["text"], r

        def broken():
            raise OSError("no")
        with swap(gamewin, mod_status=broken):       # a check that breaks is a row
            assert "Couldn't check" in by(health.check())["mod"]["text"]
    app_config.ERROR_LOG.unlink()


def t_health_counts_the_last_days_errors():
    old = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 3 * 86400))
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    app_config.ERROR_LOG.write_text(f"--- {old} a (TACMonkey 2.8.1) ---\nx\n"
                                    f"--- {now} Box farm (TACMonkey 2.9.0) ---\ny\n", "utf-8")
    r = health._errors()
    app_config.ERROR_LOG.unlink()
    assert r["st"] == "warn" and r["text"].startswith("1 in") and r["text"].endswith("Box farm"), r


# ---------- Send report ----------
def t_the_user_name_is_taken_out():
    home = r"C:\Users\Jane.Doe"
    for a, b in ((r'File "C:\Users\Jane.Doe\AppData\x.py"', r'File "C:\Users\you\AppData\x.py"'),
                 (r'{"p": "c:\\users\\jane.doe\\x"}', r'{"p": "c:\\users\\you\\x"}'),
                 ("C:/Users/Jane.Doe/x", "C:/Users/you/x"), ("Jane.Doe won", "Jane.Doe won"),
                 (r"C:\Users\Jane.Doe-2\x", r"C:\Users\Jane.Doe-2\x")):
        assert send_report.tidy(a, home) == b, (a, send_report.tidy(a, home))


def t_the_report_has_what_helps_and_no_secrets():
    root = pathlib.Path(tempfile.mkdtemp(prefix="tacmonkey_rep_"))
    user = os.path.basename(os.path.expanduser("~"))
    for d in ("logs", "stuck", "popups", "chores", "reports"):
        (root / d).mkdir()
    day = time.strftime("%Y-%m-%d")
    (root / "logs" / f"{day}.txt").write_text(f"12:00:00 C:\\Users\\{user}\\x\n", "utf-8")
    old = root / "logs" / "2020-01-01.txt"
    old.write_text("old", "utf-8")
    os.utime(old, (1, 1))
    (root / "errors.log").write_text("x" * 500_000 + "\nthe end", "utf-8")
    (root / "ui_settings.json").write_text(json.dumps(
        {"script": "a", "key_pause": "F8", "api_token": "abc123", "deep": [{"webhook": "abc123"}]}), "utf-8")
    (root / "dev.json").write_text('{"token": "abc123"}', "utf-8")
    (root / "chores" / "c.json").write_text('{"typed": "abc123"}', "utf-8")
    rng = np.random.default_rng(1)
    for i in range(14):                                 # far more than fits
        im = rng.integers(0, 255, (1000, 1800, 3), np.uint8)
        f = root / "stuck" / f"2026_{i}.jpg"
        f.write_bytes(cv2.imencode(".jpg", im)[1].tobytes())
        os.utime(f, (time.time() - i, time.time() - i))
    (root / "popups" / "bad.jpg").write_bytes(b"not a picture")
    path, what = send_report.build([{"st": "bad", "title": "Game", "text": "Not running"}], root=root)
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        texts = {n: z.read(n).decode("utf-8") for n in names if not n.endswith(".jpg")}
        shot = cv2.imdecode(np.frombuffer(z.read("stuck/2026_0.jpg"), np.uint8), 1)
    assert {"info.txt", "errors.log", f"logs/{day}.txt", "settings/ui_settings.json"} <= set(names), names
    assert "[bad] Game: Not running" in texts["info.txt"]
    assert not any("abc123" in t for t in texts.values()) and '"F8"' in texts["settings/ui_settings.json"]
    assert "\\you\\" in texts[f"logs/{day}.txt"], texts[f"logs/{day}.txt"]
    assert texts["errors.log"].endswith("the end") and len(texts["errors.log"]) < 210_000
    assert not any("dev" in n or "chores" in n or "2020" in n or "bad" in n for n in names), names
    assert path.stat().st_size < 10_000_000 and max(shot.shape) == send_report.PIC_SIDE, what
    assert not list((root / "reports").glob("*.tmp"))
    for f in (root / "stuck").iterdir():                 # (quicker without them)
        f.unlink()
    for i in range(12):
        send_report.build(root=root, now=time.time() + i + 1)
    assert len(list((root / "reports").glob("*.zip"))) == send_report.KEEP


# ---------- Start the game ----------
def _launcher(word="Play", scale=1.0):
    """The launcher's window as drawn: its gold button with PLAY_PIC's word, or another."""
    im = np.full((600, 900, 3), (12, 20, 22), np.uint8)
    im[462:514, 194:882] = start_game.GOLD
    if word == "Play":
        im[474:503, 512:564] = cv2.imread(str(APP / start_game.PLAY_PIC))
    elif word:
        cv2.putText(im, word, (500, 496), cv2.FONT_HERSHEY_SIMPLEX, .7, (10, 20, 30), 2)
    else:
        im[462:514] = (12, 20, 22)
    return cv2.resize(im, None, fx=scale, fy=scale)


def t_only_play_is_pressed():
    for k in (0.8, 1, 1.25, 1.5, 2):
        x, y = start_game.play_button(_launcher(scale=k))
        assert abs(x - 538 * k) < 6 and abs(y - 488 * k) < 6, (k, x, y)
    for w in ("Update", "Install", "Pause", ""):
        assert start_game.play_button(_launcher(w)) is None, w
    assert start_game.play_button(None) is None


class World:
    """A pretend PC: a launcher that shows `shows(t)` and a game that opens after its Play."""

    def __init__(self, shows=lambda t: "Play", opens=5, open=False, launcher=False, presses=1,
                 mod=20, home=()):
        self.t, self.shows, self.opens, self.open, self.up = 0.0, shows, opens, open, launcher
        self.presses, self.mod_after, self.homes = presses, mod, list(home)
        self.log, self.tapped, self.at, self.walked, self.started = [], [], None, 0, 0
        self.stop = threading.Event()

    def _sleep(self, s):
        self.t += max(s, 0.05)

    def closed(self):
        if not self.open and len(self.tapped) >= self.presses and self.t - self.tapped[-1] > self.opens:
            self.open, self.at = True, self.t
        return not self.open

    def back_on_track(self, to):
        self.walked += 1
        if self.homes and self.homes.pop(0) == "no":
            raise RuntimeError("still loading")

    def run(self):
        clk = types.SimpleNamespace(time=lambda: self.t + 1e6, sleep=self._sleep)

        class User:
            GetAncestor = staticmethod(lambda *a: 7)
            WindowFromPoint = SetForegroundWindow = staticmethod(lambda *a: 7)

        def opened(exe):
            self.started += 1
            self.up = True
        win = lambda: (7, (0, 0, 900, 600)) if self.up and not self.open else (None, None)
        with swap(start_game, time=clk, closed=self.closed, launcher_window=win, _open=opened,
                  launcher_exe=lambda: pathlib.Path("x.exe"), allowed=lambda: True,
                  ctypes=types.SimpleNamespace(windll=types.SimpleNamespace(user32=User))), \
             swap(gamewin, capture=lambda *a: _launcher(self.shows(self.t)),
                  touch_tap=lambda h, x, y: self.tapped.append(self.t),
                  mod_status=lambda: "pong" if self.open and self.t - (self.at or 0) > self.mod_after else None,
                  mod_send=lambda *a, **k: json.dumps([{"path": "SRPG_TITLE/x", "on": True}])):
            try:
                start_game.Starter(lambda m, *a: self.log.append(m), self.stop,
                                   farm=lambda: self).run()
            except start_game.CantStart as e:
                return str(e)


def t_start_the_game_from_nothing():
    w = World()
    assert w.run() is None and w.started == 1 and len(w.tapped) == 1 and w.walked == 1, vars(w)


def t_start_uses_a_launcher_that_is_open_and_a_game_that_is():
    w = World(launcher=True)
    assert w.run() is None and w.started == 0 and len(w.tapped) == 1, vars(w)
    w = World(open=True, mod=-1)
    assert w.run() is None and not w.tapped and not w.started and w.walked == 1, vars(w)


def t_start_waits_for_an_update_and_presses_again():
    w = World(shows=lambda t: "Update" if t < 120 else "Play")
    assert w.run() is None and w.tapped[0] >= 120, vars(w)
    assert sum("no Play yet" in m for m in w.log) == 1, w.log
    w = World(presses=2)                       # the first press didn't take
    assert w.run() is None and len(w.tapped) == 2 and w.tapped[1] - w.tapped[0] > start_game.PLAY_AGAIN, w.tapped


def t_start_says_why_it_couldnt():
    assert "look at the launcher" in World(shows=lambda t: "Update").run()
    assert "mod doesn't answer" in World(mod=1e9).run()
    w = World(home=["no", "no"])
    assert w.run() is None and w.walked == 3
    assert "home screen: still loading" in World(home=["no"] * 3).run()
    w = World()
    w.stop.set()
    assert w.run() == "Stopped." and not w.tapped


def t_tests_and_previews_never_start_the_game():
    assert not start_game.allowed() and "test data folder" in start_game.start(print, threading.Event())
    assert api.Api._game_closed() is False


# ---------- My Day ----------
class Day(api.Api):
    """My Day on a PC where the game is closed at the start and crashes in the 2nd task."""
    open, cant, crashes = False, None, 1

    def _q_home(self, r):
        return True

    def _game_closed(self):
        return not self.open

    def _task_work(self, t):
        def work(r):
            self.ran.append(t["kind"])
            if t["kind"] == "box" and self.crashes:
                self.crashes -= 1
                self.open = False
                while not r.stop.is_set():
                    time.sleep(0.01)
                return "Stopped."
            return "Finished."
        return work


def _day(cant=None, crashes=1):
    p = DATA / "ui_settings.json"
    p.unlink(missing_ok=True)
    (DATA / "my_day.json").unlink(missing_ok=True)
    a = Day(web_models.Settings(p))
    a.ran, a.starts, a.crashes = [], 0, crashes

    def start(log, stop, status):
        a.starts += 1
        a.open = not cant
        return cant
    a._s["queue"] = {"tasks": [{"id": k, "kind": k, "on": True} for k in ("daily", "box", "ex")],
                     "end": "idle", "name": "My day"}
    with swap(start_game, start=start), swap(unattended, GONE_LOOK=0.02, GONE_FOR=0.05, TICK=0.01,
                                             reset_window=lambda now=None: False,
                                             until_reset=lambda now=None: 9999):
        assert a.queue_start()
        end = time.time() + 15
        while a._runner.busy() and time.time() < end:
            time.sleep(0.02)
        assert not a._runner.busy()
    return a


def t_my_day_starts_the_game_and_carries_on_after_a_crash():
    a = _day()
    assert a.ran == ["daily", "box", "box", "ex"] and a.starts == 2, (a.ran, a.starts)
    assert [a._q_state[k]["st"] for k in ("daily", "box", "ex")] == ["done"] * 3, a._q_state


def t_my_day_gives_a_task_up_after_a_few_crashes():
    a = _day(crashes=9)
    assert a.ran.count("box") == 1 + api.GAME_AGAIN and a.ran[-1] == "ex", a.ran
    assert a._q_state["box"]["st"] == "out" and a._q_state["box"]["why"] == "game", a._q_state


def t_my_day_stops_when_the_game_doesnt_start():
    a = _day(cant="The game didn't start")
    assert not a.ran and a.starts == 1, (a.ran, a.starts)
    assert a._q_state["daily"]["st"] == "out" and "didn't start" in a._q_state["daily"]["note"]
    assert a._q_state["ex"]["st"] == "later", a._q_state


def main():
    tests = [(n, f) for n, f in globals().items() if n.startswith("t_") and callable(f)]
    bad = 0
    for name, fn in tests:
        try:
            fn()
            print(f"pass  {name}")
        except Exception:
            bad += 1
            print(f"FAIL  {name}")
            traceback.print_exc()
    print(f"\n{len(tests) - bad} of {len(tests)} passed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
