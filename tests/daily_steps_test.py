"""Tests of the Daily banner scan on the step engine (2.1, DailyFarm.read_banner_steps) on a fake
event list: a banner with stages, one that opens another screen, a slow stage list, a tap the
list ignores. No game, no mod.

    python tests/daily_steps_test.py
"""
import os
import pathlib
import sys
import tempfile
import time
import traceback

os.environ["TACMONKEY_DATA"] = tempfile.mkdtemp()
os.environ["TACMONKEY_ENGINE"] = "1"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import daily_farm  # noqa: E402
import daily_log  # noqa: E402
import daily_model  # noqa: E402
import event_scan  # noqa: E402
from flow_test import FakeGame, el  # noqa: E402

SEL = event_scan.EVENT_SCREEN
LIST = SEL + "ChapterList/contents/viewport/list/"


def chapters(g):
    out = [el(LIST + f"{b}(Clone)/bg", f"banner {b}") for b in ("b1", "b2", "b3")]
    for i, e in enumerate(out):
        e["y"] = 0.3 + 0.2 * i
    return out + [el(SEL + "ChapterList/Bottom/back", "Back")]


SCREENS = {
    "events": chapters,
    "stages b1": [el(SEL + "QuestList/contents/viewport/list/row(Clone)", "Stage A"),
                  el(SEL + "QuestList/Bottom/back/back", "Back")],
    "point b2": [el("PointQuest(Clone)/window/back", "Back")],
    "stages b3": [el(SEL + "QuestList/contents/viewport/list/row(Clone)", "Stage C"),
                  el(SEL + "QuestList/Bottom/back/back", "Back")],
}
MOVES = {
    ("events", "b1(Clone)/bg"): "stages b1",
    ("events", "b2(Clone)/bg"): "point b2",
    ("events", "b3(Clone)/bg"): "stages b3",
    ("stages b1", "back/back"): "events",
    ("stages b3", "back/back"): "events",
    ("point b2", "window/back"): "events",
}


class FakeScanner:
    def __init__(self, g):
        self.g = g

    def on_event_list(self):
        return self.g.at == "events"

    def back_to_event_list(self):
        assert self.g.at == "events", f"back_to_event_list on {self.g.at}"

    def visible_events(self):
        return {"b1": {}, "b2": {}, "b3": {}} if self.g.at == "events" else {}

    def scroll_list(self, which, v):
        pass


class Farm(daily_farm.DailyFarm):
    """A DailyFarm whose game is the fake: no mod, no window."""

    def __init__(self, g):   # noqa - none of the farm's own set-up
        import threading
        self.g, self.stop, self.lag, self.pause = g, g.stop, 1.0, threading.Event()
        self.scanner = FakeScanner(g)
        self._flow_rec = False
        self.logs = []
        self.recovered = 0

    def elements(self, usable=False):
        return self.g.elements()

    def tap(self, p):
        self.g.tap(p)

    def sleep(self, s):
        self.g.sleep(s)

    def now(self):
        return self.g.now()

    def log(self, m, tag=None):
        self.logs.append(m)

    def open_rows(self):
        row = next(e for e in self.g.elements() if "QuestList/contents" in e["path"])
        return [{"title": row["text"], "ap": 10, "per_day": 1}]

    def recover(self):
        self.recovered += 1

    def go_list(self, kind):
        self.g.at = "events"

    @property
    def navigator(self):
        import navigator
        return navigator.Navigator(self)


def farm(**kw):
    g = FakeGame(SCREENS, "events", dict(MOVES), **kw)
    return Farm(g), g


def t_banner_with_stages():
    f, g = farm()
    b = f.read_banner_steps("b1", "daily", "banner b1", 0)
    assert b["kind"] == "stages" and [s["title"] for s in b["stages"]] == ["Stage A"], b
    assert g.at == "events"
    assert [t.rsplit("/", 1)[-1] for t in g.taps] == ["bg", "back"], g.taps


def t_banner_that_opens_another_screen():
    f, g = farm()
    t0 = g.now()
    b = f.read_banner_steps("b2", "event", "banner b2", 1)
    assert b["kind"] == "other", b
    assert g.at == "events" and f.recovered == 0
    assert g.now() - t0 < 8, f"took {g.now() - t0:.1f} s of game time"


def t_folder_banner_is_noted_and_left_at_once():
    """Live 2026-12-15: 22 banners (the Seal quests, the day-of-week quests...) are folders - a
    tap opens a list of more banners on the same screen. The scan waited 10 s for a stage list
    and failed each one (33 s each, on every scan). Now: seen at once, one Back, noted."""
    def inner(g):
        out = [el(LIST + f"{b}(Clone)/bg", f"banner {b}") for b in ("b2_1", "b2_2")]
        for i, e in enumerate(out):
            e["y"] = 0.3 + 0.2 * i
        return out + [el(SEL + "ChapterList/Bottom/back", "Back")]

    moves = {**MOVES, ("events", "b2(Clone)/bg"): "folder",
             ("folder", "ChapterList/Bottom/back"): "events"}
    g = FakeGame({**SCREENS, "folder": inner}, "events", moves)
    f = Farm(g)
    t0 = g.now()
    b = f.read_banner_steps("b2", "event", "banner b2", 1)
    assert b["kind"] == "other", b
    assert g.at == "events" and f.recovered == 0, (g.at, f.recovered)
    assert [t.rsplit("/", 1)[-1] for t in g.taps] == ["bg", "back"], g.taps
    assert g.now() - t0 < 6, f"took {g.now() - t0:.1f} s of game time"
    b = f.read_banner_steps("b1", "event", "banner b1", 0)   # the list works after it
    assert b["kind"] == "stages", b


