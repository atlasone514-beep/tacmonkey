"""Tests of the step engine (app/flow.py) and the gem guard (app/guard.py) on a fake game: screens
that change when their buttons are tapped, with a clock that only moves when the engine waits, so
timeouts take no real time. No game, no mod, no window.

    python tests/flow_test.py
"""
import pathlib
import sys
import tempfile
import threading
import traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "app"))

import flow   # noqa: E402
import guard  # noqa: E402
from flow import Flow, FlowError, Replay, Run, Step, button, on, text  # noqa: E402
from mod_client import Stop  # noqa: E402


def el(path, text="", top=True, on=True):
    return {"path": path, "text": text, "top": top, "on": on}


class FakeGame:
    """screens: name -> [elements] (or fn(game) -> elements). moves: (screen, path end) -> next
    screen. A move takes `delay` reads of nothing on top (loading) before the next screen."""

    def __init__(self, screens, start, moves, delay=1, lag=1.0):
        self.screens, self.at, self.moves, self.delay = screens, start, moves, delay
        self.clock, self.lag = 0.0, lag
        self.stop = threading.Event()
        self.taps, self.logs, self.popup, self.pending = [], [], None, None
        self.reads = 0
        self.last = []

    def now(self):
        return self.clock

    def sleep(self, s):
        if self.stop.is_set():
            raise Stop()
        self.clock += s

    def log(self, m):
        self.logs.append(m)

    def elements(self):
        self.clock += 0.02
        self.reads += 1
        if self.pending:
            name, left = self.pending
            if left > 0:
                self.pending = (name, left - 1)
                self.last = []
                return []
            self.at, self.pending = name, None
        els = self.screens[self.at]
        els = els(self) if callable(els) else els
        els = [dict(e) for e in (self.popup or [])] + [dict(e) for e in els]
        if self.popup:                     # a popup covers the screen
            for e in els[len(self.popup):]:
                e["top"] = False
        for i, e in enumerate(els):        # a spot per element, to find it again on a tap
            e.setdefault("x", round(0.05 + 0.01 * i, 3))
            e.setdefault("y", 0.5)
        self.last = els
        return els

    def tap(self, p):
        e = next((e for e in self.last if (e["x"], e["y"]) == tuple(p)), None)
        assert e, f"tapped {p} with nothing there"
        self.taps.append(e["path"])
        if self.popup and any(e["path"] == q["path"] for q in self.popup):
            self.popup = None
            return
        for (screen, end), target in self.moves.items():
            if screen == self.at and e["path"].endswith(end):
                self.pending = (target, self.delay)
                return


# ---------- a small game ----------
def banners(game):
    return [el(f"EventList(Clone)/list/{b}(Clone)/bg") for b in ("b1", "b2", "b3")] + [
        el("EventList(Clone)/Bottom/back", "Back")]


SCREENS = {
    "home": [el("HomeBG/quest", "Quest"), el("HomeBG/shop", "Shop")],
    "events": banners,
    "stages b1": [el("StageList(Clone)/row0", "Stage A"), el("StageList(Clone)/back", "Back")],
    "point b2": [el("PointQuest(Clone)/back", "Back")],
    "stages b3": [el("StageList(Clone)/row0", "Stage C"), el("StageList(Clone)/back", "Back")],
    "shop": [el("ShopWindow(Clone)/item/btn_buy", "Buy"), el("ShopWindow(Clone)/btn_close")],
}
MOVES = {
    ("home", "HomeBG/quest"): "events",
    ("events", "b1(Clone)/bg"): "stages b1",
    ("events", "b2(Clone)/bg"): "point b2",
    ("events", "b3(Clone)/bg"): "stages b3",
    ("events", "Bottom/back"): "home",
    ("stages b1", "StageList(Clone)/back"): "events",
    ("stages b3", "StageList(Clone)/back"): "events",
    ("point b2", "PointQuest(Clone)/back"): "events",
    ("home", "HomeBG/shop"): "shop",
}


