"""Item goal: stop a script once you own N of an item, read off the results screen.
"""

import json
import re
import sys
import time

import stats
from app_config import WINDOW_TITLE, cv2
from gamewin import capture, find_window, mod_send
from script_store import _write_settings, script_dir, script_settings


# ---------- item goal: stop when you own N of an item ----------
GOAL_DIR = "_goal"        # in a script's folder: the goal item's picture (not a button)
GOAL_GAP = 5.0            # icon unseen this long = the results screen was left (next sighting


                          # is the next run's)
OWNED_RE = re.compile(r"\(Owned:?\s*(\d+)\)")


def goal_image_path(script=None, gid="item"):
    """A goal's picture: _goal/<id>.png ("item" = the one goal scripts had before 1.8.4)."""
    return script_dir(script) / GOAL_DIR / f"{gid}.png"


def _raw_goals(script, settings=None):
    """The script's goals as saved: [{"id", "name", "count", "ref", "owned", "got", "seen"}].
    Before 1.8.4 a script had one goal ("goal", picture _goal/item.png): it reads as the
    list's first entry, id "item"."""
    settings = script_settings(script) if settings is None else settings
    gs = settings.get("goals")
    if isinstance(gs, list):
        return [dict(g) for g in gs if isinstance(g, dict) and isinstance(g.get("id"), str)
                and re.fullmatch(r"[a-z0-9]{1,12}", g["id"])]
    g = settings.get("goal")
    if (isinstance(g, dict) and g) or goal_image_path(script).exists():
        return [{"id": "item", **(g if isinstance(g, dict) else {})}]
    return []


def _save_goals(script, raws):
    settings = script_settings(script)
    settings.pop("goal", None)
    if raws:
        settings["goals"] = raws
    else:
        settings.pop("goals", None)
    _write_settings(script, settings)


def _clean(script, g):
    f = goal_image_path(script, g["id"])
    img = cv2.imread(str(f)) if f.exists() else None
    count, ref, name = g.get("count"), g.get("ref"), g.get("name")

    def num(v):
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None

    return {"id": g["id"], "count": count if isinstance(count, int) and count > 0 else 0,
            "ref": ref if isinstance(ref, int) and 100 <= ref <= 10000 else None,
            "name": name if isinstance(name, str) and name else None,
            "img": img, "owned": num(g.get("owned")), "got": num(g.get("got")),
            "seen": num(g.get("seen")), "runs": num(g.get("runs")), "sum": num(g.get("sum"))}


def load_goals(script=None):
    """The script's item goals, in order: [{"id", "count": N (0 = off), "ref": capture width,
    "name": the item's name (picked from a results screen, or read from the game), "img": the
    picture or None, "owned" / "got" / "seen": the last reading (how many owned, how many that
    run dropped, when) - each None until read}]. Empty: no item goal."""
    return [_clean(script, g) for g in _raw_goals(script)]


HERE_GAP = 20   # s: goals read this close to the newest reading came from the same results screen


