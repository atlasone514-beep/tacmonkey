"""Tests of the 2.6 chore rework (app/chores.py): the new step kinds (hold, slide, type, back,
scroll to a spot), rows found by their game id or by a search without gaps, per-step settings
(optional, repeat, pick, skip / retry, how it's found), a Buy the player allowed (never gems),
the live list while recording, and chore files with all of it. A pretend game; no game, no mod.

    python tests/chores_v2_test.py
"""
import json
import pathlib
import sys
import tempfile
import traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import chores_test as base  # noqa: E402  (sets up the data folder and the app path)
from chores_test import (ALL, CLOSE, GIFT, LIST, OK, ROWBTN, Clicks, Game, down, drag, el,  # noqa: E402
                         press)

import chores  # noqa: E402
from flow import FlowError  # noqa: E402

PLUS = "ModalCanvas/AmountWindow(Clone)/window/btn_plus"
SLIDER = "ModalCanvas/AmountWindow(Clone)/window/slider"
FIELD = "ModalCanvas/NameWindow(Clone)/window/input"
BACK = "ModalCanvas/Mailbox2(Clone)/CanvasBoundsPanel/window/btn_back"
SHOPBUY = "ModalCanvas/Shop(Clone)/window/list/content/item(Clone)/btn_buy"


def note(n, kind, t=None, **kw):
    d = {"n": n, "kind": kind, **kw}
    if t is not None:
        d["t"] = t
    return d


# ---------- recording ----------
def t_records_every_kind():
    box = [{**el(CLOSE, "", 0.8, 0.1)}]
    screens = iter([[]] + [box] * 50)
    c = Clicks()
    rec = chores.Recording(c, screen=lambda: next(screens))
    rec.start()
    c.notes += [{**down(1, GIFT, x=0.03, y=0.3), "t": 10.0}]
    rec.poll()                                   # on the home screen; the gift box opens
    c.notes += [
        {**down(2, PLUS, x=0.7, y=0.5), "t": 14.5}, note(3, "hold", secs=1.73, x=0.7, y=0.5),
        {**down(4, SLIDER, x=0.5, y=0.5), "t": 16.0},
        note(5, "slide", path=SLIDER, x=0.5, y=0.5, v=0.6),
        {**down(6, FIELD, x=0.5, y=0.3), "t": 18.0},
        note(7, "type", t=21.0, path=FIELD, x=0.5, y=0.3, text="Zechs"),
        note(8, "key", t=22.0, key="back"),
        {**down(9, ROWBTN, lst=LIST, y=0.6), "t": 23.0}, drag(10, LIST, 0.7, 0.4),
        note(11, "stop", list=LIST, pos=0.42),
        {**down(12, CLOSE), "t": 25.0},
        {**down(13, ROWBTN, "Claim", "Claim | Gift D×1pcs |", LIST, y=0.5), "t": 26.0,
         "rowid": "gift_d_2026", "rowi": 3},
    ]
    steps = rec.poll()
    kinds = [s["do"] for s in steps]
    assert kinds == ["press", "hold", "slide", "type", "back", "scroll", "press", "press"], kinds
    gift, hold, slide, typ, back, scroll, close, row = steps
    assert hold["secs"] == 1.7 and hold["path"] == PLUS and hold["gap"] == 4.5, hold
    assert slide["v"] == 0.6 and slide["path"] == SLIDER
    assert typ["text"] == "Zechs" and typ["path"] == FIELD   # the press on the field is gone
    assert scroll["to"] == 0.42, scroll                        # where it came to rest
    assert row["rowid"] == "gift_d_2026" and row["at"] == 0.42
    assert gift.get("screen") in (None, "") and hold.get("screen")   # screens noted as seen
    assert chores.describe(hold) == "hold plus for 1.7 s", chores.describe(hold)
    assert chores.describe(slide) == "set slider to 60%"
    assert chores.describe(typ) == "type 'Zechs' in input"
    assert chores.describe(back) == "press Back"
    assert chores.describe(scroll) == "scroll list to 58%", chores.describe(scroll)