def t_slow_stage_list_is_not_another_screen():
    f, g = farm(delay=12)   # 12 reads of nothing on top after each tap
    b = f.read_banner_steps("b3", "daily", "", 2)
    assert b["kind"] == "stages", b


def t_ignored_tap_is_made_again():
    f, g = farm()
    real = g.tap
    state = {"n": 0}

    def tap(p):
        e = next((e for e in g.last if (e["x"], e["y"]) == tuple(p)), None)
        if e and e["path"].endswith("b1(Clone)/bg") and state["n"] == 0:
            state["n"] += 1
            g.taps.append(e["path"])
            return
        real(p)
    g.tap = tap
    b = f.read_banner_steps("b1", "daily", "", 0)
    assert b["kind"] == "stages"
    assert sum(t.endswith("b1(Clone)/bg") for t in g.taps) == 2, g.taps


def t_recently_read_skipped():
    """Other-screen banners are skipped for 14 days; ones read lately only when resuming a scan
    that was cut off (2.4: a scan you start again on purpose reads them all)."""
    store = daily_model.empty()
    old = time.time() - 30 * 86400
    store["banners"] = [
        {**daily_model.make_banner("other_new", "event", [], other=True)},
        {**daily_model.make_banner("other_old", "event", [], other=True), "read_at": old},
        {**daily_model.make_banner("fresh", "daily", [{"title": "A"}])},
        {**daily_model.make_banner("stale", "daily", [{"title": "B"}]), "read_at": old},
    ]
    daily_model.save(store)
    f, _ = farm()
    assert f.recently_read() == {"other_new"}, f.recently_read()
    assert f.recently_read(time.time() - 60) == {"other_new", "fresh"}, \
        f.recently_read(time.time() - 60)


class ScanFarm(Farm):
    """Farm with the rest of a full scan faked: the list's banners, the saved scan, a Stop."""

    def __init__(self, g, stop_after=None):
        super().__init__(g)
        self.read, self.stop_after = [], stop_after

    def go_list(self, kind):
        self.kind = kind
        self.g.at = "events"

    def banner_texts(self):   # Daily Quests: b1, b2; Event Quest: b3
        ids = ("b1", "b2") if self.kind == "daily" else ("b3",)
        return {b: f"banner {b}" for b in ids}

    def status(self, text):
        pass

    def say(self, text, tag):
        self.logs.append(text)

    def leave_to_list(self):
        pass

    def on_scan(self, banner):
        self.read.append(banner["id"])
        store = daily_model.load()
        daily_model.put_banner(store, banner)
        daily_model.save(store)
        if self.stop_after and len(self.read) >= self.stop_after:
            raise daily_farm.Stop()


def t_scan_resumes_only_after_a_cut_off():
    daily_model.save(daily_model.empty())
    daily_farm._open_scan.clear()
    f, _ = farm()
    f = ScanFarm(f.g, stop_after=1)
    assert f.scan_banners() == "Stopped." and f.read == ["b1"]
    f = ScanFarm(f.g)                     # started again: picks up after b1
    assert f.scan_banners() == "Read." and f.read == ["b2", "b3"], f.read
    assert any("1 skipped (read before the scan was stopped" in m for m in f.logs), f.logs
    f = ScanFarm(f.g)                     # the last one finished: all again, but b2 opens
    assert f.scan_banners() == "Read." and f.read == ["b1", "b3"], f.read   # another screen


def t_soul_shard_stages_are_named_by_unit():
    """2.5.3: the "Featuring Soul Shards" banners - every stage has that title, the row's second
    name says whose shards (seen 2026-12-18)."""
    row = "0 | / | 3 | Available | 7 | Featuring Soul Shards | Featuring Bell Cranel Soul Shards | 32"
    info = daily_farm.row_info(row)
    assert info["title"] == "Featuring Soul Shards", info
    assert info["sub"] == "Featuring Bell Cranel Soul Shards", info
    assert info["ap"] == 32, info
    assert daily_model.short_title(info["title"], "Featuring Soul Shards", info["sub"]) == \
        "Bell Cranel"
    # other stages keep their own names whole
    assert daily_model.short_title("Crystal Quest", "Crystal Quest",
                                   "Raging Fire Crystal Acquisition") == \
        "Raging Fire Crystal Acquisition"
    assert daily_model.short_title("Enlightenment Skill Learning Quest",
                                   "Enlightenment Skill Learning Quest", "Gear Type: Bow") == \
        "Gear Type: Bow"
    assert "sub" not in daily_farm.row_info("3 | / | Available | 0 | 1 | [1/Day] | Name | 10")

    def shards(bid, units):
        return daily_model.make_banner(bid, "event", [
            {"title": "Featuring Soul Shards", "ap": 32, "per_day": 7,
             "sub": f"Featuring {u} Soul Shards"} for u in units])
    store = daily_model.empty()
    for b in (shards("k10", ["Bell Cranel", "Ais Wallenstein", "Hestia"]), shards("k9", ["Lili"]),
              daily_model.make_banner("old", "event", [{"title": "Featuring Soul Shards"}]),
              daily_model.make_banner("crys", "daily", [{"title": "Crystal Quest"}])):
        daily_model.put_banner(store, b)
    names = {r["id"]: r["name"] for sec in daily_model.picker_view(store, set())["sections"]
             for r in sec["banners"]}
    assert names == {"k10": "Featuring Soul Shards: Bell Cranel +2",
                     "k9": "Featuring Soul Shards: Lili",
                     "old": "Featuring Soul Shards (3)", "crys": "Crystal Quest"}, names
    one = daily_model.banner_view(store, "k10", set())
    assert one["name"] == "Featuring Soul Shards: Bell Cranel +2"
    assert [s["short"] for s in one["stages"]] == ["Bell Cranel", "Ais Wallenstein", "Hestia"]
    spec = daily_farm.custom_spec(daily_model.stage_spec(daily_model.find(store, "k10"),
                                                         one["stages"][1]))
    assert spec["name"] == "Featuring Soul Shards - Ais Wallenstein", spec
    assert spec["key"] == "k10|Featuring Soul Shards|2", spec   # the key didn't change


