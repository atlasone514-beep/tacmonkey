"""2.9: start the game and get to its home screen.

The game's exe can't be started on its own ("A problem occurred"): Tagatame Launcher gives it a
one-time login each time. So this opens the launcher, presses its Play, waits for the game and the
mod, and walks from the title to the home screen. There is no password anywhere on the way: the
launcher keeps the login itself, and nothing of it is read here.

The launcher's window (customtkinter) only believes real input, so Play is pressed with a touch
tap: for a moment the launcher is in front. Play is pressed only when its button says "Play"
(PLAY_PIC); "Update" or "Install" is left to you, and the wait goes on meanwhile."""
import ctypes
import json
import os
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

import app_config
import gamewin
import way_back
from app_config import cv2, np

LAUNCHER, LAUNCHER_TITLE = "TagatameLauncher.exe", "Tagatame Launcher"
PLAY_PIC = "launcher_play.png"
PLAY_H = 52                    # the height of the button PLAY_PIC was cut from
GOLD = (66, 165, 218)          # BGR of the launcher's main button
GOLD_TOL = 24
PLAY_MATCH = 0.8
COMES_BACK = 5                 # s for a launcher in the tray to show itself again
LAUNCHER_WAIT = 60             # s for its window
PLAY_WAIT = 600                # s for Play and the game: an update may be downloading
PLAY_AGAIN = 45                # s after Play without a game: press it once more
MOD_WAIT = 300                 # s for the mod (the first start after an update takes minutes)
TITLE_WAIT = 180               # s for the title to come up
TRIES = 3


class CantStart(Exception):
    pass


def allowed():
    """Tests and previews (another data folder) never start the real game."""
    return not os.environ.get("TACMONKEY_DATA") or bool(os.environ.get("TACMONKEY_GAME"))


def game_dir():
    """The game's folder, as the setup wrote it down, or None."""
    try:
        d = Path(json.loads((app_config.APP_DIR / "install.json").read_text("utf-8"))["game"])
        return d if d.is_dir() else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _installed():
    """Where Windows says the launcher is installed."""
    import winreg
    root = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, root, 0, winreg.KEY_READ | view) as k:
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        try:
                            with winreg.OpenKey(k, winreg.EnumKey(k, i)) as app:
                                if "tagatame" in str(winreg.QueryValueEx(app, "DisplayName")[0]).lower():
                                    yield Path(winreg.QueryValueEx(app, "InstallLocation")[0])
                        except OSError:
                            continue
            except OSError:
                continue


def launcher_exe():
    """TagatameLauncher.exe, or None. Usually the game is a folder inside the launcher's."""
    g = game_dir()
    for d in ([g.parent, g] if g else []) + list(_installed()):
        if (d / LAUNCHER).is_file():
            return d / LAUNCHER
    return None


def closed():
    """The game has no window at all (not just minimized)."""
    return gamewin.find_window()[0] is None and gamewin.window_state() == "not found"


def launcher_window():
    """(hwnd, (left, top, width, height)) of the launcher's window on screen, or (None, None)."""
    u, got = ctypes.windll.user32, []
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def each(h, _):
        name = ctypes.create_unicode_buffer(100)
        u.GetWindowTextW(h, name, 100)
        if name.value == LAUNCHER_TITLE and u.IsWindowVisible(h) and not u.IsIconic(h):
            r, o = wintypes.RECT(), wintypes.POINT(0, 0)
            u.GetClientRect(h, ctypes.byref(r))
            u.ClientToScreen(h, ctypes.byref(o))
            if r.right > 300:
                got.append((h, (o.x, o.y, r.right, r.bottom)))
        return True
    u.EnumWindows(proto(each), 0)
    return got[0] if got else (None, None)


