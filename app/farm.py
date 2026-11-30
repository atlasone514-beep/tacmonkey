"""Story-farm button clicker for The Alchemist Code (native Windows client).

Loop it automates:
  map: newest quest -> team screen: Hire slot -> merc list: Wind tab, pick merc, Confirm -> Go!
  -> story: Skip -> Quest Missions screen: click -> results: End Quest -> repeat
When every quest on the map is cleared (finished counters, no new one), it taps
"To story selection" and then the newest act at the top of the act list. If the newest
act turns out to be finished too, it stops (next episode/chapter needs you).

Runs in the background: keep the game open and visible (e.g. on your 2nd screen) and use the
PC normally. It reads the game window directly, and taps buttons with an injected touch, so
your mouse stays where it is. Each tap gives the game focus for a split second, then hands it
back to the window you were using. The game must not be minimized, and the button being
tapped must not be covered by another window (it skips the tap and waits if it is).

Setup (once):
    pip install opencv-python numpy

Save the button images:
    python farm.py grab 01_quest_new  map screen, new quest: crop the "0/3" counter (with the dots)
    python farm.py grab 02_hire       team screen: the green "Hire" slot
    python farm.py grab 03_wind       merc list: the Wind (green swirl) tab while it is NOT selected
                                      (switch to another tab first, so it gets clicked only when needed)
    python farm.py grab 04_merc       merc list (Wind tab): the card of the merc you want
    python farm.py grab 05_confirm    "Hire ... for 1 Zeni?" popup: the blue "Confirm" button
    python farm.py grab 06_go         team screen: the red "Go!" button
    python farm.py grab 07_skip       story: the "Skip" button (top right)
    python farm.py grab 08_missions   "Quest Missions" screen: the title bar
    python farm.py grab 09_endquest   results screen: the "End Quest" button
    python farm.py grab 10_act        act list: the left end of an act panel (no "Act N" text)
    python farm.py grab x_quest_done  map screen, finished quest: its "3/3" counter with the star
    python farm.py grab x_back        map screen: the "To story selection" button
  Images starting with x_ are only used to detect the finished-act case, never tapped on their own.

Control window (start/pause/stop, run limit, live status and log):
    double-click farm_ui.pyw, or: python farm_ui.pyw

Check what it sees right now (no clicking):
    python farm.py test

Run:
    python farm.py run            (loops forever)
    python farm.py run 50         (stops after 50 End Quest clicks)
    python farm.py run nomerc     (skip the mercenary: straight from the team screen to Go!)
    F8 = pause/resume, F9 = quit (these work from any window)

Scripts (other setups, e.g. a Fire merc instead of the Wind one):
    Each folder in scripts/ is a script (Default is buttons/). Every captured image, in any of
    these folders, is in one shared pool, and each script picks the ones it uses: its
    script.json "use" list, e.g. "Default/02_hire", "Genesis/00_ok". Pick them in the
    window's Customize list. A script without a "use" list keeps the old rule: the Default
    images, with its own images replacing those with the same number.
    python farm.py scripts                           list them
    python farm.py grab 03_fire --script "Fire merc"  save an image into a script
    python farm.py test --script "Fire merc"
    python farm.py run --script "Fire merc"
  The window has a Script picker with Customize / New / Folder buttons for the same thing.

Buttons are checked in filename order and only ONE is clicked per scan, so the
number prefix is the priority. Files with the same number prefix (01_quest_new,
01_quest_done) are variants of one button and share its click cooldown. Keep the game
window the same size between `grab` and `run` (it rescales if it changed, but same size
matches best).
"""
import ctypes
import json
import re
import socket
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

import cv2
import numpy as np

VERSION = "1.8.2.1"   # TACMonkey release (the setup and the window show it)
MOD_VERSION = "1.3.1"  # TAC Auto Tap version shipped with this release (release/build.py checks it)
WINDOW_TITLE = "The Alchemist Code"
# APP_DIR holds your buttons, scripts and settings; RES_DIR the files shipped with the program.
# Run from source both are this folder; as the installed TACMonkey.exe, APP_DIR is the exe's
# folder and RES_DIR the bundled files.
if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).parent
    RES_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
else:
    APP_DIR = RES_DIR = Path(__file__).parent
BUTTON_DIR = APP_DIR / "buttons"
REF_FILE = BUTTON_DIR / "_ref_width.json"   # frame width each template was grabbed at
SCRIPTS_DIR = APP_DIR / "scripts"  # one folder per extra script (see load_templates)
DEFAULT_SCRIPT = "Default"                       # the buttons/ folder on its own
SPOTS_FILE = "taps.json"                         # optional fixed tap spots (see load_spots)
EVERY_FILE = BUTTON_DIR / "_every_script.json"   # buttons pressed in every script (see every_script_ids)
FLOW_FILE = "flow.json"                          # which button followed which in runs (FlowRecorder)
SCRIPT_FILE = "script.json"                      # per-script settings: {"use": [...], "count": [...]}
THRESHOLD = 0.85        # match confidence 0-1. Lower it if a button is missed.
COLOR_TOL = 14          # max mean colour difference (0-255) between an image and the screen
SCAN_INTERVAL = 0.25    # seconds between scans
CLICK_COOLDOWN = 2.0    # seconds before the same button can be clicked again
STALL_WARNING = 30      # warn if nothing matched for this many seconds
TOPMOST_BUTTONS = {"01", "10"}  # click the highest match (newest quest / act is at the top)
QUEST_BUTTON = "01"
DONE_MARKER, BACK_MARKER = "x_quest_done", "x_back"
COUNT_BUTTON = "09"  # default run counter (number prefix); each script can pick its own


def is_hire(name):
    """The Hire slot image(s): the only thing left untapped when skipping the merc. Without a
    Hire tap the merc list and its 'Hire for 1 Zeni?' popup never open, so the Wind tab, merc
    and Confirm images stay usable for other screens (Confirm also closes 'Skip this cutscene?')."""
    return "hire" in name.lower()
# Screens that close on a tap anywhere: tap this empty spot (fraction of the window) first, and
# alternate with the matched image if it's still up. The spot is pressable through the mod; the
# matched image (e.g. the "Quest Missions" title) isn't, so tapping it needs a touch tap.
TAP_ANYWHERE = {"08": (0.5, 0.93)}  # Quest Missions: black area below the panel
STUCK_REPEAT = 4  # same button tapped this many times in a row -> log it and save a screenshot
# Buttons that normally take extra taps: the results screen plays its EXP/item motions first and
# ignores End Quest / Try Again! until they finish.
STUCK_REPEAT_FOR = {"09": 10}
RESULTS_REPEAT = 10
STUCK_DIR = APP_DIR / "stuck"
ERROR_LOG = APP_DIR / "errors.log"   # full details of unexpected errors (newest last)


def log_error(where):
    """Append the current exception's full traceback to errors.log; returns the file's name.
    Call it inside an except block."""
    import traceback
    if type(sys.exc_info()[1]).__name__ == "Stop":   # Stop pressed: not an error
        return None
    try:
        with ERROR_LOG.open("a", encoding="utf-8") as f:
            f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} {where} (TACMonkey {VERSION}) ---\n")
            f.write(traceback.format_exc() + "\n")
        return ERROR_LOG.name
    except OSError:
        return None
VK_F8, VK_F9 = 0x77, 0x78

user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
user32.SetProcessDPIAware()
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.restype = wintypes.HWND


def find_window():
    """Return (hwnd, (left, top, width, height) of client area) or (None, None)."""
    hwnd = user32.FindWindowW(None, WINDOW_TITLE)
    if not hwnd or user32.IsIconic(hwnd):
        return None, None  # not running, or minimized
    rect = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    origin = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(origin))
    if rect.right <= 0 or rect.bottom <= 0:
        return None, None
    return hwnd, (origin.x, origin.y, rect.right, rect.bottom)


def window_state():
    """Why find_window() found no window: "not found", "minimized" or "no size"."""
    hwnd = user32.FindWindowW(None, WINDOW_TITLE)
    if not hwnd:
        return "not found"
    return "minimized" if user32.IsIconic(hwnd) else "no size"


# what the farm says while it has no picture of the game (see run and check)
NO_PICTURE = {
    "not found": f"Waiting: no window called '{WINDOW_TITLE}' - is the game running?",
    "minimized": "Waiting: the game is minimized - a minimized game isn't drawn, so there's "
                 "nothing to look at. Restore it; to keep it out of the way, put other windows "
                 "over it instead.",
    "no size": "Waiting: the game window has no size yet (still opening?)",
    "black": "Waiting: the game's picture comes back black - Windows isn't drawing it right now "
             "(on some PCs, while it's covered). With TAC Auto Tap 1.3 the farm reads the game's "
             "own picture instead (update TACMonkey with the game closed); until then keep part "
             "of it visible.",
}
FROZEN_AFTER = 20    # s: the game's picture unchanged this long while farming -> say so (once)
STILL = 0.05         # frame_change below this = the same picture (a picture Windows stopped
                     # updating comes back identical, 0.0; a quiet live screen measured 0.21+)


GAME_PICTURE_FOR = 60    # s: once Windows' picture fails, use the game's own for this long
STALE_CHECK = 3          # s: Windows' picture unchanged this long -> compare with the game's own
STALE_STUCK = 5          # s: ... but only once nothing was pressed this long, or a mod tap missed
STALE_BACKOFF_MAX = 120  # s: each check that finds Windows' picture fine doubles the wait, to this
STALE_DIFF = 2.0         # frame_change between the two above this = Windows' picture is stale


def mod_can_shot(status):
    """True if the running mod (its 'pong <version> ...') has the 'shot' command (1.3.0+)."""
    parts = (status or "").split()
    try:
        return len(parts) > 1 and tuple(int(x) for x in parts[1].split(".")[:2]) >= (1, 3)
    except ValueError:
        return False


def game_frame(region):
    """The frame the game just drew, read inside the game by the mod (mod 1.3 'shot'), sized to
    the window like capture() - or None. For PCs where Windows stops drawing a covered window."""
    import base64
    reply = mod_send("shot 70", timeout=6.0)
    if not reply or not reply.startswith("ok "):
        return None
    try:
        data = base64.b64decode(reply.split(" ", 2)[2])
        frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    except (IndexError, ValueError):
        return None
    if frame is None:
        return None
    if (frame.shape[1], frame.shape[0]) != (region[2], region[3]):
        frame = cv2.resize(frame, (region[2], region[3]), interpolation=cv2.INTER_AREA)
    return frame


def frame_change(a, b):
    """How much two captures differ (mean, 0-255, on small copies): ~0 = the same picture."""
    if a.shape != b.shape:
        return 255.0
    small = lambda f: cv2.resize(f, (96, 54), interpolation=cv2.INTER_AREA).astype(np.int16)
    return float(np.abs(small(a) - small(b)).mean())


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


def capture(hwnd, region):
    """Read the game window's own pixels (works while it's behind other windows).

    Returns None if the frame comes back black (e.g. the game isn't rendering).
    """
    w, h = region[2], region[3]
    hdc = user32.GetDC(hwnd)
    mdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mdc, bmp)
    user32.PrintWindow(hwnd, mdc, 1 | 2)  # PW_CLIENTONLY | PW_RENDERFULLCONTENT
    bih = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = (ctypes.c_char * (w * h * 4))()
    gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bih), 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mdc)
    user32.ReleaseDC(hwnd, hdc)
    frame = cv2.cvtColor(np.frombuffer(buf, np.uint8).reshape(h, w, 4), cv2.COLOR_BGRA2BGR)
    return frame if frame.mean() > 1 else None


class POINTER_INFO(ctypes.Structure):
    _fields_ = [("pointerType", ctypes.c_uint32), ("pointerId", ctypes.c_uint32),
                ("frameId", ctypes.c_uint32), ("pointerFlags", ctypes.c_uint32),
                ("sourceDevice", wintypes.HANDLE), ("hwndTarget", wintypes.HWND),
                ("ptPixelLocation", wintypes.POINT), ("ptHimetricLocation", wintypes.POINT),
                ("ptPixelLocationRaw", wintypes.POINT), ("ptHimetricLocationRaw", wintypes.POINT),
                ("dwTime", wintypes.DWORD), ("historyCount", ctypes.c_uint32),
                ("InputData", ctypes.c_int32), ("dwKeyStates", wintypes.DWORD),
                ("PerformanceCount", ctypes.c_uint64), ("ButtonChangeType", ctypes.c_int)]


class POINTER_TOUCH_INFO(ctypes.Structure):
    _fields_ = [("pointerInfo", POINTER_INFO), ("touchFlags", ctypes.c_uint32),
                ("touchMask", ctypes.c_uint32), ("rcContact", wintypes.RECT),
                ("rcContactRaw", wintypes.RECT), ("orientation", ctypes.c_uint32),
                ("pressure", ctypes.c_uint32)]


TOUCH_DOWN = 0x00010000 | 0x2 | 0x4   # POINTER_FLAG_DOWN | INRANGE | INCONTACT
TOUCH_UPDATE = 0x00020000 | 0x2 | 0x4  # POINTER_FLAG_UPDATE | INRANGE | INCONTACT
TOUCH_UP = 0x00040000                 # POINTER_FLAG_UP
# How long the finger stays down. The game draws only ~7 frames/s while it isn't the focused
# window, so a shorter tap can start and end between two frames and get missed.
TAP_HOLD = 0.2
_touch_ready = False