class LongList(event_scan.EventScanner):
    """A list of n banners 0.245 of the screen apart, as Event Quest's (2026-12-18: ~30); only
    those between y 0.2 and 0.92 count as on screen. No mod."""

    def __init__(self, n):
        self.n, self.v, self.stops = n, 1.0, []

    def elements(self, usable=True):
        return []                      # no message box up

    def scroll_list(self, which, v):
        self.v = v
        self.stops.append(v)

    def visible_events(self):
        off = (1 - self.v) * max(0.0, self.n * 0.245 - 0.75)
        out = {}
        for i in range(self.n):
            y = 0.25 + i * 0.245 - off
            if 0.2 < y < 0.92:
                out[f"b{i:02d}"] = {"x": 0.5, "y": y, "text": f"banner {i}"}
        return out


def t_long_list_has_no_gaps():
    """2.5.3: two Featuring Soul Shards banners were never read - eleven stops a tenth of the
    list apart left gaps on a long list."""
    for n in (3, 12, 24, 30, 45, 80):   # the old eleven stops missed 12 of 45, 48 of 80
        sc = LongList(n)
        got = sc.list_events()
        assert got == [f"b{i:02d}" for i in range(n)], (n, got)
        assert sc.stops[-1] == 1 and len(sc.stops) <= 50, (n, len(sc.stops))   # ~0.6 s each
    f = daily_farm.DailyFarm.__new__(daily_farm.DailyFarm)
    f.scanner = LongList(30)
    texts = f.banner_texts()
    assert list(texts) == [f"b{i:02d}" for i in range(30)] and texts["b07"] == "banner 7"
    assert all(0 <= f.banner_at[c] <= 1 for c in texts)


def t_runs_a_day_caps_a_stage():
    """The player's Runs number (2.6.1): 3 of a 7-a-day stage runs 3, a stage already at 3 is
    done, more than the game allows stops at the game's limit, no limit runs the number."""
    import types
    assert daily_farm.goal_of(7, 3) == 3 and daily_farm.goal_of(7, 20) == 7
    assert daily_farm.goal_of(7, None) == 7 and daily_farm.goal_of(None, 4) == 4
    assert daily_farm.goal_of(None, None) is None

    def go(used, limit, runs):         # a "[7/Day]" row: its own count is today's
        played, logs = [], []
        f = types.SimpleNamespace(
            read_count=lambda spec: (used, limit, {"x": 0.5, "y": 0.5}), log=lambda m, *a: logs.append(m),
            press=lambda *a: None, wait_for=lambda *a: True, state=lambda: ("team", []),
            close_popups=lambda: None, party_button=lambda: None,
            play=lambda name, n, party: played.append(n), counts={}, on_counts=lambda c: None,
            reads={"k": {"daily": True, "sure": True}}, party_stages=[], first_party=None, party_set=None,
            runlog=types.SimpleNamespace(mine=lambda k: 0, closed=lambda k: False))
        daily_farm.DailyFarm.stage(f, {"key": "k", "name": "Soul Shards", "ap": 32, "runs": runs})
        return played, f.counts, logs
    played, counts, logs = go(1, 7, 3)
    assert played == [2] and counts == {"k": (3, 7)}, (played, counts)
    assert "the game allows 7" in logs[0], logs
    assert go(3, 7, 3)[0] == [] and "already done today (3/3)" in go(3, 7, 3)[2][0]
    assert go(0, 7, 20)[0] == [7]
    assert go(0, None, 4)[0] == [4]
    assert go(0, 7, None)[0] == [7]


SHARDS = "3 | / | Available | {} | Featuring Soul Shards | Featuring Tamis Soul Shards | 32"
ANDECHS = "0 | / | 3 | Available | 7 | Featuring Soul Shards | Featuring Andechs Soul Shards | 32"
ORC = "[Fierce Battle Quest] | Orc Disaster Elimination Battle [Hell] | 10 | 2 | /"


