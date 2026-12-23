"""Tests of the navigator on the step engine (2.1, navigator.go_steps): a fake game built from the
real menu map's paths - home, Quest, Quest > Event, the event list - with popups, a results
screen, a battle, a press the game ignores and a screen nobody knows. No game, no mod.

    python tests/nav_test.py
"""
import os
import pathlib
import sys
import tempfile
import traceback

os.environ["TACMONKEY_DATA"] = tempfile.mkdtemp()   # errors.log / traces of failed tests
os.environ["TACMONKEY_ENGINE"] = "1"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import navigator  # noqa: E402
from flow_test import FakeGame, el  # noqa: E402

Q = "ModalCanvas/TownQuestList(Clone)/CanvasBoundsPanel/window/QuestList/"
SEL = "EventQuestSelector/CanvasBoundsPanel/"
R = "BattleUI(Clone)/BattleResult(Clone)/CanvasBoundsPanel/window/buttons/"
SCREENS = {
    "home": [el("HomeBG/HomeBGUI/CanvasBoundsPanel/quest/event", "Quest"),
             el("HomeBG/HomeBGUI/CanvasBoundsPanel/shop/normalshop", "Shop")],
    "quests": [el(Q + "default/button1/image"), el(Q + "default/button2/image"),
               el(Q + "default/back", "Back")],
    "quests: event": [el(Q + "event/button2/image"), el(Q + "event/button3/image"),
                      el(Q + "event/back", "Back")],
    "event list": [el(SEL + "ChapterList/contents/viewport/list/quest_ev_x(Clone)/bg"),
                   el(SEL + "ChapterList/Bottom/back", "Back")],
    "event quests": [el(SEL + "QuestList/contents/viewport/list/row(Clone)", "Stage"),
                     el(SEL + "QuestList/Bottom/back/back", "Back")],
    "results": [el(R + "btn_owaru", "End Quest"), el(R + "btn_retry", "Try Again!")],
    "battle": [el("BattleUI(Clone)/CanvasBoundsPanel/auto", "Auto")],
    "mystery": [el("Mystery(Clone)/thing", "?")],
}
MOVES = {
    ("home", "quest/event"): "quests",
    ("quests", "default/button2/image"): "quests: event",
    ("quests", "default/back"): "home",
    ("quests: event", "event/button2/image"): "event list",
    ("quests: event", "event/back"): "quests",
    ("event list", "ChapterList/Bottom/back"): "quests: event",
    ("event quests", "QuestList/Bottom/back/back"): "event list",
    ("results", "btn_owaru"): "home",
}


def game(start, **kw):
    g = FakeGame(SCREENS, start, dict(MOVES), **kw)
    g._flow_rec = False   # no recording in the tests
    g.unknown_popup = lambda els: False
    return g


def go(g, target):
    return navigator.Navigator(g, log=g.log).go(target)


def ends(g):
    return [p.rsplit("/", 2)[-2] + "/" + p.rsplit("/", 1)[-1] for p in g.taps]


# ---------- tests ----------
def t_home_to_event_list():
    g = game("home")
    assert go(g, "event list") == "event list"
    assert ends(g) == ["quest/event", "button2/image", "button2/image"], ends(g)


def t_event_quests_to_home():
    g = game("event quests")
    go(g, "home")
    assert g.at == "home"
    assert ends(g) == ["back/back", "Bottom/back", "event/back", "default/back"], ends(g)


def t_already_there():
    g = game("event list")
    go(g, "event list")
    assert g.taps == []


def t_results_screen_on_the_way():
    g = game("results")
    go(g, "home")
    assert ends(g) == ["buttons/btn_owaru"], ends(g)
    assert any("results screen" in m for m in g.logs)


def t_battle_waited_out():
    g = game("battle")
    reads = {"n": 0}
    battle = SCREENS["battle"]

    def battle_then_results(game_):
        reads["n"] += 1
        if reads["n"] > 30:
            game_.at = "results"
            return SCREENS["results"]
        return battle
    g.screens = {**SCREENS, "battle": battle_then_results}
    go(g, "home")
    assert g.at == "home" and reads["n"] > 30
    assert any("battle is on" in m for m in g.logs)


def t_peddler_popup_closed():
    g = game("home")
    g.popup = [el("UnlockGuerrillaShopPopup(Clone)/window/btn_cancel", "View Later")]
    go(g, "quests: event")
    assert g.taps[0].endswith("btn_cancel"), g.taps
    assert g.at == "quests: event"


def t_ignored_press_made_again():
    g = game("home")
    ignored = {"n": 0}
    real_tap = g.tap

    def tap(p):
        e = next((e for e in g.last if (e["x"], e["y"]) == tuple(p)), None)
        if e and e["path"].endswith("quest/event") and ignored["n"] == 0:
            ignored["n"] += 1          # the home screen was still sliding in
            g.taps.append(e["path"])
            return
        real_tap(p)
    g.tap = tap
    go(g, "quests")
    assert g.at == "quests"
    assert ends(g) == ["quest/event", "quest/event"], ends(g)


def t_loading_between_screens():
    g = game("home", delay=12)   # 12 reads of nothing on top after every press
    go(g, "event list")
    assert g.at == "event list"


