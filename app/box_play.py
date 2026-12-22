"""Box events farm, "Play stages on auto": a stage is played instead of skipped with skip
tickets. From its team screen: Go -> the battle on auto -> the results screen (its shards read) ->
Try Again! while attempts are left today -> End Quest, back to the event's list or map.

The loop is the Daily page's (DailyFarm.play, unchanged): BoxPlayer is a DailyFarm that talks to
the game through the box farm (one mod connection, one fake in the tests), reads each results
screen's drops before it is left, and stops the farm when a battle is lost.

A lost battle: the game asks whether to continue for Gems. Nothing on that screen is ever pressed
(its buttons haven't been read yet, and one of them spends Gems): the farm logs what it sees,
says so in red and stops, so the party can be changed. You give up the battle in the game.
"""
import re

import daily_farm
import event_scan
import genesis_farm
import item_goal
import notify
from party import KEEP

# what a lost battle shows (the Continue-for-Gems question, then the "Quest Failed" screen):
# texts, matched whole (case ignored), and parts of an object's name. Only looked for while the
# battle (or a screen the play loop doesn't know) is up.
LOST_TEXTS = ("give up", "retire", "retreat", "continue", "continue?", "quest failed",
              "quest failed!", "defeat", "game over", "諦める", "あきらめる", "リタイア", "コンティニュー",
              "クエスト失敗", "敗北")
LOST_NAMES = ("Continue", "Retire", "GiveUp", "Giveup", "GameOver", "Gameover", "Defeat",
              "QuestFailed", "QuestFail", "BattleLose", "Lose(Clone)")
# the Quest Missions panel after an event battle (seen 2026-12-12, Zechs's archive event): it sits
# inside the battle screen (BattleUI/BattleResult/.../MissionDetail_large) and is left with its
# "Next" button, not the Daily stages' CloseMissionDetail
MISSIONS_NEXT = ("MissionDetail", "/Button")
SHARD_RE = re.compile(r"^(.+?)(?:'s|’s)?\s+Soul Shard$")
DROP_TRIES = 12      # looks for the results screen's drop list, DROP_GAP s apart
DROP_GAP = 0.5


Moved, BattleLost = genesis_farm.Moved, genesis_farm.BattleLost   # one class each, shared


def lost_screen(els):
    """What shows the battle was lost, among the elements on top: its text or object name, or
    "" when nothing does."""
    for e in els:
        if not e.get("top"):
            continue
        t = event_scan.clean(e.get("text") or "").lower()
        if t in LOST_TEXTS:
            return f"'{event_scan.clean(e['text'])}'"
        name = next((n for n in LOST_NAMES if n in e.get("path", "")), None)
        if name:
            return name
    return ""


def missions_next(els):
    """The Next button of the Quest Missions panel an event battle ends with, or None."""
    return next((e for e in els if e.get("top") and e.get("on") and MISSIONS_NEXT[0] in e["path"]
                 and e["path"].endswith(MISSIONS_NEXT[1])), None)


def shards_of(drops):
    """{unit: shards} from a results screen's drops (item_goal.parse_drops)."""
    out = {}
    for d in drops or ():
        m = SHARD_RE.match(d.get("name") or "")
        if m:
            n = d.get("got") if d.get("got") is not None else 1
            out[m.group(1)] = out.get(m.group(1), 0) + n
    return out


