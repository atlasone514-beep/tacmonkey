"""Tests of spending owned Archive Accesses on a locked Event Archives event (map_scan.unlock_free,
box_farm.ArchiveSpend) with a pretend dialog: no game, no mod, nothing spent.

    python tests/archive_spend_test.py
"""
import json
import os
import pathlib
import sys
import tempfile
import traceback

DATA = pathlib.Path(tempfile.mkdtemp(prefix="tacmonkey_arch_"))
os.environ["TACMONKEY_DATA"] = str(DATA)   # before app_config is imported
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "app"))

import box_farm  # noqa: E402
import map_scan  # noqa: E402

POP = "Canvas/QuestArchiveOpenPopup(Clone)/window"
FREE = "Unlock the selected Quest for 24 hour(s)? / Free once per day! Opening other Quests will cost items."
# as the game showed them on 2026-12-19: the dialog, and the archive screen behind it
PAID = ('Spend <color="#FFF080">1</color> <color="#FFF080">Archive Access</color> to unlock quest '
        'for 24h.')
SAID = "Spend 1 Archive Access to unlock quest for 24h. | ＯＫ | Cancel | Confirm Unlock"
SCREEN = ("Available at: | L21h | Spend Archive Access to unlock | Flowers Bloom at Dawn | "
          "Encounter Event | Gear Event | Boss Battle Quest | Back | Help | Owned | 12")


def el(path):
    return {"path": path, "top": True, "on": True, "x": 0.5, "y": 0.5}


class Game:
    """One locked entry: its button opens the dialog (text), OK opens the event."""

    def __init__(self, text, iname="OR_ZECHS", said=SAID, screen=SCREEN, after=None, closing=0):
        self.text, self.iname, self.after = text, iname, after
        self.texts = {"QuestArchiveOpenPopup(Clone)": said, "EventQuestLibrary(Clone)": screen}
        self.closing, self.state, self.pressed = closing, "list", []

    def elements(self):
        if self.state == "dialog":
            return [el(POP + "/btn_ok"), el(POP + "/btn_cancel")]
        if self.state == "closing":   # the dialog is still there for a moment after OK
            self.closing -= 1
            if self.closing < 0:
                self.state = "after" if self.after else "open"
            else:
                return [el(POP + "/btn_ok"), el(POP + "/btn_cancel")]
        if self.state == "after":
            return [el(p) for p in self.after]
        if self.state == "open":
            return [el("list/Node_3/btn_opened")]
        return [el("list/Node_3/btn_open")]

    def press(self, e, what="button"):
        self.pressed.append((e["path"].rsplit("/", 1)[-1], what))
        if self.state == "list":
            self.state = "dialog"
        elif self.state == "dialog":
            self.state = "closing" if e["path"].endswith("/btn_ok") else "list"
        elif self.state == "after":
            self.state = "open" if "ok" in e["path"].lower() else "list"
        elif self.state == "closing":
            raise AssertionError("pressed the dialog again while it was closing")

    def inspect(self, p):
        if p == map_scan.UNLOCK_TITLE:
            return f"ok ||| pop :: X{{mChapter<iname={self.iname},name=Zechs,expr=>}}"
        return f"ok ||| t :: LText{{mCurrentText={self.text}}}"

    def send(self, cmd, timeout=8.0):
        said = self.texts[cmd.removeprefix("texts ")]
        return "err unknown command" if said is None else "ok " + json.dumps(said)

    def wait_for(self, fn, timeout=12.0, every=0):
        return next((r for r in (fn() for _ in range(3)) if r), None)

    def sleep(self, s):
        pass


def unlock(g, most=2, free_on=True, spend=True, name="Zechs"):
    logs = []
    ms = map_scan.MapScanner(g, logs.append)
    ms.event, ms.free_unlock = "ADVANCE_ZECHS", free_on
    ms.spend = box_farm.ArchiveSpend(most) if spend else None
    got = ms.unlock_free(el("list/Node_3/btn_open"), name, "Node_3")
    return got, ms, "\n".join(logs)


def clean():
    box_farm.SPENT_FILE.unlink(missing_ok=True)


def used():
    return box_farm.ArchiveSpend(99).used()


def t_off_never_spends():
    clean()
    got, ms, log = unlock(Game(PAID), spend=False)
    assert got == "locked" and used() == 0 and "never spends items" in ms.unlock_note, \
        ms.unlock_note   # not "the mod can't read the cost"


def t_free_first_then_owned():
    clean()
    got, _, log = unlock(Game(FREE))
    assert got == "unlocked" and used() == 0 and "free unlock" in log, log
    got, _, log = unlock(Game(PAID))
    assert got == "unlocked" and used() == 1, log
    assert "1 Archive Access (1 of 2 spent today, 11 left)" in log, log


def t_stops_at_the_days_limit():
    clean()
    for n in ("A", "B"):
        assert unlock(Game(PAID), name=n)[0] == "unlocked"
    g = Game(PAID)
    got, ms, _ = unlock(g, name="C")
    assert got == "locked" and g.pressed[-1][0] == "btn_cancel" and used() == 2
    assert "limit of 2 Archive Accesses a day is reached" in ms.unlock_note, ms.unlock_note
    assert unlock(Game(PAID), most=0, name="D")[0] == "locked"