def play_button(frame):
    """(x, y) of the launcher's Play in its picture, or None when its button isn't there or says
    something else."""
    if frame is None:
        return None
    near = np.abs(frame.astype(np.int16) - np.array(GOLD, np.int16)).max(axis=2) <= GOLD_TOL
    near = cv2.morphologyEx(near.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    n, _, boxes, _ = cv2.connectedComponentsWithStats(near)
    big = [b for b in boxes[1:n] if b[2] > frame.shape[1] * 0.4 and b[3] > 24]
    if not big:
        return None
    x, y, w, h = (int(v) for v in max(big, key=lambda b: b[4])[:4])
    pic = cv2.imread(str(app_config.RES_DIR / PLAY_PIC))
    face = frame[y:y + h, x:x + w]
    k = PLAY_H / h                 # Windows' scaling: the button to the size of the picture
    face = cv2.resize(face, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
    if pic is None or face.shape[0] < pic.shape[0] or face.shape[1] < pic.shape[1]:
        return None
    best = 0.0
    for s in (0.94, 1.0, 1.06):
        p = cv2.resize(pic, None, fx=s, fy=s)
        if p.shape[0] <= face.shape[0]:
            best = max(best, float(cv2.minMaxLoc(cv2.matchTemplate(face, p, cv2.TM_CCOEFF_NORMED))[1]))
    return (x + w // 2, y + h // 2) if best >= PLAY_MATCH else None


def _open(exe):
    """Start the launcher as if from Explorer: TACMonkey.exe's own library folder must not reach
    another program packed the same way."""
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    k = ctypes.windll.kernel32
    k.SetDllDirectoryW(None)
    try:
        subprocess.Popen([str(exe)], cwd=str(exe.parent), env=env, close_fds=True,
                         creationflags=0x00000008 | 0x00000200)   # detached, own group
    finally:
        base = getattr(__import__("sys"), "_MEIPASS", None)
        if base:
            k.SetDllDirectoryW(str(base))


class Starter:
    def __init__(self, log, stop, status=lambda s: None, farm=None):
        self.log, self.stop, self.status = log, stop, status
        self.farm = farm         # makes the GenesisFarm that walks home (tests)

    def sleep(self, s):
        end = time.time() + s
        while time.time() < end:
            if self.stop.is_set():
                raise CantStart("Stopped.")
            time.sleep(min(0.25, max(0.0, end - time.time())))

    def until(self, fn, secs, every=1.0):
        """fn()'s first answer that isn't nothing, or None after secs."""
        end = time.time() + secs
        while True:
            got = fn()
            if got or time.time() >= end:
                return got or None
            self.sleep(every)

    def run(self):
        """To the home screen from wherever the game is; CantStart says why not."""
        if closed():
            self.launch()
        self.mod()
        self.home()

    def launch(self):
        exe = launcher_exe()
        self.status("Opening the launcher")
        if self.until(launcher_window_on, COMES_BACK) is None:
            if not exe:
                raise CantStart(f"Couldn't find {LAUNCHER} - start the game yourself")
            self.log(f"Opening {LAUNCHER_TITLE}...")
            _open(exe)
            if self.until(launcher_window_on, LAUNCHER_WAIT) is None:
                raise CantStart("The launcher didn't open - start the game yourself")
        self.sleep(2)            # its window is drawn bit by bit
        self.status("Waiting for the launcher's Play")
        end, start, pressed, said = time.time() + PLAY_WAIT, time.time(), 0, False
        while closed():
            if time.time() > end:
                raise CantStart("The game didn't start - look at the launcher")
            hwnd, region = launcher_window()
            spot = play_button(gamewin.capture(hwnd, region)) if hwnd else None
            if spot and time.time() - pressed > PLAY_AGAIN:
                if self.press(hwnd, region, spot):
                    self.log("Pressed Play in the launcher.")
                    self.status("Waiting for the game")
                    pressed = time.time()
            elif not spot and not pressed and not said and time.time() - start > 20:
                said = True
                self.log("The launcher shows no Play yet (an update?). If it asks for something, "
                         "press it yourself - I'll carry on once the game opens.", "info")
            self.sleep(1)
        self.log("The game is starting.")

    def press(self, hwnd, region, spot):
        u = ctypes.windll.user32
        u.SetForegroundWindow(hwnd)
        self.sleep(0.4)
        x, y = region[0] + spot[0], region[1] + spot[1]
        if u.GetAncestor(u.WindowFromPoint(wintypes.POINT(x, y)), 2) != hwnd:
            return False         # something is over it: try again on the next look
        gamewin.touch_tap(hwnd, x, y)
        return True

    def mod(self):
        self.status("Waiting for the mod")
        t = time.time()

        def up():
            if closed() and time.time() - t > 30:
                raise CantStart("The game closed again while it was starting")
            return gamewin.mod_status()
        if self.until(up, MOD_WAIT, 2.0) is None:
            raise CantStart("The game is open, but the mod doesn't answer")

    def home(self):
        self.status("Going to the home screen")

        def shown():
            """The mod's list has something to press: the title, or any screen after it."""
            try:
                els = json.loads(gamewin.mod_send("list", timeout=5.0) or "[]")
            except ValueError:
                return None
            return way_back.at_title(els) or any(e.get("on") for e in els if isinstance(e, dict))
        self.until(shown, TITLE_WAIT, 2.0)
        for n in range(TRIES):
            try:
                self.make_farm().back_on_track("home")
                return
            except RuntimeError as e:   # still loading, or a message it couldn't close
                if n == TRIES - 1:
                    raise CantStart(f"The game is open, but it didn't get to the home screen: {e}")
                self.log(f"Not on the home screen yet ({e}) - trying again", "muted")
                self.sleep(10)

    def make_farm(self):
        if self.farm:
            return self.farm()
        import genesis_farm
        return genesis_farm.GenesisFarm(log=self.log, stop=self.stop)


def launcher_window_on():
    return launcher_window()[0]


def start(log, stop, status=lambda s: None):
    """Bring the game to its home screen. None, or why it couldn't."""
    if not allowed():
        return "This copy of TACMonkey doesn't start the game (test data folder)"
    try:
        Starter(log, stop, status).run()
    except CantStart as e:
        return str(e)
    return None
