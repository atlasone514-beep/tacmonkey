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
import daily_model
import engine
import event_scan
import flow as F
from event_scan import QUEST_LIST
from genesis_farm import LeafLimit, Stop
from party import KEEP
from vcr_farm import VcrFarm, GO_END, RETRY_END, EMPTY

# (chapter id, list, name in the game, Japanese banner name, AP, per day) - read 2026-11-30;
# per day is only used until the game's row is read: its "Available x/y" always wins (y is the
# limit). Road to the Top is 3/day (the row also says "[1/Day]", which isn't the limit).
STAGES = (
    ("quest_ev_rune_personal_get_mon_01", "daily", "Seal Named Material Acquisition Quest",
     "刻印銘名 素材獲得クエスト", 10, 1),
    ("quest_material_super_01", "daily", "Treasure Chamber", "財宝の間", 30, 1),
    ("quest_uexp_super_cp_02", "daily", "Road to the Top", "頂点への道", 50, 3),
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
    """A stage the user added (from the "+ Add stages" picker): its key is the banner's id + the
    stage's title (+ which one, when the banner repeats a title - daily_model.stage_key)."""
    nth = found.get("nth") or 1
    sub = found.get("sub") and daily_model.short_title(found["title"], found.get("banner") or
                                                       found["title"], found["sub"])
    name = found["title"] + (f" - {sub}" if sub else "")   # "Featuring Soul Shards - Bell Cranel"
    return {"key": daily_model.stage_key(found["id"], found["title"], nth), "id": found["id"],
            "list": found.get("list"), "title": found["title"], "name": name,
            "jp": "", "ap": found.get("ap"), "per_day": found.get("per_day"), "custom": True,
            "note": "", "nth": nth, "banner": found.get("banner") or "",
            **({"sub": found["sub"]} if found.get("sub") else {})}   # kept (2.1.3): it names the stage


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
OTHER_KEEP = 14 * 86400   # 2.4: a banner that opened some other screen is skipped this long
RESUME = 2 * 3600         # ... and a full scan cut off (Stop, an error) this recently picks up
#                           where it was: the banners it read are skipped
_open_scan = {}           # "at": when the full scan that hasn't finished yet started
BATTLE_MAX = 30 * 60


def parse_row(text):
    """A limited stage row -> {"title", "ap", "used", "limit", "options"} (missing parts left
    out).

    "Available x/y" is the count: x runs done today out of y (1.9.1 - Road to the Top shows
    "[1/Day]" next to "Available 0/3", and 3 is right). "[N/Day]" is only the limit when the row
    has no "Available".

    The mod's row text drops repeats, so "3/3 stars · Available 0/1" reads
    "3 | / | Available | 0 | 1 | [1/Day] | Name | 10". When y is missing it repeated a number
    shown before (or x itself): those are its "options", and read_count picks one with what it
    knows of the stage. When x is missing too, both repeated earlier numbers: the stage is taken
    as done, never run past its limit."""
    parts = [event_scan.clean(p) for p in text.split("|")]
    out = {}
    lim = next((m for m in (re.match(r"\[(\d+)/Day", p) for p in parts) if m), None)
    titles = [p for p in parts if p and not p.isdigit() and p not in ("/", "Available")
              and not p.startswith("[")]
    if titles:
        out["title"] = titles[0]
    if len(titles) >= 2 and titles[1] != titles[0]:
        # 2.5.3: "Featuring Soul Shards | Featuring Bell Cranel Soul Shards": the banner's
        # name, then the stage's own - the same as row_info's rows without "Available"
        out["sub"] = titles[1]
    if "Available" not in parts:
        if lim:
            out["limit"] = int(lim.group(1))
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
    if len(after) >= 2 and after[1] > 0:
        out["used"], out["limit"] = after[0], after[1]
    elif len(after) == 1:   # y repeated an earlier number, or x itself ("Available 1/1")
        out["used"] = after[0]
        out["options"] = sorted({v for v in before + after if v >= after[0] and v > 0})
    elif before:            # x and y both repeated earlier numbers: done
        out["used"] = out["limit"] = max(before)
    return out


def pick_limit(info, known=None):
    """The limit from a parsed row: its own y, else the one of its options that matches what's
    known of the stage (the built-in list, or what was read before), else the smallest that
    fits - so a stage is taken as done rather than run past its limit."""
    if info.get("limit"):
        return info["limit"]
    options = info.get("options") or []
    if known and known in options:
        return known
    return options[0] if options else known


def goal_of(limit, runs):
    """Runs to do a day: the player's own number (Runs in the Daily window) when set, never past
    the game's limit; else the game's limit (None: the game shows none)."""
    if runs and limit:
        return min(runs, limit)
    return runs or limit


def row_info(text):
    """Any stage row: a once-a-day one ("Available x/y", "[N/Day]") or a plain one."""
    if "Available" in text or "/Day" in text:
        return parse_row(text)
    parts = [p for p in text.split("|")]
    tags = [event_scan.clean(p) for p in parts if event_scan.clean(p).startswith("[")]
    rest = [p for p in parts if not event_scan.clean(p).startswith("[")]
    # "[Hard] | Phantom Soldier Manifestation ~Agatha~ | 10 | 0 | / | 4": the name is after the tag
    info = event_scan.parse_quest_text("|".join(rest) if tags and rest else text)
    if "max" in info:
        info["limit"] = info.pop("max")
    nums = [event_scan.clean(p) for p in rest]
    if nums and nums[-1] == "/" and len([n for n in nums if n.isdigit()]) >= 2:
        # "AP | used | /" - the limit repeated a number shown before, so the mod dropped it
        digits = [int(n) for n in nums if n.isdigit()]
        info["ap"], info["used"] = digits[0], digits[-1]
        info["options"] = sorted({v for v in digits if v >= digits[-1] and v > 0})
    words = [w for w in (event_scan.clean(p) for p in rest)
             if w and not w.isdigit() and w != "/"]
    if len(words) >= 2 and words[0] == info.get("title"):
        # "Crystal Quest | Raging Fire Crystal Acquisition | 50 | 0 | / | 4": the banner's name,
        # then the stage's own (all its stages share the first, so it stays the title / key)
        info["sub"] = words[1]
    if tags:
        info["tag"] = tags[0]
        info.setdefault("title", tags[0])   # "[Hell] | 10 | 0 | / | 4": the tag is all it has   # 1.9.0 saved "[Hard]" as the title; find_row still matches it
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
        self.rows_logged = set()  # stages whose raw row text was logged
        self.open_list = None     # the list go_list opened last ("daily" / "event")
        self.open_banner = None   # the banner whose stage list this farm opened last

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
        self.open_list = kind
        self.sleep(0.5)

    def known_lists(self):
        """{banner id: the list it sits in} - the built-in stages, this run's, the saved scan's.
        An id seen in both lists is left out."""
        out = {}
        for bid, kind in ([(s[0], s[1]) for s in STAGES]
                          + [(r["id"], r.get("list")) for r in self.rows]
                          + [(b["id"], b.get("list")) for b in daily_model.load()["banners"]]):
            if kind in LIST_BUTTON:
                out.setdefault(bid, set()).add(kind)
        return {bid: next(iter(kinds)) for bid, kinds in out.items() if len(kinds) == 1}

    def list_of(self, spec):
        """The list the stage's banner sits in. A stage saved without one (Spirit Forest, added
        in an older version) gets it from the saved scan; None if that doesn't know it either."""
        kind = spec.get("list")
        return kind if kind in LIST_BUTTON else self.known_lists().get(spec["id"])

    def list_now(self):
        """The list on screen, "daily" or "event" (they look alike): by the banners showing, else
        the one opened last. None: neither is open, or it can't be told."""
        if not self.on_chapter_list():
            return None
        known = self.known_lists()
        kinds = [known[b] for b in self.scanner.visible_events() if b in known]
        if kinds:
            return max(set(kinds), key=kinds.count)
        return self.open_list

    def tries_for(self, own, now):
        """The lists to look for a stage in, in order (None: the one already open). own: the
        stage's list, now: the one on screen. 2.7: its own list always comes first - the one that
        happened to be open used to be searched to its end before going to the right one."""
        both = list(LIST_BUTTON)
        if own not in LIST_BUTTON:
            return [None] + [k for k in both if k != now] if now else ["daily", "event"]
        other = next(k for k in both if k != own)
        return [None if now == own else own, other]

    def stage_rows(self):
        """The stage rows on screen (the open chapter's list)."""
        return [e for e in self.elements() if e["top"] and ROW_PART in e["path"]
                and e["path"].endswith("(Clone)") and e["text"]]

    def find_row(self, title, nth=1, sub=None):
        """The open chapter's row titled `title` (the nth of that title), scrolled into view
        (most chapters have one). sub: the stage's own name under a title its neighbours share
        ("Featuring Nimul Soul Shards") - 2.7: looked for by that, as the nth counted only the
        rows on screen (about four), so the 5th of a longer list was never found."""
        want, own = norm(title), norm(sub)
        for step in range(11):
            rows = sorted(self.stage_rows(), key=lambda r: r["y"])
            same = [r for r in rows if want in (norm(row_info(r["text"]).get("title")),
                                                norm(row_info(r["text"]).get("tag")))]
            subs = [norm(row_info(r["text"]).get("sub")) for r in same]
            if own and any(subs):
                hit = same[subs.index(own)] if own in subs else None
            else:
                hit = same[nth - 1] if len(same) >= nth else None
            if hit and 0.2 < hit["y"] < 0.92:
                return hit
            if step == 0 and len(rows) <= 1 and \
                    not self.scanner.find(QUEST_LIST + "/contents/Down"):
                return None   # one row and it isn't this one
            self.scanner.scroll_list(QUEST_LIST, 1 - step / 10)
        return None

    def open_stage(self, spec):
        """Open the stage's chapter from wherever the game is: its stage row. A stage of the
        banner already open (the one before it in a group) is found right there."""
        if self.open_banner == spec["id"] and self.on_stage_list():
            row = self.find_row(spec["title"], spec.get("nth") or 1, spec.get("sub"))
            if row:
                return row
        self.open_banner = None
        if self.on_stage_list():
            self.scanner.back_to_event_list()
        for kind in self.tries_for(self.list_of(spec), self.list_now()):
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
            self.open_banner = spec["id"]
            row = self.find_row(spec["title"], spec.get("nth") or 1, spec.get("sub"))
            if row:
                return row
            raise RuntimeError(f"{spec['name']}: its chapter is there, but not this stage")
        raise RuntimeError(f"{spec['name']}: not in Daily Quests or Event Quest (has it ended?)")

    def read_count(self, spec, row=None):
        row = row or self.open_stage(spec)
        if spec["key"] not in self.rows_logged:   # the raw row once a run: what was read from
            self.rows_logged.add(spec["key"])
            self.log(f"  ({spec['name']} row: {event_scan.clean(row['text'])})", "muted")
        info = row_info(row["text"])
        limit = pick_limit(info, spec.get("per_day"))
        used = min(info.get("used", 0), limit) if limit else 0
        self.counts[spec["key"]] = (used, limit)
        self.on_counts(dict(self.counts))
        return used, limit, row

    def leave_to_list(self):
        if self.on_stage_list():
            self.scanner.back_to_event_list()
        self.open_banner = None

    # ---------- adding stages: the banner scan ----------
    def open_rows(self):
        """The open chapter's stages: [{"title", "ap", "per_day"}] (scrolled through)."""
        out = []
        for q in self.scanner.list_quests():
            info = row_info(q["text"])
            if info.get("title"):
                out.append({"title": info["title"], "ap": info.get("ap"),
                            "per_day": pick_limit(info), "sub": info.get("sub")})
        return out

    def banner_texts(self):
        """Every banner in the open list, top to bottom: {id: its text} (scrolled through).
        Where each was seen is kept in self.banner_at (the scroll value), to open it in one go."""
        seen = {}
        self.banner_at = {}
        for v, here in self.scanner.walk_events():   # 2.5.3: no gaps between the stops
            for cid, e in sorted(here.items(), key=lambda kv: kv[1]["y"]):
                seen.setdefault(cid, event_scan.clean(e.get("text") or ""))
                self.banner_at.setdefault(cid, v)
        return seen

    # ----- 2.1: one banner as steps on the engine -----
    def read_banner_steps(self, cid, kind, text, order):
        """read_banner on the step engine: tap the banner, then whichever comes - its stage list
        (read it, Back), a list of more banners (a folder: one Back) or some other screen
        (noticed as soon as it has held for a moment, left with one Back) - instead of waiting
        8 s and walking back from home. Folders and other screens are noted as can't be added."""
        sc = self.scanner
        if not sc.on_event_list():
            sc.back_to_event_list()
        if cid not in sc.visible_events():
            v = getattr(self, "banner_at", {}).get(cid)
            if v is not None:
                sc.scroll_list(event_scan.EVENT_LIST, v)
            if cid not in sc.visible_events():
                sc.open_event(cid)              # the long way (raises "not in the event list")
                sc.back_to_event_list()
                if v is not None:
                    sc.scroll_list(event_scan.EVENT_LIST, v)
        now = getattr(self, "now", time.time)
        lag = lambda: max(1.0, float(getattr(self, "lag", 1.0) or 1.0))
        got = {"rows": None, "other": False}
        held = {}

        def chapters(s):
            return next((e for e in s.usable() if (event_scan.EVENT_SCREEN + "ChapterList/Bottom/back")
                         in e["path"]), None)

        def stages(s):
            return next((e for e in s.usable() if (event_scan.EVENT_SCREEN + "QuestList/Bottom/back")
                         in e["path"]), None)

        def entries(s):
            """The banner ids on the list, as far as they're on screen."""
            out = []
            for e in s.usable():
                m = event_scan.LIST_ENTRY.search(e["path"])
                if m and 0.2 < e["y"] < 0.92 and m.group(1) not in out:
                    out.append(m.group(1))
            return out

        def banner(s):
            for e in s.usable():
                m = event_scan.LIST_ENTRY.search(e["path"])
                if m and m.group(1) == cid and 0.2 < e["y"] < 0.92:
                    held["before"] = set(entries(s))   # the list the tap is made on
                    return e
            return None

        def folder(s):
            """The tap opened a list of more banners in the banner's place (a folder: the Seal
            quests, the day-of-week quests): the list is up, with none of its banners left."""
            b = chapters(s)
            ids = entries(s)
            return b if b and ids and not set(ids) & held.get("before", set()) else None

        def unfold(run, m):
            got["other"] = True   # can't be added (yet): its stages are a level further down
            run.press(m, FOLDER, "Back")

        def unfolded(s):
            return chapters(s) if set(entries(s)) & held.get("before", set()) else None

        def other(s):
            if chapters(s) or stages(s) or not s.usable():
                held.pop("since", None)
                return None
            first = held.setdefault("since", now())
            return s.usable()[0] if now() - first >= 2.0 * lag() else None

        def read(run, m):
            self.sleep(0.6)   # the rows draw a moment after the list's Back
            got["rows"] = self.open_rows()
            b = stages(run.read())
            if b:
                run.press(b, STAGES, "Back")

        def leave(run, m):
            if stages(run.read()):    # the stage list was only slow to come
                return read(run, m)
            got["other"] = True
            here = self.navigator.where(run.screen.els)
            btn = None
            end = (self.navigator.screens.get(here) or {}).get("back") if here else None
            if end and not end.startswith("@"):
                btn = self.navigator.find_step(end, run.screen.els)
            btn = btn or next((e for end in ("/back", "/Back", "Btn_Close", "/close", "/btn_close")
                               for e in run.screen.usable() if e["path"].endswith(end)), None)
            if not btn:
                run.fail("the banner opened a screen with no Back")
            run.press(btn, OTHER, "Back")

        TAP = F.Step("banner", banner, "press", next=("stages", "folder", "other"), settle=0.5,
                     timeout=10, max_tries=3, on_error=("banner",))   # a tap the list ignored
        STAGES = F.Step("stages", stages, read, next=("listed",), timeout=12)
        FOLDER = F.Step("folder", folder, unfold, next=("unfolded",), timeout=8, max_tries=3,
                        on_error=("folder",))   # a Back the list ignored
        OTHER = F.Step("other", other, leave, next=("listed",), fallback=True, timeout=12,
                       max_tries=2)
        LISTED = F.Step("listed", chapters, None, settle=0.3, end=True)
        UNFOLDED = F.Step("unfolded", unfolded, None, settle=0.3, end=True)
        flow = F.Flow(f"banner {cid}", [TAP, STAGES, FOLDER, OTHER, LISTED, UNFOLDED],
                      entry=("banner",), interrupts=F.standard_interrupts(), timeout=180)
        try:
            engine.run(self, flow)
        except F.FlowError:
            if got["rows"] is None and not got["other"]:
                raise
            # read, but the way back failed: get back to the list the long way
            self.recover()
            self.go_list(kind)
        if got["other"]:
            return daily_model.make_banner(cid, kind, [], text, other=True, order=order)
        return daily_model.make_banner(cid, kind, got["rows"] or [], text, order=order)

    def recently_read(self, resume_from=None):
        """Banner ids to skip in a full scan (2.4): ones that opened some other screen in the
        last 14 days and, when resuming a scan that was cut off (resume_from: when it started),
        the ones it read. A scan that finished leaves nothing to resume: the next one reads
        every banner again."""
        now, out = time.time(), set()
        for b in daily_model.load()["banners"]:
            at = float(b.get("read_at") or 0)
            if (b.get("kind") == "other" and now - at < OTHER_KEEP) or \
                    (resume_from and at >= resume_from):
                out.add(b["id"])
        return out

    @staticmethod
    def scan_resumes():
        """When the cut-off full scan to pick up from started, or None (none, or too old)."""
        at = _open_scan.get("at")
        return at if at and time.time() - at < RESUME else None

    def read_banner(self, cid, kind, text, order):
        """Open one banner, read its stages, back out (no team screen, no Go). A banner that
        opens some other screen (a point quest, a story) is noted as one that can't be added,
        and the farm finds its way back to the list."""
        try:
            self.scanner.open_event(cid)
        except RuntimeError as e:
            if "not in the event list" in str(e):
                raise
            self.recover()
            self.go_list(kind)
            return daily_model.make_banner(cid, kind, [], text, other=True, order=order)
        self.wait_for(self.stage_rows, 8)
        rows = self.open_rows()
        self.scanner.back_to_event_list()
        return daily_model.make_banner(cid, kind, rows, text, order=order)

    def scan_banners(self, only=None):
        """Read-only: every banner in Daily Quests and Event Quest with its stages, for the
        "+ Add stages" picker (only=(id, list): just that banner). on_scan(banner) gets each as
        it's read (daily_model.make_banner). No team screen, no Go, no AP."""
        steps = engine.on()
        full = steps and not only
        resume = self.scan_resumes() if full else None
        skip = self.recently_read(resume) if full else set()
        if full:
            _open_scan["at"] = resume or time.time()   # cleared once it has read everything
        try:
            n = skipped = 0
            for kind in ([only[1]] if only else [k for k, _ in daily_model.LISTS]):
                self.status(f"Daily: reading {dict(daily_model.LISTS)[kind]}")
                self.go_list(kind)
                texts = self.banner_texts()
                ids = [only[0]] if only else list(texts)
                for cid in ids:
                    if cid in skip:
                        skipped += 1
                        continue
                    order = list(texts).index(cid) if cid in texts else 0
                    read = self.read_banner_steps if steps else self.read_banner
                    try:
                        banner = read(cid, kind, texts.get(cid, ""), order)
                    except RuntimeError as e:
                        self.say(f"  {cid}: {e}", "bad")
                        self.recover()
                        self.go_list(kind)
                        continue
                    n += 1
                    stages = len(banner["stages"])
                    self.log(f"  {banner['name']}: " + (
                        "can't be added" if banner["kind"] == "other" else
                        f"{stages} stage{'s' * (stages != 1)}"))
                    self.on_scan(banner)
            self.leave_to_list()
            if full:
                _open_scan.clear()
            self.log(f"Daily scan finished: {n} banner{'s' * (n != 1)} read"
                     + (f", {skipped} skipped (" + ("read before the scan was stopped, or "
                                                    if resume else "") +
                        "they open another screen)." if skipped else "."))
            return "Read."
        except Stop:
            return "Stopped."
        finally:
            engine.close(self)

    # ---------- one stage ----------
    def stage(self, spec):
        name, ap = spec["name"], spec.get("ap") or "?"
        used, limit, row = self.read_count(spec)
        goal = goal_of(limit, spec.get("runs"))
        if goal and used >= goal:
            self.log(f"{name}: already done today ({used}/{goal})")
            return
        left = goal - used if goal else 1   # no daily limit: one run per Daily run
        self.log(f"{name}: {left} run{'s' * (left != 1)}"
                 + (f" ({used}/{goal} done" + (f", the game allows {limit}"
                                               if limit and goal < limit else "")
                    if goal else " (no daily limit")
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
        self.live_count = (spec["key"], used, limit) if limit else None   # play() counts up
        try:
            self.play(name, left, spec.get("party"))
        finally:
            self.live_count = None
        if limit:
            self.counts[spec["key"]] = (min(used + left, limit), limit)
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
                if self.wait_if_paused():   # the game may have been used meanwhile: look again
                    self.after_pause()
                    continue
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
                    live = getattr(self, "live_count", None)
                    if live:   # the page's count goes up with each run, not at the stage's end
                        key, used, limit = live
                        self.counts[key] = (min(used + done, limit), limit)
                        self.on_counts(dict(self.counts))
                    self.on_result(els)   # read the screen now, before a pause can take it away
                if done < runs:
                    if self.wait_if_paused():   # look again: Continue may find another screen
                        self.after_pause()
                        continue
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

    def on_result(self, els):
        """A new results screen came up (a run done): the box farm reads its drops here."""

    def after_pause(self):
        """Continue was pressed in the middle of play(): the box farm checks the game is still
        on a screen play() knows."""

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
        total = sum((r.get("ap") or 0) * (goal_of(r.get("per_day"), r.get("runs")) or 1)
                    for r in self.rows)
        self.log(f"Daily run: {len(self.rows)} stage{'s' * (len(self.rows) != 1)}, "
                 f"up to {total} AP" + ("" if self.use_leaves else " (no leaves)"))
        reason = "Finished."
        failed = []
        # 2.7: one list at a time, so the run changes lists once at most (the order within each
        # stays as on the page)
        lists = [self.list_of(r) for r in self.rows]
        self.rows = [r for _i, r in sorted(enumerate(self.rows),
                                           key=lambda x: (lists.index(lists[x[0]]), x[0]))]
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


__all__ = ["DailyFarm", "STAGES", "builtin_specs", "custom_spec", "KEEP", "parse_row", "pick_limit", "goal_of",
           "row_info", "LeafLimit", "Stop"]
