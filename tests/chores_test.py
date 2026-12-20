"""Tests of chores (app/chores.py): turning the mod's click notes into steps, saving them, and
playing them back on a pretend game (screens that change when tapped, a gift list that scrolls,
popups that say things). No game, no mod.

    python tests/chores_test.py
"""
import json
import os
import pathlib
import sys
import tempfile
import threading
import traceback

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
os.environ["TACMONKEY_DATA"] = tempfile.mkdtemp(prefix="tacmonkey_chores_")
sys.path.insert(0, str(APP))

import chores  # noqa: E402
import guard  # noqa: E402
from flow import FlowError  # noqa: E402
from mod_client import Stop  # noqa: E402

GIFT = "HomeBG/HomeBGUI/CanvasBoundsPanel/menu/gift"
BOX = "ModalCanvas/Mailbox2(Clone)/CanvasBoundsPanel/window"
ALL, CLOSE, LIST = BOX + "/btn_all", BOX + "/btn_close", BOX + "/list"
ROWBTN = "Mailbox2(Clone)/CanvasBoundsPanel/window/list/content/item(Clone)/btn_claim"
OK = "ModalCanvas/CommonDialog(Clone)/CanvasBoundsPanel/window/btn_ok"
BUY = "ModalCanvas/ShopBuyWindow(Clone)/window/btn_buy"


# ---------- recording ----------
def down(n, path, text="", row="", lst="", x=0.5, y=0.5):
    return {"n": n, "kind": "down", "path": path, "full": "Canvas/" + path, "text": text,
            "pic": "", "list": lst, "row": row, "x": x, "y": y}


def drag(n, lst, fy, y, x=0.4):
    return {"n": n, "kind": "drag", "list": lst, "x": x, "y": y, "fx": x, "fy": fy}


class Clicks:
    """A pretend mod_clicks: everything noted so far, and what's new since `after`."""

    def __init__(self, notes=()):
        self.notes = list(notes)

    def __call__(self, after=0):
        return [n for n in self.notes if n["n"] > after]


def t_records_presses_answers_and_leaves_out_the_rest():
    c = Clicks([down(1, "Title/UI/Play")])          # before recording: not part of the chore
    rec = chores.Recording(c)
    rec.start()
    c.notes += [down(2, GIFT, x=0.03, y=0.3),
                down(3, ROWBTN, "Claim", "Claim | Relief Selector×1pcs | 2026/12/06", LIST),
                drag(4, LIST, 0.6, 0.4),             # that press was the start of a scroll
                down(5, "", ""),                     # a tap on the background
                down(6, BUY, ""),                    # kept, but refused until allowed by hand
                down(7, ROWBTN, "Claim", "Claim | Relief Selector×1pcs | 2026/12/06", LIST,
                     y=0.7),
                down(8, OK, "OK"),
                down(9, CLOSE)]
    steps = rec.poll()
    assert [s["do"] for s in steps] == ["press", "scroll", "press", "press", "press", "press"], steps
    gift, _, buy, row, ok, close = steps
    assert buy["spends"] is True and not buy.get("allow") and not buy["answer"]
    assert chores.options_text(buy) == "needs your OK"
    assert gift["path"] == GIFT and not gift["answer"] and gift["x"] == 0.03
    assert row["row"].startswith("Claim | Relief") and row["list"] == LIST
    assert ok["answer"] is True and close["answer"] is False
    assert chores.describe(row) == "press Claim in the row 'Claim · Relief Selector×1pcs'", \
        chores.describe(row)
    assert chores.describe(ok) == "answer OK"
    skipped = rec.skipped_text()
    assert len(skipped) == 1 and "nothing pressable" in skipped[0], skipped
    assert rec.poll() == steps                       # nothing new: the same steps
    assert all("_n" not in s for s in steps)


def t_scrolls_kept_only_when_needed():
    c = Clicks()
    rec = chores.Recording(c)
    rec.start()
    c.notes += [down(1, GIFT), down(2, ROWBTN, lst=LIST), drag(3, LIST, 0.7, 0.5),
                down(4, ROWBTN, lst=LIST), drag(5, LIST, 0.7, 0.3),   # one scroll, where it ended
                down(6, CLOSE), down(7, ROWBTN, lst=LIST), drag(8, LIST, 0.3, 0.6)]
    steps = rec.poll()
    assert [s["do"] for s in steps] == ["press", "scroll", "press"], steps   # trailing one dropped
    assert steps[1]["to"] == 0.0 and steps[1]["y"] == 0.7, steps[1]    # dragged up: to the end
    assert rec.poll() is not None
    assert chores.Recording(lambda after=0: None).poll() is None       # the mod went away
    try:
        chores.Recording(lambda after=0: None).start()
        raise AssertionError("started without the mod")
    except chores.NoMod:
        pass