def t_live_list_undo_rename_settings():
    c = Clicks()
    rec = chores.Recording(c)
    rec.start()
    c.notes += [down(1, GIFT), down(2, ALL, "Claim All"), down(3, OK, "OK"), down(4, CLOSE)]
    live = rec.poll()
    assert len(live) == 4
    rec.undo()                                  # the close was a mistake
    assert [s["path"] for s in rec.steps()] == [GIFT, ALL, OK]
    ns = [s["_n"] for s in rec.steps(keep_n=True)]
    rec.label(ns[0], "Gifts")
    rec.set(ns[2], "optional", True)
    rec.remove(ns[1])
    got = rec.steps()
    assert [s["path"] for s in got] == [GIFT, OK] and got[0]["name"] == "Gifts"
    assert got[1]["optional"] is True and "_n" not in got[1]
    try:
        rec.set(ns[2], "pick", "first")
        raise AssertionError("an OK picked any row")
    except chores.EditError:
        pass
    rec.undo()
    rec.undo()
    try:
        rec.undo()
        raise AssertionError("undid nothing")
    except chores.EditError:
        pass


# ---------- a game with more in it ----------
class Big(Game):
    """Game, with a long gift list (N rows, 3 on screen), rows the mod can list by id (1.3.4) or
    not (an older mod), claimed gifts leaving the list, and the 1.3.4 commands."""

    def __init__(self, gifts=60, mod=True, **kw):
        super().__init__(gifts=gifts, **kw)
        self.mod = mod
        self.ids = [f"gift_{i:02d}" for i in range(gifts)]
        self.remove_claimed = False
        self.extra = []          # more elements on the box screen
        self.held, self.slid, self.typed = [], [], []

    def rows(self):
        return [(self.gifts[i], el(ROWBTN, "Claim", 0.6, 0.3 + 0.1 * k))
                for k, i in enumerate(range(self.top, min(self.top + 3, len(self.gifts))))]

    def elements(self):
        els = super().elements()
        if self.at == "box":
            els = els + self.extra
            self.last = els
        return els

    def tap(self, p):
        e = next(e for e in self.last if (e["x"], e["y"]) == tuple(p))
        if e["path"] == ROWBTN and self.remove_claimed:
            row = next(r for r, x in self.rows() if (x["x"], x["y"]) == tuple(p))
            i = self.gifts.index(row)
            self.claimed.append(row)
            self.taps.append(ROWBTN)
            del self.gifts[i], self.ids[i]
            self.top = max(0, min(self.top, len(self.gifts) - 3))
            return
        if e["path"] == BACK:
            self.taps.append(BACK)
            self.at = "home"
            return
        if e["path"] == SHOPBUY:
            self.taps.append(SHOPBUY)
            return
        super().tap(p)

    def send(self, cmd):
        word, *rest = cmd.split(" ", 1)
        if word in ("rows", "showrow", "hold", "slide", "type") and not self.mod:
            self.sent.append(cmd)
            return "err unknown command"
        if word == "rows":
            self.sent.append(cmd)
            pos = 1 - self.top / max(1, len(self.gifts) - 3)
            return "ok " + json.dumps({"list": LIST, "h": False, "pos": pos, "rows": [
                {"i": i, "id": self.ids[i], "name": "item(Clone)", "text": g}
                for i, g in enumerate(self.gifts)]})
        if word == "showrow":
            self.sent.append(cmd)
            i = int(rest[0].split()[2])
            self.top = max(0, min(i - 1, len(self.gifts) - 3))
            return "ok 0.5"
        if word == "scroll":
            self.sent.append(cmd)
            v = float(rest[0].split()[2])
            self.top = round((1 - v) * (len(self.gifts) - 3))
            return "ok"
        if word == "hold":
            self.sent.append(cmd)
            self.held.append(rest[0])
            return "ok " + PLUS
        if word == "slide":
            self.sent.append(cmd)
            self.slid.append(rest[0])
            return "ok 6.0000"
        if word == "type":
            self.sent.append(cmd)
            self.typed.append(rest[0].split(" ", 2)[2])
            return "ok"
        if word == "inspect":
            self.sent.append(cmd)
            return "ok ||| x :: pics=[" + getattr(self, "pics", "icon_zeni") + "]"
        return super().send(cmd)