def scan_flow():
    """The Daily banner scan as steps: open each banner, read a stage list, leave anything else
    with one Back."""
    def next_banner(run, _):
        i = run.data.setdefault("i", 0)
        if i >= 3:
            run.data["done"] = True
            return
        e = next(e for e in run.screen.usable() if f"b{i + 1}(Clone)/bg" in e["path"])
        run.data["i"] = i + 1
        run.press(e, run.flow.steps["banner list"])

    def read_stages(run, m):
        rows = [flow.text_of(e) for e in run.screen.usable() if "/row" in e["path"]]
        run.data.setdefault("read", {})[run.data["i"]] = rows
        back = button("StageList(Clone)/back")(run.screen)
        run.press(back, run.flow.steps["stage list"])

    def other(run, m):
        run.data.setdefault("other", []).append(run.data["i"])
        back = flow.text("Back")(run.screen)
        run.press(back, run.flow.steps["other screen"])

    steps = [
        Step("home", button("HomeBG/quest"), next=("banner list",)),
        Step("banner list", on("EventList(Clone)"), next_banner, anchor="list",
             next=("all read", "stage list", "other screen"), timeout=10),
        Step("all read", lambda s: None, end=True),   # run_scan: once every banner was read
        Step("stage list", on("StageList(Clone)"), read_stages, next=("[anchor]list",)),
        Step("other screen", flow.any_screen, other, next=("[anchor]list",)),
    ]
    return Flow("daily scan", steps, entry=("banner list", "home"),
                interrupts=[flow.LOADING_STEP])


def run_scan(game, **kw):
    f = scan_flow()

    def done_check(s):
        return True if r.data.get("done") else None
    f.steps["all read"].check = done_check
    r = Run(game, f, **kw)
    return r, r.run()


# ---------- tests ----------
def t_scan_reads_and_leaves_other_screens():
    game = FakeGame(SCREENS, "home", MOVES)
    r, result = run_scan(game)
    assert result == "all read", result
    assert r.data["read"] == {1: ["Stage A"], 3: ["Stage C"]}, r.data["read"]
    assert r.data["other"] == [2], r.data["other"]
    assert game.taps.count("PointQuest(Clone)/back") == 1   # one Back, not home and back
    assert "EventList(Clone)/Bottom/back" not in game.taps   # never went home
    assert game.clock < 15, f"took {game.clock:.1f} s of game time"


def t_starts_on_the_list_when_already_there():
    game = FakeGame(SCREENS, "events", MOVES)
    r, result = run_scan(game)
    assert result == "all read" and "HomeBG/quest" not in game.taps


def t_known_popup_interrupt():
    """A Peddler Shop popup in the middle: closed with View Later, then the task carries on."""
    game = FakeGame(SCREENS, "home", MOVES)
    peddler = [el("UnlockGuerrillaShopPopup(Clone)/window/btn_cancel", "View Later")]
    orig = game.elements

    def elements():
        if game.reads == 4 and game.popup is None and "peddler" not in game.logs:
            game.popup = peddler
            game.logs.append("peddler")
        return orig()
    game.elements = elements
    f = scan_flow()
    f.interrupts = flow.standard_interrupts()
    r = Run(game, f)
    f.steps["all read"].check = lambda s: True if r.data.get("done") else None
    assert r.run() == "all read"
    assert "UnlockGuerrillaShopPopup(Clone)/window/btn_cancel" in game.taps
    assert any(e["kind"] == "interrupt" and e["step"] == "known popup" for e in r.trace)
    assert any("Peddler Shop" in m for m in game.logs), game.logs


def t_vision_clear_ok_and_bazaar_dialog():
    """The real known-popup table and menu map: the Vision Clear Reward's OK is allowed for that
    popup only, and the Bazaar window is closed by its x."""
    for pop, pressed in (
            ([el("ConceptCardTrustMasterReward(Clone)/window/btn_ok", "OK")], "window/btn_ok"),
            ([el("GuerrillaShopBuyWindow(Clone)/CanvasBoundsPanel/window/btn_close")],
             "window/btn_close")):
        game = FakeGame(SCREENS, "home", MOVES)
        game.popup = pop
        steps = [Step("home", button("HomeBG/quest"), next=("list",)),
                 Step("list", on("EventList(Clone)"), None, end=True)]
        f = Flow("t", steps, entry=("home",), interrupts=flow.standard_interrupts())
        assert Run(game, f).run() == "list"
        assert game.taps[0].endswith(pressed), game.taps