def t_row_names_and_keys():
    assert chores.row_key("Claim | Relief Selector×1pcs | 2026/12/06") == \
        chores.row_key("Claim | Relief Selector×3pcs | 2026/12/09")
    assert chores.row_key("Claim | Relief Selector×1pcs |") != chores.row_key("Claim | Gems×50 |")
    assert chores.popup_of(OK) == "CommonDialog(Clone)"
    assert chores.popup_of("Canvas/Dialog/window/btn_ok") == "Canvas"


def t_save_load_list_delete():
    steps = [{"do": "press", "path": GIFT, "text": "", "answer": False}]
    cid = chores.save("  Claim   gifts ", steps)
    d = chores.load(cid)
    assert d["name"] == "Claim gifts" and d["steps"] == steps and d["tried"] is False
    chores.mark_tried(cid)
    assert chores.load(cid)["tried"] is True
    chores.save("Claim gifts", steps + steps, cid)                   # re-saved: still tried
    assert chores.all_chores() == [{"id": cid, "name": "Claim gifts", "steps": 2, "tried": True,
                                   "here": False}]
    chores.delete(cid)
    assert chores.all_chores() == []
    try:
        chores.load("../../x")
        raise AssertionError("loaded a path")
    except ValueError:
        pass


def t_edits():
    s = lambda path, text="": {"do": "press", "path": path, "text": text, "answer": False}
    cid = chores.save("Quests", [s("HomeBG/quest/event"), s("Town/back", "Back"), s(CLOSE)],
                      tried=True)
    d = chores.edit(cid, "label", 0, "  Quests ")
    assert chores.describe(d["steps"][0]) == "press Quests" and d["tried"] is True   # still tried
    d = chores.edit(cid, "label", 0, "")
    assert chores.describe(d["steps"][0]) == "press event" and "name" not in d["steps"][0]
    d = chores.edit(cid, "rename", value="Quests and back")
    assert d["name"] == "Quests and back" and d["tried"] is True
    d = chores.edit(cid, "move", 2, -1)
    assert [x["path"] for x in d["steps"]] == ["HomeBG/quest/event", CLOSE, "Town/back"]
    assert d["tried"] is False                                   # plays differently: try again
    chores.mark_tried(cid)
    d = chores.edit(cid, "remove", 1)
    assert len(d["steps"]) == 2 and d["tried"] is False
    d = chores.edit(cid, "append", value=[s(GIFT)])
    assert d["steps"][-1]["path"] == GIFT and len(d["steps"]) == 3
    for op, i, v in [("move", 0, -1), ("move", 2, 1), ("remove", 9, None), ("label", "x", "a"),
                     ("rename", None, "  "), ("append", None, []), ("explode", 0, None)]:
        try:
            chores.edit(cid, op, i, v)
            raise AssertionError(f"{op} {i} {v} went through")
        except chores.EditError:
            pass
    one = chores.save("One", [s(GIFT)])
    try:
        chores.edit(one, "remove", 0)
        raise AssertionError("removed the only step")
    except chores.EditError:
        pass
    assert len(chores.load(one)["steps"]) == 1
    chores.delete(cid)
    chores.delete(one)


# ---------- playing ----------
def el(path, text, x, y):
    return {"path": path, "text": text, "x": x, "y": y, "top": True, "on": True}