def t_never_twice_for_one_event():
    clean()
    assert unlock(Game(PAID), most=5)[0] == "unlocked"
    got, ms, _ = unlock(Game(PAID), most=5)
    assert got == "locked" and used() == 1 and "already spent on it" in ms.unlock_note


def t_unit_rule_and_free_switch_hold():
    """free_unlock is off for an event whose main unit isn't ticked (or with the page's switch
    off): nothing is spent there either."""
    clean()
    assert unlock(Game(PAID), free_on=False)[0] == "locked" and used() == 0


def t_another_event_is_cancelled():
    clean()
    assert unlock(Game(PAID, iname="OR_QILIN"))[0] == "other" and used() == 0


def t_event_ids():
    for said in ("OR_ADVANCE_BUTAI_01", "AR_ADVANCE_BUTAI_01", "OR_BUTAI_01", "ADVANCE_BUTAI_01"):
        assert map_scan.same_event(said, "ADVANCE_BUTAI_01"), said
    for said in ("OR_ADVANCE_BUTAI_02", "AR_ADVANCE_REN_CC", "", None):
        assert not map_scan.same_event(said, "ADVANCE_BUTAI_01"), said


def t_unclear_dialogs_are_cancelled():
    clean()
    none = SCREEN.replace("| 12", "| 0")
    for text, said, screen, why in (
            (PAID, SAID, none, "no Archive Access left"),
            (PAID.replace(">1<", ">2<"), SAID, SCREEN, "costs 2 Archive Accesses"),
            (PAID.replace(">1<", ">10<"), SAID, SCREEN, "costs 10 Archive Accesses"),
            (PAID, "Use 50 Gems", SCREEN, "gems"),
            ("Spend 50 Gems to unlock quest for 24h.", SAID, SCREEN, "gems"),
            ("Spend 1 Gold Key to unlock quest for 24h.", SAID, SCREEN, "couldn't read that it costs"),
            (PAID, SAID, SCREEN.replace("| 12", ""), "couldn't read how many"),
            (PAID, SAID, "", "couldn't read how many"),
            (PAID, None, None, "couldn't read how many")):     # a mod without "texts"
        g = Game(text, said=said, screen=screen)
        got, ms, log = unlock(g)
        assert got == "locked" and used() == 0 and why in ms.unlock_note, (text, ms.unlock_note)
        assert g.pressed[-1][0] == "btn_cancel", g.pressed
    assert "the unlock says:" in log, log   # what it said is kept, to learn from


def t_owned_count():
    assert map_scan.owned_count(SCREEN) == 12
    assert map_scan.owned_count("Help | Owned | 1,204") == 1204
    assert map_scan.owned_count("Owned | 3 | Back") == 3
    # an event's own name, or the dialog's hidden placeholder, is never taken for it
    for other in ("", "× | 1 | 150", "The Owned | Back", "Owned | 21h", "Owned | Back | 5"):
        assert map_scan.owned_count(other) is None, other


def t_after_ok():
    clean()
    g = Game(PAID, closing=2, after=["Canvas/Win_Btn_Decide"])   # slow close, then "opened" + OK
    g.after = ["Canvas/Notice/btn_ok"]
    assert unlock(g)[0] == "unlocked" and g.pressed[-1] == ("btn_ok", "OK")
    clean()
    g = Game(PAID, after=["Canvas/Shop/btn_ok", "Canvas/Shop/btn_cancel"])   # asks for more: no
    got, ms, _ = unlock(g)
    assert got == "locked" and g.pressed[-1][0] == "btn_cancel" and "something more" in ms.unlock_note


def t_count_file():
    clean()
    s = box_farm.ArchiveSpend(3)
    assert s.take("A") and s.used() == 1 and box_farm.ArchiveSpend(3).left() == 2   # kept on disk
    box_farm.SPENT_FILE.write_text('{"day": "2020-01-01", "names": ["A", "B", "C"]}')
    assert s.left() == 3                                # a new day
    box_farm.SPENT_FILE.write_text("{broken")
    assert s.left() == 0 and not s.take("B")            # today's count unknown: nothing spent
    os.utime(box_farm.SPENT_FILE, (1e9, 1e9))
    assert s.left() == 3                                # an old broken file doesn't block for good
    real, box_farm.SPENT_FILE = box_farm.SPENT_FILE, DATA / "no_such_folder" / "x.json"
    try:
        g = Game(PAID)
        got, ms, _ = unlock(g)
        assert got == "locked" and g.pressed[-1][0] == "btn_cancel" and "couldn't be saved" in ms.unlock_note
    finally:
        box_farm.SPENT_FILE = real


def main():
    tests = [(n, f) for n, f in globals().items() if n.startswith("t_")]
    bad = 0
    for n, f in tests:
        try:
            f()
            print("ok  ", n)
        except Exception:
            bad += 1
            print("FAIL", n)
            traceback.print_exc()
    print(f"{len(tests) - bad} of {len(tests)} passed")
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