def t_timeout_goes_to_on_error_then_recovers():
    """The list doesn't open on the first tap (the tap missed): on_error presses Quest again."""
    misses = {"n": 0}
    moves = dict(MOVES)

    class Missy(FakeGame):
        def tap(self, p):
            e = next(e for e in self.last if (e["x"], e["y"]) == tuple(p))
            if e["path"] == "HomeBG/quest" and misses["n"] == 0:
                misses["n"] += 1
                self.taps.append(e["path"])
                return                      # missed: nothing happens
            super().tap(p)
    game = Missy(SCREENS, "home", moves)
    steps = [Step("home", button("HomeBG/quest"), next=("list",), on_error=("again",),
                  timeout=5),
             Step("again", button("HomeBG/quest"), next=("list",), timeout=5),
             Step("list", on("EventList(Clone)"), None, end=True)]
    r = Run(game, Flow("open list", steps, entry=("home",)))
    assert r.run() == "list"
    assert game.taps.count("HomeBG/quest") == 2
    assert [e["kind"] for e in r.trace].count("timeout") == 1


def t_timeout_without_on_error_fails_with_trace():
    game = FakeGame(SCREENS, "home", MOVES)
    steps = [Step("home", button("HomeBG/shop"), next=("list",), timeout=3),
             Step("list", on("EventList(Clone)"), None, end=True)]
    try:
        Run(game, Flow("t", steps, entry=("home",))).run()
    except FlowError as e:
        assert "list didn't show after home" in str(e), e
        assert e.trace and e.trace[-1]["kind"] == "failed"
        return
    raise AssertionError("no FlowError")


def t_max_tries_exceeded_goes_elsewhere():
    """A step that keeps coming (the tap never works): after 3 it goes to its exceeded step."""
    game = FakeGame(SCREENS, "home", {})
    steps = [Step("home", button("HomeBG/quest"), next=("home",), max_tries=3,
                  exceeded=("give up",)),
             Step("give up", None, None, end=True)]
    r = Run(game, Flow("t", steps, entry=("home",)))
    assert r.run() == "give up"
    assert game.taps.count("HomeBG/quest") == 3


def t_max_tries_without_exceeded_fails():
    game = FakeGame(SCREENS, "home", {})
    steps = [Step("home", button("HomeBG/quest"), next=("home",), max_tries=2)]
    try:
        Run(game, Flow("t", steps, entry=("home",))).run()
    except FlowError as e:
        assert "came 2 times" in str(e)
        return
    raise AssertionError("no FlowError")


def t_interrupt_streak_fails():
    """A popup that comes back every time it's closed ends the task instead of looping."""
    game = FakeGame(SCREENS, "home", MOVES)
    pop = [el("LoginBonusWindow(Clone)/LoginBonus_month(Clone)/close", "Close")]
    orig = game.elements

    def elements():
        game.popup = pop
        return orig()
    game.elements = elements
    steps = [Step("list", on("EventList(Clone)"), None, end=True)]
    f = Flow("t", steps, entry=("list",), interrupts=flow.standard_interrupts())
    try:
        Run(game, f).run()
    except FlowError as e:
        assert "keeps coming back" in str(e), e
        return
    raise AssertionError("no FlowError")


def t_guard_refuses_buy_in_a_flow():
    game = FakeGame(SCREENS, "shop", MOVES)
    steps = [Step("item", button("btn_buy"), next=("x",)), Step("x", None, None, end=True)]
    try:
        Run(game, Flow("t", steps, entry=("item",))).run()
    except FlowError as e:
        assert "refused to press Buy" in str(e), e
        assert game.taps == []
        return
    raise AssertionError("pressed Buy")


def t_guard_soft_needs_allow():
    screens = {"pop": [el("OpenSlots(Clone)/btn_ok", "Confirm")], "next": [el("Team/go", "Go")]}
    moves = {("pop", "btn_ok"): "next"}
    steps = [Step("confirm", text("Confirm"), next=("go",)), Step("go", on("Team"), None, end=True)]
    try:
        Run(FakeGame(screens, "pop", moves), Flow("t", steps, entry=("confirm",))).run()
        raise AssertionError("pressed Confirm without allow")
    except FlowError as e:
        assert "refused" in str(e)
    steps[0] = Step("confirm", text("Confirm"), next=("go",), allow=("Confirm",))
    game = FakeGame(screens, "pop", moves)
    assert Run(game, Flow("t", steps, entry=("confirm",))).run() == "go"
    assert game.taps == ["OpenSlots(Clone)/btn_ok"]