def _gift(i):
    # (no digits in the name: rows are told apart without their numbers - a count can change)
    return f"Claim | Gift {chr(65 + i // 26)}{chr(65 + i % 26)}×1pcs | 2026/12/0{i % 9 + 1}"


def gift_row(i, **kw):
    g = _gift(i)
    return press(ROWBTN, "Claim", row=g, x=0.6, y=0.4, **kw), g


def _named_gifts(g):
    g.gifts = [_gift(i) for i in range(len(g.gifts))]


# ---------- rows ----------
def t_row_by_game_id_even_when_its_text_changed():
    g = Big(gifts=40)
    _named_gifts(g)
    st, _ = gift_row(31)
    st["rowid"] = "gift_31"
    st["row"] = "Claim | Something else entirely |"      # the text changed since recording
    chore = {"name": "One gift", "steps": [press(GIFT), st, press(CLOSE)]}
    chores.play(chore, g, interrupts=[])
    assert g.claimed == [g.gifts[31]], g.claimed
    assert any(c.startswith("showrow ") for c in g.sent), g.sent
    assert not any(c.startswith("scroll ") for c in g.sent)    # straight there, no walking
    st["rowid"] = "gift_99"
    st["find"] = "id"
    try:
        chores.play(chore, Big(gifts=40), interrupts=[])
        raise AssertionError("pressed a row with another id")
    except FlowError as e:
        assert e.kind == "missing", e


def t_row_search_without_the_mod_has_no_gaps():
    """An older mod (no "rows"): every row of a 60-row list showing 3 is reached - fixed stops
    of 0.1 would jump about 6 rows at a time and miss most of them."""
    for target in (0, 7, 23, 44, 58, 59):
        g = Big(gifts=60, mod=False)
        _named_gifts(g)
        st, _ = gift_row(target)
        st["row"] = g.gifts[target]
        chores.play({"name": "x", "steps": [press(GIFT), st, press(CLOSE)]}, g, interrupts=[])
        assert g.claimed == [g.gifts[target]], (target, g.claimed)


def t_row_search_starts_where_the_list_was():
    g = Big(gifts=60, mod=False)
    _named_gifts(g)
    st, _ = gift_row(40)
    st["row"], st["at"] = g.gifts[40], round(1 - 39 / 57, 3)
    chores.play({"name": "x", "steps": [press(GIFT), st, press(CLOSE)]}, g, interrupts=[])
    assert g.claimed == [g.gifts[40]]
    scrolls = [c for c in g.sent if c.startswith("scroll ")]
    assert len(scrolls) == 1, scrolls                       # found at the first stop


# ---------- per-step settings ----------
def t_optional_step_is_skipped_when_it_doesnt_show():
    ok = press(OK, "OK", answer=True)
    ok["optional"] = True
    g = Game()
    chores.play({"name": "x", "steps": [press(GIFT), ok, press(CLOSE)]}, g, interrupts=[])
    assert g.taps == [GIFT, CLOSE], g.taps
    assert g.clock < 15, g.clock                            # waited a short while, not 20 s
    g = Game()                                              # and pressed when it does show
    chores.play({"name": "x", "steps": [press(GIFT), press(ALL, "Claim All"), ok, press(CLOSE)]},
                g, interrupts=[])
    assert g.taps == [GIFT, ALL, OK, CLOSE], g.taps
    g = Game()                                              # an optional last step
    last = dict(ok)
    assert chores.play({"name": "x", "steps": [press(GIFT), last]}, g, interrupts=[]) == "done"
    assert g.taps == [GIFT]


def t_repeat_the_first_free_row_until_none_are_left():
    g = Big(gifts=5)
    g.remove_claimed = True
    each = press(ROWBTN, "Claim", row="Claim | whatever |", x=0.6, y=0.4)
    each.update(pick="first", repeat=20)
    chores.play({"name": "All gifts", "steps": [press(GIFT), each, press(CLOSE)]}, g,
                interrupts=[])
    assert len(g.claimed) == 5 and g.gifts == [], g.claimed
    assert g.taps[-1] == CLOSE
    g = Big(gifts=8)                                         # stops at its count
    g.remove_claimed = True
    each["repeat"] = 3
    chores.play({"name": "x", "steps": [press(GIFT), each, press(CLOSE)]}, g, interrupts=[])
    assert len(g.claimed) == 4, g.claimed                    # once, then 3 more
    assert chores.describe(each) == "press Claim in the first free row"