def t_rows_as_the_game_shows_them():
    """2.7.2: rows read on the game 2026-12-22, with what the screen really said."""
    def read(text, known=None, last=None):
        return daily_farm.pick_count(daily_farm.row_info(text), known, last)
    assert read(SHARDS.format("2 | 7"), 7) == (2, 7, True)
    assert read(ANDECHS, 7)[:2] == (0, 7)              # 0/3 stars, Available 0/7: was "7 done"
    assert read(ORC, 2) == (None, None, True)          # 2/2 stars, no count: was "2 done"
    assert daily_farm.row_info(ORC)["ap"] == 10
    winter = "Winter Big Bonus | Awakening Time! Campaign Quest | 10 | 0 | / | 11"
    assert read(winter, 11) == (None, None, True)      # 0/11 stars: was started for 11 runs
    assert daily_farm.row_info(winter)["ap"] == 10
    never = "0 | / | 1 | Available | [1/Day] | TAC Big Winter Bonus Campaign | 10"
    assert read(never, 1)[:2] == (0, 1)                # never cleared: was "1/1 done"
    # rows that were read right stay as they were
    for text, known, want in (
            ("3 | / | Available | 0 | 1 | [1/Day] | Spirit Forest", 1, (0, 1)),
            ("3 | / | Available | 1 | [1/Day] | Spirit Forest | 0", 1, (1, 1)),
            ("3 | / | Available | 0 | [3/Day] | Vision Clear Quest | 10", 3, (0, 3)),
            ("3 | / | Available | [3/Day] | Vision Clear Quest | 10", 3, (3, 3)),
            ("3 | / | Available | 2 | [1/Day] | Treasure Chamber | 30", 3, (2, 3)),
            ("1 | / | Available | 0 | [1/Day] | Road to the Top | 50", 3, (0, 1)),
            ("1 | / | Available | [1/Day] | Seal Named Material Acquisition Quest | 10", 1, (1, 1))):
        assert read(text, known) == (*want, True), (text, read(text, known))
        assert daily_farm.row_info(text).get("daily"), text
    assert not daily_farm.row_info(ANDECHS).get("daily")


def t_three_of_seven_or_seven_of_seven():
    """3/3 stars with Available 3/7 and with 7/7 read the same: the last count tells which."""
    info = daily_farm.row_info(SHARDS.format("7"))
    assert info["choices"] == [(3, 7), (7, 7)], info
    assert daily_farm.pick_count(info, 7, 3) == (3, 7, False)      # 2 before + 1 run
    assert daily_farm.pick_count(info, 7, 6) == (7, 7, False)
    assert daily_farm.pick_count(info, 7, None) == (3, 7, False)   # not known: the game decides


def t_runs_a_day_go_by_todays_own_runs():
    plan = daily_farm.plan_runs       # runs, used, limit, daily, mine -> done, goal, left
    assert plan(1, 2, 7, False, 0) == (0, 1, 1)       # Tamis: 2/7 in all, none today
    assert plan(1, 3, 7, False, 1) == (1, 1, 0)       # played once: done until tomorrow
    assert plan(3, 6, 7, False, 0) == (0, 3, 1)       # never past the game's 7
    assert plan(1, 7, 7, False, 0)[2] == 0
    assert plan(1, 0, None, False, 0) == (0, 1, 1) and plan(1, 0, None, False, 1)[2] == 0   # Orc
    assert plan(None, 2, 7, False, 0) == (2, 7, 5)    # no Runs set: what the game has left
    assert plan(None, 0, None, False, 1)[1:] == (None, 1)
    assert plan(2, 1, 3, True, 0) == (1, 2, 1)        # a daily count: also runs made by hand


def _daily_farm(text, spec, opens=True):
    """A DailyFarm on one row, its runs played by a stand-in that counts like play()."""
    f = daily_farm.DailyFarm.__new__(daily_farm.DailyFarm)
    f.logs, f.played, f.counts, f.reads, f.rows_logged = [], [], {}, {}, {spec["key"]}
    f.runlog, f.parties, f.first_party = daily_log.RunLog(), ["x"], None
    f.log = lambda m, *a: f.logs.append(m)
    f.on_counts, f.press, f.close_popups = lambda c: None, lambda *a: None, lambda: None
    f.open_stage = lambda s: {"text": text, "x": 0.5, "y": 0.5}
    f.state, f.wait_for = lambda: ("team" if opens else "list", []), lambda fn, t: fn()
    f.party_button = lambda: None

    def play(name, n, party):
        f.played.append(n)
        for i in range(n):
            f.runlog.add(f.run_key)
            if f.live_count:
                k, used, limit = f.live_count
                f.runlog.note(k, min(used + i + 1, limit), limit, f.reads[k]["daily"])
    f.play = play
    f.stage(spec)
    return f


def t_soul_shards_once_a_day_for_a_week():
    """The user's stages 2026-12-22: Runs 1, never played. Day after day until the 7 are used."""
    daily_log.FILE.unlink(missing_ok=True)
    spec = {"key": "tamis", "name": "Tamis", "ap": 32, "per_day": 7, "runs": 1}
    real, days = daily_log.game_day, iter(range(1, 30))
    try:
        for used in range(2, 7):
            day = f"2027-01-{next(days):02d}"
            daily_log.game_day = lambda: day
            shown = "7" if used == 3 else f"{used} | 7"            # 3/7: the 3 is dropped
            f = _daily_farm(SHARDS.format(shown), spec)
            assert f.played == [1], (used, f.logs)
            assert f"{used}/7 in all" in f.logs[0], f.logs
            again = _daily_farm(SHARDS.format("7" if used + 1 in (3, 7) else f"{used + 1} | 7"),
                                spec)
            assert again.played == [], (used, again.logs)          # once a day
        day = f"2027-01-{next(days):02d}"
        f = _daily_farm(SHARDS.format("7"), spec)
        assert f.played == [] and "no runs left (7/7 in all)" in f.logs[0], f.logs
        # not known and really used up: the game doesn't open it - said once, not an error
        daily_log.FILE.unlink()
        f = _daily_farm(SHARDS.format("7"), spec, opens=False)
        assert f.played == [] and "no runs left (7/7)" in f.logs[-1], f.logs
        # Orc Disaster: no count at all
        orc = {"key": "orc", "name": "Orc", "ap": 10, "per_day": 2, "runs": 1}
        assert _daily_farm(ORC, orc).played == [1] and _daily_farm(ORC, orc).played == []
    finally:
        daily_log.game_day = real
        daily_log.FILE.unlink(missing_ok=True)