def t_guard_words():
    ok = [("ShopMenu(Clone)/shop_coin", "Coin Exchange"),
          ("GuerrillaShopBuyWindow(Clone)/CanvasBoundsPanel/window/btn_close", ""),
          ("HomeBG/HomeBGUI/CanvasBoundsPanel/shop/normalshop", "Shop"),
          ("PartyEditor2(Clone)/CanvasBoundsPanel/main/w/go", "Go"),
          ("BattleResult(Clone)/btn_owaru", "End Quest"),
          ("Dialog(Clone)/btn_cancel", "Cancel"),
          ("UnlockGuerrillaShopPopup(Clone)/window/btn_cancel", "View Later")]
    bad = [("EventShopBuyWindow(Clone)/item0/btn_buy", ""), ("ShopBuyWindow(Clone)/updated", ""),
           ("X(Clone)/ok_button", "Exchange"), ("HomeBG/summon", "Summon"),
           ("ShopBuyConfirmWindow(Clone)/btn_close", ""), ("Gacha(Clone)/draw", "召喚"),
           ("Win(Clone)/Win_Btn_Decide", "OK"), ("Popup(Clone)/btn_ok", "")]
    for path, t in ok:
        assert guard.refuse({"path": path, "text": t}) is None, (path, guard.refuse({"path": path, "text": t}))
    for path, t in bad:
        assert guard.refuse({"path": path, "text": t}), path
    assert guard.refuse({"path": "Popup(Clone)/window/btn_ok", "text": "OK"},
                        allow=("window/btn_ok",)) is None
    assert guard.refuse({"path": "Shop/btn_buy", "text": "Buy"}, allow=("Buy", "btn_buy"))
    assert guard.refuse_probe("ok EventShopBuyWindow > btn_buy") and not guard.refuse_probe("ok bg")


def t_anchor_unset_is_skipped():
    game = FakeGame(SCREENS, "home", MOVES)
    steps = [Step("home", button("HomeBG/quest"), next=("[anchor]nope", "list")),
             Step("list", on("EventList(Clone)"), None, end=True)]
    assert Run(game, Flow("t", steps, entry=("home",))).run() == "list"


def t_settle_waits_for_a_sliding_list():
    xs = iter([0.20, 0.30, 0.40, 0.45, 0.45, 0.45, 0.45, 0.45, 0.45, 0.45, 0.45, 0.45])
    pressed = {}

    def sliding(game):
        return [{"path": "EventList(Clone)/list/b1(Clone)/bg", "text": "", "top": True,
                 "on": True, "x": next(xs, 0.45), "y": 0.4}]

    class G(FakeGame):
        def tap(self, p):
            pressed["x"] = p[0]
    game = G({"slide": sliding}, "slide", {})
    steps = [Step("banner", button("b1(Clone)/bg"), settle=0.3, end=True)]
    Run(game, Flow("t", steps, entry=("banner",))).run()
    assert pressed["x"] == 0.45, pressed


def t_settle_takes_a_match_with_no_place():
    """Live 2026-12-15 (to multiplay): the arrived check gave the marker element, then a plain
    True once the marker wasn't on top - settle crashed on True["x"]. Now it takes the True."""
    seen = iter([{"path": "M/marker", "x": 0.3, "y": 0.3}])

    def check(s):
        return next(seen, True)
    game = FakeGame({"a": [el("M/marker")]}, "a", {})
    steps = [Step("arrived", check, None, settle=0.3, end=True)]
    assert Run(game, Flow("t", steps, entry=("arrived",))).run() == "arrived"


def t_lag_stretches_timeouts():
    for lag, should in ((1.0, False), (3.0, True)):
        game = FakeGame(SCREENS, "home", MOVES, delay=40, lag=lag)   # ~20 s of loading
        steps = [Step("home", button("HomeBG/quest"), next=("list",), timeout=10),
                 Step("list", on("EventList(Clone)"), None, end=True)]
        try:
            ok = Run(game, Flow("t", steps, entry=("home",))).run() == "list"
        except FlowError:
            ok = False
        assert ok == should, (lag, ok)


