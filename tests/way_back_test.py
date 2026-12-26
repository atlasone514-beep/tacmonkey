"""Tests of app/way_back.py and its users (2.8): the game's "A new day has begun" message, the
title screen and the daily reset, for the farms and for scripts. No game, no mod.

    python tests/way_back_test.py
"""
import json
import os
import pathlib
import sys
import tempfile
import threading
import traceback

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
os.environ.setdefault("TACMONKEY_DATA", tempfile.mkdtemp(prefix="tacmonkey_way_"))
sys.path.insert(0, str(APP))

import daily_farm  # noqa: E402
import farm  # noqa: E402
import gamewin  # noqa: E402
import genesis_farm  # noqa: E402
import popup_watch  # noqa: E402
import script_store  # noqa: E402
import unattended  # noqa: E402
import way_back  # noqa: E402

NEW_DAY = "日付が変わりました。タイトルに戻ります。 / A new day has begun. Returning to the title screen."


def el(path, text="", top=True, on=True):
    return {"path": path, "text": text, "x": 0.5, "y": 0.75, "top": top, "on": on}


NIGHT = [el("NetworkErrorWindow(Clone)/window/Button", "OK")]      # 2026-12-20, 03:04
TITLE = [el("SRPG_TITLE/CanvasBoundsPanel/btn_start", "Play")]


def t_messages_have_one_button():
    ok = way_back.message_ok
    assert ok(NIGHT) is NIGHT[0]
    notice = [el("UICanvas(Clone)/Win_Btn_Decide_Title_Flx(Clone)/window/Btn_Decide", "OK")]
    assert ok(notice + [el("SRPG_MAINMENU/x/AddBtn")]) is notice[0]
    # two buttons: a choice, never made here
    assert ok(NIGHT + [el("NetworkErrorWindow(Clone)/window/Button2", "Buy")]) is None
    assert ok([el("Win_Btn_YN(Clone)/window/Btn_Yes", "Yes")]) is None
    assert ok([{**NIGHT[0], "top": False}]) is None
    said = way_back.message_text(NIGHT[0], lambda c: "ok " + json.dumps(NEW_DAY + " | OK"))
    assert said == NEW_DAY, said
    assert way_back.message_text(NIGHT[0], lambda c: "notfound") == ""


ASK = "UICanvas(Clone)/Win_Btn_DecideCancel_Flx_C(Clone)/layout/Btn/"      # as on the game 2026-12-23


def t_a_question_is_never_confirmed():
    """2.7.2 and 2.7.3 took the Confirm of "...? Cancel / Confirm" for a message's OK."""
    import event_scan
    question = [el(ASK + "Btn_Cancel", "Cancel"), el(ASK + "Btn_Decide", "Confirm")]
    question[0]["x"], question[1]["x"] = 0.4, 0.6
    assert way_back.message_ok(question) is None and event_scan.notice_button(question) is None
    assert popup_watch.safe_button(question) is question[0]
    for els, want in ((question, [0.4]), (question[1:] + [el(ASK + "Btn_Other", "?")], []),
                      ([el("Win_Btn_Decide_Title_Flx(Clone)/window/Btn_Decide", "OK")], [0.5])):
        f = _bare(genesis_farm.GenesisFarm)
        f.tapped, up = [], [True]
        f.elements = lambda *a: els if up[0] else []
        f.probe = lambda p: "ok Win_Btn_Decide" if up[0] else "ok nothing"
        f.tap = lambda p: (f.tapped.append(p[0]), up.__setitem__(0, False))
        f.wait_for = lambda fn, *a, **k: fn()
        f.close_popups()
        assert f.tapped == want, (els, f.tapped)


def t_the_new_day_message_is_answered():
    """It used to be "unknown": every farm paused on it, and a script sat there for five hours."""
    pressed, logs = [], []
    real, gamewin.mod_send = gamewin.mod_send, lambda c, **k: "ok " + json.dumps(NEW_DAY + " | OK")
    try:
        got = popup_watch.handle(NIGHT, pressed.append, lambda m, tag=None: logs.append(m),
                                 shot=lambda: None)
    finally:
        gamewin.mod_send = real
    assert got == "closed" and pressed == NIGHT and "A new day has begun" in logs[0], (got, logs)


