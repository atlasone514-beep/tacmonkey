"""The game window and the mod: find and capture the window, tap it (an injected touch or
through the TAC Auto Tap mod), the mod connection, and the popups any farm may meet.
"""

import ctypes
import json
import socket
import threading
import time
from ctypes import wintypes

import app_config
import stats
from app_config import MOD_VERSION, WINDOW_TITLE, cv2, np


VK_F8, VK_F9 = 0x77, 0x78
# The keys that pause / stop a farm from any window: Settings in either window picks them
# (ui_settings.json "key_pause" / "key_stop", by these names). F8 / F9 when not set.
HOTKEYS = {**{f"F{n}": 0x6F + n for n in range(1, 13)}, "Pause": 0x13, "Scroll Lock": 0x91,
           "Insert": 0x2D, "Home": 0x24, "End": 0x23, "Page Up": 0x21, "Page Down": 0x22}
_hot = {"at": None, "keys": ("F8", "F9")}


def hotkey_names():
    """(pause key, stop key) names as set in Settings, re-read when the settings file changes."""
    path = app_config.APP_DIR / "ui_settings.json"
    try:
        at = path.stat().st_mtime
    except OSError:
        at = None
    if at != _hot["at"]:
        _hot["at"] = at
        try:
            s = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            s = {}
        p, q = (s.get("key_pause"), s.get("key_stop")) if isinstance(s, dict) else (None, None)
        p = p if p in HOTKEYS else "F8"
        q = q if q in HOTKEYS and q != p else ("F9" if p != "F9" else "F10")
        _hot["keys"] = (p, q)
    return _hot["keys"]


def hotkeys():
    """(pause key code, stop key code)."""
    p, q = hotkey_names()
    return HOTKEYS[p], HOTKEYS[q]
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
    "hung": "Waiting: the game has stopped answering (Windows says its window is frozen)",
    "black": "Waiting: the game's picture comes back black - Windows isn't drawing it right now "
             "(on some PCs, while it's covered). With TAC Auto Tap 1.3 the farm reads the game's "
             "own picture instead (update TACMonkey with the game closed); until then keep part "
             "of it visible.",
}
FROZEN_AFTER = 20    # s: the game's picture unchanged this long while farming -> say so (once)
STILL = 0.05         # frame_change below this = the same picture (a picture Windows stopped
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


def hung(hwnd):
    """2.8.1: Windows says the game's window has stopped answering. Asking such a window to draw
    itself (PrintWindow) can block until it answers again - for hours."""
    try:
        return bool(user32.IsHungAppWindow(hwnd))
    except (AttributeError, OSError):
        return False


def capture(hwnd, region):
    """Read the game window's own pixels (works while it's behind other windows).

    Returns None if the frame comes back black (e.g. the game isn't rendering).
    """
    if hung(hwnd):
        return None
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
last_tap_path = None   # the button the last mod tap pressed ("ok <path>" reply), else None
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
    asked = time.time()
    try:
        with s:
            s.settimeout(timeout)
            s.sendall((command + "\n").encode("ascii"))
            reply = s.makefile("r", encoding="utf-8").readline().strip() or None
    except OSError:
        _mod_call.error = "slow"
        stats.reply(command, None, time.time() - asked)
        return None
    stats.reply(command, reply, time.time() - asked)
    _mod_down_until = 0.0  # reachable again (e.g. a forced ping after the game started)
    _mod_call.error = None
    return reply


def mod_error():
    """Why this thread's last mod_send returned None: "down" (not running), "slow" (no reply in
    time) or None."""
    return getattr(_mod_call, "error", None)


def mod_clicks(after=0, send=None):
    """2.5 (mod 1.3.3): the player's own presses after note number `after`, oldest first - each
    a dict: kind "down" (path, full, text, pic, list, row, x, y) or "drag" (list, fx, fy, x, y),
    with its number n; 1.3.4 adds "hold", "slide", "stop", "key" and "type" (see the mod's
    UiClicks.cs). None if the mod can't say (not running, or older than 1.3.3)."""
    reply = (send or mod_send)(f"clicks {int(after)}", timeout=2.0)
    if not reply or not reply.startswith("ok "):
        return None
    try:
        notes = json.loads(reply[3:])
    except ValueError:
        return None
    return [n for n in notes if isinstance(n, dict) and n.get("kind") in NOTE_KINDS]