def _touch(x, y, flags):
    t = POINTER_TOUCH_INFO()
    t.pointerInfo.pointerType = 2  # PT_TOUCH
    t.pointerInfo.pointerFlags = flags
    t.pointerInfo.ptPixelLocation = wintypes.POINT(x, y)
    t.touchMask = 0x7  # contact area, orientation, pressure
    t.rcContact = wintypes.RECT(x - 2, y - 2, x + 2, y + 2)
    t.orientation = 90
    t.pressure = 32000
    return user32.InjectTouchInput(1, ctypes.byref(t))


# TAC Auto Tap: BepInEx plugin inside the game (D:\Games\...\TAC Auto Mod\src\TACAutoTap) that
# presses UI buttons from inside the game - no mouse, no focus change, works while covered.
MOD_PORT = 47613
USE_MOD = True
last_tap = ""  # how the last successful tap was done: "mod" or "touch" (for the log)
MOD_RETRY = 30.0      # after failing to reach the mod, wait this long before trying again
MOD_TAP_WAIT = 4.0    # a tap's reply wait: longer than the mod's own 3 s, so "err timeout" arrives
_mod_down_until = 0.0


_mod_call = threading.local()   # .error: why this thread's last mod_send gave None


def mod_send(command, timeout=3.0, force=False):
    """Send one line to the TAC Auto Tap mod and return its reply, or None if it isn't running.
    (Windows takes a moment to refuse a local connection, so a failure is remembered for
    MOD_RETRY seconds instead of slowing every tap down.)

    A connection that opens but gets no reply in time is different: the mod is running but the
    game is busy (loading) or another program holds the mod's one connection. That gives None
    too (mod_error() says "slow") but doesn't count as "not running" - before, one slow reply
    switched the farm to touch taps for MOD_RETRY seconds."""
    global _mod_down_until
    if not force and time.time() < _mod_down_until:
        _mod_call.error = "down"
        return None
    try:
        s = socket.create_connection(("127.0.0.1", MOD_PORT), timeout=0.5)
    except OSError:
        _mod_down_until = time.time() + MOD_RETRY
        _mod_call.error = "down"
        return None
    try:
        with s:
            s.settimeout(timeout)
            s.sendall((command + "\n").encode("ascii"))
            reply = s.makefile("r", encoding="utf-8").readline().strip() or None
    except OSError:
        _mod_call.error = "slow"
        return None
    _mod_down_until = 0.0  # reachable again (e.g. a forced ping after the game started)
    _mod_call.error = None
    return reply


def mod_error():
    """Why this thread's last mod_send returned None: "down" (not running), "slow" (no reply in
    time) or None."""
    return getattr(_mod_call, "error", None)


def mod_status():
    """'pong <version> <w>x<h>' from the mod, or None if it isn't running."""
    reply = mod_send("ping", timeout=2.0, force=True)
    return reply if reply and reply.startswith("pong") else None


def go_home(log=print, stop=None):
    """After a finished script: walk the game back to the home screen with the menu map (only
    Back and close buttons are pressed). Needs the mod. True if it got there."""
    if not mod_status():
        log("Couldn't go to the home screen: that needs the TAC Auto Tap mod.")
        return False
    import genesis_farm   # (it imports this module)
    f = genesis_farm.GenesisFarm(log=log, stop=stop)
    try:
        f.navigator.go("home")
    except genesis_farm.Stop:
        return False
    except RuntimeError as e:
        log(f"Couldn't go to the home screen: {e}")
        return False
    log("Back on the home screen.")
    return True


def mod_mismatch(status):
    """A warning if the running mod isn't the version this app came with, else None."""
    parts = (status or "").split()
    if len(parts) < 2 or parts[1] == MOD_VERSION:
        return None
    return (f"The game has TAC Auto Tap {parts[1]}, but this TACMonkey is made for {MOD_VERSION}. "
            "Close the game and run the TACMonkey setup (or the update) to bring them in step - "
            "some buttons may not work until then.")


last_mod_miss = 0.0   # when a mod tap last found nothing pressable at the point (stale picture?)


def mod_tap(hwnd, x, y):
    """Ask the mod to press what's at screen point (x, y). Returns its 'ok ...' reply, or None if
    the mod isn't running or found nothing pressable there (the caller then touch-taps)."""
    rect, origin = wintypes.RECT(), wintypes.POINT(0, 0)
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    user32.ClientToScreen(hwnd, ctypes.byref(origin))
    if rect.right <= 0 or rect.bottom <= 0:
        return None
    fx, fy = (x - origin.x) / rect.right, (y - origin.y) / rect.bottom
    reply = mod_send(f"tap {fx:.5f} {fy:.5f}", timeout=MOD_TAP_WAIT)
    if reply and reply.startswith("ok"):
        return reply
    if reply and reply.startswith(("nohandler", "notfound")):
        global last_mod_miss
        last_mod_miss = time.time()   # nothing pressable where the picture showed a button
    if (reply and reply.startswith("err timeout")) or (reply is None and mod_error() == "slow"):
        # the game was busy: the tap waits in the mod's queue and runs when the game catches up.
        # Touch-tapping as well pressed the button twice.
        return "late"
    return None


def tap(hwnd, x, y):
    """Tap screen point (x, y) on the game. Through the TAC Auto Tap mod when it's running and
    there is a UI button there (mouse and focus untouched); otherwise a touch tap that gives
    focus and the cursor back afterwards.

    Returns False (and taps nothing) if the touch tap is needed but another window covers the point.
    """
    global _touch_ready, last_tap
    x, y = int(x), int(y)
    reply = mod_tap(hwnd, x, y) if USE_MOD else None
    if reply:
        last_tap = "mod, late - the game was busy" if reply == "late" else "mod"
        return True
    if user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(x, y)), 2) != hwnd:
        return False
    last_tap = "touch"
    if not _touch_ready:
        _touch_ready = bool(user32.InitializeTouchInjection(1, 3))  # 1 contact, no feedback
    prev = user32.GetForegroundWindow()
    cursor = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(cursor))
    _touch(x, y, TOUCH_DOWN)
    end = time.time() + TAP_HOLD
    while time.time() < end:
        time.sleep(0.03)
        _touch(x, y, TOUCH_UPDATE)  # keep the contact alive while held
    _touch(x, y, TOUCH_UP)
    time.sleep(0.1)
    if prev and prev != hwnd and user32.GetForegroundWindow() != prev:
        user32.SetForegroundWindow(prev)
    user32.SetCursorPos(cursor.x, cursor.y)
    return True


def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def list_scripts():
    """Default plus every folder in scripts/."""
    extra = sorted(d.name for d in SCRIPTS_DIR.iterdir() if d.is_dir()) if SCRIPTS_DIR.is_dir() else []
    return [DEFAULT_SCRIPT] + extra


def script_dir(script=None):
    return SCRIPTS_DIR / script if script and script != DEFAULT_SCRIPT else BUTTON_DIR


NUMBERED = re.compile(r"^(\d+)_")


def group_key(name, steps=None):
    """The step an image belongs to (images of one step are variants of one button): the step
    the script assigns it (script.json "steps"), else an old-style number prefix (07_skip and
    07_talk are step 07), else the image is a step of its own. x_ markers are their own name."""
    if steps and name in steps:
        return steps[name]
    if name.startswith("x_"):
        return name
    m = NUMBERED.match(name)
    return m.group(1) if m else name


# What a step does besides "tap it when seen". Old numbered buttons get these by number (01 =
# topmost + new quest, 10 = topmost, 08 = empty spot); any step can have them set in Customize.
STEP_OPTIONS = {
    "top": "Tap the highest one (the newest quest or act is at the top)",
    "spot": "Tap an empty spot first (screens that close on a tap anywhere)",
    "quest": "It's the new-quest button (tells when an act is finished)",
}
OLD_OPTIONS = {"01": {"top", "quest"}, "10": {"top"}, "08": {"spot"}}
EMPTY_SPOT = (0.5, 0.93)   # where "tap an empty spot" taps: below the Quest Missions panel
# The usual order of a story run, for steps without a priority list: a step whose name starts
# with one of these words sorts at that place. Numbered steps keep their number order.
STARTER_ORDER = (("quest", "new quest"), ("skip",), ("hire",), ("wind",), ("merc",),
                 ("confirm",), ("go",), ("auto",), ("talk",), ("missions",),
                 ("end quest", "endquest", "try again", "tryagain"), ("act", "next act"))


# Steps that start another run (a script that counts runs on Go has only just started its last
# quest at the limit: "finish, then home" lets it finish and stops at the next of these)
START_WORDS = ("go", "try again", "tryagain", "retry", "again")
FINISH_WAIT = 20 * 60   # s: the last quest gets this long to finish before the script stops


def is_start_step(key):
    low = key.lower()
    return any(low == w or low.startswith(w + " ") or low.startswith(w + "_") for w in START_WORDS)


def step_rank(key):
    if key.isdigit():
        return (0, int(key), "")
    low = key.lower()
    for i, words in enumerate(STARTER_ORDER):
        if any(low == w or low.startswith(w + " ") or low.startswith(w + "_") for w in words):
            return (1, i, low)
    return (2, 0, low)


def step_sort(keys):
    """Steps in their default priority order (see STARTER_ORDER)."""
    return sorted(keys, key=step_rank)


def step_options(script=None):
    """{step: set of STEP_OPTIONS keys}: what the script set in Customize, plus the old
    numbered defaults for steps it never set."""
    raw = script_settings(script).get("options", {})
    out = {k: {o for o in v if o in STEP_OPTIONS} for k, v in raw.items()
           if isinstance(k, str) and isinstance(v, list)} if isinstance(raw, dict) else {}
    for key, opts in OLD_OPTIONS.items():
        out.setdefault(key, set(opts))
    return out


def set_step_option(script, key, option, on):
    settings = script_settings(script)
    raw = settings.get("options") if isinstance(settings.get("options"), dict) else {}
    opts = step_options(script).get(key, set())
    opts = opts | {option} if on else opts - {option}
    raw[key] = sorted(opts)
    settings["options"] = dict(sorted(raw.items()))
    _write_settings(script, settings)


def step_map(script=None):
    """{image name: step} the script assigns by hand (variants grouped in Customize)."""
    steps = script_settings(script).get("steps", {})
    return {k: v for k, v in steps.items() if isinstance(k, str) and isinstance(v, str)} \
        if isinstance(steps, dict) else {}


def set_step(script, name, key):
    """Put image `name` into step `key` for this script (None = its own default step)."""
    before = rank_steps(script_steps(script), priority_order(script))
    settings = script_settings(script)
    steps = step_map(script)
    if key is None or key == group_key(name):
        steps.pop(name, None)
    else:
        steps[name] = key
    if steps:
        settings["steps"] = dict(sorted(steps.items()))
    else:
        settings.pop("steps", None)
    _write_settings(script, settings)
    added = [k for k in script_steps(script) if k not in before]
    if added and before:  # a step split off goes to the bottom of the priority
        set_priority_order(script, [k for k in before if k in script_steps(script)] + added)


def script_steps(script=None):
    """The steps this script's picked images make up (markers and built-ins left out), in plain
    sort order - the starting point that priority_order reorders."""
    steps = step_map(script)
    names = [i.split("/", 1)[1] for i in used_ids(script) if i not in ACTIONS]
    return step_sort({group_key(n, steps) for n in names if not n.startswith("x_")})


def load_refs(folder=BUTTON_DIR):
    ref_file = folder / REF_FILE.name
    return json.loads(ref_file.read_text()) if ref_file.exists() else {}


def grab(name, script=None):
    """Drag a box on a fresh capture of the game and save it as <name>.png in the script's folder."""
    hwnd, region = find_window()
    if not region:
        sys.exit(f"Window '{WINDOW_TITLE}' not found or minimized.")
    frame = capture(hwnd, region)
    if frame is None:
        sys.exit("Captured a black frame - make sure the game is open and not minimized.")
    x, y, w, h = cv2.selectROI("Drag a box around the button, ENTER to save, C to cancel",
                               frame, showCrosshair=False)
    cv2.destroyAllWindows()
    if w == 0 or h == 0:
        sys.exit("Cancelled.")
    out = save_image(script, name, frame[y:y + h, x:x + w], frame.shape[1])
    print(f"Saved {out} (grabbed at window width {frame.shape[1]})")
    return out


def save_image(script, name, img, ref_width):
    """Save a button image into a script folder, with the window width it was cut at."""
    folder = script_dir(script)
    folder.mkdir(parents=True, exist_ok=True)
    if img.ndim == 3 and img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    out = folder / f"{name}.png"
    cv2.imwrite(str(out), img)
    refs = load_refs(folder)
    refs[name] = int(ref_width)
    (folder / REF_FILE.name).write_text(json.dumps(refs, indent=2))
    return out


def remove_image(script, name):
    """Take an image out of a script (moved to its _old folder, not deleted)."""
    folder = script_dir(script)
    old = folder / "_old"
    old.mkdir(exist_ok=True)
    (folder / f"{name}.png").replace(old / f"{name}.png")
    refs = load_refs(folder)
    refs.pop(name, None)
    (folder / REF_FILE.name).write_text(json.dumps(refs, indent=2))


# ---------- item goal: stop when you own N of an item ----------
GOAL_DIR = "_goal"        # in a script's folder: the goal item's picture (not a button)
GOAL_GAP = 5.0            # icon unseen this long = the results screen was left (next sighting
                          # is the next run's)
OWNED_RE = re.compile(r"\(Owned:?\s*(\d+)\)")


def goal_image_path(script=None):
    return script_dir(script) / GOAL_DIR / "item.png"


