"""Daily run (1.8.1): each ticked once-a-day stage until today's attempts are used, with a party
picked for it.

The stages sit in Quest > Event > Daily Quests (five) and Quest > Event > Event Quest (two); both
are the same game screen (EventQuestSelector), so a stage is found by its chapter id in either
list. Each chapter holds one stage row, "[1/Day] Treasure Chamber ... Available 0/1": used/limit.
A run, from that row: tap it -> team screen (the party is switched there when the row asks for
one) -> Go -> the battle plays on auto -> Quest Missions / EXP -> result screen -> Try Again!
while attempts are left, else back to the list and the next stage.

The party is ONE choice shared by every stage (tested 2026-11-30): the game saves it the moment
it's tapped, even without Go. So it's checked on every team screen, and at the end put back to
the one the game had when the run started (when "put my party back" is on).
"""
import re
import time

import app_config
import event_scan
from event_scan import QUEST_LIST
from genesis_farm import LeafLimit, Stop
from party import KEEP
from vcr_farm import VcrFarm, GO_END, RETRY_END, EMPTY

# (chapter id, list, name in the game, Japanese banner name, AP, per day) - read 2026-11-30;
# per day is only used until the game's row is read, and the row's "[N/Day]" always wins
# (Treasure Chamber: reported as 3/day on 2026-12-04; this account's row says [1/Day])
STAGES = (
    ("quest_ev_rune_personal_get_mon_01", "daily", "Seal Named Material Acquisition Quest",
     "刻印銘名 素材獲得クエスト", 10, 1),
    ("quest_material_super_01", "daily", "Treasure Chamber", "財宝の間", 30, 1),
    ("quest_uexp_super_cp_02", "daily", "Road to the Top", "頂点への道", 50, 1),
    ("quest_ev_vision_clear_cp_14", "daily", "Super Vision Clear Quest",
     "超ビジョンクリアクエスト", 10, 1),
    ("quest_ev_vision_clear_cp_16", "daily", "Vision Clear Quest", "ビジョンクリアクエスト", 10, 3),
    ("quest_ev_rune_cyclops_cp_05", "event", "Cyclops' Truth Seal Enhancement Workshop",
     "サイクロプスの真理刻印 強化工房", 10, 1),
    ("quest_ev_runeenh_get_cp_01", "event", "Seal Enhancement Quest", "刻印強化石 獲得クエスト",
     10, 1),
)
NOTES = {"quest_uexp_super_cp_02": "units Lv95+"}


def builtin_specs():
    """The 7 stages as specs: {"key", "id", "list", "title", "name", "jp", "ap", "per_day"}."""
    return [{"key": sid, "id": sid, "list": kind, "title": name, "name": name, "jp": jp,
             "ap": ap, "per_day": per_day, "note": NOTES.get(sid, "")}
            for sid, kind, name, jp, ap, per_day in STAGES]


def custom_spec(found):
    """A stage the user added (from add_open): its key is chapter id + the stage's title."""
    return {"key": f"{found['id']}|{found['title']}", "id": found["id"],
            "list": found.get("list"), "title": found["title"], "name": found["title"],
            "jp": "", "ap": found.get("ap"), "per_day": found.get("per_day"), "custom": True,
            "note": ""}


def norm(t):
    return re.sub(r"\s+", " ", event_scan.clean(t or "")).strip().lower()


# Quest > Event > (button2 Event Quest | button3 Daily Quests)
LIST_BUTTON = {"event": "QuestList/event/button2/image", "daily": "QuestList/event/button3/image"}
ROW_PART = QUEST_LIST + "/contents/viewport/list/"
TEAM_BACK_END = "main/w/LB_Buttons/back"
# result screen: ways back to the list (the first that shows is pressed; Try Again! never).
# Seen 2026-11-30: btn_owaru "End Quest", btn_retry "Try Again!", btn_upload_team "Share Clear Data"
LEAVE_ENDS = ("/btn_owaru", "/btn_questlist", "/btn_quest", "/btn_next", "/btn_ok",
              "/btn_back", "/btn_close", "/btn_end")