class BoxPlayer(daily_farm.DailyFarm):
    NOTICE_LOST = False    # state() below does
    """DailyFarm.play for the box farm: the game is reached through `farm` (its send / list /
    tap / sleep), so the mod is asked by one client and the tests fake one farm."""

    def __init__(self, farm):
        self.farm = farm
        super().__init__(log=farm.log, stop=farm.stop, pause=farm.pause, status=farm.status,
                         leaves=farm.leaves, use_leaves=True, go_home=False,
                         restore_party=False)
        self.stage_name = ""
        self.back_here = lambda: False   # the event's list / map the stage was opened from
        self.got, self.counted_at = {}, None

    # ---------- the game, through the box farm ----------
    def send(self, cmd, timeout=8.0):
        return self.farm.send(cmd, timeout)

    def elements(self, usable=False):
        return self.farm.elements(usable)

    def tap(self, p):
        return self.farm.tap(p)

    def sleep(self, s):
        return self.farm.sleep(s)

    def on_stage_list(self):
        return self.back_here()

    def on_chapter_list(self):
        return False

    # ---------- the play loop's screens ----------
    def state(self):
        st, els = super().state()
        if st in ("battle", "other"):
            seen = lost_screen(els)
            if seen:
                self.lost(seen, els)
            nxt = missions_next(els)
            if nxt:   # Quest Missions with "Next": pressed here, the loop carries on
                self.press(nxt, "Quest Missions' Next")
                self.gone(nxt, 3)
                return "other", els
        return st, els

    def lost(self, seen, els):
        buttons = [e["path"].split("/")[-1] + (f" '{event_scan.clean(e['text'])}'"
                                               if e.get("text") else "")
                   for e in els if e.get("top") and e.get("on")]
        self.say(f"  (lost-battle screen: {seen}; buttons: {', '.join(buttons[:12])})", "muted")
        notify.notify("TACMonkey stopped", f"{self.stage_name}: the party lost on auto")
        raise BattleLost(self.stage_name,
                         f"{self.stage_name}: the party lost the battle on auto - the box farm "
                         "stopped. Give up the battle in the game (never Continue: it costs "
                         "Gems), then change the party or play it by hand")

    PLAY_SCREENS = ("team", "battle", "result", "missions", "expskip", "apwindow", "shop",
                    "popup", "confirm")

    def on_result(self, els):
        self.count_run()

    def after_pause(self):
        # a screen between two (loading, the results still animating) gets a few seconds
        if not self.wait_for(lambda: self.state()[0] in self.PLAY_SCREENS, 6):
            raise Moved(f"{self.stage_name}: after the pause the game is on another screen "
                        "- opening the stage again")

    def press_end(self, els, end, what):
        if end == daily_farm.RETRY_END:
            self.count_run()
        super().press_end(els, end, what)

    def leave_result(self, els):
        self.count_run()
        super().leave_result(els)

    # ---------- shards ----------
    def count_run(self):
        """The open results screen's shards, added once per run (Try Again! may be pressed
        more than once on one results screen)."""
        if self.counted_at == self.done_runs:
            return
        self.counted_at = self.done_runs
        got = self.read_shards()
        if got is None:
            self.say(f"  {self.stage_name}: its results screen's drops couldn't be read - "
                     "shards not counted", "bad")
            return
        for u, n in got.items():
            self.got[u] = self.got.get(u, 0) + n
        if got:
            self.log(f"  {self.stage_name}: " + ", ".join(f"{u} x{n}" for u, n in got.items()))

    def read_shards(self):
        """{unit: shards} on the results screen, or None if its drop list never showed. Read
        twice a moment apart once it shows (its entries fill in), the later read kept."""
        drops = None
        for _ in range(DROP_TRIES):
            reply = self.send(f"itemsof {item_goal.DROP_LIST}", timeout=6.0)
            if reply and reply.startswith("ok"):
                drops = item_goal.parse_drops(reply)
                break
            self.sleep(DROP_GAP)
        if drops is None:
            return None
        self.sleep(DROP_GAP)
        reply = self.send(f"itemsof {item_goal.DROP_LIST}", timeout=6.0)
        again = item_goal.parse_drops(reply) if reply and reply.startswith("ok") else []
        return shards_of(again if len(again) >= len(drops) else drops)

    # ---------- one stage ----------
    def play_stage(self, name, runs, back_here, party=KEEP):
        """From the stage's team screen: `runs` runs on auto. Returns ({unit: shards}, runs
        played). Raises BattleLost, Stop, LeafLimit, or RuntimeError (stuck)."""
        f = self.farm
        self.stage_name, self.back_here = name, back_here
        self.got, self.counted_at, self.done_runs = {}, None, 0
        self.lag, self.leaves_used, self.leaves_left = f.lag, f.leaves_used, f.leaves_left
        self.mini_used = f.mini_used
        self.log(f"  {name}: playing {runs}x on auto")
        # 2.7: a stage can have its own party. The choice is one setting in the game, so a stage
        # after it that keeps "the party the game has" gets the one from before the first switch
        memo = f.party_memo
        if (party or KEEP) == KEEP:
            party = memo.get("first") or KEEP
        elif not memo.get("first"):
            memo["first"] = self.party_now()   # None on a stage with a fixed party: next time
        try:
            self.play(name, runs, party or KEEP)
        finally:
            f.lag = max(f.lag, self.lag)
            f.leaves_used, f.leaves_left, f.mini_used = self.leaves_used, self.leaves_left, self.mini_used
        return dict(self.got), self.done_runs