def t_title_screen():
    assert way_back.at_title(TITLE) and not way_back.at_title(NIGHT) and not way_back.at_title([])
    real = gamewin.mod_send
    try:
        gamewin.mod_send = lambda c, **k: json.dumps(TITLE)
        assert way_back.at_title()
        gamewin.mod_send = lambda c, **k: None
        assert not way_back.at_title()
    finally:
        gamewin.mod_send = real


def _near(n):
    """reset_window() true for the next n asks."""
    left = [n]

    def near(now=None):
        left[0] -= 1
        return left[0] >= 0
    return near


def _with_reset(n, fn):
    real, unattended.reset_window = unattended.reset_window, _near(n)
    try:
        return fn()
    finally:
        unattended.reset_window = real


def _bare(cls):
    f = cls.__new__(cls)
    f.logs, f.slept, f.went = [], [], []
    f.log = f.say = lambda m, *a: f.logs.append(m)
    f.sleep, f.status = f.slept.append, lambda *a: None
    f.back_on_track = lambda to="home": f.went.append(to)
    return f


def t_farms_by_hand_wait_out_the_reset():
    f = _bare(genesis_farm.GenesisFarm)
    unattended.end()
    assert _with_reset(0, f.mind_reset) is False and not f.logs and not f.went
    assert _with_reset(4, f.mind_reset) is True
    assert f.went == ["home"] and len(f.slept) == 3 and "00:00 GMT" in f.logs[0], (f.slept, f.logs)
    unattended.start()                 # My Day does it itself
    try:
        assert _with_reset(4, f.mind_reset) is False
    finally:
        unattended.end()


def t_back_on_track_closes_messages_first():
    f = _bare(genesis_farm.GenesisFarm)
    del f.back_on_track
    screens, done = [NIGHT, TITLE], []
    f.elements = lambda *a: screens[0]
    f.dismiss_popup = lambda els=None: False
    f.close_popups = lambda: done.append("popups")
    f.press = lambda e, *a: (done.append(e["text"]), screens.pop(0))
    f.gone, f.send = (lambda *a: True), lambda c, *a: "ok " + json.dumps(NEW_DAY + " | OK")
    f._nav = type("N", (), {"go": lambda self, to: done.append(to)})()
    f.back_on_track("coin shops")
    assert done == ["OK", "popups", "coin shops"], done
    assert "A new day has begun" in f.logs[0], f.logs


def t_daily_opens_the_stage_again_after_the_reset():
    f = _bare(daily_farm.DailyFarm)
    f.open_banner, f.open_list, calls = "x", "event", []

    def stage(r, again=None):
        calls.append(f.open_banner)
        f.open_banner = "x"
        if len(calls) == 1:            # its second run would start in the reset
            f.new_run("Vision Clear Quest")
            raise AssertionError("a run was started")
        return True
    f.try_stage = stage
    # asks: before the stage (no), before the run (yes), then the wait and once more
    asks = iter([False, True, True, True, False, False, False, False])
    real, unattended.reset_window = unattended.reset_window, lambda now=None: next(asks)
    try:
        assert f.through_reset({"name": "VCR"}) is True
    finally:
        unattended.reset_window = real
    assert calls == ["x", None] and f.went == ["home"], (calls, f.went)
    assert any("no new run until it's over" in m for m in f.logs), f.logs


def _thrown(way, near=0):
    said, homes, stop = [], [], threading.Event()
    real = gamewin.go_home, farm.notify.notify, unattended.wait_reset
    gamewin.go_home = lambda log=None, stop=None: homes.append(1)
    farm.notify.notify = lambda *a: None
    unattended.wait_reset = lambda stop, **k: said.append("waited")
    try:
        why = _with_reset(near, lambda: farm.thrown_out(way, said.append, lambda s: None, stop,
                                                        threading.Event()))
    finally:
        gamewin.go_home, farm.notify.notify, unattended.wait_reset = real
    return why, said, homes


def t_a_script_goes_back_or_says_why_it_stops():
    why, said, homes = _thrown(lambda: True, near=1)
    assert why is None and "waited" in said and "carrying on" in said[-1] and not homes, said
    for way in (None, lambda: False):
        why, said, homes = _thrown(way)
        assert "title screen" in why and homes == [1], (why, homes)
        import api
        assert api.Api.FAILED_WORDS.search(why)      # My Day: this task didn't work