NOTE_KINDS = ("down", "drag", "hold", "slide", "stop", "key", "type")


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
last_tap_why = None   # why the last tap() pressed nothing: "covered", "not pressable" or None


def mod_tap(hwnd, x, y):
    """Ask the mod to press what's at screen point (x, y). Returns its 'ok ...' reply, or None if
    the mod isn't running or found nothing pressable there (last_mod_miss says when)."""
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


def tap(hwnd, x, y, touch=False):
    """Tap screen point (x, y) on the game. Through the TAC Auto Tap mod when it's running (mouse
    and focus untouched); without it a touch tap, that gives focus and the cursor back afterwards.

    Returns False and taps nothing (last_tap_why) when the touch tap is needed but another window
    covers the point, or when the mod answers that nothing there takes a press yet. 2.9: that
    used to be a touch tap too. It took the keyboard from whatever you were typing in, and 785 of
    839 of them had to be pressed again anyway. touch=True: touch all the same.
    """
    global last_tap, last_tap_path, last_tap_why
    x, y = int(x), int(y)
    asked = time.time()
    reply = mod_tap(hwnd, x, y) if USE_MOD else None
    last_tap_path = last_tap_why = None
    if reply:
        last_tap = "mod, late - the game was busy" if reply == "late" else "mod"
        if reply.startswith("ok "):
            last_tap_path = reply[3:].split(" (", 1)[0].strip() or None
        return True
    # the mod answered "nothing there takes presses": the screen isn't ready for it yet (a results
    # screen still animating) - not a window in the way
    unready = USE_MOD and last_mod_miss >= asked
    if (unready and not touch) or \
            user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(x, y)), 2) != hwnd:
        last_tap_why = "not pressable" if unready else "covered"
        return False
    last_tap = "touch"
    touch_tap(hwnd, x, y)
    return True


def touch_tap(hwnd, x, y):
    """A finger's tap at screen point (x, y) on the window hwnd; focus and cursor go back."""
    global _touch_ready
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


def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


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

# "サーバーとの通信に失敗しました。" (couldn't reach the server) with リトライ / タイトル画面: found by
# its two buttons' texts, since its object's name hasn't been read yet (the first sighting logs
# it). Only Retry is ever pressed - the title screen would throw the run away. After
# SERVER_RETRIES tries within SERVER_WINDOW s the farm pauses and says so instead.
SERVER_ERROR = "Couldn't reach the server"
SERVER_RETRY_TEXTS = ("リトライ", "Retry")
SERVER_TITLE_TEXTS = ("タイトル画面", "Title Screen", "Title")
SERVER_RETRIES, SERVER_GAP, SERVER_WINDOW = 5, 10.0, 300.0
_server_tries = []        # when Retry was pressed (time.time())
_server_paths_said = set()


def _text(e):
    return str(e.get("text") or "").replace("\xa0", " ").strip()


def _usable(e):
    return (isinstance(e, dict) and e.get("on") and e.get("top", True)
            and isinstance(e.get("x"), (int, float)) and isinstance(e.get("y"), (int, float)))


def server_error(els):
    """The server error popup's Retry button in the mod's list els, or None."""
    on = [e for e in els if _usable(e)]
    retry = next((e for e in on if _text(e) in SERVER_RETRY_TEXTS), None)
    if retry and any(_text(e) in SERVER_TITLE_TEXTS for e in on):
        return retry
    return None


def server_retry_allowed():
    """True while Retry may be pressed again (fewer than SERVER_RETRIES tries lately)."""
    now = time.time()
    _server_tries[:] = [t for t in _server_tries if now - t < SERVER_WINDOW]
    return len(_server_tries) < SERVER_RETRIES


def server_retry_pressed():
    """Count a press of Retry; returns which try it was (1-based)."""
    _server_tries.append(time.time())
    return len(_server_tries)