def _playing(states, **kw):
    """A DailyFarm whose play() sees `states` [(name, seconds)], on a clock of its own."""
    import types
    f = daily_farm.DailyFarm.__new__(daily_farm.DailyFarm)
    f.t, f.go, f.parties_set, f.logs = [0.0], [], [], []
    ends, at = [], 0.0
    for name, secs in states:
        at += secs
        ends.append((at, name))
    now = lambda: next((n for e, n in ends if f.t[0] < e), ends[-1][1])
    f.state = lambda: (now() if now() != "list" else "other", [])
    f.on_stage_list, f.on_chapter_list = (lambda: now() == "list"), (lambda: False)

    def sleep(s):
        f.t[0] += s
        assert f.t[0] < 4000, "went on for ever"
    f.sleep = sleep
    f.wait_for = lambda fn, t=12, **_k: sleep(1.0) or fn()
    f.wait_if_paused = lambda: False
    f.set_party = lambda p: f.parties_set.append(p)
    f.press_end = lambda els, end, what: f.go.append(what)
    f.status, f.log = (lambda *a: None), (lambda m, *a: f.logs.append(m))
    f.nudge = f.on_result = f.leave_result = lambda *a: None
    f.done_runs, f.counts, f.reads = 0, {}, {}
    f.clock = types.SimpleNamespace(time=lambda: f.t[0])
    for k, v in kw.items():
        setattr(f, k, v)
    return f


def _play(f, runs=1):
    real, daily_farm.time = daily_farm.time, f.clock
    try:
        f.play("Orc", runs, "Keep current")
    finally:
        daily_farm.time = real


def t_a_lost_battle_is_noticed():
    """2.7.2: Orc Disaster 2026-12-22 - lost, back on the list, 3 minutes of nothing."""
    f = _playing([("team", 1), ("other", 4), ("battle", 60), ("other", 3), ("result", 9)])
    _play(f)
    assert f.done_runs == 1 and f.go == ["Go"], f.go             # a won one goes as before
    for after in ("list", "team"):
        f = _playing([("team", 1), ("other", 4), ("battle", 400), ("other", 5), (after, 9999)])
        try:
            _play(f)
            raise AssertionError("not noticed: " + after)
        except daily_farm.StageLost as e:
            assert "lost" in str(e)
        assert f.go == ["Go"] and f.done_runs == 0, (after, f.go)   # Go once: never fought again
        assert f.t[0] < 425, (after, f.t)
    # the game asks to continue for Gems: the run ends, nothing on it is pressed
    f = _playing([("team", 1), ("battle", 20), ("battle", 9999)])
    calm = f.state
    f.state = lambda: (calm()[0], [] if f.t[0] < 21 else
                       [{"path": "Win_Continue(Clone)/btn_yes", "text": "Continue", "top": True, "on": True}])
    try:
        _play(f)
        raise AssertionError("not noticed")
    except daily_farm.BattleLost as e:
        assert "Gems" in str(e) and f.go == ["Go"], (e, f.go)


def t_try_again_is_not_a_lost_battle():
    """2.7.3: Treasure Chamber and a friend's Vision Clear Quest, 2026-12-23 - after Try Again!
    the won battle is still loaded behind the team screen, and 2.7.2 called it lost."""
    one = [("other", 3), ("battle", 40), ("other", 3), ("result", 5), ("battle", 3), ("team", 9)]
    f = _playing([("team", 2)] + one * 2 + one[:4] + [("result", 99)])
    _play(f, runs=3)
    assert f.done_runs == 3, (f.done_runs, f.go)
    # a Go that has to be pressed again (refilled AP, a slow screen) isn't one either
    f = _playing([("team", 2), ("battle", 4), ("team", 14), ("other", 3), ("battle", 40), ("result", 99)])
    _play(f)
    assert f.done_runs == 1 and f.go.count("Go") >= 2, f.go
    # and a second run that really is lost still is
    f = _playing([("team", 2)] + one + [("battle", 60), ("team", 9999)])
    try:
        _play(f, runs=3)
        raise AssertionError("not noticed")
    except daily_farm.StageLost:
        assert f.done_runs == 1


