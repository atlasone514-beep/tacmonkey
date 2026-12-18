"""Daily stages (1.9.1), without any UI: the saved banner scan behind "+ Add stages", what the picker
shows, and how a banner with several stages groups on the Daily list.

A front end (the Tk page in farm_ui_daily.py today, a WebView page later) only calls:
    load() / save(store)                  the saved scan (daily_scan.json in the app folder)
    put_banner(store, banner)             a banner just read by DailyFarm.scan_banners
    picker_view(store, have_keys, show_added)    the picker's left side
    banner_view(store, bid, have_keys)    the picker's right side: one banner's stages
    stage_spec(banner, stage)             a picked stage -> a Daily spec (daily_farm.custom_spec)
    insert_specs(custom, new)             new specs placed next to their banner's others
    group_specs(specs)                    the Daily list in groups (one per multi-stage banner)
Every view is plain dicts and lists (JSON-ready).
"""
import json
import os
import re
import time

import app_config

SCAN_FILE = app_config.APP_DIR / "daily_scan.json"
LISTS = (("daily", "Daily Quests"), ("event", "Event Quest"))


# ---------- the saved scan ----------
def empty():
    return {"v": 1, "scanned": None, "banners": []}


def load(path=None):
    try:
        d = json.loads((path or SCAN_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty()
    if not isinstance(d, dict) or not isinstance(d.get("banners"), list):
        return empty()
    d["banners"] = [b for b in d["banners"] if isinstance(b, dict) and b.get("id")]
    return d


def save(store, path=None):
    p = path or SCAN_FILE
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def make_banner(bid, kind_list, rows, text="", other=False, order=0):
    """A read banner. rows: [{"title", "ap", "per_day"}] from the banner's stage list (in order);
    other: the banner opens some other screen (a point quest, a story) - it can't be added."""
    stages, seen = [], {}
    for r in rows:
        seen[r["title"]] = seen.get(r["title"], 0) + 1
        stages.append({"title": r["title"], "ap": r.get("ap"), "per_day": r.get("per_day"),
                       "nth": seen[r["title"]], **({"sub": r["sub"]} if r.get("sub") else {})})
    return {"id": bid, "list": kind_list, "name": banner_name(text, stages, bid),
            "kind": "other" if other else "stages", "stages": stages, "order": order,
            "read_at": time.time()}


def banner_name(text, stages, bid):
    """What its stages share ("激闘クエスト 初級", "激闘クエスト 中級" -> "激闘クエスト"), else its
    first stage, else the banner's own text, else its id. Stage names first: a banner's own
    text is mostly a label ("Attempts", "L23d" - time left)."""
    titles = [s["title"] for s in stages]
    if len(titles) > 1:
        common = os.path.commonprefix(titles)
        if not all(t == common or not t[len(common):len(common) + 1].strip() for t in titles):
            common = common.rsplit(" ", 1)[0] if " " in common else ""   # whole words only
        common = re.sub(r"(\s*[-–:~]?\s*\b(Episode|Part|Chapter|Stage|Ep\.?))?[\s~\-–:(\[]*$", "",
                        common)   # "Call of the Scarlet Flame - Episode" -> "... Flame"
        if len(common) >= 2:
            return common
    if titles:
        return titles[0]
    words = [p.strip() for p in (text or "").split("|") if p.strip() and not p.strip().isdigit()
             and not re.fullmatch(r"[A-Za-z]*\d[A-Za-z0-9]*", p.strip())]   # not a code ("L26686d")
    return words[0] if words else bid


def put_banner(store, banner):
    store["banners"] = [b for b in store["banners"] if b["id"] != banner["id"]] + [banner]
    store["banners"].sort(key=lambda b: ([k for k, _ in LISTS].index(b["list"])
                                         if b["list"] in dict(LISTS) else 9, b.get("order", 0)))
    store["scanned"] = time.time()


def find(store, bid):
    return next((b for b in store["banners"] if b["id"] == bid), None)


def when(ts):
    return time.strftime("%b %d, %H:%M", time.localtime(ts)) if ts else ""


def scanned_text(store):
    if not store.get("scanned"):
        return "Not scanned yet"
    n = len(store["banners"])
    return f"Saved scan from {when(store['scanned'])} · {n} banner{'s' * (n != 1)}"


# ---------- stages <-> Daily specs ----------
def stage_key(bid, title, nth=1):
    """The Daily list's key for a stage: banner + title (+ which one, when a banner repeats a
    title). The same as daily_farm.custom_spec's, so ticks and parties carry over."""
    return f"{bid}|{title}" + (f"|{nth}" if nth and nth > 1 else "")


def stage_spec(banner, stage):
    return {"id": banner["id"], "list": banner["list"], "title": stage["title"],
            "ap": stage.get("ap"), "per_day": stage.get("per_day"), "nth": stage.get("nth", 1),
            "banner": banner["name"], "sub": stage.get("sub")}


def insert_specs(custom, new):
    """custom + new, each new spec right after the last one of its own banner (so a banner's
    stages stay together and run back to back), else at the end."""
    out = list(custom)
    for s in new:
        last = max((i for i, c in enumerate(out) if c["id"] == s["id"]), default=None)
        if last is None:
            out.append(s)
        else:
            out.insert(last + 1, s)
    return out


def group_specs(specs):
    """The Daily list in drawing order: [{"group": banner id or None, "name", "specs": [...]}].
    Neighbouring specs of the same banner make one group when there are 2 or more."""
    out = []
    for s in specs:
        if out and out[-1]["id"] == s["id"]:
            out[-1]["specs"].append(s)
        else:
            out.append({"id": s["id"], "name": s.get("banner") or s["name"], "specs": [s]})
    return [{"group": g["id"] if len(g["specs"]) > 1 else None, "name": g["name"],
             "specs": g["specs"]} for g in out]


# ---------- the picker ----------
def banner_state(banner, have_keys):
    """"other" (can't be added), "empty" (no stages read), "added" (every stage is on the list)
    or "open" (something left to add)."""
    if banner["kind"] == "other":
        return "other"
    if not banner["stages"]:
        return "empty"
    keys = [stage_key(banner["id"], s["title"], s.get("nth", 1)) for s in banner["stages"]]
    return "added" if all(k in have_keys for k in keys) else "open"


def shown_names(store):
    """{banner id: the name the picker shows}: its own, unless other banners of its list have
    the same one (2.5.3: the "Featuring Soul Shards" banners, one per set of units) - then its
    stages' own names after it ("Featuring Soul Shards: Bell Cranel +4"), else a number (a scan
    from before 2.5.3 didn't keep them)."""
    by = {}
    for b in store["banners"]:
        by.setdefault((b["list"], b["name"]), []).append(b)
    out = {}
    for (_, name), same in by.items():
        for i, b in enumerate(same, 1):
            subs = [short_title(s["title"], name, s.get("sub")) for s in b["stages"]
                    if s.get("sub")]
            out[b["id"]] = name if len(same) == 1 else \
                f"{name}: {subs[0]}" + (f" +{len(subs) - 1}" if len(subs) > 1 else "") if subs \
                else f"{name} ({i})"
    return out


def picker_view(store, have_keys, builtin_ids=(), show_added=False):
    """{"scanned", "sections": [{"list", "label", "banners": [...], "added": n, "other": n}]}:
    per list, the banners with something to add, how many are already on the list (shown too
    with show_added) and how many open a screen of their own (can't be added, only counted)."""
    sections, names = [], shown_names(store)
    for kind, label in LISTS:
        rows, added, other = [], 0, 0
        for b in store["banners"]:
            if b["list"] != kind:
                continue
            state = "added" if b["id"] in builtin_ids else banner_state(b, have_keys)
            if state == "other":
                other += 1
                continue
            if state == "added":
                added += 1
                if not show_added:
                    continue
            rows.append({"id": b["id"], "name": names[b["id"]], "state": state,
                         "stages": len(b["stages"])})
        sections.append({"list": kind, "label": label, "banners": rows, "added": added,
                         "other": other})
    return {"scanned": scanned_text(store), "sections": sections}


def short_title(title, group, sub=None):
    """A stage's own part when its banner's name starts it: "激闘クエスト 初級" -> "初級",
    "Phantom Soldier Manifestation ~Agatha~" -> "Agatha"; its own name when the row has one
    after the banner's ("Crystal Quest | Raging Fire Crystal Acquisition"), less the words it
    shares with the banner's at both ends ("Featuring Bell Cranel Soul Shards" under "Featuring
    Soul Shards" -> "Bell Cranel")."""
    if sub:
        a, b = sub.split(), (group or "").split()
        i = 0
        while i < min(len(a), len(b)) and a[i] == b[i]:
            i += 1
        j = 0
        while j < min(len(a), len(b)) - i and a[-1 - j] == b[-1 - j]:
            j += 1
        mid = a[i:len(a) - j]
        return " ".join(mid) if mid and (i or j) else sub
    if group and title.startswith(group):
        rest = title[len(group):].strip(" ~-–:")
        if rest:
            return rest
    return title


def banner_view(store, bid, have_keys, builtin_ids=()):
    """{"id", "name", "list", "info", "stages": [{"key", "title", "short", "ap", "per_day",
    "nth", "on_list"}]} for the picked banner, or None."""
    b = find(store, bid)
    if not b:
        return None
    builtin = bid in builtin_ids
    stages = [{**s, "key": stage_key(bid, s["title"], s.get("nth", 1)),
               "short": short_title(s["title"], b["name"], s.get("sub")),
               "on_list": builtin or stage_key(bid, s["title"], s.get("nth", 1)) in have_keys}
              for s in b["stages"]]
    n = len(stages)
    info = " · ".join(x for x in (dict(LISTS).get(b["list"], ""),
                                  f"{n} stage{'s' * (n != 1)}",
                                  f"read {when(b.get('read_at'))}") if x)
    return {"id": bid, "name": shown_names(store)[bid], "list": b["list"], "kind": b["kind"],
            "info": info,
            "stages": stages}


def stage_bits(stage):
    """"15 AP · 1/day" (what the picker shows beside a stage)."""
    return " · ".join(x for x in (f"{stage['ap']} AP" if stage.get("ap") else "",
                                  f"{stage['per_day']}/day" if stage.get("per_day")
                                  else "no daily limit") if x)


__all__ = ["SCAN_FILE", "LISTS", "empty", "load", "save", "make_banner", "banner_name", "short_title",
           "shown_names", "put_banner", "find", "scanned_text", "stage_key", "stage_spec", "insert_specs",
           "group_specs", "banner_state", "picker_view", "banner_view", "stage_bits"]