def load_goal(script=None):
    """The script's item goal: {"count": N (0 = off), "ref": capture width, "name": the item's
    name (picked from a results screen, or read from the game), "img": the picture or None,
    "owned" / "got" / "seen": the last reading (how many owned, how many that run dropped, when)
    - each None until read}, or None if it has none."""
    g = script_settings(script).get("goal")
    g = g if isinstance(g, dict) else {}
    f = goal_image_path(script)
    img = cv2.imread(str(f)) if f.exists() else None
    if img is None and not g:
        return None
    count, ref, name = g.get("count"), g.get("ref"), g.get("name")

    def num(v):
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None

    return {"count": count if isinstance(count, int) and count > 0 else 0,
            "ref": ref if isinstance(ref, int) and 100 <= ref <= 10000 else None,
            "name": name if isinstance(name, str) and name else None,
            "img": img, "owned": num(g.get("owned")), "got": num(g.get("got")),
            "seen": num(g.get("seen"))}


GOAL_TOP = 0.65   # share of the goal picture that is matched (from the top)


def goal_template(goal):
    """The part of the goal picture to look for: its top. The results screen draws the drop
    count ("x85") over the bottom of the icon, and it changes every run - with it, a captured
    icon scored 0.79 on the results screen; its top 65% scores 0.97."""
    img = goal["img"]
    return img[:max(8, int(img.shape[0] * GOAL_TOP))]


def set_goal(script, **changes):
    """Change the script's goal settings (count / ref / name); a value of None removes it."""
    settings = script_settings(script)
    g = settings.get("goal") if isinstance(settings.get("goal"), dict) else {}
    for k, v in changes.items():
        if v is None:
            g.pop(k, None)
        else:
            g[k] = v
    if g:
        settings["goal"] = g
    else:
        settings.pop("goal", None)
    _write_settings(script, settings)


def set_goal_image(script, img, ref_width):
    """Save the goal item's picture (cut from the game at window width ref_width)."""
    f = goal_image_path(script)
    f.parent.mkdir(parents=True, exist_ok=True)
    if img.ndim == 3 and img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    cv2.imwrite(str(f), img)
    set_goal(script, ref=int(ref_width), name=None, owned=None, got=None, seen=None)
    # (a new item: its name and count are read again)
    return f


def clear_goal(script):
    """Remove the item goal (its picture goes to the script's _old folder, not erased)."""
    f = goal_image_path(script)
    if f.exists():
        old = script_dir(script) / "_old"
        old.mkdir(exist_ok=True)
        f.replace(old / f"goal item {time.strftime('%Y%m%d-%H%M%S')}.png")
    set_goal(script, count=None, ref=None, name=None, owned=None, got=None, seen=None)


def grab_goal(script=None):
    """Drag a box round the item's icon on a fresh capture of the game; saves it as the goal."""
    hwnd, region = find_window()
    if not region:
        sys.exit(f"Window '{WINDOW_TITLE}' not found or minimized.")
    frame = capture(hwnd, region)
    if frame is None:
        sys.exit("Captured a black frame - make sure the game is open and not minimized.")
    x, y, w, h = cv2.selectROI("Drag a box around the item's icon (just the picture), ENTER to "
                               "save, C to cancel", frame, showCrosshair=False)
    cv2.destroyAllWindows()
    if w == 0 or h == 0:
        sys.exit("Cancelled.")
    return set_goal_image(script, frame[y:y + h, x:x + w], frame.shape[1])


def drop_texts(chunk):
    return [t.replace("\xa0", " ").strip() for t in re.findall(r"text:([^,\]]*)", chunk)]


DROP_LIST = "itemlist"   # a results screen's drop list: .../itemlist_new/... (quests) or
                         # .../itemlist/... (boss battles)
GOAL_POLL = 0.7          # seconds between looks for the drop list (goal found by name)
DROP_NAME_RE = re.compile(r"\bname=([^,{}=]+?),type=")


def parse_drops(reply):
    """The entries of an "itemsof" reply for a drop list: [{"node", "name", "got", "owned"}]
    (got / owned None if not shown). Entries without an item name are left out."""
    out = []
    for chunk in (reply or "").split(" ||| ")[1:]:
        node = re.match(r"#(\d+) ", chunk)
        m = DROP_NAME_RE.search(chunk)
        name = " ".join(re.sub(r"<[^>]*>", " ", m.group(1)).replace("\xa0", " ").split()) \
            if m else ""
        if not (node and name):
            continue
        t = drop_texts(chunk)
        i = next((i for i, x in enumerate(t) if OWNED_RE.search(x)), None)
        owned = int(OWNED_RE.search(t[i]).group(1)) if i is not None else None
        got = re.fullmatch(r"[x×X]?\s*(\d+)", t[i - 1]) if i else None
        out.append({"node": int(node.group(1)), "name": name,
                    "got": int(got.group(1)) if got else None, "owned": owned})
    return out


def results_drops():
    """The drops on the results screen showing now, read through the mod (every entry, even
    ones scrolled out of view): see parse_drops. None if no drop list is showing or the mod
    doesn't answer."""
    reply = mod_send(f"itemsof {DROP_LIST}", timeout=6.0)
    if not reply or not reply.startswith("ok"):
        return None
    return parse_drops(reply)


def drop_numbers(text):
    """(dropped, owned) from a results-screen drop's text in the mod's "list", e.g.
    "* | 89 | (Owned: 10498)" -> (89, 10498); None if it shows no "(Owned"."""
    parts = [t.strip() for t in str(text or "").replace("\xa0", " ").split("|")]
    i = next((i for i, t in enumerate(parts) if OWNED_RE.search(t)), None)
    if i is None:
        return None
    got = re.fullmatch(r"[x×X]?\s*(\d+)", parts[i - 1]) if i > 0 else None
    return int(got.group(1)) if got else None, int(OWNED_RE.search(parts[i]).group(1))


def drop_box(drop):
    """(x, y, w, h) of results-screen drop `drop` (from results_drops; centre and size, as
    fractions of the window), from the mod's "list"; None if it isn't listed.

    Matched by the count and owned it shows, not by number: "list" names the drops Node_0,
    Node_1 ... while "itemsof" numbers the list's children, a hidden template first (Node_5 is
    itemsof #6)."""
    if drop.get("owned") is None:
        return None
    reply = mod_send("list", timeout=5.0)
    try:
        els = json.loads(reply) if reply else []
    except ValueError:
        return None
    if any("CloseMissionDetail" in str(e.get("path", "")) for e in els if isinstance(e, dict)):
        return None   # the Quest Missions page is over the drops (the list is filled already)
    for e in els:
        path = str(e.get("path", "")) if isinstance(e, dict) else ""
        if (DROP_LIST in path and path.endswith("dropitem")
                and all(isinstance(e.get(k), (int, float)) for k in "xywh")
                and drop_numbers(e.get("text")) == (drop.get("got"), drop["owned"])):
            return e["x"], e["y"], e["w"], e["h"]
    return None


def pick_goal(script, drop):
    """Make results-screen drop `drop` (from results_drops) the script's goal item: its name
    and owned count, plus its icon cut from the game (the row's thumbnail, and how the goal is
    seen when the mod isn't running). Returns True if the icon was cut too."""
    box = drop_box(drop)
    hwnd, region = find_window()
    frame = capture(hwnd, region) if region and box else None
    cut = None
    if frame is not None:
        h, w = frame.shape[:2]
        x0, x1 = int((box[0] - box[2] / 2) * w), int((box[0] + box[2] / 2) * w)
        y0, y1 = int((box[1] - box[3] / 2) * h), int((box[1] + box[3] / 2) * h)
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
        if x1 - x0 >= 12 and y1 - y0 >= 12:
            cut = frame[y0:y1, x0:x1]
            if cv2.cvtColor(cut, cv2.COLOR_BGR2GRAY).std() < 15:
                cut = None   # an empty slot: the drops show one by one, this one not yet
    if cut is not None:
        set_goal_image(script, cut, frame.shape[1])
    else:   # no icon: an old item's picture would be matched as this item - put it away
        f = goal_image_path(script)
        if f.exists():
            old = script_dir(script) / "_old"
            old.mkdir(exist_ok=True)
            f.replace(old / f"goal item {time.strftime('%Y%m%d-%H%M%S')}.png")
    set_goal(script, name=drop["name"], owned=drop["owned"], got=None,
             seen=time.time() if drop["owned"] is not None else None)
    return cut is not None


def listed_drop(fx, fy):
    """(dropped, owned) of the results-screen drop at (fx, fy), from the mod's "list": a normal
    quest's results list each drop as e.g. "* | 89 | (Owned: 10498)" at .../itemlist_new/
    viewport/content/Node_0/dropitem, with its position (no item name). None if there's none."""
    reply = mod_send("list", timeout=5.0)
    try:
        els = json.loads(reply) if reply else []
    except ValueError:
        return None
    best = None
    for e in els:
        if not (isinstance(e, dict) and str(e.get("path", "")).endswith("dropitem")
                and "itemlist" in str(e.get("path", "")) and OWNED_RE.search(str(e.get("text", "")))
                and isinstance(e.get("x"), (int, float)) and isinstance(e.get("y"), (int, float))):
            continue
        dx, dy = abs(e["x"] - fx), abs(e["y"] - fy)
        if dx > e.get("w", 0.08) * 0.75 or dy > e.get("h", 0.13):   # not this icon's entry
            continue
        if best is None or dx + dy < best[0]:
            best = (dx + dy, e)
    if not best:
        return None
    got, owned = drop_numbers(best[1]["text"])
    node = re.search(r"/Node_(\d+)/", best[1]["path"])
    return got, owned, int(node.group(1)) if node else None


def listed_name(got, owned):
    """The name of the drop showing (got, owned) on the results screen, read through the mod's
    "itemsof" (mod 1.3+; the list is found by its path, past the skip button). None if unknown
    or if drops with different names show the same numbers.

    By the numbers, not the drop's number: "itemsof" counts a hidden template first, so the
    "list"'s Node_5 is its #6 (by number, the farm read the next drop's name)."""
    if owned is None:
        return None
    names = {d["name"] for d in results_drops() or () if (d["got"], d["owned"]) == (got, owned)}
    return names.pop() if len(names) == 1 else None


def read_drop(fx, fy, want=None):
    """Through the mod, the reward under (fx, fy) (fractions of the window): (item name, how many
    dropped, how many owned) - each None if it can't be read.

    want: the goal item's name once known. Some drops look nearly alike (the gear Diagram
    scrolls differ only in the small figure), so the picture can match the wrong one: the
    entry is then picked from the reward list by name, wherever the picture matched. Returns
    None if the list was read and that item isn't in it.

    A normal quest's results screen has a skip button over everything, so pointing at the icon
    reaches that button; there the count and owned come from the mod's list instead (by
    position, without the name)."""
    listed = listed_drop(fx, fy)
    if listed:
        got, owned, node = listed
        name = listed_name(got, owned)   # mod 1.3: the drop's name, from the list by its path
        if want and name and name != want:
            return None            # a look-alike icon: not the goal item
        return name or want, got, owned
    reply = mod_send(f"inspect {fx:.4f} {fy:.4f}", timeout=5.0) or ""
    m = re.search(r"\bname=([^,<>{}=]+?),type=", reply)
    name = want or (m.group(1).strip() if m else None)
    items = mod_send(f"items {fx:.4f} {fy:.4f}", timeout=8.0) or ""
    chunks = items.split(" ||| ")[1:] if items.startswith("ok") else []
    if name:
        named = [c for c in chunks if f"name={name},type=" in c]
        if want and not named and any(",type=" in c for c in chunks):
            return None   # the list names its items, and this one isn't among them
        chunks = named
    if len(chunks) != 1:   # no list, or can't tell which entry: the icon's own description
        chunks = [reply] if OWNED_RE.search(reply) else []
    if not chunks:
        return name, None, None
    t = drop_texts(chunks[0])
    i = next((i for i, x in enumerate(t) if OWNED_RE.search(x)), None)
    if i is None:
        return name, None, None
    owned = int(OWNED_RE.search(t[i]).group(1))
    # the dropped count sits just before "(Owned" and reads "12", "x12" or "×12"
    got = re.fullmatch(r"[x×X]?\s*(\d+)", t[i - 1]) if i > 0 else None
    return name, int(got.group(1)) if got else None, owned


def script_settings(script=None):
    f = script_dir(script) / SCRIPT_FILE
    try:
        settings = json.loads(f.read_text())
    except (OSError, ValueError):
        return {}
    return settings if isinstance(settings, dict) else {}   # e.g. a hand-edited "[]"


def new_script_settings(script):
    """A new script starts with nothing picked (a folder without script.json would use every
    Default image, the old behaviour kept for scripts made before the pool existed)."""
    _write_settings(script, {"use": []})


def _write_settings(script, settings):
    folder = script_dir(script)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / SCRIPT_FILE).write_text(json.dumps(settings, indent=2))


IMPORT_SKIP = {"_old", "_original", "__pycache__"}