def t_failed_step_skip_retry_or_ask():
    missing = press("Nowhere/btn_x")
    for how in ("skip", "retry", "stop"):
        st = dict(missing, fail=how) if how != "stop" else dict(missing)
        g = Game()
        chore = {"name": "x", "steps": [press(GIFT), st, press(CLOSE)]}
        try:
            chores.play(chore, g, interrupts=[])
            assert how == "skip", how
            assert g.taps == [GIFT, CLOSE], g.taps
        except FlowError as e:
            assert how in ("retry", "stop"), (how, e)
            assert e.kind == "timeout" and "step 2" in str(e), e
            assert g.taps == [GIFT], g.taps
            if how == "retry":                                   # waited for it twice
                assert g.clock > 2 * chores.STEP_WAIT, g.clock
    asked = []
    g = Game()
    chores.play({"name": "x", "steps": [press(GIFT), missing, press(CLOSE)]}, g, interrupts=[],
                on_fail=lambda why, st: asked.append(why) or "skip")
    assert len(asked) == 1 and "step 2" in asked[0] and g.taps == [GIFT, CLOSE], (asked, g.taps)


def t_timeout_says_which_screen_it_expected():
    st = press("Nowhere/btn_x")
    st["screen"] = "Mailbox2"
    try:
        chores.play({"name": "x", "steps": [press(GIFT), st]}, Game(), interrupts=[])
        raise AssertionError("went on")
    except FlowError as e:
        assert "step 2 (press x) didn't come: expected Mailbox2" in str(e), e


def t_found_by_text_or_at_its_spot():
    g = Game()
    st = press(ALL + "_renamed", "Claim All")      # its path changed in an update; its text didn't
    st["find"] = "text"
    chores.play({"name": "x", "steps": [press(GIFT), st, press(OK, "OK", answer=True)]}, g,
                interrupts=[])
    assert g.taps == [GIFT, ALL, OK], g.taps
    g = Game()
    spot = press("Gone/thing", x=0.03, y=0.3)
    spot["find"] = "spot"
    chores.play({"name": "x", "steps": [spot]}, g, interrupts=[])
    assert g.taps == [GIFT]
    try:
        chores._set(press(OK, "OK", answer=True), "find", "spot")
        raise AssertionError("an OK pressed by its spot")
    except chores.EditError:
        pass


# ---------- spending ----------
def t_a_buy_needs_your_ok_and_never_gems():
    buy = press(SHOPBUY, "Buy", x=0.7, y=0.5)
    buy["spends"] = True

    def game(says, pics="icon_zeni"):
        g = Big(gifts=3, says=says)
        g.extra = [el(SHOPBUY, "Buy", 0.7, 0.5)]
        g.pics = pics
        g.send = (lambda cmd, _s=g.send: "ok " + json.dumps(says)
                  if cmd.startswith("texts") and says is not None else _s(cmd))
        return g

    chore = {"name": "Buy", "steps": [press(GIFT), buy]}
    g = game("Buy for 5000 Zeni?")
    try:
        chores.play(chore, g, interrupts=[])
        raise AssertionError("bought without the player's OK")
    except FlowError as e:
        assert e.kind == "refused" and "allow it" in str(e), e
    assert SHOPBUY not in g.taps
    buy["allow"] = True
    g = game("Buy for 5000 Zeni?")
    chores.play(chore, g, interrupts=[])
    assert g.taps == [GIFT, SHOPBUY], g.taps
    for says, pics in (("Buy for 50 Gems?", "icon_zeni"), ("Buy for 50?", "icon_gem_s")):
        g = game(says, pics)
        try:
            chores.play(chore, g, interrupts=[])
            raise AssertionError(f"bought with gems: {says} {pics}")
        except FlowError as e:
            assert e.kind == "refused", e
        assert SHOPBUY not in g.taps
    plain = press(SHOPBUY, "Buy", x=0.7, y=0.5)            # not recorded as a spend: never
    plain["allow"] = True
    g = game("Buy for 5000 Zeni?")
    try:
        chores.play({"name": "x", "steps": [press(GIFT), plain]}, g, interrupts=[])
        raise AssertionError("pressed a Buy that wasn't recorded as one")
    except FlowError as e:
        assert e.kind == "refused", e
    try:
        chores._set(press(GIFT), "allow", True)
        raise AssertionError("allowed a step that spends nothing")
    except chores.EditError:
        pass