def _night(way, limit=4 * 3600):
    """farm.run on the night of 2026-12-20: nothing of the script's on screen, the new-day message
    up, then the title once it's answered. Its own clock. -> (why it ended, log, seconds)."""
    import types
    import numpy as np
    clock, logs, stop = [1000.0], [], threading.Event()
    game = {"at": "message"}

    def sleep(s):
        clock[0] += max(s, 0.05)
        if clock[0] > 1000 + limit:
            stop.set()

    def mod(cmd, **k):
        if cmd == "list":
            return json.dumps({"message": NIGHT, "title": TITLE}.get(game["at"], []))
        if cmd.startswith("texts "):
            return "ok " + json.dumps(NEW_DAY + " | OK")
        if cmd.startswith("tap ") and game["at"] == "message":
            game["at"] = "title"
        return "ok"

    def back():
        ok = way(game)
        if ok:                             # at the quest again: ended by hand a while later
            limit_at[0] = clock[0] + 100
        return ok
    limit_at = [None]

    def key(vk):
        return bool(limit_at[0] and clock[0] > limit_at[0]) and vk == gamewin.hotkeys()[1]
    fakes = {"time": types.SimpleNamespace(time=lambda: clock[0], sleep=sleep,
                                           strftime=lambda *a: "00:00:00"),
             "load_templates": lambda script=None: [], "every_script_templates": lambda s=None: [],
             "find_window": lambda: (1, (0, 0, 64, 64)), "key_down": key,
             "capture": lambda *a: np.random.randint(0, 255, (64, 64, 3), np.uint8),
             "mod_status": lambda: "pong 1.3.5 64x64", "press_known_popup": lambda: None,
             "game_frame": lambda r: None}
    real = {k: getattr(farm, k) for k in fakes}
    keep = gamewin.mod_send, gamewin.go_home, farm.notify.notify, popup_watch.save
    gamewin.mod_send, farm.notify.notify = mod, lambda *a: None
    gamewin.go_home = lambda log=None, stop=None: logs.append("went home")
    popup_watch.save = lambda *a: None
    for k, v in fakes.items():
        setattr(farm, k, v)
    try:
        why = _with_reset(0, lambda: farm.run(log=lambda m, *a: logs.append(str(m)), stop=stop,
                                              script="WayBack", way=back if way else None))
    finally:
        for k, v in real.items():
            setattr(farm, k, v)
        gamewin.mod_send, gamewin.go_home, farm.notify.notify, popup_watch.save = keep
    return why, logs, clock[0] - 1000


def t_the_night_of_december_20():
    script_store.script_dir("WayBack").mkdir(parents=True, exist_ok=True)
    why, logs, secs = _night(lambda game: game.update(at="quest") or True)
    text = "\n".join(logs)
    assert "A new day has begun" in text and "carrying on" in text, text
    assert why.startswith("Stopped (") and secs < 300, (why, secs)       # not five hours
    why, logs, secs = _night(None)
    assert "title screen" in why and "went home" in logs and secs < 150, (why, secs, logs)
    why, logs, secs = _night(lambda game: False)
    assert "title screen" in why and secs < 150, (why, secs)