def t_loading_interrupt_extends_the_wait():
    game = FakeGame(SCREENS, "home", MOVES, delay=30)   # 15 s of nothing on top
    steps = [Step("home", button("HomeBG/quest"), next=("list",), timeout=10),
             Step("list", on("EventList(Clone)"), None, end=True)]
    f = Flow("t", steps, entry=("home",), interrupts=[flow.LOADING_STEP])
    assert Run(game, f).run() == "list"


def t_stop_raises_stop():
    game = FakeGame(SCREENS, "home", {})
    game.stop.set()
    try:
        Run(game, Flow("t", [Step("x", on("Nope"), end=True)], entry=("x",))).run()
    except Stop:
        return
    raise AssertionError("no Stop")


def t_whole_task_ceiling():
    game = FakeGame(SCREENS, "home", {})
    steps = [Step("home", button("HomeBG/quest"), next=("home",))]
    try:
        Run(game, Flow("t", steps, entry=("home",), timeout=30)).run()
    except FlowError as e:
        assert "whole task took over" in str(e), e
        return
    raise AssertionError("no FlowError")


def t_pause_looks_again():
    game = FakeGame(SCREENS, "home", MOVES)
    paused = {"n": 0}

    def wait_if_paused():
        paused["n"] += 1
        return paused["n"] == 2
    game.wait_if_paused = wait_if_paused
    r, result = run_scan(game)
    assert result == "all read" and paused["n"] > 2


def t_mod_lost_is_an_event_and_raises():
    game = FakeGame(SCREENS, "home", MOVES)

    def gone():
        raise RuntimeError("TAC Auto Tap mod not reachable")
    game.elements = gone
    events = []
    try:
        Run(game, Flow("t", [Step("x", on("Nope"), end=True)], entry=("x",)),
            on_event=events.append).run()
    except RuntimeError as e:
        assert "not reachable" in str(e)
        assert events[-1]["kind"] == "lost"
        return
    raise AssertionError("no error")


def t_flow_names_are_checked():
    try:
        Flow("t", [Step("a", next=("b",))], entry=("a",))
    except ValueError as e:
        assert "'b'" in str(e)
        return
    raise AssertionError("no ValueError")


def t_record_and_replay():
    """A recorded run plays back without the game, pressing the same things in the same order."""
    with tempfile.TemporaryDirectory() as d:
        path = pathlib.Path(d) / "scan.jsonl"
        game = FakeGame(SCREENS, "home", MOVES)
        rec = flow.Recorder(path)
        r1, res1 = run_scan(game, recorder=rec)
        rec.close()
        replay = Replay(path)
        assert len(replay.recorded) == len(game.taps), (len(replay.recorded), len(game.taps))
        r2, res2 = run_scan(replay)
        assert res1 == res2 == "all read"
        assert r2.data["read"] == r1.data["read"] and r2.data["other"] == r1.data["other"]
        assert len(replay.taps) == len(game.taps)
        # a timeout keeps the screen and the trace
        game = FakeGame(SCREENS, "home", MOVES)
        rec = flow.Recorder(pathlib.Path(d) / "fail.jsonl")
        steps = [Step("home", button("HomeBG/shop"), next=("list",), timeout=2),
                 Step("list", on("EventList(Clone)"), None, end=True)]
        try:
            Run(game, Flow("t", steps, entry=("home",)), recorder=rec).run()
        except FlowError:
            pass
        rec.close()
        lines = (pathlib.Path(d) / "fail.jsonl").read_text(encoding="utf-8").splitlines()
        assert any('"error"' in ln and '"trace"' in ln for ln in lines)


def t_events_reach_the_listener():
    game = FakeGame(SCREENS, "home", MOVES)
    events = []
    run_scan(game, on_event=events.append)
    kinds = [e["kind"] for e in events]
    assert kinds[0] == "start" and kinds[-1] == "done" and kinds.count("step") >= 6, kinds