# ---------- holds, sliders, typing, Back ----------
def t_hold_slide_type_and_back_play():
    g = Big(gifts=3)
    g.extra = [el(PLUS, "", 0.7, 0.5), el(BACK, "", 0.1, 0.06)]
    hold = press(PLUS, x=0.7, y=0.5)
    hold.update(do="hold", secs=1.5)
    slide = {"do": "slide", "path": SLIDER, "x": 0.5, "y": 0.55, "v": 0.6}
    typ = {"do": "type", "path": FIELD, "x": 0.5, "y": 0.3, "text": "Zechs ゼクス"}
    chore = {"name": "x", "steps": [press(GIFT), hold, slide, typ, {"do": "back"}]}
    chores.play(chore, g, interrupts=[])
    assert g.held == ["0.7000 0.5000 1.50"], g.held
    assert g.slid == ["0.5000 0.5500 0.6000"], g.slid
    assert json.loads(g.typed[0]) == "Zechs ゼクス" and g.typed[0].isascii(), g.typed
    assert g.taps[-1] == BACK, g.taps
    g = Big(gifts=3, mod=False)
    g.extra = [el(PLUS, "", 0.7, 0.5)]
    try:
        chores.play({"name": "x", "steps": [press(GIFT), hold]}, g, interrupts=[])
        raise AssertionError("held without the mod")
    except FlowError as e:
        assert "1.3.4" in str(e) and e.kind == "missing", e


# ---------- 2.7.1: a slider in every row of a list (the hard quest skips window) ----------
HQROW = "QuestBookmarkBulkSkipWindow(Clone)/window/list/content/item(Clone)/body/slider_use/select/slider/slider_area"
HQLIST = "QuestBookmarkBulkSkipWindow(Clone)/window/list"
QUESTS = ["Hard 1 | Wild Card HERO", "Hard 2 | Wild Card HERO", "Hard 3 | Wild Card HERO"]


class Rows(Big):
    """Big, with a slider on each of three quest rows (all with the same path)."""

    def __init__(self, order=QUESTS, **kw):
        super().__init__(gifts=3, **kw)
        self.order = list(order)
        self.extra = [el(HQROW, "", 0.48, 0.484 + 0.1 * k) for k in range(3)]

    def send(self, cmd):
        word, *rest = cmd.split(" ", 1)
        if word == "rowat":
            x, y = (float(v) for v in rest[0].split())
            for k, e in enumerate(self.extra):
                if abs(e["x"] - x) < 1e-3 and abs(e["y"] - y) < 1e-3:
                    return "ok " + json.dumps({"list": HQLIST, "row": self.order[k]})
        if word == "rows":
            self.sent.append(cmd)
            return "ok " + json.dumps({"list": HQLIST, "h": False, "pos": 1, "rows": [
                {"i": i, "id": f"q{QUESTS.index(t)}", "name": "item(Clone)", "text": t}
                for i, t in enumerate(self.order)]})
        return super().send(cmd)


def t_slider_in_a_list_row_records_its_row():
    c = Clicks()
    screens = iter([[]] + [[]] * 50)
    rec = chores.Recording(c, screen=lambda: next(screens))
    rec.start()
    # the press on a slider isn't on a button (no path), but the mod still names its row
    c.notes += [{**down(1, "", row=QUESTS[2], lst=HQLIST, x=0.48, y=0.684), "rowid": "q2"},
                note(2, "slide", path=HQROW, x=0.48, y=0.684, v=1.0)]
    steps = rec.poll()
    assert [s["do"] for s in steps] == ["slide"], steps
    st = steps[0]
    assert st["row"] == QUESTS[2] and st["list"] == HQLIST and st["rowid"] == "q2", st
    assert chores.describe(st) == f"set slider area in the row '{chores.row_name(QUESTS[2])}' to 100%"
    kept = chores.clean_steps([st])[0][0] if isinstance(chores.clean_steps([st]), tuple) \
        else chores.clean_steps([st])[0]
    assert kept["row"] == QUESTS[2] and kept["rowid"] == "q2", kept