def t_a_stuck_script_says_what_the_game_does():
    """2.8.1: 2026-12-26, six hours of nothing after the reset, and the log didn't say why."""
    import types
    clock, said, sent, answer = [1000.0], [], [], [None]
    keep = farm.time, gamewin.mod_send, gamewin.mod_error, popup_watch.mod_shot
    farm.time = types.SimpleNamespace(time=lambda: clock[0], strftime=lambda *a: "20261226-030200")
    gamewin.mod_send = lambda c, **k: sent.append(c) or (answer[0] if c == "list" else "ok")
    gamewin.mod_error, popup_watch.mod_shot = (lambda: "slow"), lambda: b"jpg"
    try:
        s = farm.Stuck(said.append)

        def wait(secs):
            for _ in range(int(secs // 10)):
                clock[0] += 10
                s.look()
        wait(3700)
        assert "doesn't answer" in said[0] and "stuck folder" in said[0], said
        assert len(said) == 3 and "60 min" in said[-1], said          # not every minute
        assert sent.count("list") <= 62
        answer[0] = json.dumps([el("Movie(Clone)/screen", on=False)])
        wait(180)
        assert "nothing to press" in said[-1] and "tap 0.5000 0.5000" in sent, (said, sent[-4:])
        n = len(sent)
        answer[0] = json.dumps(TITLE)
        wait(60)
        assert said[-1].startswith("Still nothing recognised: the game shows SRPG_TITLE"), said
        assert not any(c.startswith("tap") for c in sent[n:]), sent[n:]     # something to press: hands off
    finally:
        farm.time, gamewin.mod_send, gamewin.mod_error, popup_watch.mod_shot = keep


def t_a_frozen_window_is_not_asked_to_draw():
    real, gamewin.hung = gamewin.hung, lambda h: True
    try:
        assert gamewin.capture(1, (0, 0, 9, 9)) is None and "hung" in gamewin.NO_PICTURE
    finally:
        gamewin.hung = real
    assert gamewin.hung(0) is False


def _script(buttons, mod, secs, spots=()):
    """farm.run with buttons = {name: shows(t)} (first = top priority) and the mod's answer to a
    tap = mod(name or None for the empty area, t). -> (log, [(second, name, "mod"/"touch")])."""
    import types
    import numpy as np
    clock, logs, stop, taps = [1000.0], [], threading.Event(), []
    names = list(buttons)
    at = {n: 10 + 10 * i for i, n in enumerate(names)}       # each at its own x
    now = lambda: clock[0] - 1000
    which = lambda x: next((n for n in names if abs(at[n] - x) < 2), None)

    def sleep(s):
        clock[0] += max(s, 0.05)
        if now() > secs:
            stop.set()

    def find(frame, variants, top):
        n = variants[0][0]
        return (n, 0.98, at[n], 5) if buttons[n](now()) else None

    def send(cmd, **k):
        if cmd == "list":
            return "[]"
        if cmd.startswith("tap "):
            n = which(float(cmd.split()[1]) * 100)
            r = mod(n, now())
            if r.startswith("ok"):
                taps.append((now(), n, "mod"))
            return r
        return "ok"

    class User:                                              # the game's window, never covered
        def GetClientRect(self, h, r):
            r._obj.right, r._obj.bottom = 100, 100

        def InjectTouchInput(self, n, t):
            i = t._obj.pointerInfo
            if i.pointerFlags == gamewin.TOUCH_DOWN:
                taps.append((now(), which(i.ptPixelLocation.x), "touch"))
            return 1
        GetAncestor = staticmethod(lambda *a: 1)
        InitializeTouchInjection = staticmethod(lambda *a: 1)
        GetForegroundWindow = staticmethod(lambda: 1)

        def __getattr__(self, k):
            return lambda *a: 0
    tpl = np.zeros((4, 4, 3), np.uint8)
    clk = types.SimpleNamespace(time=lambda: clock[0], sleep=sleep, strftime=lambda *a: "00:00:00")
    fakes = {"time": clk, "load_templates": lambda s=None: [(n, tpl, None) for n in names],
             "group_templates": lambda *a: {n: [(n, tpl, None)] for n in names},
             "every_script_templates": lambda s=None: [], "find_button": find,
             "press_point": lambda b, hit, *a: (hit[2], hit[3], ""),
             "step_options": lambda s: {n: {"spot"} for n in spots},
             "find_window": lambda: (1, (0, 0, 100, 100)), "key_down": lambda vk: False,
             "capture": lambda *a: np.random.randint(0, 255, (100, 100, 3), np.uint8),
             "mod_status": lambda: "pong 1.3.5 100x100", "press_known_popup": lambda: None,
             "game_frame": lambda r: None}
    real = {k: getattr(farm, k) for k in fakes}
    keep = gamewin.mod_send, gamewin.user32, gamewin.time, popup_watch.save
    gamewin.mod_send, gamewin.user32, gamewin.time = send, User(), clk
    gamewin.last_mod_miss = 0.0
    popup_watch.save = lambda *a: None
    for k, v in fakes.items():
        setattr(farm, k, v)
    try:
        _with_reset(0, lambda: farm.run(log=lambda m, *a: logs.append(str(m)), stop=stop,
                                        script="WayBack"))
    finally:
        for k, v in real.items():
            setattr(farm, k, v)
        gamewin.mod_send, gamewin.user32, gamewin.time, popup_watch.save = keep
    return logs, taps


NOT_YET = "nohandler Results(Clone)/back takes no presses"


def t_a_script_waits_for_the_mod_instead_of_touching():
    """2.9: a friend's typing went to the game each time "back" showed before it took a press."""
    script_store.script_dir("WayBack").mkdir(parents=True, exist_ok=True)
    logs, taps = _script({"back": lambda t: t < 7}, lambda n, t: "ok x" if t > 6 else NOT_YET, 40)
    assert [t[1:] for t in taps] == [("back", "mod")] and 6 < taps[0][0] < 7, taps
    assert not any("touch]" in m or "right picture" in m for m in logs), logs
    # its OK is on top of it, further down the list: not held up
    up = [True]

    def mod(n, t):
        if n == "ok2":
            up[0] = False
            return "ok y"
        return NOT_YET if up[0] else "ok x"
    logs, taps = _script({"try again": lambda t: True, "ok2": lambda t: up[0]}, mod, 3)
    assert [t[1:] for t in taps][:2] == [("ok2", "mod"), ("try again", "mod")], taps
    assert taps[1][0] < 2, taps


def t_a_button_only_touch_can_press_still_gets_it():
    logs, taps = _script({"odd": lambda t: True}, lambda n, t: NOT_YET, 40)
    assert [t[1:] for t in taps] == [("odd", "touch")] * 2 and 15 <= taps[0][0] < 17, taps
    assert any("[touch - the mod couldn't press it for 15 s]" in m for m in logs), logs
    # seen now and then (a screen fading out): each time counts from the start
    logs, taps = _script({"go": lambda t: t % 20 < 2}, lambda n, t: NOT_YET, 100)
    assert not taps, taps


def t_an_empty_area_that_takes_no_press_is_not_retried_for_ever():
    logs, taps = _script({"missions": lambda t: True},
                         lambda n, t: "ok x" if n else NOT_YET, 3, spots=["missions"])
    assert taps and taps[0][1:] == ("missions", "mod") and taps[0][0] < 1, taps
    logs, taps = _script({"missions": lambda t: True},
                         lambda n, t: NOT_YET if n else "ok x", 6, spots=["missions"])
    assert len(taps) >= 2 and all(t[1:] == (None, "mod") for t in taps), taps


def t_without_the_mod_it_touches_at_once():
    logs, taps = _script({"back": lambda t: t < 1}, lambda n, t: "", 5)
    assert [t[1:] for t in taps] == [("back", "touch")] and taps[0][0] < 1, (taps, logs)


def t_short_of_memory_is_waited_out():
    """2.8: 2026-12-03, twice: one picture that couldn't be made ended the script."""
    import cv2
    oom = cv2.error("OpenCV(5.0.0) alloc.cpp:73: error: (-4:Insufficient memory) Failed to allocate")
    real, slept, logged = (farm.time, farm.log_error), [], []
    import types
    farm.time, farm.log_error = types.SimpleNamespace(sleep=slept.append), logged.append
    try:
        todo = [oom, MemoryError(), "picture", oom, "picture"]

        def shot(*a):
            got = todo.pop(0)
            if isinstance(got, Exception):
                raise got
            return got
        f = farm.steady(shot)
        assert [f() for _ in range(5)] == [None, None, "picture", None, "picture"]
        assert len(slept) == 3 and len(logged) == 2, (slept, logged)      # said once each time
        for e, tries in ((cv2.error("bad argument"), 1), (oom, farm.MEMORY_TRIES)):
            def bad():
                raise e
            f, n = farm.steady(bad), 0
            try:
                while True:
                    n += 1
                    f()
            except cv2.error:
                assert n == tries, (e, n)           # a real error at once, no memory in the end
    finally:
        farm.time, farm.log_error = real


def t_the_way_back_is_kept_with_the_script():
    script_store.script_dir("WayBack").mkdir(parents=True, exist_ok=True)
    assert script_store.way_back("WayBack") is None
    script_store.set_way_back("WayBack", "abc12345")
    assert script_store.way_back("WayBack") == "abc12345"
    script_store.set_way_back("WayBack", None)
    assert script_store.way_back("WayBack") is None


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