def goal_view(goals, now=None):
    """What the goal list shows, one dict per goal, without any drawing: name, count, here (read
    on the last results screen), share (0..1 of the bar, None: no number), reached, owned_text
    ("742 / 2,000", or None until read), more_text ("+12 · 14:02")."""
    now = now or time.time()
    newest = max((g["seen"] for g in goals if g["seen"]), default=None)
    out = []
    for g in goals:
        count, owned = g["count"], g["owned"]
        row = {"id": g["id"], "name": g["name"], "count": count, "img": g["img"],
               "here": bool(newest and g["seen"] and newest - g["seen"] <= HERE_GAP),
               "share": None, "reached": False, "owned_text": None, "more_text": ""}
        if owned is not None:
            owned = int(owned)
            row["share"] = min(1.0, owned / count) if count else None
            row["reached"] = bool(count and owned >= count)
            row["owned_text"] = f"{owned:,} / {count:,}" if count else f"owned {owned:,}"
            more = []
            if g["got"]:
                more.append(f"+{int(g['got']):,}")
            if g["seen"]:
                when, today = time.localtime(g["seen"]), time.localtime(now)
                more.append(time.strftime("%H:%M" if when[:3] == today[:3] else "%d %b", when))
            runs = int(g.get("runs") or 0)
            if runs:                # 2.8: what a run gives on average, this session
                avg = (g.get("sum") or 0) / runs
                more.append(f"{avg:,.1f} a run".replace(".0 ", " "))
                if count and owned < count and avg > 0:
                    left = -(-(count - owned) // avg)
                    more.append(f"about {int(left):,} run{'s' * (left != 1)} to go")
            row["more_text"] = " · ".join(more)
        out.append(row)
    return out


def load_goal(script=None):
    """The first item goal (see load_goals), or None."""
    goals = load_goals(script)
    return goals[0] if goals else None


GOAL_TOP = 0.65   # share of the goal picture that is matched (from the top)


def goal_template(goal):
    """The part of the goal picture to look for: its top. The results screen draws the drop
    count ("x85") over the bottom of the icon, and it changes every run - with it, a captured
    icon scored 0.79 on the results screen; its top 65% scores 0.97."""
    img = goal["img"]
    return img[:max(8, int(img.shape[0] * GOAL_TOP))]


def update_goal(script, gid, **changes):
    """Change one goal's settings (count / ref / name / owned / got / seen); None removes it.
    Nothing happens if there's no goal `gid`."""
    raws = _raw_goals(script)
    for g in raws:
        if g["id"] == gid:
            for k, v in changes.items():
                if v is None:
                    g.pop(k, None)
                else:
                    g[k] = v
            _save_goals(script, raws)
            return True
    return False


def add_goal(script, **fields):
    """A new goal at the end of the list (fields: name / count / ref / owned / got / seen);
    returns its id. With a name already in the list, that goal is updated instead (its count
    kept) and its id returned."""
    raws = _raw_goals(script)
    name = fields.get("name")
    for g in raws:
        if name and g.get("name") == name:
            g.update({k: v for k, v in fields.items() if k != "count" and v is not None})
            _save_goals(script, raws)
            return g["id"]
    used = {g["id"] for g in raws}
    n = 1
    while f"g{n}" in used or goal_image_path(script, f"g{n}").exists():
        n += 1
    raws.append({"id": f"g{n}", **{k: v for k, v in fields.items() if v is not None}})
    _save_goals(script, raws)
    return f"g{n}"


def _put_away(script, gid):
    """A goal's picture goes to the script's _old folder (never erased)."""
    f = goal_image_path(script, gid)
    if f.exists():
        old = script_dir(script) / "_old"
        old.mkdir(exist_ok=True)
        f.replace(old / f"goal item {time.strftime('%Y%m%d-%H%M%S')} {gid}.png")


def remove_goal(script, gid):
    """Take one goal off the list (its picture goes to the script's _old folder)."""
    _put_away(script, gid)
    _save_goals(script, [g for g in _raw_goals(script) if g["id"] != gid])


def clear_goals(script):
    for g in _raw_goals(script):
        _put_away(script, g["id"])
    _save_goals(script, [])


def transfer_goals(src, dst, gids, move=False):
    """Copy (or move) goals `gids` of script src to script dst, pictures and readings with them
    (1.9.2). An item dst already has by name gets the copied number; the rest go at the end.
    Moved goals leave src (their pictures go to its _old folder, as when removed). Returns
    (added, updated): how many of each."""
    if src == dst:
        return 0, 0
    added = updated = 0
    for g in [g for g in _raw_goals(src) if g["id"] in set(gids)]:
        fields = {k: v for k, v in g.items() if k != "id"}
        have = {x.get("name") for x in _raw_goals(dst)}
        gid = add_goal(dst, **fields)
        if fields.get("name") and fields["name"] in have:
            if fields.get("count"):
                update_goal(dst, gid, count=fields["count"])
            updated += 1
        else:
            added += 1
        pic = goal_image_path(src, g["id"])
        if pic.exists():
            out = goal_image_path(dst, gid)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(pic.read_bytes())
        if move:
            remove_goal(src, g["id"])
    return added, updated


def set_goal_image(script, img, ref_width, gid=None):
    """Save a goal item's picture (cut from the game at window width ref_width): for goal
    `gid`, or as a new goal (no name yet) when gid is None. Returns the goal's id."""
    if gid is None:
        gid = add_goal(script, ref=int(ref_width))
    f = goal_image_path(script, gid)
    f.parent.mkdir(parents=True, exist_ok=True)
    if img.ndim == 3 and img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    cv2.imwrite(str(f), img)
    update_goal(script, gid, ref=int(ref_width))
    return gid


def grab_goal(script=None):
    """Drag a box round the item's icon on a fresh capture of the game; saves it as a new goal
    (returns its id)."""
    hwnd, region = find_window()
    if not region:
        sys.exit(f"Window '{WINDOW_TITLE}' not found or minimized.")
    frame = capture(hwnd, region)
    if frame is None:
        sys.exit("Captured a black frame - make sure the game is open and not minimized.")
    x, y, w, h = cv2.selectROI("Drag a box around the item's icon (just the picture), ENTER to "
                               "save, C to cancel", frame, showCrosshair=False)
    cv2.destroyAllWindows()
    if w == 0 or h == 0:
        sys.exit("Cancelled.")
    return set_goal_image(script, frame[y:y + h, x:x + w], frame.shape[1])


def drop_texts(chunk):
    return [t.replace("\xa0", " ").strip() for t in re.findall(r"text:([^,\]]*)", chunk)]


DROP_LIST = "itemlist"   # a results screen's drop list: .../itemlist_new/... (quests) or


                         # .../itemlist/... (boss battles)
GOAL_POLL = 0.7          # seconds between looks for the drop list (goal found by name)
DROP_NAME_RE = re.compile(r"\bname=([^,{}=]+?),type=")


def parse_drops(reply):
    """The entries of an "itemsof" reply for a drop list: [{"node", "name", "got", "owned"}]
    (got / owned None if not shown). Entries without an item name are left out."""
    out = []
    for chunk in (reply or "").split(" ||| ")[1:]:
        node = re.match(r"#(\d+) ", chunk)
        m = DROP_NAME_RE.search(chunk)
        name = " ".join(re.sub(r"<[^>]*>", " ", m.group(1)).replace("\xa0", " ").split()) \
            if m else ""
        if not (node and name):
            continue
        t = drop_texts(chunk)
        i = next((i for i, x in enumerate(t) if OWNED_RE.search(x)), None)
        owned = int(OWNED_RE.search(t[i]).group(1)) if i is not None else None
        got = re.fullmatch(r"[x×X]?\s*(\d+)", t[i - 1]) if i else None
        out.append({"node": int(node.group(1)), "name": name,
                    "got": int(got.group(1)) if got else None, "owned": owned})
    return out


def results_drops():
    """The drops on the results screen showing now, read through the mod (every entry, even
    ones scrolled out of view): see parse_drops. None if no drop list is showing or the mod
    doesn't answer."""
    reply = mod_send(f"itemsof {DROP_LIST}", timeout=6.0)
    if not reply or not reply.startswith("ok"):
        return None
    return parse_drops(reply)


def drop_numbers(text):
    """(dropped, owned) from a results-screen drop's text in the mod's "list", e.g.
    "* | 89 | (Owned: 10498)" -> (89, 10498); None if it shows no "(Owned"."""
    parts = [t.strip() for t in str(text or "").replace("\xa0", " ").split("|")]
    i = next((i for i, t in enumerate(parts) if OWNED_RE.search(t)), None)
    if i is None:
        return None
    got = re.fullmatch(r"[x×X]?\s*(\d+)", parts[i - 1]) if i > 0 else None
    return int(got.group(1)) if got else None, int(OWNED_RE.search(parts[i]).group(1))


def drop_box(drop):
    """(x, y, w, h) of results-screen drop `drop` (from results_drops; centre and size, as
    fractions of the window), from the mod's "list"; None if it isn't listed.

    Matched by the count and owned it shows, not by number: "list" names the drops Node_0,
    Node_1 ... while "itemsof" numbers the list's children, a hidden template first (Node_5 is
    itemsof #6)."""
    if drop.get("owned") is None:
        return None
    reply = mod_send("list", timeout=5.0)
    try:
        els = json.loads(reply) if reply else []
    except ValueError:
        return None
    if any("CloseMissionDetail" in str(e.get("path", "")) for e in els if isinstance(e, dict)):
        return None   # the Quest Missions page is over the drops (the list is filled already)
    for e in els:
        path = str(e.get("path", "")) if isinstance(e, dict) else ""
        if (DROP_LIST in path and path.endswith("dropitem")
                and all(isinstance(e.get(k), (int, float)) for k in "xywh")
                and drop_numbers(e.get("text")) == (drop.get("got"), drop["owned"])):
            return e["x"], e["y"], e["w"], e["h"]
    return None


def pick_goal(script, drop):
    """Add results-screen drop `drop` (from results_drops) to the script's goals: its name and
    owned count, plus its icon cut from the game (the row's thumbnail, and how the goal is seen
    when the mod isn't running). An item already in the list keeps its count; its reading (and
    its icon, when cut) is refreshed. Returns (goal id, icon cut, new in the list)."""
    box = drop_box(drop)
    hwnd, region = find_window()
    frame = capture(hwnd, region) if region and box else None
    cut = None
    if frame is not None:
        h, w = frame.shape[:2]
        x0, x1 = int((box[0] - box[2] / 2) * w), int((box[0] + box[2] / 2) * w)
        y0, y1 = int((box[1] - box[3] / 2) * h), int((box[1] + box[3] / 2) * h)
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
        if x1 - x0 >= 12 and y1 - y0 >= 12:
            cut = frame[y0:y1, x0:x1]
            if cv2.cvtColor(cut, cv2.COLOR_BGR2GRAY).std() < 15:
                cut = None   # an empty slot: the drops show one by one, this one not yet
    new = not any(g.get("name") == drop["name"] for g in _raw_goals(script))
    gid = add_goal(script, name=drop["name"], owned=drop["owned"],
                   seen=time.time() if drop["owned"] is not None else None)
    update_goal(script, gid, got=None)
    if cut is not None:
        set_goal_image(script, cut, frame.shape[1], gid)
    return gid, cut is not None, new


def listed_drop(fx, fy):
    """(dropped, owned) of the results-screen drop at (fx, fy), from the mod's "list": a normal
    quest's results list each drop as e.g. "* | 89 | (Owned: 10498)" at .../itemlist_new/
    viewport/content/Node_0/dropitem, with its position (no item name). None if there's none."""
    reply = mod_send("list", timeout=5.0)
    try:
        els = json.loads(reply) if reply else []
    except ValueError:
        return None
    best = None
    for e in els:
        if not (isinstance(e, dict) and str(e.get("path", "")).endswith("dropitem")
                and "itemlist" in str(e.get("path", "")) and OWNED_RE.search(str(e.get("text", "")))
                and isinstance(e.get("x"), (int, float)) and isinstance(e.get("y"), (int, float))):
            continue
        dx, dy = abs(e["x"] - fx), abs(e["y"] - fy)
        if dx > e.get("w", 0.08) * 0.75 or dy > e.get("h", 0.13):   # not this icon's entry
            continue
        if best is None or dx + dy < best[0]:
            best = (dx + dy, e)
    if not best:
        return None
    got, owned = drop_numbers(best[1]["text"])
    node = re.search(r"/Node_(\d+)/", best[1]["path"])
    return got, owned, int(node.group(1)) if node else None


def listed_name(got, owned):
    """The name of the drop showing (got, owned) on the results screen, read through the mod's
    "itemsof" (mod 1.3+; the list is found by its path, past the skip button). None if unknown
    or if drops with different names show the same numbers.

    By the numbers, not the drop's number: "itemsof" counts a hidden template first, so the
    "list"'s Node_5 is its #6 (by number, the farm read the next drop's name)."""
    if owned is None:
        return None
    names = {d["name"] for d in results_drops() or () if (d["got"], d["owned"]) == (got, owned)}
    return names.pop() if len(names) == 1 else None


def read_drop(fx, fy, want=None):
    """Through the mod, the reward under (fx, fy) (fractions of the window): (item name, how many
    dropped, how many owned) - each None if it can't be read.

    want: the goal item's name once known. Some drops look nearly alike (the gear Diagram
    scrolls differ only in the small figure), so the picture can match the wrong one: the
    entry is then picked from the reward list by name, wherever the picture matched. Returns
    None if the list was read and that item isn't in it.

    A normal quest's results screen has a skip button over everything, so pointing at the icon
    reaches that button; there the count and owned come from the mod's list instead (by
    position, without the name)."""
    listed = listed_drop(fx, fy)
    if listed:
        got, owned, node = listed
        name = listed_name(got, owned)   # mod 1.3: the drop's name, from the list by its path
        if want and name and name != want:
            return None            # a look-alike icon: not the goal item
        return name or want, got, owned
    reply = mod_send(f"inspect {fx:.4f} {fy:.4f}", timeout=5.0) or ""
    m = re.search(r"\bname=([^,<>{}=]+?),type=", reply)
    name = want or (m.group(1).strip() if m else None)
    items = mod_send(f"items {fx:.4f} {fy:.4f}", timeout=8.0) or ""
    chunks = items.split(" ||| ")[1:] if items.startswith("ok") else []
    if name:
        named = [c for c in chunks if f"name={name},type=" in c]
        if want and not named and any(",type=" in c for c in chunks):
            return None   # the list names its items, and this one isn't among them
        chunks = named
    if len(chunks) != 1:   # no list, or can't tell which entry: the icon's own description
        chunks = [reply] if OWNED_RE.search(reply) else []
    if not chunks:
        return name, None, None
    t = drop_texts(chunks[0])
    i = next((i for i, x in enumerate(t) if OWNED_RE.search(x)), None)
    if i is None:
        return name, None, None
    owned = int(OWNED_RE.search(t[i]).group(1))
    # the dropped count sits just before "(Owned" and reads "12", "x12" or "×12"
    got = re.fullmatch(r"[x×X]?\s*(\d+)", t[i - 1]) if i > 0 else None
    return name, int(got.group(1)) if got else None, owned


# ---------- during a script run ----------
class GoalWatch:
    """The script's item goals while it runs (1.8.4: a list - Asha's coin targets, one script
    for every coin farm). On each results screen every listed item is looked for in the drops:
    the ones there are this stage's goals, the rest are left alone, and the run stops once all
    of the ones there have reached their number.

    With the mod, goals with a name are found by name in the drop list ("itemsof"); the others
    (and every goal without the mod) by their picture, read through the mod when it runs, else
    counted as drops. find_button: vision.find_button (passed in: vision imports this file's
    neighbours)."""

    def __init__(self, script, status, say, find_button, on_goal=None):
        self.script, self.say, self.find, self.on_goal = script, say, find_button, on_goal
        self.status = status
        self.tally, self.here = {}, set()   # 2.8: {goal id: [runs, items]} since Start; those
        #                                     read on the results screen showing
        self.poll_at, self.last, self.read, self.absent = 0.0, 0.0, False, False
        self.take([g for g in load_goals(script) if g["count"]])

    def take(self, goals, before=()):
        """The goals to watch. before: the ones watched so far, whose counts go on."""
        status = self.status
        self.named = [g for g in goals if status and g["name"]]
        self.pictured = [g for g in goals if g not in self.named and g["img"] is not None]
        self.off = [g for g in goals if g not in self.named and g not in self.pictured]
        kept = {g["id"]: g for g in before}
        for g in goals:
            old = kept.get(g["id"], {})
            g["drops"], g["last"] = old.get("drops", 0), old.get("last", 0.0)
        for g in self.pictured:
            g["tpl"] = [("goal item", goal_template(g), g["ref"])]

    def reload(self):
        """2.8: after a pause: the numbers may have been changed meanwhile. True if they were."""
        before = self.named + self.pictured + self.off
        goals = [g for g in load_goals(self.script) if g["count"]]
        if {g["id"]: g["count"] for g in goals} == {g["id"]: g["count"] for g in before}:
            return False
        self.take(goals, before)
        return True

    def ran(self, readings):
        """2.8: one more run for the average: what each listed item gave. An item seen earlier
        this session that isn't in this run's drops gave 0 (known once the next run is read)."""
        for g, _name, got, _owned in readings:
            if got is None or g["id"] in self.here:
                continue
            t = self.tally.setdefault(g["id"], [0, 0])
            t[0], t[1] = t[0] + 1, t[1] + got
            self.here.add(g["id"])
            update_goal(self.script, g["id"], runs=t[0], sum=t[1])

    def on(self):
        return bool(self.named or self.pictured)

    def describe(self):
        """The lines logged at Start."""
        out = []
        goals = self.named + self.pictured
        if goals:
            names = ", ".join(f"{g['count']:,} {g['name'] or '(a picture)'}" for g in goals)
            how = (" owned (found by name in each run's drops)" if self.status and not self.pictured
                   else " owned" if self.status else
                   " drops - the mod isn't running, so it counts drops instead of reading Owned")
            out.append(f"Item goal{'s' if len(goals) > 1 else ''}: stop at {names}{how}." +
                       (" Each results screen: the listed items it drops must all be reached."
                        if len(goals) > 1 else ""))
        for g in self.off:
            out.append(f"Item goal ({g['name']}) is off: without the mod it needs the item's "
                       "picture (Picture... on the Item goals row).")
        return out

    def look(self, frame, region):
        """One look at the screen (a results screen or not). Returns the reason to stop, or
        None."""
        now, readings = time.time(), []
        if self.named and now - self.poll_at >= GOAL_POLL:
            self.poll_at = now
            drops = results_drops()
            if drops:   # a drop list with named entries is showing
                if now - self.last > GOAL_GAP:   # a new results screen
                    self.read, self.absent = False, False
                    if self.here or self.tally:
                        for gid in set(self.tally) - self.here:
                            self.tally[gid][0] += 1       # the last run gave none of it
                    self.here = set()
                self.last = now
                if not self.read:
                    for g in self.named:
                        d = next((d for d in drops if d["name"] == g["name"]), None)
                        if d:
                            readings.append((g, d["name"], d["got"], d["owned"]))
                    if readings:
                        self.read = True
                    elif not self.absent and not self.pictured:   # (looked at again while it
                        self.absent = True                        # shows: it may be filling)
                        self.say("Item goal: " + ("none of the listed items" if
                                                  len(self.named) > 1 else
                                                  f"no {self.named[0]['name']}") +
                                 " in this run's drops")
        for g in self.pictured:
            hit = self.find(frame, g["tpl"], False)
            if not hit:
                continue
            fresh = now - g["last"] > GOAL_GAP
            g["last"] = now
            if not fresh:
                continue
            res = (read_drop(hit[2] / region[2], hit[3] / region[3], g["name"])
                   if self.status else (None, None, None))
            if res is None:   # a look-alike icon: not in this run's drops
                self.say(f"Item goal: no {g['name'] or 'goal item'} in this run's drops")
                continue
            self.here.discard(g["id"])         # by its picture: every fresh sight is a new run
            readings.append((g, *res))
        return self.judge(readings) if readings else None

    def judge(self, readings):
        done_all, parts, saved = True, [], False
        self.ran(readings)
        for g, name, got, owned in readings:
            if name and name != g["name"]:
                g["name"] = name
                update_goal(self.script, g["id"], name=name)
            label = g["name"] or "goal item"
            xn = f" x{got}" if got else ""
            stats.event("item_run", item=label, got=got, owned=owned, goal=g["count"])
            if owned is not None:
                self.say(f"Item goal: {label}{xn} (owned {owned:,} / {g['count']:,})")
                update_goal(self.script, g["id"], owned=owned, got=got, seen=time.time())
                saved = True
                done = owned >= g["count"]
                parts.append(f"{g['count']:,} {label} (owned {owned:,})")
            else:
                g["drops"] += 1
                self.say(f"Item goal: {label} dropped{xn} ({g['drops']} / {g['count']} drops)")
                done = g["drops"] >= g["count"]
                parts.append(f"{g['count']:,} {label} drops")
            done_all = done_all and done
        if saved and self.on_goal:
            self.on_goal()
        if done_all:
            return "Reached " + ", ".join(parts) + " - stopped on the results screen."
        return None
