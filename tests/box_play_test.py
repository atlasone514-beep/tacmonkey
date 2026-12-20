"""Tests of the box events farm's "Play stages on auto" (box_farm.BoxFarm(play=True), box_play.py)
on a fake game: an event's quest list, the team screen, the battle, the results screen with its
drops. Played runs and their shards, skipping still the same with the switch off, a lost battle
stopping the farm (its Continue never pressed), out of leaves. No game, no mod.

    python tests/box_play_test.py
"""
import os
import pathlib
import sys
import tempfile
import threading
import traceback

os.environ["TACMONKEY_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import box_farm  # noqa: E402
import box_play  # noqa: E402
import genesis_farm  # noqa: E402
from flow_test import FakeGame, el  # noqa: E402

box_play.notify.notify = lambda *a, **k: None   # no Windows toasts from the tests

ROW = "EventQuestSelector/QuestList/contents/viewport/list/row(Clone)"
TEAM = "PartyEditor2(Clone)/main/w/"
RESULT = "QuestResult(Clone)/buttons/"
CONTINUE = "BattleContinueWindow(Clone)/window/btn_continue"


def battle(g):
    """The battle plays for a few looks, then ends: the results screen, or the lost screen."""
    g.battle_reads = getattr(g, "battle_reads", 0) + 1
    if g.battle_reads >= 4:
        g.battle_reads = 0
        g.runs += 1
        if g.runs in g.lose_on:
            g.at = "lost"
        else:
            g.used += 1
            g.at = "missions"
    return [el("BattleUI(Clone)/auto", "Auto")]


SCREENS = {
    "list": lambda g: [el(ROW, f"Box Quest | 10 | {g.used} | / | 3")],
    "team": [el(TEAM + "go", "Go"), el(TEAM + "ticket/btn", "Skip")],
    "battle": battle,
    # Quest Missions as an event battle ends it (seen live): inside BattleUI, left with "Next"
    "missions": [el("BattleUI(Clone)/BattleResult(Clone)/CanvasBoundsPanel/MissionDetail_large/"
                    "Scroll_View/Viewport/Content/item_item(Clone)/dropitem", "Reward: | Gems | 10"),
                 el("BattleUI(Clone)/BattleResult(Clone)/CanvasBoundsPanel/MissionDetail_large/"
                    "Button", "Next")],
    "result": [el(RESULT + "btn_retry", "Try Again!"), el(RESULT + "btn_owaru", "End Quest")],
    "lost": [el("BattleUI(Clone)/auto", "Auto"), el(CONTINUE, "Continue"),
             el("BattleContinueWindow(Clone)/window/btn_giveup", "Give Up")],
    "apwindow": [el("HealAPItemList(Clone)/window/list", ""),
                 el("HealAPItemList(Clone)/window/btn_close", "Close")],
}
MOVES = {
    ("list", "row(Clone)"): "team",
    ("team", "/go"): "battle",
    ("missions", "MissionDetail_large/Button"): "result",
    ("result", "btn_retry"): "team",
    ("result", "btn_owaru"): "list",
    ("apwindow", "btn_close"): "team",
}
# a results screen's drop list, as the mod's "itemsof itemlist" answers it
DROPS = ("ok 2 ||| #1 name=Eins's Soul Shard,type=UnitPiece [text:2, text:(Owned: 40)] "
         "||| #2 name=Zeni,type=Gold [text:5000, text:(Owned: 9)]")
DATA = {"format": 1, "events": {"ev1": {"name": "Box Event", "quests": [
    {"title": "Box Quest", "max": 3, "ap": 10,
     "loot": [{"name": "Eins's Soul Shard", "type": "UnitPiece", "iname": "IT_EINS"}]}]}}}


class FakeNav:
    def __init__(self, g):
        self.g = g

    def on_quest_list(self):
        return self.g.at == "list"


class Farm(box_farm.BoxFarm):
    """A BoxFarm whose game is the fake: no mod, no window."""

    def __init__(self, g, **kw):
        self.g, self.logs = g, []
        super().__init__(data=DATA, counter=box_farm.DayCounter(
            pathlib.Path(tempfile.mkdtemp()) / "done.json"), log=self.say_log, stop=g.stop,
            pause=threading.Event(), **kw)
        self.nav = FakeNav(g)
        self.mapper.free_unlock = False

    def say_log(self, m, tag=None):
        self.logs.append(m)

    def elements(self, usable=False):
        els = self.g.elements()
        return [e for e in els if e["top"] and e["on"]] if usable else els

    def tap(self, p):
        if tuple(p) == tuple(genesis_farm.TEAM_BACK):   # the team screen's Back (a fixed spot)
            self.g.taps.append("TEAM_BACK")
            self.g.at = "list"
            return "ok"
        self.g.tap(p)
        return "ok"

    def sleep(self, s):
        self.g.sleep(s)

    def send(self, cmd, timeout=8.0):
        if cmd.startswith("itemsof"):
            return DROPS if self.g.at == "result" else "err no such object"
        return "ok"

    def open_quest_list(self, eid, tab):
        assert self.g.at == "list", f"open_quest_list on {self.g.at}"

    def find_row(self, title):
        row = next(e for e in self.elements() if e["path"].endswith("row(Clone)"))
        return row, {"title": title, "used": self.g.used, "max": 3}


def farm(play=True, lose_on=(), used=0, at="list", **kw):
    g = FakeGame(SCREENS, at, dict(MOVES), delay=1)
    g.runs, g.used, g.lose_on = 0, used, set(lose_on)
    return Farm(g, play=play, **kw), g


def t_plays_the_attempts_left_and_counts_shards():
    f, g = farm()
    reason = f.run(["Eins"])
    assert reason == "Finished.", (reason, f.logs)
    assert g.used == 3 and g.runs == 3, (g.used, g.runs)
    assert g.taps.count(TEAM + "go") == 3, g.taps
    assert g.taps.count(RESULT + "btn_retry") == 2, g.taps      # Try Again! between runs
    assert g.taps.count(RESULT + "btn_owaru") == 1, g.taps      # End Quest after the last
    assert TEAM + "ticket/btn" not in g.taps, "pressed the skip"
    assert sum(t.endswith("MissionDetail_large/Button") for t in g.taps) == 3, g.taps
    assert f.shards == {"Eins": 6}, f.shards                     # 2 a run, 3 runs
    assert f.gave == 1 and not f.misses, (f.gave, f.misses)
    assert g.at == "list"
    assert f.counter.finished(box_farm.quest_key("ev1", DATA["events"]["ev1"]["quests"][0]), 3)


def t_only_the_runs_left_today():
    f, g = farm(used=2)
    assert f.run(["Eins"]) == "Finished."
    assert g.runs == 1 and f.shards == {"Eins": 2}, (g.runs, f.shards)
    assert RESULT + "btn_retry" not in g.taps, g.taps


def t_done_today_is_not_played():
    f, g = farm(used=3)
    assert f.run(["Eins"]) == "Finished."
    assert g.runs == 0 and TEAM + "go" not in g.taps, g.taps


def t_switch_off_still_skips():
    f, g = farm(play=False)
    calls = []

    def skip_stage(name):
        calls.append(name)
        return {"Eins": 6}, True
    f.skip_stage = skip_stage
    assert f.run(["Eins"]) == "Finished."
    assert calls == ["Box Quest"], calls
    assert TEAM + "go" not in g.taps and g.runs == 0, g.taps
    assert f.shards == {"Eins": 6}, f.shards


EX_DATA = {"format": 1, "events": {"ev1": {"name": "Box Event", "quests": [
    {"title": "Box Quest", "tab": "Extra", "max": 3, "ap": 10,
     "loot": [{"name": "Eins's Soul Shard", "type": "UnitPiece", "iname": "IT_EINS"}]}]}}}


def t_ex_stages_skip_even_on_auto():
    """2.2.1: EX stages are only ever skip-ticketed: Play stages on auto doesn't play them."""
    f, g = farm(play=True)
    f.data = EX_DATA
    calls = []

    def skip_stage(name):
        calls.append(name)
        return {"Eins": 6}, True
    f.skip_stage = skip_stage
    assert f.run([], ex={"ev1"}) == "Finished.", f.logs
    assert calls == ["Box Quest (Extra)"], calls
    assert TEAM + "go" not in g.taps and g.runs == 0, g.taps
    assert f.shards == {"Eins": 6}, f.shards
    assert f.run(["Eins"]) == "Finished."   # the unit alone doesn't get its EX stages
    assert calls == ["Box Quest (Extra)"], calls


def t_ex_stage_out_of_tickets_carries_on():
    f, g = farm(play=True)
    f.data = EX_DATA
    f.skip_stage = lambda name: ({}, False)
    assert f.run([], ex={"ev1"}) == "Finished.", f.logs
    assert f.misses and f.misses[0][1] == "couldn't skip", f.misses
    assert g.runs == 0


def t_lost_battle_stops_the_farm():
    f, g = farm(lose_on={2})   # the first run is won, the second lost
    reason = f.run(["Eins"])
    assert reason == "Lost a battle on auto - stopped.", (reason, f.logs)
    assert CONTINUE not in g.taps, "pressed Continue (it costs Gems)"
    assert not any("btn_giveup" in t for t in g.taps), g.taps   # nothing pressed on it
    assert g.runs == 2 and g.at == "lost", (g.runs, g.at)
    assert f.shards == {"Eins": 2}, f.shards                     # the won run still counts
    assert ("Box Quest", "lost on auto") in f.misses, f.misses
    assert any("lost the battle on auto" in m for m in f.logs), f.logs
    # stopped, not retried: nothing after the loss
    assert g.taps.count(TEAM + "go") == 2, g.taps


def t_lost_screen_by_its_name_only():
    assert box_play.lost_screen([el("Foo/QuestFailed(Clone)/bg", "")]) == "QuestFailed"
    assert box_play.lost_screen([el("X/y", "コンティニュー")])
    assert box_play.lost_screen([el("X/y", "Continue", top=False)]) == ""
    assert box_play.lost_screen([el("BattleUI(Clone)/auto", "Auto")]) == ""


def t_out_of_leaves_stops():
    f, g = farm(leaves={"per": 1, "most": 0, "floor": None})
    SCREENS_AP = dict(MOVES)
    SCREENS_AP[("team", "/go")] = "apwindow"   # Go opens Replenish AP: out of AP
    g.moves = SCREENS_AP
    reason = f.run(["Eins"])
    assert "Leaf limit" in reason, reason
    assert g.runs == 0 and f.shards == {}, (g.runs, f.shards)
    assert "HealAPItemList(Clone)/window/btn_close" in g.taps, g.taps   # closed, not refilled


def paused_farm(user_action):
    """Pause is pressed during the first battle; while paused the 'player' does user_action(g),
    then presses Continue."""
    f, g = farm()
    state = {"armed": True, "waits": 0}
    plain = f.sleep

    def sleep(s):
        if state["armed"] and g.at == "battle":
            state["armed"] = False
            f.pause.set()
        elif f.pause.is_set() and g.at == "result":   # the farm waits there (the battle plays on)
            state["waits"] += 1
            if state["waits"] == 3:
                user_action(g)
                f.pause.clear()
        plain(s)
    f.sleep = sleep
    return f, g


def t_pause_then_continue_carries_on():
    f, g = paused_farm(lambda g: None)
    assert f.run(["Eins"]) == "Finished.", f.logs
    assert g.runs == 3 and f.shards == {"Eins": 6}, (g.runs, f.shards, f.logs)
    assert not any("couldn't be read" in m for m in f.logs), f.logs


def t_pause_end_quest_by_hand_then_continue():
    # the results screen is up while paused; the player presses End Quest, then Continue:
    # the run's drops were read before the pause, and the stage is opened again for the rest
    def end_quest(g):
        g.at = "list"
    f, g = paused_farm(end_quest)
    assert f.run(["Eins"]) == "Finished.", f.logs
    assert g.runs == 3 and g.used == 3, (g.runs, g.used, f.logs)
    assert f.shards == {"Eins": 6}, (f.shards, f.logs)
    assert any("opening the stage again" in m for m in f.logs), f.logs
    assert not any("couldn't be read" in m for m in f.logs), f.logs


def t_shard_names():
    drops = [{"name": "Eins's Soul Shard", "got": 2}, {"name": "Demi-fiend’s Soul Shard",
                                                         "got": None},
             {"name": "Zeni", "got": 5000}, {"name": "Eins's Soul Shard", "got": 1}]
    assert box_play.shards_of(drops) == {"Eins": 3, "Demi-fiend": 1}



def t_genesis_plays_on_auto():
    """2.2: a Genesis Hard stage with Play on auto is played (the attempts left), not skipped,
    with the party picked for it; the shards go to today's record under its chapter."""
    import genesis_farm
    import shard_day
    seen = {}
    g = genesis_farm.GenesisFarm(mode="hard", play=True, record=True, counter=box_farm.DayCounter(),
                                 party=lambda key: "Boss" if key == "genesis|19-1" else "Keep current")
    st = {"stage": "19-1", "hard": 1, "chapter": 19, "chapter_name": "X"}
    g.set_mode = lambda: None
    g.tap = lambda p: None
    g.sleep = lambda s: None
    g.popup_title = lambda: "Hard 1"
    g.popup_attempts = lambda: (1, 3)
    g.on_team = lambda: True
    g.title_re = "Hard"
    g.skip_stage = lambda key: seen.setdefault("skipped", True)

    class P:
        got, parties, on_parties = {}, [], None

        def play_stage(self, name, runs, back_here, party):
            seen.update(name=name, runs=runs, party=party)
            return {"Mira": 4}, runs
    g._player = P()
    g.back_after_play = lambda *a: None
    g.source = "Genesis · X"
    g.farm_stage(st)
    assert seen == {"name": "19-1", "runs": 2, "party": "Boss"}, seen
    assert g.shards == {"Mira": 4} and g.counter.finished("genesis|19-1", 3)
    assert shard_day.load()["rows"]["Genesis · X"] == {"Mira": 4}
    shard_day.FILE.unlink()



def t_genesis_searches_a_moved_node():
    """2.2: a Genesis stage not at its fixed spot is searched for on the map (as box events)
    and its spot remembered; a stage found nowhere is missed, not mis-farmed."""
    import genesis_farm
    import map_scan
    g = genesis_farm.GenesisFarm(mode="hard", counter=box_farm.DayCounter())
    taps, opened = [], {"at": None}
    real = (0.62, 0.33)
    titles = {genesis_farm.NODES[2]: "Hard 2", real: "Hard 3", (0.2, 0.6): "Hard 1"}
    g.set_mode = lambda: None
    g.sleep = lambda s: None
    g.title_re = "Hard"

    def tap(p):
        taps.append(p)
        opened["at"] = p
    g.tap = tap
    g.wait_for = lambda f, t=0: f()
    g.popup_title = lambda: titles.get(opened["at"])
    g.notice = lambda: None
    g.close_popups = lambda: opened.update(at=None)
    g.popup_attempts = lambda: (3, 3)   # used up: no skip needed for the test
    real_spots = map_scan.MapScanner.node_spots
    map_scan.MapScanner.node_spots = lambda self, step=0.03: {"A": (0.2, 0.6), "B": real}
    try:
        st = {"stage": "19-3", "hard": 3, "chapter": 19, "chapter_name": "X"}
        g.farm_stage(st)
        assert g.node_at[(19, 3)] == real and taps[-1] == real, taps
        taps.clear()
        g.farm_stage(st)   # remembered: straight there
        assert taps == [real], taps
        titles.pop(real)
        g.node_at.clear()
        g.farm_stage(st)
        assert g.misses[-1] == ("19-3", "not found on the map"), g.misses
    finally:
        map_scan.MapScanner.node_spots = real_spots


def t_own_stages_and_teams():
    """2.7: exactly the stages picked by hand are farmed (whatever the units say), each with its
    own party; a stage that keeps the game's party gets the one from before the first switch."""
    import box_play
    loot = lambda *us: [{"name": f"{u}'s Soul Shard", "type": "UnitPiece", "iname": u} for u in us]  # noqa: E731
    data = {"format": 1, "events": {"ev1": {"name": "Box Event", "quests": [
        {"title": t, "max": 3, "ap": 10, "loot": loot(*us)} for t, us in
        (("A", ["Eins"]), ("B", ["Eins", "Zwei"]), ("C", ["Zwei"]))]}}}
    key = {q["title"]: box_farm.quest_key("ev1", q) for q in data["events"]["ev1"]["quests"]}
    titles = lambda *a, **k: [q["title"] for _e, q in box_farm.plan(data, *a, **k)]  # noqa: E731
    assert titles(["Eins"]) == ["A", "B"] and titles(["Eins"], solo=True) == ["A"]
    assert titles(["Eins"], solo=True, own={"ev1": {key["C"], key["B"]}}) == ["B", "C"]
    out = box_farm.solo_left_out(data, ["Eins"], solo=True)
    assert [q["title"] for _e, q in out] == ["B"], out
    assert not box_farm.solo_left_out(data, ["Eins"])

    f, g = farm()
    now, used = ["General"], []
    p = box_play.BoxPlayer(f)
    p.party_now = lambda: now[0]

    def play(name, runs, party):
        used.append((name, party))
        if party != "Keep current":
            now[0] = party
    p.play = play
    for name, party in (("A", "Keep current"), ("B", "Boss"), ("C", "Keep current"), ("D", "VCR"),
                        ("E", None)):
        p.play_stage(name, 1, lambda: True, party)
    assert used == [("A", "Keep current"), ("B", "Boss"), ("C", "General"), ("D", "VCR"),
                    ("E", "General")], used


def t_solo_says_what_it_leaves_out():
    """2.7: a friend saw "every stage skipped": the log names the stages Solo leaves out."""
    f, g = farm()
    f.data = {"format": 1, "events": {"ev1": {"name": "Box Event", "quests": [
        {"title": "Both", "max": 3, "ap": 10, "loot": [
            {"name": f"{u}'s Soul Shard", "type": "UnitPiece", "iname": u} for u in ("Eins", "Zwei")]},
        {"title": "Box Quest", "max": 3, "ap": 10, "loot": [
            {"name": "Eins's Soul Shard", "type": "UnitPiece", "iname": "Eins"}]}]}}}
    f.run(["Eins"], solo=True)
    assert any("leaves out 1 stage that also drops" in m and "Both" in m for m in f.logs), f.logs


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