def import_buttons(src):
    """Copy button images and scripts from another copy of this program (a folder holding
    buttons/ and/or scripts/, or a buttons folder itself). Files already here are kept.
    Returns (images copied, scripts touched, files skipped because they already exist)."""
    import shutil
    src = Path(src)
    if src.name.lower() == "buttons" and not (src / "buttons").is_dir():
        pairs = [(src, BUTTON_DIR)]
    else:
        pairs = [(src / "buttons", BUTTON_DIR)]
        if (src / "scripts").is_dir():
            pairs += [(d, SCRIPTS_DIR / d.name) for d in sorted((src / "scripts").iterdir())
                      if d.is_dir() and d.name not in IMPORT_SKIP]
    images = skipped = 0
    scripts = set()
    for frm, to in pairs:
        if not frm.is_dir() or frm.resolve() == to.resolve():
            continue
        for f in sorted(frm.iterdir()):
            if not f.is_file() or f.suffix.lower() not in (".png", ".json"):
                continue
            out = to / f.name
            if out.exists():
                skipped += 1
                continue
            to.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, out)
            if f.suffix.lower() == ".png":
                images += 1
            scripts.add(DEFAULT_SCRIPT if to == BUTTON_DIR else to.name)
    return images, sorted(scripts), skipped


# ---------- sharing a script as one file ----------
SHARE_EXT = ".tacscript"   # a zip: manifest.json + images/<name>.png
SHARE_FORMAT = 1
SHARE_MAX_IMAGES = 400
SHARE_MAX_IMAGE_BYTES = 5_000_000
SHARE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,80}$")


class ShareError(Exception):
    pass


def export_script(script, path):
    """Write one script to a .tacscript file: the images it uses (wherever they live), their
    capture widths, its run counter, tap spots and built-in actions.

    Returns (images written, names renamed {old: new}, ids missing on disk)."""
    import zipfile
    want = used_ids(script)
    actions = [i for i in want if i in ACTIONS]
    pool = {bid: (name, home) for bid, name, home, _, _ in library()}
    counters = counter_names(script)
    src_steps = step_map(script)
    images, renamed, missing, out_steps = {}, {}, [], {}
    files, out_of, press_images = {}, {}, {}
    targets = press_targets(script)   # 'When seen, press' buttons travel along, unpicked
    extra = sorted({t["image"] for t in targets.values() if "image" in t} - set(want))
    for bid in sorted(i for i in want if i not in ACTIONS) + extra:
        if bid not in pool:
            missing.append(bid)
            continue
        name, home = pool[bid]
        src = script_dir(home) / f"{name}.png"
        data = src.read_bytes()
        out = name
        if out in files and files[out] != data:  # same name from two folders: keep both
            n = 2
            while f"{name}_{n}" in files:
                n += 1
            out = f"{name}_{n}"
            renamed[f"{home}/{name}"] = out
        out_of[bid] = out
        if out in files:
            continue  # the very same image twice
        files[out] = data
        if bid in extra:   # only pressed through 'When seen, press': kept apart from "images"
            press_images[out] = {"ref": load_refs(script_dir(home)).get(name)}
            continue       # so versions before it don't make it a step of its own
        images[out] = {"ref": load_refs(script_dir(home)).get(name),
                       "count": name in counters}
        step = group_key(name, src_steps)
        if step != group_key(out):
            out_steps[out] = step
    if not files and not actions:
        raise ShareError("This script has no buttons picked - nothing to export.")
    pairs, _ = load_flow(script)  # the learned arrows travel along (renamed images left out)
    flow = {f"{a}>{b}": n for (a, b), n in pairs.items() if a in images and b in images and
            a not in renamed.values() and b not in renamed.values()}
    manifest = {"format": SHARE_FORMAT, "app_version": VERSION, "name": script,
                "images": images, "actions": actions, "flow": flow,
                "order": priority_order(script), "steps": out_steps,
                "options": {k: sorted(v) for k, v in step_options(script).items()
                            if any(group_key(n, out_steps) == k for n in images)},
                "spots": {k: list(v) for k, v in load_spots(script).items()}}
    press_as = {}
    for name, t in targets.items():
        if name not in images or name in renamed.values():
            continue
        if "spot" in t:
            press_as[name] = {"spot": list(t["spot"])}
        elif t["image"] in out_of:
            press_as[name] = {"image": out_of[t["image"]]}
    if press_as:
        manifest["press_as"] = press_as
        manifest["press_images"] = {k: v for k, v in press_images.items()
                                    if any(t.get("image") == k for t in press_as.values())}
    goal = load_goal(script)
    if goal and goal["img"] is not None:
        manifest["goal"] = {"count": goal["count"], "ref": goal["ref"], "name": goal["name"]}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        for name, data in files.items():
            if name in images:
                z.writestr(f"images/{name}.png", data)
            elif name in manifest.get("press_images", {}):
                z.writestr(f"press/{name}.png", data)
        if "goal" in manifest:
            z.write(goal_image_path(script), "goal/item.png")
    return len(images) + len(manifest.get("press_images", {})), renamed, missing


def free_script_name(name):
    """name, or 'name (2)', 'name (3)' ... whichever isn't taken yet."""
    taken = {s.lower() for s in list_scripts()}
    out, n = name, 2
    while out.lower() in taken:
        out, n = f"{name} ({n})", n + 1
    return out


def import_script(path, name=None):
    """Make a new script from a .tacscript file. Nothing that's already here is touched: the
    images go into the new script's own folder. Returns (script name, images, notes)."""
    import zipfile
    try:
        z = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as e:
        raise ShareError(f"Not a TACMonkey script file ({e}).") from e
    with z:
        try:
            manifest = json.loads(z.read("manifest.json").decode("utf-8"))
        except (KeyError, ValueError, UnicodeDecodeError) as e:
            raise ShareError("Not a TACMonkey script file (no readable manifest).") from e
        if not isinstance(manifest, dict) or manifest.get("format") != SHARE_FORMAT:
            raise ShareError("This script file is from a different TACMonkey version - "
                             "update TACMonkey and try again.")
        images = manifest.get("images") or {}
        if not isinstance(images, dict) or len(images) > SHARE_MAX_IMAGES:
            raise ShareError("The script file's image list is broken.")
        notes = []
        decoded, press_decoded = {}, {}   # press_*: 'When seen, press' pictures (1.6+)
        press_images = manifest.get("press_images") or {}
        if not isinstance(press_images, dict) or \
                len(images) + len(press_images) > SHARE_MAX_IMAGES:
            press_images = {}
        for folder_name, listed, into in (("images", images, decoded),
                                          ("press", press_images, press_decoded)):
            for img_name, meta in listed.items():
                if not isinstance(img_name, str) or not SHARE_NAME.match(img_name) or \
                        not isinstance(meta, dict) or img_name in decoded:
                    raise ShareError(f"Unsafe image name in the script file: {img_name!r}")
                try:
                    info = z.getinfo(f"{folder_name}/{img_name}.png")
                except KeyError:
                    notes.append(f"{img_name} is listed but missing from the file - skipped")
                    continue
                if info.file_size > SHARE_MAX_IMAGE_BYTES:
                    raise ShareError(f"{img_name}.png is too large to be a button image.")
                img = cv2.imdecode(np.frombuffer(z.read(info), np.uint8), cv2.IMREAD_COLOR)
                if img is None:
                    raise ShareError(f"{img_name}.png isn't a readable image.")
                into[img_name] = (img, meta)
        raw_actions = manifest.get("actions")
        actions = [a for a in raw_actions if isinstance(a, str) and a in ACTIONS] \
            if isinstance(raw_actions, list) else []
        if not decoded and not actions:
            raise ShareError("The script file has no buttons in it.")
        spots = {}
        raw_spots = manifest.get("spots")
        for key, val in (raw_spots.items() if isinstance(raw_spots, dict) else []):
            try:
                x, y = float(val[0]), float(val[1])
            except (TypeError, ValueError, IndexError, KeyError):
                continue
            if isinstance(key, str) and SHARE_NAME.match(key) and 0 <= x <= 1 and 0 <= y <= 1:
                spots[key] = [x, y]
        goal = None   # the item goal: its picture and settings, checked like the buttons
        raw_goal = manifest.get("goal")
        if isinstance(raw_goal, dict):
            try:
                info = z.getinfo("goal/item.png")
                if info.file_size <= SHARE_MAX_IMAGE_BYTES:
                    img = cv2.imdecode(np.frombuffer(z.read(info), np.uint8), cv2.IMREAD_COLOR)
                    if img is not None:
                        count, ref, gname = (raw_goal.get("count"), raw_goal.get("ref"),
                                             raw_goal.get("name"))
                        goal = (img, count if isinstance(count, int) and 0 < count < 10**9 else 0,
                                ref if isinstance(ref, int) and 100 <= ref <= 10000 else None,
                                gname[:80] if isinstance(gname, str) else None)
            except KeyError:
                notes.append("The item goal's picture is missing from the file - skipped")
        flow = {}
        raw_flow = manifest.get("flow") or {}
        for key, n in (raw_flow.items() if isinstance(raw_flow, dict) else []):
            a, _, b = str(key).partition(">")
            if a in decoded and b in decoded and isinstance(n, int) and 0 < n < 10**7:
                flow[f"{a}>{b}"] = n

    wanted = str(name or manifest.get("name") or Path(path).stem)
    wanted = "".join(c for c in wanted if c not in '\\/:*?"<>|').strip(" .") or "Imported"
    if wanted == DEFAULT_SCRIPT:
        wanted = "Imported"
    script = free_script_name(wanted[:60])
    folder = script_dir(script)
    folder.mkdir(parents=True)
    refs = {}
    for img_name, (img, meta) in {**decoded, **press_decoded}.items():
        cv2.imwrite(str(folder / f"{img_name}.png"), img)  # re-encoded: only pixels come in
        ref = meta.get("ref")
        if isinstance(ref, int) and 100 <= ref <= 10000:
            refs[img_name] = ref
    (folder / REF_FILE.name).write_text(json.dumps(refs, indent=2))
    if spots:
        (folder / SPOTS_FILE).write_text(json.dumps(spots, indent=2))
    if flow:
        (folder / FLOW_FILE).write_text(json.dumps({"pairs": flow, "pressed": {}}, indent=2))
    settings = {
        "use": sorted([f"{script}/{n}" for n in decoded] + actions),
        "count": sorted(n for n, (_, meta) in decoded.items() if meta.get("count") is True)}
    raw_steps = manifest.get("steps")
    step_of = {n: k for n, k in (raw_steps.items() if isinstance(raw_steps, dict) else [])
               if n in decoded and isinstance(k, str) and SHARE_NAME.match(k)}
    if step_of:
        settings["steps"] = dict(sorted(step_of.items()))
    steps = {group_key(n, step_of) for n in decoded}
    raw_order = manifest.get("order")
    order = [k for k in raw_order if isinstance(k, str) and k in steps] \
        if isinstance(raw_order, list) else []
    if order:
        settings["order"] = order
    raw_opts = manifest.get("options")
    opts = {k: sorted({o for o in v if o in STEP_OPTIONS})
            for k, v in (raw_opts.items() if isinstance(raw_opts, dict) else [])
            if isinstance(k, str) and k in steps and isinstance(v, list)}
    if opts:
        settings["options"] = dict(sorted(opts.items()))
    press_as = {}   # 'When seen, press': only to pictures that came in this file
    raw_press = manifest.get("press_as")
    for n, t in (raw_press.items() if isinstance(raw_press, dict) else []):
        if n not in decoded or not isinstance(t, dict):
            continue
        if isinstance(t.get("image"), str) and t["image"] != n and \
                (t["image"] in decoded or t["image"] in press_decoded):
            press_as[n] = {"image": f"{script}/{t['image']}"}
            continue
        try:
            x, y = float(t["spot"][0]), float(t["spot"][1])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if 0 <= x <= 1 and 0 <= y <= 1:
            press_as[n] = {"spot": [x, y]}
    if press_as:
        settings["press_as"] = dict(sorted(press_as.items()))
    _write_settings(script, settings)
    if goal:
        img, count, ref, gname = goal
        set_goal_image(script, img, ref or 0)   # (no width: removed again just below)
        set_goal(script, count=count or None, ref=ref, name=gname or None)
    if manifest.get("app_version") and manifest["app_version"] != VERSION:
        notes.append(f"made with TACMonkey {manifest['app_version']} (you have {VERSION})")
    return script, len(decoded) + len(press_decoded), notes


TIDY_WORDS = {"endquest": "end quest", "tryagain": "try again"}


def tidy_name(name):
    """06_go -> go, 01_quest_new_4 -> quest new 4, 09_endquest -> end quest (others unchanged)."""
    base = NUMBERED.sub("", name)
    if base == name:
        return name
    out = re.sub(r"\s+", " ", base.replace("_", " ")).strip()
    for a, b in TIDY_WORDS.items():
        out = re.sub(rf"\b{a}\b", b, out, flags=re.I)
    return out or name


def numbered_images():
    """Pool ids of button images that still have an old number prefix (x_ markers aren't)."""
    return [bid for bid, name, _, _, _ in library() if NUMBERED.match(name)]


