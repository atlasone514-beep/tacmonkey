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

    def go(used, limit, runs):
        played, logs = [], []
        f = types.SimpleNamespace(
            read_count=lambda spec: (used, limit, {"x": 0.5, "y": 0.5}), log=lambda m, *a: logs.append(m),
            press=lambda *a: None, wait_for=lambda *a: True, state=lambda: ("team", []),
            close_popups=lambda: None, party_button=lambda: None,
            play=lambda name, n, party: played.append(n), counts={}, on_counts=lambda c: None)
        daily_farm.DailyFarm.stage(f, {"key": "k", "name": "Soul Shards", "ap": 32, "runs": runs})
        return played, f.counts, logs
    played, counts, logs = go(1, 7, 3)
    assert played == [2] and counts == {"k": (3, 7)}, (played, counts)
    assert "the game allows 7" in logs[0], logs
    assert go(3, 7, 3)[0] == [] and "already done today (3/3)" in go(3, 7, 3)[2][0]
    assert go(0, 7, 20)[0] == [7]
    assert go(0, None, 4)[0] == [4]
    assert go(0, 7, None)[0] == [7]


def t_the_stages_own_list_comes_first():
    """2.7: a Daily Quests stage after an Event Quest one used to search the whole open list
    first (they look alike), then the right one."""
    import types
    f = daily_farm.DailyFarm.__new__(daily_farm.DailyFarm)
    assert f.tries_for("daily", "event") == ["daily", "event"]
    assert f.tries_for("daily", "daily") == [None, "event"]
    assert f.tries_for("event", None) == ["event", "daily"]
    assert f.tries_for(None, "event") == [None, "daily"] and f.tries_for(None, None) == ["daily", "event"]
    f.rows, f.open_list = [{"id": "x1", "list": "event"}, {"id": "x2", "list": "daily"}], "daily"
    shown = {"x1": {}}
    f.scanner = types.SimpleNamespace(visible_events=lambda: shown)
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