class Game:
    """Home -> gift box (Claim all, Close, a list of 8 gifts showing 3) -> a popup."""

    def __init__(self, says="Claim all gifts?", gifts=8):
        self.at, self.says, self.top = "home", says, 0
        self.gifts = [f"Claim | Gift {chr(65 + i)}×1pcs | 2026/12/0{i + 1}" for i in range(gifts)]
        self.clock, self.lag = 0.0, 1.0
        self.stop = threading.Event()
        self.taps, self.sent, self.logs, self.claimed = [], [], [], []
        self.last = []

    def now(self):
        return self.clock

    def sleep(self, s):
        if self.stop.is_set():
            raise Stop()
        self.clock += s

    def log(self, m):
        self.logs.append(m)

    def rows(self):
        return [(self.gifts[i], el(ROWBTN, "Claim", 0.6, 0.3 + 0.1 * k))
                for k, i in enumerate(range(self.top, min(self.top + 3, len(self.gifts))))]

    def elements(self):
        self.clock += 0.02
        if self.at == "home":
            els = [el(GIFT, "", 0.03, 0.3)]
        elif self.at == "box":
            els = [el(ALL, "Claim All", 0.5, 0.9), el(CLOSE, "", 0.84, 0.06)] + \
                  [e for _, e in self.rows()]
        else:
            els = [el(OK, "OK", 0.5, 0.6)]
        self.last = els
        return els

    def tap(self, p):
        e = next(e for e in self.last if (e["x"], e["y"]) == tuple(p))
        self.taps.append(e["path"])
        if e["path"] == GIFT:
            self.at = "box"
        elif e["path"] == ALL:
            self.at = "pop"
        elif e["path"] == OK:
            self.at = "box"
        elif e["path"] == CLOSE:
            self.at = "home"
        elif e["path"] == ROWBTN:
            row = next(r for r, x in self.rows() if (x["x"], x["y"]) == tuple(p))
            self.claimed.append(row)

    def send(self, cmd):
        self.sent.append(cmd)
        word, *rest = cmd.split(" ", 1)
        if word == "texts":
            return "ok " + json.dumps(self.says) if self.at == "pop" and \
                rest == ["CommonDialog(Clone)"] else "notfound"
        if word == "rowat":
            x, y = (float(v) for v in rest[0].split())
            for row, e in self.rows():
                if abs(e["x"] - x) < 1e-3 and abs(e["y"] - y) < 1e-3:
                    return "ok " + json.dumps({"list": LIST, "row": row})
            return "notfound"
        if word == "scroll":
            v = float(rest[0].split()[2])
            self.top = round((1 - v) * (len(self.gifts) - 3))
            return "ok"
        return "err"


def press(path, text="", answer=False, row="", x=None, y=None):
    return {"do": "press", "path": path, "text": text, "answer": answer, "row": row,
            "list": LIST if row else "", "x": x, "y": y}


CLAIM_ALL = {"name": "Claim gifts",
             "steps": [press(GIFT, x=0.03, y=0.3), press(ALL, "Claim All"),
                       press(OK, "OK", answer=True), press(CLOSE)]}


def t_plays_claim_gifts():
    g = Game()
    assert chores.play(CLAIM_ALL, g, interrupts=[]).startswith("4. press close")
    assert g.taps == [GIFT, ALL, OK, CLOSE], g.taps
    assert "texts CommonDialog(Clone)" in g.sent          # read the popup before its OK
    assert any("answer OK" in m for m in g.logs), g.logs


def t_refuses_an_ok_that_costs_gems():
    g = Game(says="Spend 50 Gems to claim all?")
    try:
        chores.play(CLAIM_ALL, g, interrupts=[])
        raise AssertionError("pressed an OK that spends gems")
    except FlowError as e:
        assert e.kind == "refused" and "Gems" in str(e), e
    assert g.taps == [GIFT, ALL], g.taps
    g = Game(says=None)                                    # can't read it: not pressed either
    g.send = lambda cmd, _s=g.send: "notfound" if cmd.startswith("texts") else _s(cmd)
    try:
        chores.play(CLAIM_ALL, g, interrupts=[])
        raise AssertionError("pressed an OK it couldn't read")
    except FlowError as e:
        assert e.kind == "refused", e
    assert OK not in g.taps



def t_spends_zeni_but_never_gems():
    """2.5.2: a chore may spend anything but gems (the Soul Port's 60,000 Zeni replenish)."""
    for says in ("Replenish Alchemic Materia? | 60000 | Zeni | Max",
                 "Use 3 coins? | Spend items | Price 500"):
        g = Game(says=says)
        chores.play(CLAIM_ALL, g, interrupts=[])
        assert OK in g.taps, (says, g.taps)
    for says in ("Use 50 Gems to recover AP?", "ジェムを消費します", "幻晶石 x50"):
        g = Game(says=says)
        try:
            chores.play(CLAIM_ALL, g, interrupts=[])
            raise AssertionError(f"pressed OK on {says!r}")
        except FlowError as e:
            assert e.kind == "refused", e
        assert OK not in g.taps
    assert guard.spends_gems("Free Gem x1") == "Gem" and guard.spends_gems("Gemstone") == ""


def t_an_ok_recorded_elsewhere_is_still_refused():
    chore = {"name": "x", "steps": [press(GIFT), press(ALL, "Claim All"),
                                    press(OK, "OK", answer=False)]}    # not recorded as an answer
    g = Game()
    try:
        chores.play(chore, g, interrupts=[])
        raise AssertionError("pressed an OK that wasn't recorded as one")
    except FlowError as e:
        assert e.kind == "refused", e