def tidy_buttons():
    """Rename every numbered button image (06_go -> go) in buttons/ and every script, and
    rewrite what points at them, so each script runs exactly as before: picks, run counter,
    variant grouping, priority (the old number order is written out as the script's list),
    step options (01 / 10 / 08), tap spots, learned arrows, every-script buttons.
    A zip of buttons/ and scripts/ is saved first. Returns (images renamed, backup path)."""
    import zipfile
    homes = [h for h in list_scripts() if script_dir(h).is_dir()]
    plan = {}   # home -> {old name: new name}
    for home in homes:
        names = [f.stem for f in script_dir(home).glob("*.png")]
        taken = {n.lower() for n in names if not NUMBERED.match(n)}
        renames = {}
        for old in sorted(n for n in names if NUMBERED.match(n)):
            new = base = tidy_name(old)
            n = 2
            while new.lower() in taken:
                new, n = f"{base} {n}", n + 1
            taken.add(new.lower())
            renames[old] = new
        if renames:
            plan[home] = renames
    if not plan:
        return 0, None
    backup = APP_DIR / f"buttons-backup-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    with zipfile.ZipFile(backup, "w", zipfile.ZIP_DEFLATED) as z:
        for top in (BUTTON_DIR, SCRIPTS_DIR):
            if top.is_dir():
                for f in sorted(top.rglob("*")):
                    if f.is_file() and "_old" not in f.relative_to(top).parts:
                        z.write(f, f.relative_to(APP_DIR).as_posix())

    def new_id(bid):
        home, _, name = bid.partition("/")
        return f"{home}/{plan.get(home, {}).get(name, name)}" if home in plan else bid

    key_maps = {}
    for script in homes:
        settings = script_settings(script)
        used = used_ids(script)
        old_steps = step_map(script)
        name_map = {}
        for bid in used:
            if bid not in ACTIONS:
                home, _, name = bid.partition("/")
                name_map[name] = plan.get(home, {}).get(name, name)
        groups = {}
        for bid in sorted(used):
            name = bid.split("/", 1)[1]
            if bid not in ACTIONS and not name.startswith("x_"):
                groups.setdefault(group_key(name, old_steps), []).append(name)
        key_map = {k: name_map[sorted(v)[0]] for k, v in groups.items() if k.isdigit()}
        key_maps[script] = key_map
        if not used and not (script_dir(script) / SCRIPT_FILE).exists():
            continue
        new_steps = {}
        for key, names in groups.items():
            nk = key_map.get(key, key)
            for n in names:
                if group_key(name_map[n]) != nk:
                    new_steps[name_map[n]] = nk
        old_order = rank_steps(step_sort(groups), priority_order(script))
        opts = {key_map.get(k, k): sorted(v) for k, v in step_options(script).items()
                if k in groups and (v or k in (settings.get("options") or {}))}
        settings["use"] = sorted(new_id(i) for i in used)
        settings.pop("off", None)
        settings["count"] = sorted(name_map.get(n, n) for n in counter_names(script))
        if new_steps:
            settings["steps"] = dict(sorted(new_steps.items()))
        else:
            settings.pop("steps", None)
        if old_order:
            settings["order"] = [key_map.get(k, k) for k in old_order]
        if opts:
            settings["options"] = dict(sorted(opts.items()))
        _write_settings(script, settings)
        flow_file = script_dir(script) / FLOW_FILE
        if flow_file.exists():
            pairs, pressed = load_flow(script)
            flow_file.write_text(json.dumps({
                "pairs": {f"{name_map.get(a, a)}>{name_map.get(b, b)}": n
                          for (a, b), n in pairs.items()},
                "pressed": {name_map.get(k, k): n for k, n in pressed.items()}}, indent=2))
    for home in homes:   # tap spots (keyed by step) and capture widths (keyed by image)
        folder = script_dir(home)
        spots_file = folder / SPOTS_FILE
        if spots_file.exists():
            spots = json.loads(spots_file.read_text())
            km = key_maps.get(home, {})
            spots_file.write_text(json.dumps({km.get(k, k): v for k, v in spots.items()},
                                             indent=2))
        if home in plan:
            refs = load_refs(folder)
            (folder / REF_FILE.name).write_text(json.dumps(
                {plan[home].get(k, k): v for k, v in refs.items()}, indent=2))
    every = every_script_ids()
    if every:
        EVERY_FILE.write_text(json.dumps(sorted(new_id(i) for i in every), indent=2),
                              encoding="utf-8")
    count = 0
    for home, renames in plan.items():
        folder = script_dir(home)
        for old, new in renames.items():
            (folder / f"{old}.png").rename(folder / f"{new}.png")
            count += 1
    return count, backup


def library():
    """Every captured button image, whichever script it was captured in:
    [(id, name, home, image, ref width)] with id "<home>/<name>" and home = Default (buttons/)
    or the script folder it lives in."""
    out = []
    for home in list_scripts():
        folder = script_dir(home)
        if folder.is_dir():
            out += [(f"{home}/{name}", name, home, tpl, ref) for name, tpl, ref in _load_folder(folder)]
    return out


def used_ids(script=None):
    """Pool ids this script uses: its pick list (script.json "use"). A script not edited since
    the pool was added keeps what it used before: the Default images, with the script's own
    images replacing those with the same number, minus any it had turned off."""
    settings = script_settings(script)
    if "use" in settings:
        use = settings["use"]
        return [i for i in use if isinstance(i, str) and "/" in i] if isinstance(use, list) else []
    ids = [f"{DEFAULT_SCRIPT}/{f.stem}" for f in sorted(BUTTON_DIR.glob("*.png"))]
    if script and script != DEFAULT_SCRIPT:
        own = [f.stem for f in sorted(script_dir(script).glob("*.png"))]
        replaced = {group_key(name) for name in own}
        ids = [i for i in ids if group_key(i.split("/", 1)[1]) not in replaced]
        ids += [f"{script}/{name}" for name in own]
    off = set(settings.get("off", []))
    return [i for i in ids if i.split("/", 1)[1] not in off]


def freeze_use(script=None):
    """Write the script's current picks to its script.json, so later additions don't change them."""
    settings = script_settings(script)
    if "use" not in settings:
        settings["use"] = sorted(used_ids(script))
        settings.pop("off", None)
        _write_settings(script, settings)


def set_used(script, button_id, on):
    """Pick (or un-pick) one pool image for this script. A new step goes to the bottom of the
    priority (not wherever its name would sort)."""
    freeze_use(script)
    before = rank_steps(script_steps(script), priority_order(script))
    settings = script_settings(script)
    ids = set(settings["use"])
    ids = ids | {button_id} if on else ids - {button_id}
    settings["use"] = sorted(ids)
    _write_settings(script, settings)
    added = [k for k in script_steps(script) if k not in before]
    if on and added and before:
        set_priority_order(script, before + added)


def counter_names(script=None, templates=None):
    """Images whose tap counts as one finished run: the script's own pick (script.json "count"),
    or by default every used image numbered COUNT_BUTTON (09_endquest, 09_tryagain)."""
    settings = script_settings(script)
    if "count" in settings:
        count = settings["count"]
        return {n for n in count if isinstance(n, str)} if isinstance(count, list) else set()
    if templates is not None:
        names = [name for name, _, _ in templates]
    else:  # from the picks, not load_templates(): that stops on a script with nothing picked
        names = [i.split("/", 1)[1] for i in used_ids(script) if i not in ACTIONS]
    steps = step_map(script)
    return {name for name in names if group_key(name, steps) == COUNT_BUTTON}


def set_counter(script, name, on):
    """Make one image count as a run (or stop counting) for this script only."""
    names = counter_names(script)
    names = names | {name} if on else names - {name}
    settings = script_settings(script)
    settings["count"] = sorted(names)
    _write_settings(script, settings)


# Buttons pressed in every script, e.g. "View Later" on the Peddler Shop popup that can show
# up after any quest. They're checked before the script's own steps, and aren't part of any
# script's steps, priority or flow.
EVERY_PREFIX = "*"   # their step keys in the farm loop, so they never clash with a script's steps