def t_slider_sets_the_recorded_row_not_the_first():
    st = {"do": "slide", "path": HQROW, "x": 0.48, "y": 0.684, "v": 1.0,
          "list": HQLIST, "row": QUESTS[2], "rowid": "q2"}
    g = Rows()
    chores.play({"name": "hq", "steps": [press(GIFT), st]}, g, interrupts=[])
    assert g.slid == ["0.4800 0.6840 1.0000"], g.slid
    # the rows came back in another order: still Hard 3's slider, now on top
    g = Rows(order=[QUESTS[2], QUESTS[0], QUESTS[1]])
    chores.play({"name": "hq", "steps": [press(GIFT), st]}, g, interrupts=[])
    assert g.slid == ["0.4800 0.4840 1.0000"], g.slid
    assert any("in the row" in m for m in g.logs), g.logs


def t_slider_without_a_row_takes_the_nearest():
    """A chore recorded before 2.7.1 (no row): the slider nearest where it was set, not the
    first one with that path."""
    st = {"do": "slide", "path": HQROW, "x": 0.4832, "y": 0.684, "v": 1.0}
    g = Rows()
    chores.play({"name": "hq", "steps": [press(GIFT), st]}, g, interrupts=[])
    assert g.slid == ["0.4800 0.6840 1.0000"], g.slid
    assert any("no. 3 of 3" in m for m in g.logs), g.logs


def t_a_hold_that_misses_fails():
    """2.7.1: the mod's reply to a hold is checked - a hold on nothing pressable isn't a step done."""
    class Miss(Big):
        def send(self, cmd):
            if cmd.startswith("hold "):
                self.sent.append(cmd)
                return "nohandler QuestBookmarkBulkSkipWindow(Clone)/bg takes no presses"
            return super().send(cmd)
    g = Miss(gifts=3)
    g.extra = [el(PLUS, "", 0.7, 0.5)]
    hold = press(PLUS, x=0.7, y=0.5)
    hold.update(do="hold", secs=0.7, fail="stop")
    try:
        chores.play({"name": "x", "steps": [press(GIFT), hold]}, g, interrupts=[])
        raise AssertionError("a missed hold passed")
    except FlowError as e:
        assert "couldn't hold" in str(e) and e.kind == "missing", e


# ---------- saved and shared ----------
def t_settings_edits_and_files_keep_the_new_kinds():
    hold = press(PLUS, x=0.7, y=0.5)
    hold.update(do="hold", secs=1.5)
    row, _ = gift_row(3)
    row["rowid"] = "gift_03"
    buy = press(SHOPBUY, "Buy")
    buy.update(spends=True)
    cid = chores.save("Mix", [press(GIFT), hold, row, buy,
                              {"do": "slide", "path": SLIDER, "x": 0.5, "y": 0.5, "v": 0.3},
                              {"do": "type", "path": FIELD, "x": 0.5, "y": 0.3, "text": "hi"},
                              {"do": "back"}])
    chores.mark_tried(cid)
    chores.edit(cid, "set", 2, "first", key="pick")
    chores.edit(cid, "set", 2, 5, key="repeat")
    chores.edit(cid, "set", 2, "skip", key="fail")
    d = chores.edit(cid, "set", 3, True, key="allow")
    assert not d["tried"]                                   # a setting changes what plays
    st = d["steps"][2]
    assert st["pick"] == "first" and st["repeat"] == 5 and st["fail"] == "skip"
    assert d["steps"][3]["allow"] is True
    assert chores.options_text(st) == "again while it's there (up to 5) · skipped if it fails"
    for bad in ((0, "first", "pick"), (3, 2, "repeat"), (1, "x", "fail"), (0, "id", "find")):
        try:
            chores.edit(cid, "set", bad[0], bad[1], key=bad[2])
            raise AssertionError(f"set {bad}")
        except chores.EditError:
            pass
    f = pathlib.Path(tempfile.mkdtemp()) / "mix.tacchore"
    chores.export(cid, f)
    assert '"allow"' not in f.read_text(encoding="utf-8")   # a friend allows it themselves
    cid2, name, left = chores.import_file(f)
    got = chores.load(cid2)["steps"]
    assert [s["do"] for s in got] == ["press", "hold", "press", "press", "slide", "type", "back"]
    assert got[1]["secs"] == 1.5 and got[2]["rowid"] == "gift_03" and got[2]["pick"] == "first"
    assert got[3]["spends"] and "allow" not in got[3] and len(left) == 1, left
    assert got[5]["text"] == "hi" and got[4]["v"] == 0.3
    chores.delete(cid)
    chores.delete(cid2)