def t_finds_a_row_by_scrolling():
    chore = {"name": "One gift", "steps": [
        press(GIFT), press(ROWBTN, "Claim", row="Claim | Gift G×5pcs | 2026/12/07", x=0.6, y=0.4),
        press(CLOSE)]}
    g = Game()
    chores.play(chore, g, interrupts=[])
    assert g.claimed == ["Claim | Gift G×1pcs | 2026/12/07"], g.claimed   # count/date may differ
    assert any(c.startswith("scroll ") for c in g.sent)
    chore["steps"][1]["row"] = "Claim | Gift Z×1pcs |"
    try:
        chores.play(chore, Game(), interrupts=[])
        raise AssertionError("pressed some other row")
    except FlowError as e:
        assert e.kind == "missing" and "Gift Z" in str(e), e


def t_first_try_asks_before_each_press():
    asked = []
    g = Game()
    chores.play(CLAIM_ALL, g, ask=lambda what, st: asked.append(what) or True, interrupts=[])
    assert asked == ["press gift", "press Claim All", "answer OK", "press close"], asked
    g = Game()
    try:
        chores.play(CLAIM_ALL, g, ask=lambda what, st: False, interrupts=[])
        raise AssertionError("pressed after a no")
    except Stop:
        pass
    assert g.taps == []


def t_guard_unlock_recover_use():
    for path, text in [("X(Clone)/btn_use", ""), ("Stamina(Clone)/w/Recover", "Recover"),
                       ("Archive(Clone)/btn_unlock", ""), ("Item(Clone)/x", "Use")]:
        e = {"path": path, "text": text}
        assert guard.refuse(e), path
        assert guard.refuse(e, (path,)) is None, path       # allowed by its exact path
    assert guard.refuse({"path": "Town/house", "text": "House"}) is None
    assert guard.costs_something("Use 1 Gem to recover AP?") == "Gem"
    assert guard.costs_something("消費ジェム 50") in ("ジェム", "消費")
    assert guard.costs_something("Claim all gifts?") == ""
    assert guard.costs_something("Receive the rewards?") == ""


def t_chore_file_is_checked_on_import():
    """A friend's file is checked as if just recorded: a Buy press kept but needing the player's
    OK (never allowed from the file), "answer" worked out again, unknown steps and fields
    dropped, saved untried."""
    import json
    import tempfile
    steps = [{"do": "press", "path": "menu/gift", "text": "", "answer": True, "evil": 1},
             {"do": "press", "path": "ModalCanvas/CommonDialog(Clone)/window/btn_ok", "text": "OK",
              "answer": False, "name": "Yes please"},
             {"do": "press", "path": "ModalCanvas/ShopBuyWindow(Clone)/window/btn_buy", "text": "Buy",
              "allow": True, "spends": False},
             {"do": "run", "cmd": "anything"}, "junk",
             {"do": "scroll", "list": "Mailbox2/window/list", "to": 0, "x": "a"}]
    f = pathlib.Path(tempfile.mkdtemp()) / "x.tacchore"
    f.write_text(json.dumps({"tacmonkey_chore": 1, "name": "Gifts", "steps": steps}), encoding="utf-8")
    cid, name, left = chores.import_file(f)
    d = chores.load(cid)
    assert name == "Gifts" and not d["tried"] and left == ["Buy (needs your OK before it plays)"], \
        (name, left)
    got = d["steps"]
    assert [s["do"] for s in got] == ["press", "press", "press", "scroll"], got
    assert got[0]["answer"] is False and "evil" not in got[0]
    assert got[1]["answer"] is True and got[1]["name"] == "Yes please"
    assert got[2]["spends"] is True and "allow" not in got[2]
    assert got[3]["to"] == 0.0 and got[3]["x"] is None
    for text in ("", "[]", json.dumps({"name": "x", "steps": []}),
                 json.dumps({"tacmonkey_chore": 1, "steps": [{"do": "run", "path": "a/btn_buy"}]})):
        f.write_text(text, encoding="utf-8")
        try:
            chores.import_file(f)
            raise AssertionError(f"imported {text!r}")
        except chores.ChoreFileError:
            pass
    f.write_bytes(b"{" + b" " * (chores.MAX_FILE + 10))
    try:
        chores.import_file(f)
        raise AssertionError("imported a huge file")
    except chores.ChoreFileError as e:
        assert "too big" in str(e)
    assert chores.file_name('a/b:c?') == "a b c.tacchore"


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