def every_script_ids():
    """Pool ids ("<home>/<name>") pressed in every script."""
    try:
        ids = json.loads(EVERY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [i for i in ids if isinstance(i, str) and "/" in i] if isinstance(ids, list) else []


def set_every_script(button_id, on):
    ids = set(every_script_ids())
    ids = ids | {button_id} if on else ids - {button_id}
    BUTTON_DIR.mkdir(parents=True, exist_ok=True)
    EVERY_FILE.write_text(json.dumps(sorted(ids), indent=2), encoding="utf-8")


def every_script_templates(script=None):
    """[(name, image, ref)] of the every-script buttons this script doesn't pick itself."""
    own = set(used_ids(script))
    want = {i for i in every_script_ids() if i not in own}
    return sorted(((name, tpl, ref) for button_id, name, _, tpl, ref in library()
                   if button_id in want), key=lambda t: t[0])


def every_script_groups(templates):
    """{"*view later": [(name, image, ref)]}: one step each, checked before the script's."""
    return {EVERY_PREFIX + name: [(name, tpl, ref)] for name, tpl, ref in templates}


# Built-in actions: pool entries with no image, done through the TAC Auto Tap mod. A script
# picks them in Customize like any button. They're checked before the images on every scan.
ACTION_HOME = "Built-in"
AP_REFILL = f"{ACTION_HOME}/ap_refill"
ACTIONS = {AP_REFILL: ("AP refill - Alchemy Drops",
                       "When the Replenish AP window is open: picks Alchemy Drops, sets the "
                       "amount from the main window's AP refill row (7 unless changed; fewer if "
                       "the game caps it), OK, OK. Stops the farm when a leaf limit is reached. "
                       "Needs the mod.")}
ACTION_CHECK = 1.0  # seconds between checks for an action's screen
REFILL_TRIES = 3    # AP refills in a row that may fail before the run ends


def action_badge(text):
    """A small picture for an action in the customizer (it has no captured image)."""
    img = np.full((60, 180, 3), (60, 40, 25), np.uint8)
    for i, line in enumerate(text.split("\n")):
        cv2.putText(img, line, (8, 24 + 24 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                    (255, 230, 170), 1, cv2.LINE_AA)
    return img


def used_actions(script=None):
    return [i for i in used_ids(script) if i in ACTIONS]


# Popups that can come up during any farm, with the one safe button for each - pressed through
# the mod by the script farm and the Genesis farm alike. A popup is found by its object's name in
# the mod's list (e.g. "UICanvas(Clone)/ConceptCardTrustMasterReward(Clone)/window/btn_ok") and
# answered with the button whose path ends so. To add one: read its list while it's showing.
# Never add a button that spends gems or opens a shop.
KNOWN_POPUPS = (
    # (name for the log, popup object, end of its button's path, what the button says)
    ("Peddler Shop", "UnlockGuerrillaShopPopup", "btn_cancel", "View Later"),
    ("Vision Clear Reward", "ConceptCardTrustMasterReward", "window/btn_ok", "OK"),
    # the monthly login bonus on the main menu; its "Receive" (the free total-days reward) is
    # left for you - or a future "claim rewards" task
    ("Login Bonus", "LoginBonusWindow", "LoginBonus_month(Clone)/close", "Close"),
    # player level up on a results screen ("LEVEL UP!", Level 11 -> 12, AP refilled): its close
    # covers the whole screen; seen in a second account's VM, 2026-11-28
    ("Level Up", "PlayerLvUp", "root/close", "Close"),
)
PEDDLER = KNOWN_POPUPS[0][1]


def known_popup(els):
    """(name, answer, button) of a known popup showing in the mod's list els, or None."""
    for name, obj, end, answer in KNOWN_POPUPS:
        btn = next((e for e in els if isinstance(e, dict) and obj in str(e.get("path", ""))
                    and str(e["path"]).endswith(end) and e.get("on")
                    and isinstance(e.get("x"), (int, float)) and isinstance(e.get("y"), (int, float))),
                   None)
        if btn:
            return name, answer, btn
    return None


def press_known_popup():
    """If a known popup is showing, press its safe button (through the mod). Returns (name,
    answer) if one was pressed, else None."""
    reply = mod_send("list", timeout=5.0)
    if not reply or not any(obj in reply for _, obj, _, _ in KNOWN_POPUPS):
        return None
    try:
        els = json.loads(reply)
    except ValueError:
        return None
    hit = known_popup(els)
    if hit and mod_send(f"tap {hit[2]['x']:.4f} {hit[2]['y']:.4f}", timeout=5.0) is not None:
        return hit[:2]
    return None


def press_view_later():
    """Kept for older callers: press any known popup's safe button. True if one was pressed."""
    return press_known_popup() is not None


def ap_window_open():
    """True if the game shows the Replenish AP window (asked through the mod)."""
    reply = mod_send("list", timeout=5.0)
    return bool(reply) and "HealAPItemList" in reply


def describe_library(script=None):
    """Every pool entry for the customizer, in priority order: dicts with id, name, home, img,
    ref, used (this script uses it), counter, spot, marker, action (built-in, no image)."""
    used = set(used_ids(script))
    every = set(every_script_ids())
    counters = counter_names(script)
    spots = load_spots(script)
    steps = step_map(script)
    targets = press_targets(script)
    out = [{"id": aid, "name": name, "home": ACTION_HOME, "img": action_badge("AP refill\nAlch. Drops"),
            "ref": None, "used": aid in used, "counter": False, "marker": False, "spot": None,
            "press": None, "action": True, "every": False, "about": about} for aid, (name, about) in ACTIONS.items()]
    for button_id, name, home, tpl, ref in sorted(library(), key=lambda b: (b[1], b[2])):
        marker = name.startswith("x_")
        out.append({"id": button_id, "name": name, "home": home, "img": tpl, "ref": ref,
                    "used": button_id in used, "counter": name in counters, "marker": marker,
                    "spot": None if marker else spots.get(group_key(name, steps)),
                    "press": None if marker else targets.get(name),
                    "step": group_key(name, steps), "action": False,
                    "every": button_id in every})
    return out


# ---------- the flow: which button follows which (drawn by the customizer) ----------
def load_flow(script=None):
    """({(a, b): times b was pressed right after a}, {name: times pressed}) from runs."""
    try:
        data = json.loads((script_dir(script) / FLOW_FILE).read_text())
        pairs = {tuple(k.split(">", 1)): int(v) for k, v in data.get("pairs", {}).items()
                 if ">" in k}
        return pairs, {k: int(v) for k, v in data.get("pressed", {}).items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}, {}


def reset_flow(script=None):
    (script_dir(script) / FLOW_FILE).unlink(missing_ok=True)


class FlowRecorder:
    """Counts, during a run, which button was pressed after which. Repeat taps of the same
    button are one step. Saved every few presses and at the end."""

    def __init__(self, script):
        self.script = script
        self.pairs, self.pressed = load_flow(script)
        self.prev, self.unsaved = None, 0

    def press(self, name):
        self.pressed[name] = self.pressed.get(name, 0) + 1
        if self.prev and self.prev != name:
            self.pairs[(self.prev, name)] = self.pairs.get((self.prev, name), 0) + 1
        self.prev = name
        self.unsaved += 1
        if self.unsaved >= 5:
            self.save()

    def save(self):
        if not self.unsaved:
            return
        try:
            folder = script_dir(self.script)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / FLOW_FILE).write_text(json.dumps(
                {"pairs": {f"{a}>{b}": n for (a, b), n in sorted(self.pairs.items())},
                 "pressed": dict(sorted(self.pressed.items()))}, indent=2))
            self.unsaved = 0
        except OSError:
            pass


def flow_model(script=None):
    """What the customizer draws: this script's buttons grouped like the farm groups them
    (same number = variants of one step), in the order runs went through them.

    {"groups": {key: [entries]}, "order": [keys], "pairs": {(ka, kb): n}, "pressed": {key: n},
     "learned": bool, "actions": [entries], "markers": [entries], "every": [entries]} - entries
    as describe_library ("every": buttons pressed in every script that this one doesn't pick)."""
    library_entries = describe_library(script)
    entries = [b for b in library_entries if b["used"]]
    every = [b for b in library_entries if b["every"] and not b["used"]]
    actions = [b for b in entries if b["action"]]
    markers = [b for b in entries if not b["action"] and b["marker"]]
    groups = {}
    for b in sorted((b for b in entries if not b["action"] and not b["marker"]),
                    key=lambda b: (b["step"], b["name"], b["home"])):
        groups.setdefault(b["step"], []).append(b)
    key_of = {b["name"]: k for k, bs in groups.items() for b in bs}
    pairs, pressed = load_flow(script)
    gpairs, gpressed = {}, {}
    for (a, b), n in pairs.items():
        if a in key_of and b in key_of and key_of[a] != key_of[b]:
            gpairs[(key_of[a], key_of[b])] = gpairs.get((key_of[a], key_of[b]), 0) + n
    for name, n in pressed.items():
        if name in key_of:
            gpressed[key_of[name]] = gpressed.get(key_of[name], 0) + n
    own = priority_order(script)
    priority = rank_steps(step_sort(groups), own)
    return {"groups": groups, "order": flow_order(priority, gpairs, gpressed),
            "priority": priority, "custom_priority": bool(own),
            "pairs": gpairs, "pressed": gpressed, "learned": bool(gpairs),
            "actions": actions, "markers": markers, "every": every}


def flow_order(keys, pairs, pressed):
    """Steps in the order runs go through them: from the first pressed step (in priority
    order), always on to its most frequent next step not placed yet; never-pressed steps go
    last. Without any runs it's simply the priority order (keys as given)."""
    if not pairs:
        return list(keys)
    nxt = {}
    for (a, b), n in pairs.items():
        nxt.setdefault(a, []).append((n, b))
    seen_pressed = [k for k in keys if pressed.get(k) or any(k in p for p in pairs)]
    order, placed = [], set()
    current = seen_pressed[0] if seen_pressed else None
    while current is not None:
        order.append(current)
        placed.add(current)
        options = sorted((o for o in nxt.get(current, []) if o[1] not in placed),
                         key=lambda o: (-o[0], keys.index(o[1])))
        current = options[0][1] if options else next(
            (k for k in seen_pressed if k not in placed), None)
    return order + [k for k in keys if k not in placed]


def load_spots(script=None):
    """Fixed tap spots: {"04": (0.12, 0.35)} = when button 04's image is seen, tap that spot
    (fractions of the window width/height) instead of the image. Read from taps.json in
    buttons/ and then the script folder (the script wins)."""
    spots = {}
    for folder in (BUTTON_DIR, script_dir(script)):
        f = folder / SPOTS_FILE
        if f.exists():
            spots.update({k: tuple(v) for k, v in json.loads(f.read_text()).items()})
    return spots


PRESS_AS_WAIT = 5   # s: X seen but its "press" button Y isn't: say so after this long


def press_targets(script=None):
    """'When seen, press' (Scripts page): {image name: {"image": button id}} = when that image
    is seen, find that other button and tap it instead; {image name: {"spot": (x, y)}} = tap
    that spot (fractions of the window). Images without an entry are tapped themselves."""
    raw = script_settings(script).get("press_as")
    out = {}
    for name, val in (raw.items() if isinstance(raw, dict) else []):
        if not isinstance(name, str) or not isinstance(val, dict):
            continue
        if isinstance(val.get("image"), str) and val["image"]:
            out[name] = {"image": val["image"]}
            continue
        try:
            x, y = float(val["spot"][0]), float(val["spot"][1])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if 0 <= x <= 1 and 0 <= y <= 1:
            out[name] = {"spot": (x, y)}
    return out


def set_press_target(script, name, target):
    """target: {"image": button id}, {"spot": (x, y)}, or None = press the image itself."""
    settings = script_settings(script)
    targets = press_targets(script)
    if target:
        targets[name] = target
    else:
        targets.pop(name, None)
    if targets:
        settings["press_as"] = {k: ({"spot": [round(v["spot"][0], 4), round(v["spot"][1], 4)]}
                                    if "spot" in v else v) for k, v in sorted(targets.items())}
    else:
        settings.pop("press_as", None)
    _write_settings(script, settings)


def target_templates(targets):
    """{button id: (name, image, capture width)} for the buttons press targets point at."""
    want = {v["image"] for v in targets.values() if "image" in v}
    return {bid: (name, tpl, ref) for bid, name, _, tpl, ref in library() if bid in want}         if want else {}


def describe_target(target):
    """'next button' / 'a fixed spot (50% across, 93% down)' / '' for a press target."""
    if not target:
        return ""
    if "spot" in target:
        return f"a fixed spot ({target['spot'][0]:.0%} across, {target['spot'][1]:.0%} down)"
    return target["image"].rsplit("/", 1)[-1]


def press_point(button, hit, frame, size, spots, targets, target_tpls):
    """Where to tap for a hit: (x, y, note). x is None when the image's 'When seen, press'
    button isn't on screen (then nothing is tapped)."""
    target = targets.get(hit[0])
    if target and "spot" in target:
        return int(size[0] * target["spot"][0]), int(size[1] * target["spot"][1]), " -> fixed spot"
    if target:
        label = describe_target(target)
        tpl = target_tpls.get(target["image"])
        if tpl is None:
            return None, None, f" -> {label}, but that picture is gone"
        found = find_button(frame, [tpl], False)
        if not found:
            return None, None, f" -> {label} isn't on screen"
        return found[2], found[3], f" -> {found[0]} ({found[1]:.2f})"
    return tap_point(button, hit, size, spots)


def pick_spot():
    """Drag a small box on a fresh capture of the game: its centre as (x, y) fractions of the
    window, or None if cancelled."""
    hwnd, region = find_window()
    if not region:
        sys.exit(f"Window '{WINDOW_TITLE}' not found or minimized.")
    frame = capture(hwnd, region)
    if frame is None:   # Windows' picture black: the game's own (mod 1.3)
        frame = game_frame(region)
    if frame is None:
        sys.exit("Captured a black frame - make sure the game is open and not minimized.")
    x, y, w, h = cv2.selectROI("Drag a small box on the spot to press, ENTER to save, C to cancel",
                               frame, showCrosshair=True)
    cv2.destroyAllWindows()
    if w == 0 or h == 0:
        return None
    return (x + w / 2) / frame.shape[1], (y + h / 2) / frame.shape[0]


def tap_point(button, hit, size, spots):
    """Where to tap for a hit: its fixed spot if the button has one, else the image centre."""
    if button in spots:
        return int(size[0] * spots[button][0]), int(size[1] * spots[button][1]), " (fixed spot)"
    return hit[2], hit[3], ""


def _load_folder(folder):
    refs = load_refs(folder)
    return [(f.stem, cv2.imread(str(f)), refs.get(f.stem)) for f in sorted(folder.glob("*.png"))]


def load_templates(script=None):
    """The images a script uses (see used_ids), from the shared pool, in priority order."""
    if script and script != DEFAULT_SCRIPT and not script_dir(script).is_dir():
        sys.exit(f"Script folder not found: {script_dir(script)}")
    want = set(used_ids(script))
    templates = sorted(((name, tpl, ref) for button_id, name, _, tpl, ref in library()
                        if button_id in want), key=lambda t: t[0])
    if not templates:
        sys.exit("This script has no buttons picked - tick some in Customize "
                 "(or capture images with: python farm.py grab <name>)")
    return templates


def match_map(frame, tpl, ref_width):
    """Full-size score map: (map, template scaled to the frame), or None if it doesn't fit.
    (The farm loop uses the faster _search; this is kept for checking images by hand.)"""
    # rescale on any size change: even a 1% difference drops text-heavy images below THRESHOLD
    if ref_width and frame.shape[1] != ref_width:
        s = frame.shape[1] / ref_width
        tpl = cv2.resize(tpl, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    if tpl.shape[0] > frame.shape[0] or tpl.shape[1] > frame.shape[1]:
        return None
    return cv2.matchTemplate(frame, tpl, cv2.TM_CCOEFF_NORMED), tpl


def color_ok(frame, tpl, x, y):
    """True if the screen at top-left (x, y) has the image's colours, not just its shape.

    The match score mostly ignores colour, so e.g. the Fire tab icon scores 0.82-0.87 on a
    selected (bright) tab or behind a dimmed popup. Real matches differ by ~11/255 at most.
    """
    return color_diff(frame, tpl, x, y) <= COLOR_TOL


def color_diff(frame, tpl, x, y):
    """Mean colour difference (0-255) between the image and the screen at top-left (x, y).

    Both are blurred a little first. An image grabbed at another window size is resized to
    match, which softens its edges; compared pixel by pixel, those soft edges counted as wrong
    colours (an enlarged "Try Again!" read ~13 against the limit of 14 and was sometimes
    skipped). Blurring compares the colours themselves; a dimmed or brighter screen still differs.
    """
    h, w = tpl.shape[:2]
    patch = frame[y:y + h, x:x + w]
    if patch.shape[:2] != (h, w):
        return 255.0
    a = cv2.GaussianBlur(patch, (5, 5), 0).astype(np.int16)
    b = cv2.GaussianBlur(tpl, (5, 5), 0).astype(np.int16)
    return float(np.abs(a - b).mean())


def score_and_colour(frame, tpl, ref_width):
    """(shape score, colour difference) of the best match - what Check screen shows."""
    t, spots = _search(frame, tpl, ref_width)
    if not spots:
        return 0.0, None
    score, x, y = spots[0]
    return score, color_diff(frame, t, x, y)


# Fast search: look on a half-size copy of the screen first (about 4x less work), then
# re-check only the promising spots at full size, so scores and positions stay exact.
COARSE = 0.5       # size of the quick first look
COARSE_THR = 0.6   # quick-look score a spot needs before it's checked at full size
COARSE_PAD = 8     # pixels around a quick-look spot searched at full size
_scaled_cache = {}            # id(template) -> (template, frame width, full-size copy, half-size copy)
_small_frame = [None, None]   # [frame, its half-size copy] for the frame being scanned


def _small(frame):
    if _small_frame[0] is not frame:
        _small_frame[:] = [frame, cv2.resize(frame, None, fx=COARSE, fy=COARSE,
                                             interpolation=cv2.INTER_AREA)]
    return _small_frame[1]


def _scaled(tpl, ref_width, frame_width):
    """The template resized to this window width, plus its half-size copy (cached)."""
    hit = _scaled_cache.get(id(tpl))
    if hit and hit[0] is tpl and hit[1] == frame_width:
        return hit[2], hit[3]
    t = tpl
    if ref_width and frame_width != ref_width:
        s = frame_width / ref_width
        t = cv2.resize(tpl, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    small = cv2.resize(t, None, fx=COARSE, fy=COARSE, interpolation=cv2.INTER_AREA)
    if len(_scaled_cache) > 500:
        _scaled_cache.clear()
    _scaled_cache[id(tpl)] = (tpl, frame_width, t, small)  # holding tpl keeps its id unique
    return t, small


def _full_res(frame, t, x0, y0, x1, y1):
    """Full-size score map for top-left positions in [x0, x1] x [y0, y1]: (map, x offset, y offset)."""
    h, w = t.shape[:2]
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(frame.shape[1] - w, x1), min(frame.shape[0] - h, y1)
    if x1 < x0 or y1 < y0:
        return None
    crop = frame[y0:y1 + h, x0:x1 + w]
    return cv2.matchTemplate(crop, t, cv2.TM_CCOEFF_NORMED), x0, y0


def _search(frame, tpl, ref_width, all_above=None):
    """Find a template. Returns (scaled template, spots) where spots is [(score, x, y)] (top-left):
    the single best spot, or with all_above=thr every full-size position scoring >= thr."""
    t, ts = _scaled(tpl, ref_width, frame.shape[1])
    if t.shape[0] > frame.shape[0] or t.shape[1] > frame.shape[1]:
        return t, []
    if min(ts.shape[:2]) < 12:  # too small to look at half size: search at full size
        found = _full_res(frame, t, 0, 0, frame.shape[1], frame.shape[0])
    else:
        quick = cv2.matchTemplate(_small(frame), ts, cv2.TM_CCOEFF_NORMED)
        if all_above is None:
            _, s, _, loc = cv2.minMaxLoc(quick)
            if s < COARSE_THR:  # nothing promising: report the quick score
                return t, [(s, int(loc[0] / COARSE), int(loc[1] / COARSE))]
            xs, ys = np.array([loc[0]]), np.array([loc[1]])
        else:
            ys, xs = np.where(quick >= COARSE_THR)
            if not len(ys):
                return t, []
        found = _full_res(frame, t, int(xs.min() / COARSE) - COARSE_PAD,
                          int(ys.min() / COARSE) - COARSE_PAD,
                          int(xs.max() / COARSE) + COARSE_PAD, int(ys.max() / COARSE) + COARSE_PAD)
    if found is None:
        return t, []
    res, ox, oy = found
    if all_above is None:
        _, s, _, loc = cv2.minMaxLoc(res)
        return t, [(s, ox + loc[0], oy + loc[1])]
    ys, xs = np.where(res >= all_above)
    return t, [(float(res[y, x]), ox + x, oy + y) for y, x in zip(ys, xs)]


def match(frame, tpl, ref_width):
    """Return (score, center_x, center_y) of the best match in frame coordinates (shape only)."""
    t, spots = _search(frame, tpl, ref_width)
    if not spots:
        return 0.0, 0, 0
    score, x, y = spots[0]
    return score, x + t.shape[1] // 2, y + t.shape[0] // 2


def find_button(frame, variants, topmost):
    """Return (name, score, x, y) to click for one button, or None.

    Normal buttons: the first variant that matches. Topmost buttons: the highest match on
    screen across all variants (the story map lists the newest quest at the top).
    A match also has to pass the colour check.
    """
    hits = []
    for name, tpl, ref in variants:
        if not topmost:
            t, spots = _search(frame, tpl, ref)
            if spots:
                score, x, y = spots[0]
                if score >= THRESHOLD and color_ok(frame, t, x, y):
                    return name, score, x + t.shape[1] // 2, y + t.shape[0] // 2
            continue
        t, spots = _search(frame, tpl, ref, all_above=THRESHOLD)
        hits += [(name, score, x, y, t) for score, x, y in spots]
    while hits:
        # best-scoring point of the topmost match (its top edge only just clears the threshold)
        top = min(hit[3] for hit in hits)
        cluster = [hit for hit in hits if hit[3] - top < 20]
        name, score, x, y, tpl = max(cluster, key=lambda hit: hit[1])
        if color_ok(frame, tpl, x, y):
            return name, score, x + tpl.shape[1] // 2, y + tpl.shape[0] // 2
        hits = [hit for hit in hits if hit[3] - top >= 20]  # wrong colours: try the next one down
    return None


def group_templates(templates, order=None, steps=None):
    """Group clickable templates into steps (see group_key): {"01": [variants], "go": [...]}.
    The dict order is the priority (checked first to last): plain sort order of the steps, or
    the script's own priority list (see priority_order) when it has one.

    x_ marker images are left out (see split_markers).
    """
    groups = {}
    for name, tpl, ref in templates:
        if not name.startswith("x_"):
            groups.setdefault(group_key(name, steps), []).append((name, tpl, ref))
    return {k: groups[k] for k in rank_steps(step_sort(groups), order)}


def rank_steps(keys, order=None):
    """keys (in number order) in priority order: the ones in the script's priority list in that
    order, then any others (e.g. added since) in number order after them."""
    if not order:
        return list(keys)
    listed = [k for k in order if k in keys]
    return listed + [k for k in keys if k not in listed]


def priority_order(script=None):
    """The script's own priority list of steps ([] = plain number order)."""
    order = script_settings(script).get("order", [])
    return [k for k in order if isinstance(k, str)] if isinstance(order, list) else []


def set_priority_order(script, keys):
    """Save the step priority for this script; the default order is stored as no list."""
    settings = script_settings(script)
    if list(keys) == step_sort(keys) or not keys:
        settings.pop("order", None)
    else:
        settings["order"] = list(keys)
    _write_settings(script, settings)


def split_markers(templates):
    return {name: (tpl, ref) for name, tpl, ref in templates if name.startswith("x_")}


def act_finished(frame, groups, markers, quest_steps=(QUEST_BUTTON,)):
    """Return the back-button hit if this is a quest map with no new quest left, else None."""
    if DONE_MARKER not in markers or BACK_MARKER not in markers:
        return None
    if any(k in groups and find_button(frame, groups[k], True) for k in quest_steps):
        return None
    if match(frame, *markers[DONE_MARKER])[0] < THRESHOLD:
        return None
    score, x, y = match(frame, *markers[BACK_MARKER])
    return (BACK_MARKER, score, x, y) if score >= THRESHOLD else None


def check(script=None):
    """Score every button image of a script on the current screen.

    Returns ((width, height), [(name, score, colour difference), ...], what-it-would-click
    text).
    """
    templates = load_templates(script)
    hwnd, region = find_window()
    if not region:
        sys.exit(NO_PICTURE[window_state()].replace("Waiting: ", "Check screen: "))
    frame = capture(hwnd, region)
    source = "Windows"
    if frame is None and mod_can_shot(mod_status()):
        frame, source = game_frame(region), "the game (through the mod)"
    if frame is None:
        sys.exit(NO_PICTURE["black"].replace("Waiting: ", "Check screen: "))
    time.sleep(1.0)   # a second look: does Windows keep the picture up to date?
    again = capture(hwnd, region) if source == "Windows" else game_frame(region)
    moved = frame_change(frame, again) if again is not None else None
    picture = ("Picture: black on the second look - Windows stops drawing the game at times"
               if moved is None else
               "Picture: live (it changed within a second)" if moved > STILL else
               "Picture: didn't change within a second - fine on a still screen, but if the "
               "game is moving, Windows isn't updating its picture (e.g. while it's covered)")
    picture += f"; read from {source}"
    if source == "Windows" and moved is not None and moved <= STILL and mod_can_shot(mod_status()):
        own = game_frame(region)
        if own is not None and frame_change(again, own) > STALE_DIFF:
            picture += (" - but the game's own picture is different: Windows' picture is stale "
                        "here, so the farm uses the game's own")
    every = every_script_templates(script)
    scores = [(name, *score_and_colour(frame, tpl, ref)) for name, tpl, ref in templates + every]
    goal = load_goal(script)
    if goal and goal["img"] is not None:
        scores.append(("item goal", *score_and_colour(frame, goal_template(goal), goal["ref"])))
    groups = {**every_script_groups(every),
              **group_templates(templates, priority_order(script), step_map(script))}
    opts = step_options(script)
    top = {k for k, o in opts.items() if "top" in o}
    back = act_finished(frame, groups, split_markers(templates),
                        [k for k, o in opts.items() if "quest" in o])
    if AP_REFILL in used_actions(script) and ap_window_open():
        action = "Replenish AP is open -> would refill AP with Alchemy Drops"
    elif back:
        action = f"Act finished -> would click: {back[0]} at ({back[2]},{back[3]}) in the window"
    else:
        spots = load_spots(script)
        targets = press_targets(script)
        target_tpls = target_templates(targets)
        for button, variants in groups.items():
            hit = find_button(frame, variants, button in top)
            if hit:
                x, y, note = press_point(button, hit, frame, (region[2], region[3]), spots,
                                         targets, target_tpls)
                action = (f"{hit[0]} is seen{note} -> would wait for it" if x is None else
                          f"Would click: {hit[0]}{note} at ({x},{y}) in the window")
                break
        else:
            action = "Would click: nothing"
    return (region[2], region[3]), scores, action + "\n" + picture


def check_note(score, diff):
    """'<- seen', or why a good shape match still isn't tapped."""
    if score < THRESHOLD:
        return ""
    if diff is not None and diff > COLOR_TOL:
        return f"<- shape matches, but colours are off ({diff:.0f} > {COLOR_TOL}) - not tapped"
    return "<- seen"


def test(script=None):
    (w, h), scores, action = check(script)
    print(f"Window {w}x{h}. Threshold {THRESHOLD}. Scores on the current screen:")
    for name, score, diff in scores:
        print(f"  {name:<16} {score:.2f}  {check_note(score, diff)}")
    print(action)


def run(max_runs=None, log=print, stop=None, pause=None, on_status=None, act_switch=True,
        skip_merc=None, script=None, leaves=None, finish_last=False, on_goal=None):
    """Farm until stopped and return why it stopped.
    leaves: the AP refill action's leaf settings (genesis_farm.leaf_settings).
    finish_last: when max_runs is reached on a step that starts a run (Go), let that last quest
    finish and stop at the next step that would start another (Go / Try again), unpressed.
    on_goal: called (no arguments) after the item goal's owned count is read and saved.

    The window (farm_ui.pyw) passes threading.Events for stop/pause/skip_merc, its own log
    function and on_status(state, runs, last_click). F8 (pause/resume) and F9 (stop) work either
    way. While skip_merc is set, the Hire slot is never tapped (straight to Go!).
    """
    stop = stop or threading.Event()
    pause = pause or threading.Event()
    skip_merc = skip_merc or threading.Event()

    def say(msg):
        log(f"{time.strftime('%H:%M:%S')} {msg}")

    templates = load_templates(script)
    groups = group_templates(templates, priority_order(script), step_map(script))
    log(f"Loaded {len(templates)} buttons: {', '.join(n for n, _, _ in templates)}")
    log("Priority: " + " > ".join(groups) + (" (own list)" if priority_order(script) else ""))
    every = every_script_templates(script)
    if every:
        log("Pressed in every script (checked first): " + ", ".join(n for n, _, _ in every))
        groups = {**every_script_groups(every), **groups}
    markers = split_markers(templates)
    spots = load_spots(script)
    counters = counter_names(script, templates)
    log(f"Run counter: {', '.join(sorted(counters)) or 'none - runs are not counted'}")
    opts = step_options(script)
    top_steps = {k for k, o in opts.items() if "top" in o}
    spot_steps = {k for k, o in opts.items() if "spot" in o}
    quest_steps = [k for k, o in opts.items() if "quest" in o and k in groups]
    results_steps = {k for k, v in groups.items() if any(n in counters for n, _, _ in v)}
    finishing = None   # time the run limit was reached on a Go (finish_last: the last quest)
    if spots:
        log("Fixed tap spots: " + ", ".join(f"{b} at {x:.0%} across, {y:.0%} down"
                                            for b, (x, y) in sorted(spots.items())))
    targets = press_targets(script)
    target_tpls = target_templates(targets)
    waiting_for, waiting_since, waiting_said = None, 0.0, False   # X seen, its Y not yet
    if targets:
        log("When seen, press: " + ", ".join(f"{n} -> {describe_target(t)}"
                                            for n, t in sorted(targets.items())))
        gone = sorted(t["image"] for t in targets.values()
                      if "image" in t and t["image"] not in target_tpls)
        if gone:
            log(f"Note: pictures picked to press are gone: {', '.join(gone)}")
    if not act_switch:
        markers = {}  # act_finished() never fires without the markers
        log("Act switching is off.")
    elif DONE_MARKER not in markers or BACK_MARKER not in markers or not quest_steps:
        log("Note: act switching is off (needs the x_quest_done and x_back markers and a step "
            "ticked as the new-quest button).")
    if skip_merc.is_set():
        log("Skipping the mercenary (the Hire slot is never tapped).")
    status = mod_status() if USE_MOD else None
    if status:
        log(f"TAC Auto Tap mod is running ({status.split()[1]}): buttons are pressed inside the "
            "game - your mouse is left alone (touch taps only where there's no UI button).")
        if mod_mismatch(status):
            log("WARNING: " + mod_mismatch(status))
    else:
        log("TAC Auto Tap mod not running - using touch taps.")
    goal = load_goal(script)
    goal_tpl, goal_name, goal_last, goal_drops = None, None, 0.0, 0
    goal_poll, goal_read, goal_absent = 0.0, False, False   # name mode: last look; this
    # results screen read / said "not in the drops"
    goal_on = bool(goal and goal["count"] and (goal["img"] is not None
                                               or (status and goal["name"])))
    if goal_on:
        goal_name = goal["name"]
        if goal["img"] is not None:
            goal_tpl = [("goal item", goal_template(goal), goal["ref"])]
        log(f"Item goal: stop at {goal['count']} {goal_name or '(the goal item)'}" +
            (" owned (found by name in each run's drops)." if status and goal_name else
             " owned." if status else
             " drops - the mod isn't running, so it counts drops instead of reading Owned."))
    elif goal and goal["count"] and goal["name"]:
        log(f"Item goal ({goal['name']}) is off: without the mod it needs the item's picture "
            "(Picture... on the Item row).")
    refill = None  # the AP refill action, if this script uses it
    if AP_REFILL in used_actions(script):
        import genesis_farm  # its refill routine (imported here: it imports this file)
        leaves = leaves or genesis_farm.leaf_settings()
        refill = genesis_farm.GenesisFarm(log=log, stop=stop, leaves=leaves)
        limits = "".join([f", at most {leaves['most']} this session" if leaves["most"] else "",
                          f", stops below {leaves['floor']} owned" if leaves["floor"] else ""])
        log(f"AP refill is on: when Replenish AP opens, it uses {leaves['per']} "
            f"{genesis_farm.AP_ITEM}{limits}." +
            ("" if status else " (Needs the mod - it isn't running.)"))
    last_ap_check = last_peddler_check = 0.0
    refill_fails = 0   # AP refills in a row that didn't finish
    no_picture = None  # why there's no picture of the game right now (a NO_PICTURE key)
    can_shot = USE_MOD and mod_can_shot(status)   # mod 1.3+: the game can send its own picture
    game_picture_until = stale_checked = 0.0      # using the game's own picture until then
    stale_wait = STALE_CHECK                      # gap between stale checks (grows while fine)
    still_frame, still_since, frozen_said = None, time.time(), False   # frozen-picture watch
    log("F8 = pause/resume, F9 = stop (from any window). Keep the game open and uncovered.")
    flow = FlowRecorder(script)  # learns the arrows the customizer draws
    last_click, runs, f8_prev = {}, 0, False
    went_back = False  # tapped "back" for a finished act, no new quest found since
    last_action = time.time()
    warned = covered_warned = False
    last, shown, reason = "", None, None
    repeat_button, repeats = None, 0  # same button tapped how many times in a row

    def show(state):
        nonlocal shown
        if on_status and (state, runs, last) != shown:
            shown = (state, runs, last)
            on_status(state, runs, last)

    while not stop.is_set():
        if key_down(VK_F9):
            reason = "Stopped (F9)."
            break
        f8 = key_down(VK_F8)
        if f8 and not f8_prev:
            if pause.is_set():
                pause.clear()
                say("RESUMED")
            else:
                pause.set()
                say("PAUSED")
        f8_prev = f8
        if pause.is_set():
            show("Paused")
            time.sleep(SCAN_INTERVAL)
            continue

        hwnd, region = find_window()
        if region and time.time() < game_picture_until:
            frame = game_frame(region)   # Windows' picture failed a moment ago: the game's own
            if frame is None:
                game_picture_until = 0.0
        else:
            if game_picture_until:
                say("Trying Windows' picture of the game again")
                game_picture_until = 0.0
            frame = capture(hwnd, region) if region else None
            if frame is None and region and can_shot:
                frame = game_frame(region)
                if frame is not None:
                    say("Windows isn't drawing the game (black picture) - using the game's own "
                        "picture from the mod instead")
                    game_picture_until = time.time() + GAME_PICTURE_FOR
            elif frame is not None and can_shot and still_frame is not None and \
                    time.time() - still_since > STALE_CHECK and \
                    frame_change(frame, still_frame) <= STILL and \
                    (last_mod_miss > stale_checked or            # a tap found no button there
                     (time.time() - last_action > STALE_STUCK and  # or nothing pressed for a while
                      time.time() - stale_checked > stale_wait)):
                # Windows' picture hasn't moved and something's off: is it stale? (On PCs where
                # Windows' picture works this rarely runs, and backs off each time it's fine.)
                stale_checked = time.time()
                own = game_frame(region)
                if own is not None and frame_change(frame, own) > STALE_DIFF:
                    say("Windows' picture of the game is stale (the game shows something else) - "
                        "using the game's own picture from the mod instead")
                    frame, game_picture_until = own, time.time() + GAME_PICTURE_FOR
                    stale_wait = STALE_CHECK
                else:
                    stale_wait = min(stale_wait * 2, STALE_BACKOFF_MAX)
        if frame is None:
            why = "black" if region else window_state()
            if why != no_picture:   # each new reason goes into the log once
                say(NO_PICTURE[why])
                no_picture = why
            show(NO_PICTURE[why].split(" - ")[0])
            time.sleep(SCAN_INTERVAL)
            continue
        if no_picture:
            say("The game's picture is back - carrying on")
            no_picture = None
        if still_frame is None or frame_change(frame, still_frame) > STILL:
            still_frame, still_since, frozen_said = frame, time.time(), False
        elif not frozen_said and time.time() - still_since > FROZEN_AFTER:
            say(f"The game's picture hasn't changed for {FROZEN_AFTER} s. If the game is behind "
                "other windows, Windows may not be updating its picture on this PC: bring it to "
                "the front, or press Check screen while it's covered (it says if the picture is "
                "live).")
            frozen_said = True

        if status and time.time() - last_peddler_check >= ACTION_CHECK:
            last_peddler_check = time.time()
            popup = press_known_popup()
            if popup:
                say(f"{popup[0]} popped up - {popup[1]} [mod]")
                last = f"{popup[1]} ({popup[0]})"
                last_action = time.time()
                repeat_button, warned = None, False
                time.sleep(1.0)
                continue

        if refill and time.time() - last_ap_check >= ACTION_CHECK:
            last_ap_check = time.time()
            if ap_window_open():
                say("Replenish AP is open - refilling [mod]")
                show("Refilling AP")
                try:
                    refill.replenish_ap()
                except genesis_farm.Stop:
                    break
                except genesis_farm.LeafLimit as e:
                    reason = str(e)
                    say(reason)
                    break
                except Exception as e:
                    # a missed button mid-refill: leave the refill window be and try again on the
                    # next check, rather than ending the whole run
                    refill_fails += 1
                    if not isinstance(e, RuntimeError):
                        log_error("AP refill")
                    if refill_fails >= REFILL_TRIES:
                        reason = f"AP refill failed {refill_fails} times in a row: {e}"
                        break
                    say(f"AP refill didn't finish ({e}) - trying again")
                    last_ap_check = time.time() - ACTION_CHECK + 2.0
                    time.sleep(1.0)
                    continue
                refill_fails = 0
                last = ACTIONS[AP_REFILL][0]
                last_action = last_ap_check = time.time()
                repeat_button, warned = None, False
                show("Running")
                continue

        if goal_on:   # results screen: read the goal item before tapping on
            res, read = False, False   # res: (name, got, owned), None = not in the drops
            if status and goal_name:   # by name, in the drop list the mod reads
                if time.time() - goal_poll >= GOAL_POLL:
                    goal_poll = time.time()
                    drops = results_drops()
                    if drops:   # a drop list with named entries is showing
                        if time.time() - goal_last > GOAL_GAP:   # a new results screen
                            goal_read, goal_absent = False, False
                        goal_last = time.time()
                        if not goal_read:
                            hit = next((d for d in drops if d["name"] == goal_name), None)
                            if hit:
                                res, read, goal_read = (hit["name"], hit["got"], hit["owned"]), \
                                    True, True
                            elif not goal_absent:   # (looked at again while it's showing:
                                res, read, goal_absent = None, True, True   # still filling)
            elif goal_tpl:   # by picture
                ghit = find_button(frame, goal_tpl, False)
                if ghit:
                    fresh = time.time() - goal_last > GOAL_GAP
                    goal_last = time.time()
                    if fresh:   # (read: once it has the name it goes by name, not this screen again)
                        read, goal_read, goal_absent = True, True, True
                        res = (read_drop(ghit[2] / region[2], ghit[3] / region[3], goal_name)
                               if status else (None, None, None))
            if read:
                if res is None:   # not in this run's drops (or a look-alike icon)
                    name = got = owned = None
                else:
                    name, got, owned = res
                if name and name != goal_name:
                    goal_name = name
                    set_goal(script, name=name)
                label = goal_name or "goal item"
                xn = f" x{got}" if got else ""
                if res is None:
                    say(f"Item goal: no {label} in this run's drops")
                    done = False
                elif owned is not None:
                    say(f"Item goal: {label}{xn} (owned {owned} / {goal['count']})")
                    set_goal(script, owned=owned, got=got, seen=time.time())
                    if on_goal:
                        on_goal()
                    done = owned >= goal["count"]
                else:
                    goal_drops += 1
                    say(f"Item goal: {label} dropped{xn} ({goal_drops} / {goal['count']} "
                        "drops)")
                    done = goal_drops >= goal["count"]
                if done:
                    reason = (f"Reached {goal['count']} {label}" +
                              (f" (owned {owned})" if owned is not None else " drops") +
                              " - stopped on the results screen.")
                    break

        back = act_finished(frame, groups, markers, quest_steps)
        if back and time.time() - last_click.get(BACK_MARKER, 0) >= CLICK_COOLDOWN:
            if went_back:
                reason = ("The newest act is finished too - pick the next episode/chapter "
                          "yourself, then start again.")
                break
            if tap(hwnd, region[0] + back[2], region[1] + back[3]):
                say(f"act finished - click {BACK_MARKER} [{last_tap}]")
                last = BACK_MARKER
                last_click[BACK_MARKER] = last_action = time.time()
                went_back, warned = True, False
                show("Running")
            else:
                show(f"Waiting: {BACK_MARKER} is covered by another window")
            time.sleep(SCAN_INTERVAL)
            continue

        for button, variants in groups.items():
            if time.time() - last_click.get(button, 0) < CLICK_COOLDOWN:
                continue
            if skip_merc.is_set():
                variants = [v for v in variants if not is_hire(v[0])]
                if not variants:
                    continue
            hit = find_button(frame, variants, button in top_steps)
            if hit:
                name, score, cx, cy = hit
                cx, cy, where = press_point(button, hit, frame, (region[2], region[3]), spots,
                                            targets, target_tpls)
                if cx is None:   # 'When seen, press' button not up yet: wait, don't tap X
                    if waiting_for != name:
                        waiting_for, waiting_since, waiting_said = name, time.time(), False
                    elif not waiting_said and time.time() - waiting_since > PRESS_AS_WAIT:
                        say(f"{name} is seen{where} - waiting for it")
                        waiting_said = True
                    show(f"Waiting: {name} seen{where}")
                    break
                waiting_for = None
                if finishing and button != repeat_button and is_start_step(button):
                    reason = f"Reached {max_runs} runs - the last quest is finished."
                    say(f"{name} would start another run - not pressed")
                    break
                streak = repeats + 1 if button == repeat_button else 1
                if button in spot_steps and streak % 2 == 1:  # 1st, 3rd... tap: empty area
                    fx, fy = TAP_ANYWHERE.get(button, EMPTY_SPOT)
                    cx, cy = int(region[2] * fx), int(region[3] * fy)
                    where = " - tapping the empty area instead"
                if not tap(hwnd, region[0] + cx, region[1] + cy):
                    if not covered_warned:
                        say(f"{name} is covered by another window - waiting until it's visible")
                        covered_warned = True
                    show(f"Waiting: {name} is covered by another window")
                    break
                covered_warned = False
                repeat_button, repeats = button, streak
                say(f"click {name} ({score:.2f}){f' x{streak}' if streak > 1 else ''}{where}"
                    f" [{last_tap}]")
                # the results screen (a run counter's step) takes extra taps: it plays its
                # EXP / item motions first
                if streak == STUCK_REPEAT_FOR.get(button, RESULTS_REPEAT if button in
                                                  results_steps else STUCK_REPEAT):
                    STUCK_DIR.mkdir(exist_ok=True)
                    shot = STUCK_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}_{name}.png"
                    cv2.imwrite(str(shot), frame)
                    say(f"{name} tapped {streak} times in a row and the screen hasn't moved on "
                        f"- saved {shot.name} in the stuck folder")
                last = f"{name} ({score:.2f})"
                if streak == 1 and not button.startswith(EVERY_PREFIX):
                    flow.press(name)
                last_click[button] = last_action = time.time()
                warned = False
                if button in quest_steps:
                    went_back = False
                if name in counters and streak == 1 and not button.startswith(EVERY_PREFIX):
                    # (repeat taps are still the same screen)
                    runs += 1
                    log(f"  runs completed: {runs}")
                    if max_runs and runs >= max_runs:
                        if finish_last and is_start_step(button):
                            finishing = time.time()
                            say(f"Reached {max_runs} runs - letting the last quest finish")
                        else:
                            reason = f"Reached {max_runs} runs."
                show("Running")
                break
        else:
            if refill and status and time.time() - last_action > 5 and refill.close_success(0):
                say("Closed the \"AP successfully replenished\" popup [mod]")
                last_action = time.time()
            elif time.time() - last_action > STALL_WARNING:
                if not warned:
                    say(f"nothing recognised for {STALL_WARNING}s - unknown screen/popup? "
                        "(Check screen / `python farm.py test` shows the scores)")
                    warned = True
                show(f"Stuck: nothing recognised for {STALL_WARNING}s+")
            else:
                show("Running")
        if finishing and not reason and time.time() - finishing > FINISH_WAIT:
            reason = (f"Reached {max_runs} runs - the last quest didn't finish within "
                      f"{FINISH_WAIT // 60} minutes.")
        if reason:
            break
        time.sleep(SCAN_INTERVAL)
    flow.save()
    reason = reason or "Stopped."
    say(reason)
    show("Stopped")
    return reason


if __name__ == "__main__":
    cmd, args = (sys.argv[1], sys.argv[2:]) if len(sys.argv) > 1 else ("", [])
    chosen = None
    if "--script" in args:  # --script "Fire merc"
        i = args.index("--script")
        chosen = args[i + 1] if i + 1 < len(args) else None
        del args[i:i + 2]
    if cmd == "grab" and args:
        grab(args[0], chosen)
    elif cmd == "test":
        test(chosen)
    elif cmd == "scripts":
        print("\n".join(list_scripts()))
    elif cmd == "run":
        no_merc = threading.Event()
        if "nomerc" in args:
            args.remove("nomerc")
            no_merc.set()
        run(int(args[0]) if args else None, skip_merc=no_merc, script=chosen)
    else:
        print(__doc__)