def t_unknown_popup_step_uses_the_farm():
    game = FakeGame(SCREENS, "home", MOVES)
    seen = []
    game.unknown_popup = lambda els: seen.append(len(els)) or True
    steps = [Step("home", button("HomeBG/shop"), next=("list",), timeout=2,
                  on_error=("unknown",)),
             flow.unknown_popup_step("unknown", next=("list", "shop")),
             Step("list", on("EventList(Clone)"), None, end=True),
             Step("shop", on("ShopWindow(Clone)"), None, end=True)]
    assert Run(game, Flow("t", steps, entry=("home",))).run() in ("shop",)
    # here the shop opened slowly; with no handler the step fails the task
    game = FakeGame(SCREENS, "home", {})
    steps[0] = Step("home", button("HomeBG/shop"), next=("list",), timeout=2,
                    on_error=("unknown",))
    try:
        Run(game, Flow("t", steps, entry=("home",))).run()
    except FlowError as e:
        assert "no safe way out" in str(e), e
        return
    raise AssertionError("no FlowError")


def t_errors_name_their_step_and_kind():
    """2.4: callers tell failures apart by .step / .kind, never by the message's words."""
    def err(steps, entry, start="home", moves=None, **kw):
        game = FakeGame(SCREENS, start, MOVES if moves is None else moves)
        try:
            Run(game, Flow("t", steps, entry=entry, **kw)).run()
        except FlowError as e:
            return e.step, e.kind
        raise AssertionError("no FlowError")
    # nothing that may come next shows: about the step that came before
    assert err([Step("home", button("HomeBG/shop"), next=("list",), timeout=2),
                Step("list", on("EventList(Clone)"), None, end=True)], ("home",)) == \
        ("home", "timeout")
    # a step out of tries
    assert err([Step("home", button("HomeBG/quest"), next=("home",), max_tries=2)], ("home",),
               moves={}) == ("home", "exceeded")
    # the gem guard
    assert err([Step("item", button("btn_buy"), next=("x",)), Step("x", None, None, end=True)],
               ("item",), start="shop") == ("item", "refused")
    # the whole task's time
    assert err([Step("home", button("HomeBG/quest"), next=("home",))], ("home",), moves={},
               timeout=30) == ("", "total")
    # an action that gives up is about its own step
    def give_up(run, m):
        run.fail("nothing to do here")
    assert err([Step("home", button("HomeBG/quest"), give_up, next=("home",))], ("home",)) == \
        ("home", "failed")


def t_long_loading_waits_then_gives_up():
    """Loading (nothing on top) may last over a minute - logging in again after the title screen
    - and the task gives up on it after 90 s."""
    steps = [Step("home", button("HomeBG/quest"), next=("list",), timeout=10),
             Step("list", on("EventList(Clone)"), None, end=True)]
    f = Flow("t", steps, entry=("home",), interrupts=[flow.LOADING_STEP])
    game = FakeGame(SCREENS, "home", MOVES, delay=120)   # ~60 s of nothing on top
    assert Run(game, f).run() == "list"
    game = FakeGame(SCREENS, "home", MOVES, delay=10 ** 6)   # it never ends
    try:
        Run(game, f).run()
    except FlowError as e:
        assert (e.step, e.kind) == ("loading", "repeated"), (e.step, e.kind)
        assert 85 < game.now() < 110, game.now()
        return
    raise AssertionError("no FlowError")


def t_recorder_caps_screens_and_never_stops_a_farm():
    with tempfile.TemporaryDirectory() as d:
        path = pathlib.Path(d) / "cap.jsonl"
        rec = flow.Recorder(path, limit=3000)
        for i in range(200):   # 200 different screens
            rec.round(i, [el(f"Screen{i}(Clone)/button{j}", "x" * 20) for j in range(5)])
        rec.action(200, "press", "Screen1/button1", "s")
        rec.error(201, [], "why", [])
        lines = path.read_text(encoding="utf-8").splitlines()
        screens = [ln for ln in lines if '"els"' in ln and '"error"' not in ln]
        assert 1 <= len(screens) < 200, len(screens)
        assert '"act"' in lines[-2] and '"error"' in lines[-1]
        # a path that can't be written: recording stops, the run goes on
        blocker = pathlib.Path(d) / "afile"
        blocker.write_text("x")
        bad = flow.Recorder(blocker / "sub" / "x.jsonl")
        game = FakeGame(SCREENS, "home", MOVES)
        r, result = run_scan(game, recorder=bad)
        assert result == "all read" and bad.broken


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