def t_one_a_day_though_the_row_has_more():
    """2.7.2: Soul Shards without a Runs number: 5 left in all, but the game gives 1 a day."""
    box = [{"path": OK_BOX, "text": "OK", "x": 0.5, "y": 0.7625, "top": True, "on": True}]
    f = _playing([("team", 1), ("other", 3), ("battle", 30), ("result", 6), ("other", 9999)])
    calm, taps, left = f.state, [], []
    f.state = lambda: (calm()[0], box if f.t[0] >= 40 and not taps else [])
    f.notice, f.tap = (lambda: "No attempts left for today."), taps.append
    f.leave_result, f.run_key, f.live_count = left.append, "k", None
    f.runlog = daily_log.RunLog(daily_log.FILE.with_name("other3.json"))
    _play(f, runs=5)
    assert f.done_runs == 1 and taps == [(0.5, 0.7625)] and len(left) == 1, (f.done_runs, taps)
    assert f.runlog.closed("k") and f.runlog.mine("k") == 1
    # Try Again! that just does nothing: left after a while, not 3 minutes and an error
    f = _playing([("team", 1), ("battle", 30), ("result", 9999)])
    left = []
    f.leave_result = left.append
    _play(f, runs=5)
    assert f.done_runs == 1 and len(left) == 1 and f.t[0] < 75, (f.done_runs, f.t)


def t_a_skipped_stage_gets_a_second_go():
    """2.7.2 (a friend, 3 stages skipped): tried once more at the end; a lost battle isn't."""
    def go(errors):
        f = daily_farm.DailyFarm.__new__(daily_farm.DailyFarm)
        daily_log.FILE.unlink(missing_ok=True)
        f.rows = [{"key": k, "id": k, "name": k.upper(), "list": "daily", "runs": 1} for k in "abc"]
        f.tried, f.said, f.runlog = [], [], daily_log.RunLog()
        f.use_leaves, f.done_runs = True, 0
        f.log, f.say = lambda m, *a: f.said.append(m), lambda m, *a: f.said.append(m)
        f.recover = f.wrap_up = lambda: None

        def stage(r):
            f.tried.append(r["key"])
            left = errors.get(r["key"])
            if left:
                raise left.pop(0)
        f.stage = stage
        return f.run(), f
    slow = "b: the event's quest list didn't open"
    reason, f = go({"b": [RuntimeError(slow)]})
    assert f.tried == ["a", "b", "c", "b"] and reason == "Finished.", f.tried
    assert not any("skipped" in m for m in f.said), f.said
    reason, f = go({"b": [RuntimeError(slow), RuntimeError(slow)]})
    assert f.tried == ["a", "b", "c", "b"] and "1 stage skipped - B" in " ".join(f.said), f.said
    assert reason == "Finished, but 1 stage skipped: B.", reason
    for e in (daily_farm.StageLost("B: lost"), daily_farm.StageGone("B: not in Daily Quests")):
        reason, f = go({"b": [e]})
        assert f.tried == ["a", "b", "c"] and "1 stage skipped - B" in " ".join(f.said), f.said
    reason, f = go({"b": [daily_farm.BattleLost("B", "B: the party lost")]})
    assert f.tried == ["a", "b"] and reason.startswith("Stopped"), (f.tried, reason)


def t_used_up_for_good_is_named():
    """2.8.1: five Soul Shards stages at 7/7 on 2026-12-26: the report just said Finished."""
    names = {"a": "Featuring Soul Shards - Celis", "b": "Featuring Soul Shards - Tamis", "c": "Orc"}

    def go(seen, errors=()):
        f = daily_farm.DailyFarm.__new__(daily_farm.DailyFarm)
        daily_log.FILE.unlink(missing_ok=True)
        f.rows = [{"key": k, "id": k, "name": n, "list": "daily", "runs": 1} for k, n in names.items()]
        f.said, f.runlog, f.use_leaves, f.done_runs = [], daily_log.RunLog(), True, 0
        f.log = f.say = lambda m, *a: f.said.append(m)
        f.recover = f.wrap_up = lambda: None

        def stage(r):
            if r["key"] in errors:
                raise daily_farm.StageGone(f"{r['name']}: not in Daily Quests")
            if r["key"] in seen:
                f.runlog.note(r["key"], *seen[r["key"]])
        f.stage = stage
        return f.run(), f.said
    why, said = go({"a": (7, 7, False), "b": (7, 7, False), "c": (1, 1, True)})
    assert why == "Finished, but used up for good: Featuring Soul Shards - Celis, Tamis.", why
    assert any("Untick them" in m for m in said), said
    why, _ = go({"a": (6, 7, False), "c": (3, 3, True)})        # one left / a daily limit
    assert why == "Finished.", why
    why, _ = go({"a": (7, 7, False)}, errors=("c",))
    assert why == ("Finished, but 1 stage skipped: Orc; used up for good: "
                   "Featuring Soul Shards - Celis."), why
    import api
    assert api.done_tag(why) == "warn" and not api.Api.FAILED_WORDS.search(why)
    assert daily_farm.short_names(["A", "B - x", "B - y"]) == "A; B - x, y"
    daily_log.FILE.unlink(missing_ok=True)


def t_keep_current_is_the_party_from_before():
    """2.7.2: after a stage with a party of its own, "Keep current" was that party."""
    seen = []
    for party, was_set, want in (("Keep current", None, "Keep current"), ("Keep current", "VCR", "Team 4"),
                                 ("Boss", "VCR", "Boss"), ("Keep current", "Team 4", "Keep current")):
        f = _daily_farm.__globals__["_daily_farm"](ORC, {"key": "x", "name": "X", "ap": 1, "runs": 1})
        f.first_party, f.party_set = "Team 4", was_set
        f.play = lambda name, n, p: seen.append(p)
        f.runlog = daily_log.RunLog(daily_log.FILE.with_name("other.json"))
        f.stage({"key": "y", "name": "Y", "ap": 1, "runs": 1, "party": party})
        assert seen[-1] == want, (party, was_set, seen[-1])
    daily_log.FILE.unlink(missing_ok=True)


