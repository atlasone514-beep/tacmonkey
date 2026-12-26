"""2.9: the health check in Settings: is everything TACMonkey needs in order, and if not, what to
do about it. Only looks - nothing is pressed or changed."""
import os
import re
import shutil
import time

import app_config
import gamewin
import start_game

OK, WARN, BAD = "ok", "warn", "bad"
SLOW = 1.0        # s for the mod's answer (17 ms is normal)
LOW_DISK = 500e6
LOW_MEMORY = 700e6


def _row(key, title, st, text, fix=None):
    return {"key": key, "title": title, "st": st, "text": text, "fix": fix}


def _game():
    hwnd, region = gamewin.find_window()
    if hwnd:
        if gamewin.hung(hwnd):
            return _row("game", "Game", BAD, "Its window has stopped answering. Close the game and "
                        "start it again."), None
        return _row("game", "Game", OK, f"Running, {region[2]} x {region[3]}"), (hwnd, region)
    if gamewin.window_state() == "not found":
        return _row("game", "Game", BAD, "Not running", "start"), None
    return _row("game", "Game", BAD, "Minimized: a minimized game isn't drawn. Restore it and put "
                "other windows over it instead"), None


def _mod(running):
    want = app_config.MOD_VERSION
    t = time.time()
    pong = gamewin.mod_status()
    took = time.time() - t
    if pong:
        have = (pong.split() + ["?", "?"])[1]
        if have != want:
            return _row("mod", "Mod", WARN, f"Version {have}, this TACMonkey needs {want}. Close "
                        "the game and run the TACMonkey setup")
        if took > SLOW:
            return _row("mod", "Mod", WARN, f"Answers slowly ({took:.1f} s): the game is loading, "
                        "or the PC is busy")
        return _row("mod", "Mod", OK, f"TAC Auto Tap {have}, answers in {took * 1000:.0f} ms")
    if gamewin.mod_error() == "slow":
        return _row("mod", "Mod", WARN, "No answer in time: the game is loading, or stuck")
    game = start_game.game_dir()
    dll = game and game / "BepInEx" / "plugins" / "TACAutoTap.dll"
    if game and not dll.exists():
        return _row("mod", "Mod", BAD, "Not in the game's folder. Close the game and run the "
                    "TACMonkey setup")
    if not running:
        return _row("mod", "Mod", WARN, "Starts with the game")
    return _row("mod", "Mod", BAD, "Doesn't answer. If the game has just started, wait a minute; "
                "otherwise close the game and run the TACMonkey setup")


def _picture(win):
    hwnd, region = win
    if gamewin.capture(hwnd, region) is not None:
        return _row("picture", "Picture", OK, "Windows gives a picture of the game")
    if gamewin.game_frame(region) is not None:
        return _row("picture", "Picture", OK, "From the mod (Windows isn't drawing the game)")
    return _row("picture", "Picture", BAD, "No picture of the game: scripts can't see anything. "
                "Bring the game to the front once")


def _folder():
    d = app_config.APP_DIR
    probe = d / ".health"
    try:
        probe.write_text("x")
        probe.unlink()
    except OSError:
        return _row("folder", "Saving", BAD, "TACMonkey can't write in its own folder: settings "
                    "and logs aren't kept")
    free = shutil.disk_usage(d).free
    if free < LOW_DISK:
        return _row("folder", "Saving", WARN, f"Only {free / 1e6:.0f} MB left on the disk")
    return _row("folder", "Saving", OK, f"{free / 1e9:.0f} GB free")


def _memory():
    import ctypes

    class Mem(ctypes.Structure):
        _fields_ = [("len", ctypes.c_uint32), ("load", ctypes.c_uint32)] + \
                   [(n, ctypes.c_uint64) for n in ("total", "free", "page", "page_free", "virt",
                                                   "virt_free", "ext")]
    m = Mem(len=ctypes.sizeof(Mem))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
        return None
    left = min(m.free, m.page_free)
    if left < LOW_MEMORY:
        return _row("memory", "Memory", WARN, f"Only {left / 1e6:.0f} MB free. Close something, or "
                    "restart the game: it grows over the days")
    return _row("memory", "Memory", OK, f"{left / 1e9:.1f} GB free")


def _script(name):
    import script_store
    if not name:
        return None
    n = len(script_store.used_ids(name))
    if not n:
        return _row("script", "Script", WARN, f"{name} has no buttons picked")
    if not script_store.way_back(name):
        return _row("script", "Script", WARN, f"{name}: no way back picked. After the daily reset "
                    "it stops (Scripts > If thrown out)")
    return _row("script", "Script", OK, f"{name}: {n} button{'s' if n != 1 else ''}, way back set")


def _errors(now=None):
    """Errors written down since yesterday."""
    since = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime((now or time.time()) - 86400))
    try:
        with app_config.ERROR_LOG.open("rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 400_000))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        text = ""
    got = [(t, what) for t, what in re.findall(r"^--- (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (.+?) ---",
                                               text, re.M) if t >= since]
    if not got:
        return _row("errors", "Errors", OK, "None in the last 24 hours")
    t, what = got[-1]
    what = re.sub(r" \(TACMonkey [\d.]+\)$", "", what)
    return _row("errors", "Errors", WARN, f"{len(got)} in the last 24 hours, the last at "
                f"{t[11:16]}: {what}", "report")


def check(script=None, update=None):
    """All rows, top to bottom. A check that breaks is a row too, never an error."""
    rows, win = [], None

    def run(fn, title):
        try:
            return fn()
        except Exception as e:
            app_config.log_error(f"health check: {title}")
            return _row(title.lower(), title, WARN, f"Couldn't check: {e}")
    got = run(_game, "Game")
    row, win = got if isinstance(got, tuple) else (got, None)
    rows.append(row)
    rows.append(run(lambda: _mod(win is not None), "Mod"))
    if win:
        rows.append(run(lambda: _picture(win), "Picture"))
    rows += [run(lambda: _script(script), "Script"), run(_folder, "Saving"),
             run(_memory, "Memory"), run(_errors, "Errors")]
    if update:
        rows.append(_row("update", "Update", WARN, f"TACMonkey {update} is out"))
    else:
        rows.append(_row("update", "Version", OK, f"TACMonkey {app_config.VERSION}"))
    return [r for r in rows if r]