LEAVE_TEXTS = ("Quest List", "Return", "Back", "Next", "OK", "ＯＫ", "End Quest")
STUCK = 180
BATTLE_MAX = 30 * 60


def parse_row(text):
    """A limited stage row -> {"title", "ap", "used", "limit"} (missing parts left out).

    The mod's row text drops repeats, so "3/3 stars · Available 0/1" reads
    "3 | / | Available | 0 | 1 | [1/Day] | Name | 10". The limit is taken from "[N/Day]"; "used"
    is the number after "Available". When that number is missing (it repeated one shown before),
    it's one of the earlier numbers - the highest that fits (never more than the limit), so a
    stage is only ever taken as done, never run past its limit. A row without "[N/Day]" takes
    its limit from "Available x/y" when both numbers are there."""
    parts = [event_scan.clean(p) for p in text.split("|")]
    out = {}
    lim = next((m for m in (re.match(r"\[(\d+)/Day", p) for p in parts) if m), None)
    if lim:
        out["limit"] = int(lim.group(1))
    titles = [p for p in parts if p and not p.isdigit() and p not in ("/", "Available")
              and not p.startswith("[")]
    if titles:
        out["title"] = titles[0]
    if "Available" not in parts:
        return out
    i = parts.index("Available")
    before = [int(p) for p in parts[:i] if p.isdigit()]
    after = []
    for p in parts[i + 1:]:
        if not p.isdigit():
            break
        after.append(int(p))
    rest = [int(p) for p in parts[i + 1 + len(after):] if p.isdigit()]
    if rest:
        out["ap"] = rest[-1]
    n = out.get("limit")
    if n is None:
        if after:
            out["used"] = after[0]
        if len(after) >= 2 and after[1] > 0:
            out["limit"] = after[1]
        return out
    if len(after) >= 2:
        out["used"] = after[0]
    elif len(after) == 1 and after[0] != n:
        out["used"] = after[0]
    else:   # "used" repeated an earlier number (or is the limit itself)
        fits = [v for v in before + after if v <= n]
        out["used"] = max(fits) if fits else n
    return out


def row_info(text):
    """Any stage row: a once-a-day one ("Available x/y", "[N/Day]") or a plain one."""
    if "Available" in text or "/Day" in text:
        return parse_row(text)
    info = event_scan.parse_quest_text(text)
    if "max" in info:
        info["limit"] = info.pop("max")
    return info