def t_a_press_that_didnt_take_goes_again():
    """Live 2026-12-18: a press made while the screen was still fading in did nothing. A press
    that should change the screen goes again once nothing has changed for a few s; a press that
    stays on its screen (a tab, a toggle) never does."""
    class Deaf(base.Game):
        def tap(self, p):
            e = next(e for e in self.last if (e["x"], e["y"]) == tuple(p))
            if e["path"] == GIFT and not getattr(self, "missed", False):
                self.missed = True                 # the first press on Gifts lands on nothing
                self.taps.append(e["path"])
                return
            super().tap(p)
    g = Deaf()
    home = chores.screen_of(g.elements())
    g.at = "box"
    box = chores.screen_of(g.elements())
    g.at = "home"
    assert home != box, (home, box)
    gift, close = press(GIFT, x=0.03, y=0.3), press(CLOSE)
    gift["screen"], close["screen"] = home, box
    chores.play({"name": "x", "steps": [gift, close]}, g, interrupts=[])
    assert g.taps == [GIFT, GIFT, CLOSE] and g.at == "home", g.taps
    assert any("press gift again" in m for m in g.logs), g.logs
    tab = dict(close, screen=box)
    assert not chores._can_again([dict(gift, screen=box), tab], 0)      # same screen: a tab
    assert not chores._can_again([dict(gift, spends=True), close], 0)
    assert not chores._can_again([gift, dict(close, optional=True)], 0)
    g2 = Deaf()                                    # and it gives up after AGAIN_MAX more
    g2.tap = lambda p: g2.taps.append("x")
    try:
        chores.play({"name": "x", "steps": [gift, close]}, g2, interrupts=[])
        raise AssertionError("went on")
    except FlowError as e:
        assert len(g2.taps) == 1 + chores.AGAIN_MAX and "step 2" in str(e), (g2.taps, e)


def t_row_text_ignores_how_long_ago():
    a = "Claim | Reminiscences of a Robot×1pcs | 12/18 login bonus | 1h ago"
    for b in ("Claim | Reminiscences of a Robot×1pcs | 12/19 login bonus | 3d ago",
              "Claim | Reminiscences of a Robot×2pcs | 12/18 login bonus | 25 mins ago",
              "Claim | Reminiscences of a Robot×1pcs | 12/18 login bonus | just now"):
        assert chores.row_key(a) == chores.row_key(b), (chores.row_key(a), chores.row_key(b))
    assert chores.row_key(a) != chores.row_key("Claim | Relief Selector×1pcs | 1h ago")


# ---------- 2.7: presses that came too early, waits, starting where you are ----------
class Slow(Game):
    """The gift box's buttons slide in for a while after it opens."""
    slide = 1.5

    def elements(self):
        els = super().elements()
        if self.at == "box":
            self.since = getattr(self, "since", self.clock)
            left = max(0.0, self.slide - (self.clock - self.since))
            for e in els:
                e["y"] = round(e["y"] - 0.2 * left, 4)
        return els


def t_a_button_still_moving_is_waited_for():
    g = Slow()
    chores.play({"name": "x", "steps": [press(GIFT), press(ALL, "Claim All")]}, g, interrupts=[])
    assert g.taps == [GIFT, ALL] and g.clock - g.since >= Slow.slide, (g.taps, g.clock - g.since)