def t_the_stages_own_list_comes_first():
    """2.7: a Daily Quests stage after an Event Quest one used to search the whole open list
    first (they look alike), then the right one."""
    import types
    f = daily_farm.DailyFarm.__new__(daily_farm.DailyFarm)
    assert f.tries_for("daily", "event") == ["daily", "event"]
    assert f.tries_for("daily", "daily") == [None, "daily", "event"]
    assert f.tries_for("event", None) == ["event", "daily"]
    assert f.tries_for(None, "event") == [None, "event", "daily"] and f.tries_for(None, None) == ["daily", "event"]
    f.rows, f.open_list = [{"id": "x1", "list": "event"}, {"id": "x2", "list": "daily"}], "daily"
    shown = {"x1": {}}
    f.scanner = types.SimpleNamespace(wait_banners=lambda: shown)
    f.on_chapter_list = lambda: True
    assert f.list_now() == "event"          # what shows beats what was opened last
    shown = {"unknown": {}}
    assert f.list_now() == "daily"
    f.on_chapter_list = lambda: False
    assert f.list_now() is None
    # a stage saved without its list (Spirit Forest, live 2026-12-20): the scan knows it
    store = daily_model.empty()
    daily_model.put_banner(store, daily_model.make_banner("forest", "event",
                                                          [{"title": "Spirit Forest"}]))
    real, daily_model.load = daily_model.load, lambda: store
    try:
        assert f.list_of({"id": "forest", "list": None}) == "event"
        assert f.list_of({"id": "forest", "list": "daily"}) == "daily"
        assert f.list_of({"id": "new", "list": None}) is None
    finally:
        daily_model.load = real


class Filling(LongList):
    """The list as a battle leaves it (2026-12-22 11:06): open, its banners a moment later."""

    def __init__(self, n, after):
        super().__init__(n)
        self.lag, self.ready, self.opened = 1.0, time.time() + after, None

    def visible_events(self):
        return super().visible_events() if time.time() >= self.ready else {}

    def scroll_list(self, which, v):
        if self.visible_events():          # nothing to scroll by while it's empty, and no wait
            super().scroll_list(which, v)

    def back_to_event_list(self):
        pass

    def settled_event(self, name, **_kw):
        return self.visible_events().get(name)

    def tap(self, p):
        self.opened = p

    def sleep(self, s):
        time.sleep(min(s, 0.05))

    def on_quest_list(self):
        return self.opened


def t_a_list_still_filling_is_waited_for():
    """2.7.2: the stage after a played one was "not in the list" - searched while empty."""
    for name in ("b01", "b20"):            # on screen at once / further down
        sc = Filling(24, 0.6)
        sc.open_event(name)
        assert sc.opened, name
    sc = Filling(24, 0.0)
    try:
        sc.open_event("gone")
        raise AssertionError("opened a banner that isn't there")
    except RuntimeError as e:
        assert "not in the event list" in str(e), e


def t_the_next_banner_is_looked_for_below_the_last():
    """2.7.2: six Soul Shards banners far down a list of 60 - each was ~40 scrolls from the top."""
    sc = Filling(60, 0.0)
    sc.open_event("b48")
    first = len(sc.stops)
    for name in ("b49", "b51", "b52", "b55"):
        sc.stops, sc.opened = [], None
        sc.open_event(name)
        assert sc.opened and len(sc.stops) <= 8 < first, (name, sc.stops, first)
    for name in ("b03", "b47", "b59", "b00"):       # above it, and the ends: still found
        sc.opened = None
        sc.open_event(name)
        assert sc.opened, name
    try:
        sc.open_event("gone")
        raise AssertionError("opened a banner that isn't there")
    except RuntimeError as e:
        assert "not in the event list" in str(e), e
    # nothing between two stops is missed, wherever the walk starts
    for start in (1.0, 0.63, 0.31, 0.0):
        for i in range(60):
            sc = Filling(60, 0.0)
            sc.walk_at, sc.walk_step = start, 0.1
            assert any(f"b{i:02d}" in here for _v, here in sc.stops_for(f"b{i:02d}")), (start, i)


OK_BOX = "UICanvas(Clone)/Win_Btn_Decide_Title_Flx(Clone)/window/Btn_Decide"


class UsedUp(Filling):
    """2.7.2: Orc Disaster with its attempt used - the banner answers with a message box."""
    says = "No attempts left for today. | OK"

    def __init__(self):
        super().__init__(6, 0.0)
        self.box, self.taps = False, []

    def elements(self, usable=True):
        return [{"path": OK_BOX, "text": "OK", "x": 0.5, "y": 0.7625, "top": True, "on": True}] \
            if self.box else []

    def tap(self, p):
        self.taps.append(p)
        self.box = not self.box

    def send(self, cmd, timeout=8.0):
        assert cmd == "texts Win_Btn_Decide_Title_Flx(Clone)", cmd
        return "ok " + __import__("json").dumps(self.says)