class DailyFarm(VcrFarm):
    """rows: stage specs (builtin_specs / custom_spec) with "party", in run order - only the
    ticked ones. on_counts({key: (used, limit)}) and on_parties([names]) report what was read."""

    def __init__(self, rows=(), go_home=True, restore_party=True, on_counts=None, on_scan=None,
                 **kw):
        super().__init__(**kw)
        self.rows = [r for r in rows if r.get("id") and r.get("title")]
        self.go_home = go_home
        self.restore_party = restore_party
        self.on_counts = on_counts or (lambda c: None)
        self.on_scan = on_scan or (lambda found: None)
        self.scanner = event_scan.EventScanner(log=self.log, stop=self.stop)
        self.counts = {}
        self.done_runs = 0
        self.result_buttons_logged = False
        self.party_stage = None   # the last stage seen with a party button

    # ---------- lists and stages ----------
    def on_chapter_list(self):
        return self.scanner.on_event_list()

    def on_stage_list(self):
        return self.scanner.on_quest_list()

    def go_list(self, kind):
        """To Daily Quests or Event Quest (they're the same screen, so it always goes through
        Quest > Event and presses the list's button)."""
        nav = self.navigator
        nav.go("quests: event")
        if not nav.forward([LIST_BUTTON[kind]]):
            raise RuntimeError(f"couldn't open the {kind} list")
        if not self.wait_for(self.on_chapter_list, 10):
            raise RuntimeError(f"the {kind} list didn't open")
        self.sleep(0.5)

    def stage_rows(self):
        """The stage rows on screen (the open chapter's list)."""
        return [e for e in self.elements() if e["top"] and ROW_PART in e["path"]
                and e["path"].endswith("(Clone)") and e["text"]]

    def find_row(self, title):
        """The open chapter's row titled `title`, scrolled into view (most chapters have one)."""
        want = norm(title)
        for step in range(11):
            rows = self.stage_rows()
            hit = next((r for r in rows if norm(row_info(r["text"]).get("title")) == want
                        and 0.2 < r["y"] < 0.92), None)
            if hit:
                return hit
            if step == 0 and len(rows) <= 1 and \
                    not self.scanner.find(QUEST_LIST + "/contents/Down"):
                return None   # one row and it isn't this one
            self.scanner.scroll_list(QUEST_LIST, 1 - step / 10)
        return None

    def open_stage(self, spec):
        """Open the stage's chapter from wherever the game is: its stage row."""
        lists = [spec["list"]] if spec.get("list") in LIST_BUTTON else []
        lists += [k for k in ("daily", "event") if k not in lists]
        if self.on_stage_list():
            self.scanner.back_to_event_list()
        # the list already open first (Daily Quests and Event Quest look alike), then its own
        # list, then the other one
        tries = ([None] if self.on_chapter_list() else []) + lists
        for kind in tries:
            if self.on_stage_list():
                self.scanner.back_to_event_list()
            if kind:
                self.go_list(kind)
            try:
                self.scanner.open_event(spec["id"])
            except RuntimeError as e:
                if "not in the event list" in str(e):
                    continue   # the other list was open, or it's gone
                raise
            self.wait_for(self.stage_rows, 8)
            row = self.find_row(spec["title"])
            if row:
                return row
            raise RuntimeError(f"{spec['name']}: its chapter is there, but not this stage")
        raise RuntimeError(f"{spec['name']}: not in Daily Quests or Event Quest (has it ended?)")

    def read_count(self, spec, row=None):
        row = row or self.open_stage(spec)
        info = row_info(row["text"])
        limit = info.get("limit") or spec.get("per_day")
        used = info.get("used", 0) if limit else 0
        self.counts[spec["key"]] = (used, limit)
        self.on_counts(dict(self.counts))
        return used, limit, row

    def leave_to_list(self):
        if self.on_stage_list():
            self.scanner.back_to_event_list()

    # ---------- adding stages ----------
    def open_rows(self):
        """The open chapter's stages: [{"title", "ap", "per_day"}] (scrolled through)."""
        out = []
        for q in self.scanner.list_quests():
            info = row_info(q["text"])
            if info.get("title"):
                out.append({"title": info["title"], "ap": info.get("ap"),
                            "per_day": info.get("limit")})
        return out

    def add_open(self):
        """Read-only: the stages of the chapter open in the game (its stage list), for the user
        to add. The chapter's id isn't on its own screen, so the farm backs out to the list and
        opens the banners showing there (2-3) until one has the same stages. No team screen, no
        Go. on_scan gets [{"id", "list", "title", "ap", "per_day"}]."""
        try:
            if not self.on_stage_list():
                raise RuntimeError("open the stage's list in the game first (Quest > Event > "
                                   "Daily Quests or Event Quest > its banner)")
            rows = self.open_rows()
            if not rows:
                raise RuntimeError("no stages on the open screen")
            titles = [norm(r["title"]) for r in rows]
            self.log("Open stage" + ("s" if len(rows) > 1 else "") + ": "
                     + ", ".join(r["title"] for r in rows))
            self.scanner.back_to_event_list()
            self.sleep(0.5)
            seen = sorted(self.scanner.visible_events().items(), key=lambda kv: kv[1]["y"])
            for cid, _ in seen:
                self.scanner.open_event(cid)
                self.wait_for(self.stage_rows, 6)
                here = [norm(row_info(r["text"]).get("title")) for r in self.stage_rows()]
                if here and here[0] == titles[0]:
                    self.log(f"  It's in the banner {cid}")
                    self.on_scan([{"id": cid, "list": None, **r} for r in rows])
                    return "Read."
                self.scanner.back_to_event_list()
            raise RuntimeError("couldn't tell which banner it's in - open the stage's list "
                               "straight from the banner list and try again")
        except Stop:
            return "Stopped."

    # ---------- one stage ----------
    def stage(self, spec):
        name, ap = spec["name"], spec.get("ap") or "?"
        used, limit, row = self.read_count(spec)
        if limit and used >= limit:
            self.log(f"{name}: already done today ({used}/{limit})")
            return
        left = limit - used if limit else 1   # no daily limit: one run per Daily run
        self.log(f"{name}: {left} run{'s' * (left != 1)}"
                 + (f" ({used}/{limit} done" if limit else " (no daily limit")
                 + f", {ap} AP each)")
        self.press(row, name)
        self.fixed_noted = False
        if not self.wait_for(lambda: self.state()[0] == "team", 10):
            # a popup over the way (Peddler Shop, Level Up, a notice): close it, look again
            self.close_popups()
            if not self.wait_for(lambda: self.state()[0] == "team", 6):
                raise RuntimeError(f"{name}: its team screen didn't open (out of attempts?)")
        if self.party_button():   # none: a fixed party (Road to the Top)
            self.party_stage = spec   # where the party can be put back at the end
            if self.first_party is None:
                self.first_party = self.party_now()
            if not self.parties:
                self.read_parties()
        self.play(name, left, spec.get("party"))
        if limit:
            self.counts[spec["key"]] = (limit, limit)
            self.on_counts(dict(self.counts))

    def play(self, name, runs, party):
        """From the team screen: `runs` runs (Try Again! between them), then back to the list."""
        done = 0
        last, since, nudged, read_at = None, time.time(), False, None
        while True:
            state, els = self.state()
            if state != last:
                last, since, nudged = state, time.time(), False
            stuck_for = time.time() - since
            if state == "battle":
                if stuck_for > BATTLE_MAX:
                    raise RuntimeError("the battle has been going for 30 minutes - is auto on?")
                self.sleep(2.0)
                continue
            if stuck_for > STUCK:
                raise RuntimeError(f"stuck on the same screen ({state}) for {STUCK // 60} minutes")
            if state == "team":
                self.wait_if_paused()
                self.set_party(party)
                self.status(f"{name}: run {done + 1} of {runs}")
                self.press_end(self.state()[1], GO_END, "Go")
                self.wait_for(lambda: self.state()[0] != "team", 10)
            elif state == "apwindow":
                self.refill()
                self.sleep(1.0)
            elif state in ("missions", "expskip"):
                self.tap(EMPTY)
                self.sleep(1.0)
            elif state == "shop":
                self.press_end(els, "/btn_cancel", "View Later")
                self.sleep(1.0)
            elif state == "popup":
                self.dismiss_popup(els)
            elif state == "confirm":
                self.confirm_open_slots(els)
            elif state == "result":
                if read_at != since:
                    read_at = since
                    done += 1
                    self.done_runs += 1
                    self.log(f"  {name}: run {done} of {runs} done")
                if done < runs:
                    self.wait_if_paused()
                    self.press_end(els, RETRY_END, "Try Again!")
                    self.wait_for(lambda: self.state()[0] != "result", 10)
                else:
                    self.leave_result(els)
                    return
            else:
                if stuck_for > 20 and not nudged:
                    nudged = True
                    self.nudge()
                self.sleep(1.0)

    def leave_result(self, els):
        """From the last result screen back to the stage list (any screen but the result)."""
        if not self.result_buttons_logged:   # what this screen offers, for the first live runs
            self.result_buttons_logged = True
            names = [f"{e['path'].split('/')[-1]}" + (f" '{e['text']}'" if e["text"] else "")
                     for e in els if e["on"] and not e["path"].startswith("SRPG_MAINMENU")]
            self.log("  (result screen buttons: " + ", ".join(names[:12]) + ")", )
        for _ in range(4):
            if self.dismiss_popup(els):   # e.g. Vision Clear Reward over the result screen
                els = self.state()[1]
            btn = next((e for e in els if e["on"] and e["path"].endswith(LEAVE_ENDS)
                        and not e["path"].endswith(RETRY_END)), None)
            btn = btn or next((e for e in els if e["on"] and event_scan.clean(e["text"]) in
                               LEAVE_TEXTS and not e["path"].endswith(RETRY_END)), None)
            if btn:
                self.press(btn, "leave the result")
            else:
                self.tap(EMPTY)
            if self.wait_for(lambda: self.state()[0] not in ("result", "missions", "expskip",
                                                            "popup"), 6):
                break
            els = self.state()[1]
        # whatever came up (the stage list, a popup, home): open_stage finds its way from there
        self.wait_for(lambda: self.on_stage_list() or self.on_chapter_list()
                      or self.navigator.where() is not None, 8)

    # ---------- the whole run ----------
    def read_all(self):
        """Read-only: today's count of every stage, opening each chapter and backing out (no team
        screen, no Go). The parties are read on the first team screen of a run."""
        try:
            for spec in self.rows:
                try:
                    used, limit, _ = self.read_count(spec)
                except RuntimeError as e:
                    self.log(f"  {e}")
                    continue
                self.log(f"  {spec['name']}: " + (f"{used}/{limit}" if limit
                                                   else "no daily limit"))
            self.leave_to_list()
            return "Read."
        except Stop:
            return "Stopped."

    def run(self):
        if not self.rows:
            return "Nothing ticked."
        total = sum((r.get("ap") or 0) * (r.get("per_day") or 1) for r in self.rows)
        self.log(f"Daily run: {len(self.rows)} stage{'s' * (len(self.rows) != 1)}, "
                 f"up to {total} AP" + ("" if self.use_leaves else " (no leaves)"))
        reason = "Finished."
        failed = []
        try:
            for r in self.rows:
                try:
                    self.stage(r)
                except RuntimeError as e:   # this stage went wrong: say so, go on to the next
                    failed.append(r["name"])
                    saved = app_config.log_error(f"Daily run: {r['name']}")
                    self.say(f"{r['name']}: {e} - skipped (details saved in {saved})", "bad")
                    self.recover()
        except Stop:
            reason = "Stopped."
        except LeafLimit as e:
            self.log(f"{e}.")
            reason = str(e)
        finally:
            if reason != "Stopped.":
                self.wrap_up()
        if failed:
            self.say(f"Daily run: {len(failed)} stage{'s' * (len(failed) != 1)} skipped - "
                     + ", ".join(failed), "bad")
        if reason == "Finished.":
            self.log(f"Daily run finished: {self.done_runs} run{'s' * (self.done_runs != 1)}.")
        else:
            self.log(f"Daily run stopped after {self.done_runs} run"
                     f"{'s' * (self.done_runs != 1)}.")
        return reason

    def recover(self):
        """After a stage failed: close what's in the way and get back to a list, or home, so
        the next stage starts from somewhere open_stage knows."""
        try:
            self.dismiss_popup()
            self.close_popups()
            if self.on_stage_list():
                self.scanner.back_to_event_list()
            elif not self.on_chapter_list():
                self.navigator.go("home")
        except RuntimeError as e:
            self.log(f"  (couldn't tidy up after it: {e})")

    def wrap_up(self):
        try:
            changed = self.party_set not in (None, self.first_party)
            if self.restore_party and self.first_party and self.rows and changed:
                self.put_party_back()
            self.leave_to_list()
            if self.go_home:
                self.navigator.go("home")
        except (RuntimeError, Stop) as e:
            self.log(f"  (couldn't finish tidying up: {e})")

    def put_party_back(self):
        """The party is shared by every stage: open the last stage's team screen and pick the
        one the game had at the start, then back out. A used-up stage still opens its team
        screen, just without Go (seen 2026-11-30), so the last stage always works - the last
        one with a party button (a fixed-party stage has none)."""
        spec = self.party_stage or self.rows[-1]
        row = self.open_stage(spec)
        self.press(row, spec["name"])
        if not self.wait_for(lambda: self.party_button() is not None, 8):
            self.log("  (couldn't open a team screen to put the party back)")
            self.close_popups()
            return
        self.sleep(0.5)
        if self.party_now() != self.first_party:
            self.set_party(self.first_party)
            self.log(f"  Party put back to {self.first_party}")
        back = self.find(path_end=TEAM_BACK_END)
        self.press(back, "Back")
        self.wait_for(lambda: self.team_el() is None, 6)


__all__ = ["DailyFarm", "STAGES", "builtin_specs", "custom_spec", "KEEP", "parse_row",
           "row_info", "LeafLimit", "Stop"]