def server_retry_count():
    return len(_server_tries)


def server_retry_reset():
    """Forget the tries (after pausing: Resume gets a fresh set)."""
    _server_tries.clear()


def server_path_note(btn):
    """The Retry button's object path, once per path (for pinning the popup's name later)."""
    p = str(btn.get("path", ""))
    if p in _server_paths_said:
        return None
    _server_paths_said.add(p)
    return p


# "There's one or more open slots in your party. Start anyway?" (Cancel / Confirm) after Go on a
# team screen whose party has empty slots - Road to the Top's fixed party. Found by its buttons'
# texts over the team screen; answered with Confirm only right after the farm's own Go.
CONFIRM_TEXTS = ("Confirm", "OK", "はい", "決定")
CANCEL_TEXTS = ("Cancel", "キャンセル", "いいえ")


def team_confirm(els):
    """Confirm of a Cancel / Confirm dialog over the team screen (PartyEditor2), or None."""
    if not any("PartyEditor2" in str(e.get("path", "")) for e in els if isinstance(e, dict)):
        return None
    on = [e for e in els if _usable(e)]   # the dialog's buttons; the team screen's are under it
    ok = next((e for e in on if _text(e) in CONFIRM_TEXTS), None)
    if ok and any(_text(e) in CANCEL_TEXTS for e in on):
        return ok
    return None


def known_popup(els):
    """(name, answer, button) of a known popup showing in the mod's list els, or None."""
    retry = server_error(els)
    if retry:
        return SERVER_ERROR, "Retry", retry
    for name, obj, end, answer in KNOWN_POPUPS:
        btn = next((e for e in els if isinstance(e, dict) and obj in str(e.get("path", ""))
                    and str(e["path"]).endswith(end) and e.get("on")
                    and isinstance(e.get("x"), (int, float)) and isinstance(e.get("y"), (int, float))),
                   None)
        if btn:
            return name, answer, btn
    return None


# pieces of the mod's raw list reply that mean a known popup may be up (the list is JSON, so a
# Japanese text may come escaped)
_POPUP_HINTS = tuple(obj for _, obj, _, _ in KNOWN_POPUPS) + tuple(
    h for t in SERVER_RETRY_TEXTS for h in {t, json.dumps(t)[1:-1]})


def press_known_popup():
    """If a known popup is showing, press its safe button (through the mod). Returns (name,
    answer) if one was pressed, else None. The server error popup: Retry while tries are left
    (counted; the caller waits SERVER_GAP), else (SERVER_ERROR, None) - nothing pressed, the
    caller pauses."""
    reply = mod_send("list", timeout=5.0)
    if not reply or not any(h in reply for h in _POPUP_HINTS):
        return None
    try:
        els = json.loads(reply)
    except ValueError:
        return None
    hit = known_popup(els)
    if not hit:
        return None
    if hit[0] == SERVER_ERROR:
        if not server_retry_allowed():
            return SERVER_ERROR, None
        server_retry_pressed()
    if mod_send(f"tap {hit[2]['x']:.4f} {hit[2]['y']:.4f}", timeout=5.0) is not None:
        return hit[:2]
    return None


def stuck_popup(log):
    """For a script that's seen nothing it knows for a while: answer a known dialog, or close a
    popup no farm knows through its Close / Later / Cancel / Back (popup_watch: saved in the
    popups folder first). Returns popup_watch.handle's answer: "dialog", "closed", "unknown"
    (nothing safe to press) or None."""
    import popup_watch
    reply = mod_send("list", timeout=5.0)
    try:
        els = json.loads(reply) if reply else None
    except ValueError:
        els = None
    if not isinstance(els, list):
        return None
    press = lambda e: mod_send(f"tap {e['x']:.4f} {e['y']:.4f}", timeout=5.0)
    return popup_watch.handle(els, press, log)


def ap_window_open():
    """True if the game shows the Replenish AP window (asked through the mod)."""
    reply = mod_send("list", timeout=5.0)
    return bool(reply) and "HealAPItemList" in reply