def t_unknown_screen_gives_up():
    g = game("mystery")
    try:
        go(g, "home")
    except RuntimeError as e:
        assert "doesn't know" in str(e), e
        return
    raise AssertionError("no RuntimeError")


def t_unknown_popup_closed_by_the_farm():
    g = game("mystery")

    def closes(els):
        g.at = "home"
        return True
    g.unknown_popup = closes
    go(g, "quests")
    assert g.at == "quests"


def t_never_presses_a_buy_button():
    g = game("mystery")
    g.screens = {**SCREENS, "mystery": [el("ShopWindow(Clone)/item/btn_buy", "Buy")]}
    try:
        go(g, "home")
    except RuntimeError:
        pass
    assert not any("btn_buy" in t for t in g.taps), g.taps


def t_missing_button_gives_up_after_one_more_look():
    """Live 2026-12-15: Quest > Event had no Boss Battle Quest button (no such event on), and
    the walk went back and forth 16 times (165 s). Now: one more look, then it says so."""
    g = game("home")   # the fake's Quest > Event has button2 / button3, not button1
    try:
        go(g, "boss battle list")
    except RuntimeError as e:
        assert "has no button for it" in str(e) and "quests: event" in str(e), e
        backs = sum(t.endswith("event/back") for t in g.taps)
        assert backs == 1, g.taps
        assert g.now() < 45, g.now()
        return
    raise AssertionError("no RuntimeError")


def t_dead_back_goes_by_home():
    """Live 2026-12-15: the coin shops' Back stopped working (the game ignored 48 presses, both
    ways), while the header's Home button still worked. Now: after 3 dead Backs, Home."""
    shop = [el("EVENT_SRPG_SHOP/UI/CanvasBoundsPanel/EventShopWindow/window/Bottom/back", "Back"),
            el("SRPG_MAINMENU/CanvasBoundsPanel/PlayerStatus/option_back/back")]
    g = FakeGame({**SCREENS, "coin shops": shop}, "coin shops",
                 {**MOVES, ("coin shops", "option_back/back"): "home"})
    g._flow_rec = False
    g.unknown_popup = lambda els: False
    go(g, "event list")
    assert g.at == "event list", g.at
    dead = [t for t in g.taps if "EventShopWindow" in t]
    assert len(dead) == navigator.DEAD_BACKS, g.taps
    assert g.taps[len(dead)].endswith("option_back/back"), g.taps
    assert any("did nothing" in m for m in g.logs), g.logs


def t_team_screen_over_an_old_battle():
    """2.7.3: Try Again!'s team screen has the last battle loaded behind it (the paths as on the
    game 2026-12-23): not a battle to wait for - by either way of walking."""
    old = [el("BattleUI(Clone)/CanvasBoundsPanel/top/toggle_autobattle", top=False),
           el(R + "btn_retry", "Try Again!", top=False)]
    team = [el("PartyEditor2(Clone)/CanvasBoundsPanel/main/w/LB_Buttons/back", "Back")]
    on = navigator.battle_on
    assert not on(old + team) and on(old) and on(SCREENS["battle"])
    assert not on(SCREENS["results"]) and not on(SCREENS["home"])
    assert on(SCREENS["battle"] + [{**team[0], "top": False}])      # a team screen left below one
    g = game("battle")
    nav = navigator.Navigator(g, log=g.log)
    g.screens = {**SCREENS, "battle": old + team}
    nav.off_route(g.elements())
    assert not any("battle is on" in m for m in g.logs) and g.now() < 30, g.logs


def t_long_battle_says_so():
    g = game("battle")   # a battle that never ends
    try:
        go(g, "home")
    except RuntimeError as e:
        assert "battle has been on for 15 minutes" in str(e), e
        assert 900 <= g.now() < 1000, g.now()
        return
    raise AssertionError("no RuntimeError")


def t_messages_go_by_the_step_not_the_words():
    """2.4: a failure is told apart by the step it was about - a message that happens to hold
    "unknown" or "battle" doesn't change what the player is told."""
    import engine
    import flow as F
    real = engine.run
    cases = [(("forward", "exceeded", "unknown battle words"), "couldn't get to home"),
             (("back", "timeout", "battle didn't show"), "couldn't get to home"),
             (("unknown", "exceeded", "came 6 times"), "doesn't know"),
             (("battle", "failed", "too long"), "battle has been on"),
             (("battle", "timeout", "nothing after it"), "couldn't get to home")]
    try:
        for (step, kind, msg), want in cases:
            def boom(farm, flow, *a, **kw):
                raise F.FlowError(f"to home: {msg}", (), step, kind)
            engine.run = boom
            try:
                go(game("results"), "home")
                raise AssertionError("no RuntimeError")
            except RuntimeError as e:
                assert want in str(e), (step, kind, str(e))
    finally:
        engine.run = real


def t_switch_off_uses_the_old_walk():
    os.environ["TACMONKEY_ENGINE"] = "0"
    try:
        g = game("home")
        g.dismiss_popup = lambda els=None: False
        nav = navigator.Navigator(g)
        called = []
        nav.go_steps = lambda target: called.append(target)
        nav.where = lambda els=None: "home"
        nav.go("home")
        assert called == [], "the engine ran with the switch off"
    finally:
        os.environ["TACMONKEY_ENGINE"] = "1"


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
