"""Item goal: stop a script once you own N of an item, read off the results screen.
"""

import json
import re
import sys
import time

from app_config import WINDOW_TITLE, cv2
from gamewin import capture, find_window, mod_send
from script_store import _write_settings, script_dir, script_settings


# ---------- item goal: stop when you own N of an item ----------
GOAL_DIR = "_goal"        # in a script's folder: the goal item's picture (not a button)
GOAL_GAP = 5.0            # icon unseen this long = the results screen was left (next sighting


                          # is the next run's)
OWNED_RE = re.compile(r"\(Owned:?\s*(\d+)\)")


def goal_image_path(script=None):
    return script_dir(script) / GOAL_DIR / "item.png"


def load_goal(script=None):
    """The script's item goal: {"count": N (0 = off), "ref": capture width, "name": the item's
    name (picked from a results screen, or read from the game), "img": the picture or None,
    "owned" / "got" / "seen": the last reading (how many owned, how many that run dropped, when)
    - each None until read}, or None if it has none."""
    g = script_settings(script).get("goal")
    g = g if isinstance(g, dict) else {}
    f = goal_image_path(script)
    img = cv2.imread(str(f)) if f.exists() else None
    if img is None and not g:
        return None
    count, ref, name = g.get("count"), g.get("ref"), g.get("name")

    def num(v):
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None

    return {"count": count if isinstance(count, int) and count > 0 else 0,
            "ref": ref if isinstance(ref, int) and 100 <= ref <= 10000 else None,
            "name": name if isinstance(name, str) and name else None,
            "img": img, "owned": num(g.get("owned")), "got": num(g.get("got")),
            "seen": num(g.get("seen"))}


GOAL_TOP = 0.65   # share of the goal picture that is matched (from the top)


def goal_template(goal):
    """The part of the goal picture to look for: its top. The results screen draws the drop
    count ("x85") over the bottom of the icon, and it changes every run - with it, a captured
    icon scored 0.79 on the results screen; its top 65% scores 0.97."""
    img = goal["img"]
    return img[:max(8, int(img.shape[0] * GOAL_TOP))]


def set_goal(script, **changes):
    """Change the script's goal settings (count / ref / name); a value of None removes it."""
    settings = script_settings(script)
    g = settings.get("goal") if isinstance(settings.get("goal"), dict) else {}
    for k, v in changes.items():
        if v is None:
            g.pop(k, None)
        else:
            g[k] = v
    if g:
        settings["goal"] = g
    else:
        settings.pop("goal", None)
    _write_settings(script, settings)


def set_goal_image(script, img, ref_width):
    """Save the goal item's picture (cut from the game at window width ref_width)."""
    f = goal_image_path(script)
    f.parent.mkdir(parents=True, exist_ok=True)
    if img.ndim == 3 and img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    cv2.imwrite(str(f), img)
    set_goal(script, ref=int(ref_width), name=None, owned=None, got=None, seen=None)
    # (a new item: its name and count are read again)
    return f


def clear_goal(script):
    """Remove the item goal (its picture goes to the script's _old folder, not erased)."""
    f = goal_image_path(script)
    if f.exists():
        old = script_dir(script) / "_old"
        old.mkdir(exist_ok=True)
        f.replace(old / f"goal item {time.strftime('%Y%m%d-%H%M%S')}.png")
    set_goal(script, count=None, ref=None, name=None, owned=None, got=None, seen=None)


def grab_goal(script=None):
    """Drag a box round the item's icon on a fresh capture of the game; saves it as the goal."""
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
    """Make results-screen drop `drop` (from results_drops) the script's goal item: its name
    and owned count, plus its icon cut from the game (the row's thumbnail, and how the goal is
    seen when the mod isn't running). Returns True if the icon was cut too."""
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
    if cut is not None:
        set_goal_image(script, cut, frame.shape[1])
    else:   # no icon: an old item's picture would be matched as this item - put it away
        f = goal_image_path(script)
        if f.exists():
            old = script_dir(script) / "_old"
            old.mkdir(exist_ok=True)
            f.replace(old / f"goal item {time.strftime('%Y%m%d-%H%M%S')}.png")
    set_goal(script, name=drop["name"], owned=drop["owned"], got=None,
             seen=time.time() if drop["owned"] is not None else None)
    return cut is not None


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