def t_no_attempts_left_today():
    sc = UsedUp()
    try:
        sc.open_event("b01")
        raise AssertionError("it opened")
    except event_scan.BannerNotice as e:
        assert e.text == "No attempts left for today.", e.text
    assert len(sc.taps) == 2 and sc.taps[1] == (0.5, 0.7625) and not sc.box, sc.taps   # its own OK
    # the Daily run: done for today, no error, nothing played, tried in one list only
    daily_log.FILE.unlink(missing_ok=True)
    spec = {"key": "orc", "id": "b01", "name": "Orc", "title": "Orc", "list": "event", "runs": 1}
    f = _daily_farm(ORC, spec)
    f.played, f.logs, lists, counts = [], [], [], []
    del f.open_stage
    f.open_banner, f.open_list, f.rows, f.on_counts = None, "event", [spec], counts.append
    f.on_stage_list, f.on_chapter_list = (lambda: False), (lambda: False)
    f.go_list, f.scanner = lists.append, UsedUp()
    f.runlog = daily_log.RunLog(daily_log.FILE.with_name("other2.json"))
    f.stage(spec)
    assert f.played == [] and f.logs == ["Orc: no attempts left today"], f.logs
    assert lists == ["event"] and counts, (lists, counts)
    assert f.runlog.closed("orc") and daily_log.RunLog(f.runlog.path).closed("orc")   # saved
    f.runlog.note("orc", 3, 7, False)
    real, daily_log.game_day = daily_log.game_day, lambda: "2099-01-01"
    try:
        new = daily_log.RunLog(f.runlog.path)                    # a new day: open again, and
        assert not new.closed("orc") and new.seen("orc")["used"] == 3      # still 3 of 7 in all
    finally:
        daily_log.game_day = real
    # the party goes back on the stage before it
    f.party_stages, opened = [{"name": "Seal"}, spec], []
    f.first_party, f.rows = "Team 4", [spec]

    def open_stage(s):
        opened.append(s["name"])
        if s is spec:
            raise daily_farm.StageDone("x")
        return {"x": 0, "y": 0}
    f.open_stage, f.party_button, f.party_now = open_stage, (lambda: 1), (lambda: "Team 4")
    f.sleep, f.find, f.team_el = (lambda s: None), (lambda **k: {}), (lambda: None)
    f.put_party_back()
    assert opened == ["Orc", "Seal"], opened
    # another message: not taken for "done"
    f = UsedUp()
    f.says = "This quest has ended. | OK"
    try:
        f.open_event("b01")
    except event_scan.BannerNotice as e:
        assert not daily_farm.NO_ATTEMPTS.search(e.text), e.text


class Rows:
    """A chapter of "Featuring Soul Shards" rows, four on screen at a time, as the game's."""

    def __init__(self, units, sub=True):
        self.units, self.sub, self.top = units, sub, 0

    def rows(self):
        return [{"y": 0.3 + 0.16 * k, "unit": u,
                 "text": "0 | / | 3 | Available | 7 | Featuring Soul Shards | "
                         + (f"Featuring {u} Soul Shards | " if self.sub else "") + "32"}
                for k, u in enumerate(self.units[self.top:self.top + 4])]

    def find(self, path):
        return True

    def scroll_list(self, which, v):
        self.top = round((1 - v) * (len(self.units) - 4))


def t_a_stage_past_the_fourth_is_found_by_its_unit():
    """2.7 (the user's own logs, 2026-12-18 and 19): Tamis (5th), Nimul (5th) and Andechs (6th)
    were skipped - the nth row was counted among those on screen."""
    units = ["Shahel", "Irene", "Caesar", "Benika", "Tanosuke", "Andechs", "Ryui", "Mikasa"]
    for n, u in enumerate(units, 1):
        f = daily_farm.DailyFarm.__new__(daily_farm.DailyFarm)
        f.scanner = Rows(units)
        f.stage_rows = f.scanner.rows
        row = f.find_row("Featuring Soul Shards", n, f"Featuring {u} Soul Shards")
        assert row and row["unit"] == u, (u, row)
    assert f.find_row("Featuring Soul Shards", 1, "Featuring Nobody Soul Shards") is None
    f.scanner = Rows(units, sub=False)       # rows that don't say whose: by its place, as before
    f.stage_rows = f.scanner.rows
    assert f.find_row("Featuring Soul Shards", 2, "Featuring Irene Soul Shards")["unit"] == "Irene"


def t_open_event_has_no_gaps():
    """2.7: opening a banner looked for it at eleven fixed stops, so on a long list some were
    "not in Daily Quests or Event Quest" - it goes through the list as the scan does now."""
    for i in (0, 7, 23, 44):
        sc = LongList(45)
        sc.back_to_event_list = lambda: None
        at = [None]

        def tap(p, sc=sc, at=at):
            at[0] = next(n for n, e in sc.visible_events().items() if (e["x"], e["y"]) == p)
        sc.settled_event = lambda name, sc=sc: sc.visible_events().get(name)
        sc.tap, sc.wait_for, sc.sleep = tap, lambda fn, s: True, lambda s: None
        sc.open_event(f"b{i:02d}")
        assert at[0] == f"b{i:02d}"
        first = len(sc.stops)
        sc.scroll_list(None, 1.0)
        sc.open_event(f"b{i:02d}")             # again: straight to where it was seen
        assert len(sc.stops) - first <= 2, (i, first, len(sc.stops))
    try:
        sc.open_event("gone")
        raise AssertionError("opened a banner that isn't there")
    except RuntimeError as e:
        assert "not in the event list" in str(e)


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