def t_a_press_by_place_waits_for_the_screen():
    g = Slow()
    g.slide = 3.0
    spot = press(ALL, "Claim All", x=0.5, y=0.9)     # where it was while recording
    spot["find"] = "spot"
    chores.play({"name": "x", "steps": [press(GIFT), spot]}, g, interrupts=[])
    assert g.taps == [GIFT, ALL] and g.clock - g.since >= 3.0, (g.taps, g.clock)


def t_a_scroll_bar_is_pressed_where_you_pressed_it():
    bar = "ModalCanvas/Mailbox2(Clone)/CanvasBoundsPanel/window/Scrollbar_Vertical/handle"
    g = Big()
    g.extra = [el(bar, "", 0.95, 0.5)]               # its middle
    taps = []
    g.tap = lambda p: (taps.append(tuple(p)), setattr(g, "at", "box"))
    chores.play({"name": "x", "steps": [press(GIFT), press(bar, x=0.95, y=0.8)]}, g, interrupts=[])
    assert taps == [(0.03, 0.3), (0.95, 0.8)], taps


def t_a_drag_that_moves_no_list_is_said():
    c = Clicks()
    rec = chores.Recording(c)
    rec.start()
    c.notes += [down(1, GIFT), down(2, "Scrollbar/handle"), drag(3, "", 0.7, 0.4)]
    assert len(rec.poll()) == 1
    assert any("no list" in str(s) for s in rec.skipped), rec.skipped


def t_wait_first():
    cid = chores.save("Waits", [press(GIFT), press(ALL, "Claim All")])
    chores.mark_tried(cid)
    d = chores.edit(cid, "set", 1, "7,5".replace(",", "."), key="delay")
    assert d["tried"] and d["steps"][1]["delay"] == 7.5       # what it presses didn't change
    assert chores.options_text(d["steps"][1]) == "waits 7.5 s first"
    g = Game()
    chores.play(d, g, interrupts=[])
    assert g.taps == [GIFT, ALL] and g.clock >= 7.5, g.clock
    f = pathlib.Path(tempfile.mkdtemp()) / "w.tacchore"
    chores.export(cid, f)
    cid2, _name, _left = chores.import_file(f)
    assert chores.load(cid2)["steps"][1]["delay"] == 7.5
    for bad in ("soon", -1, float("nan")):
        try:
            chores.edit(cid, "set", 0, bad, key="delay")
            raise AssertionError(bad)
        except chores.EditError:
            pass
    assert chores.edit(cid, "set", 1, 9999, key="delay")["steps"][1]["delay"] == chores.MAX_DELAY
    assert "delay" not in chores.edit(cid, "set", 1, 0, key="delay")["steps"][1]
    # a button gone after the wait is not pressed blind
    st = press(ALL, "Claim All")
    st["delay"] = 5
    g = Game()
    real = g.elements
    g.elements = lambda: [e for e in real() if not (g.clock > 4 and e["path"] == ALL)]
    try:
        chores.play({"name": "x", "steps": [press(GIFT), st]}, g, interrupts=[])
        raise AssertionError("pressed a button that was gone")
    except FlowError as e:
        assert "gone after the 5 s wait" in str(e), e
    chores.delete(cid)
    chores.delete(cid2)


def t_starts_where_you_are():
    cid = chores.save("Upgrade", [press(ALL, "Claim All")], start="here")
    chores.mark_tried(cid)
    assert chores.load(cid)["start"] == "here" and chores.all_chores()[0]["here"]
    chores.save("Upgrade", [press(ALL, "Claim All"), press(OK, "OK", answer=True)], cid)
    assert chores.load(cid)["start"] == "here"                # kept when re-saved
    f = pathlib.Path(tempfile.mkdtemp()) / "u.tacchore"
    chores.export(cid, f)
    cid2, _n, _l = chores.import_file(f)
    assert chores.load(cid2)["start"] == "here"
    d = chores.load(cid)
    g = Game()
    assert "open that first" in chores.here_problem(d, g.elements())
    g.at = "box"
    assert chores.here_problem(d, g.elements()) == ""
    d = chores.edit(cid, "start", None, "home")
    assert not d["tried"] and d.get("start") != "here"
    chores.delete(cid)
    chores.delete(cid2)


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
