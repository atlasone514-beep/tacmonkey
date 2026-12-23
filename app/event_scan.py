"""Event scanner: read every event's quests and their loot through the TAC Auto Tap mod (1.2+).

Start with the game on the Event Quest list (Quest > Event). For each event in the list: open it,
read every quest row (title, AP, attempts), and - unless survey only - open each quest's
magnifier (Quest Details) and read its Loot from the game data, then close back out. It finds
everything by the game's object names, not by screen positions, so it works for any event.
Never presses a quest itself, so no AP, tickets or attempts are used.

    python event_scan.py              every event: quests + loot
    python event_scan.py --survey     every event: quest rows only (quick)
    python event_scan.py glanz inazuma    only events whose id contains one of these

Results go to event_scan.json in the TACMonkey folder (one entry per event, saved after every
quest, so a re-run skips what's done; --fresh starts over).
"""
import json
import re
import sys
import time

import app_config
import way_back
from mod_client import ModClient, Stop

SCAN_FILE = app_config.APP_DIR / "event_scan.json"

# the mod shortens deep paths to their last parts, so match on short, telling pieces
EVENT_LIST, QUEST_LIST = "ChapterList", "QuestList"
EVENT_SCREEN = "EventQuestSelector/CanvasBoundsPanel/"   # on the event screen's Back buttons
LIST_ENTRY = re.compile(r"ChapterList/contents/viewport/list/([^/]+)\(Clone\)")
OUTSIDE = (0.12, 0.75)              # an empty spot: closes Quest Details
# a name may hold a tag from the game's text: "Ais Wallenstein Soul Shard <br>"
LOOT_RE = re.compile(r"[<,{]iname=([^,>]+),name=((?:[^,<>]|<[^>]*>)*),type=([^,>]+)")


def clean(t):
    return re.sub(r"<[^>]*>", "", t).replace("\xa0", " ").strip()   # "<br>" from the game's text


def parse_quest_text(text):
    """A quest row reads "Unit Lv20 Job Lv2 Recommended | Episode 1: ... | 10 | 0 | / | 3"
    -> {"title", "ap", "used", "max", "note"} (missing parts left out)."""
    parts = [clean(p) for p in text.split("|")]
    out = {}
    if "/" in parts:
        i = parts.index("/")
        if i > 0 and parts[i - 1].isdigit() and i + 1 < len(parts) and parts[i + 1].isdigit():
            out["used"], out["max"] = int(parts[i - 1]), int(parts[i + 1])
            parts = parts[:i - 1] + parts[i + 2:]
    nums = [p for p in parts if p.isdigit()]
    if nums:
        out["ap"] = int(nums[-1])
    words = [p for p in parts if p and not p.isdigit()]
    notes = [w for w in words if "Recommended" in w]
    titles = [w for w in words if w not in notes]
    if titles:
        out["title"] = titles[0]
    if notes:
        out["note"] = notes[0]
    return out


def parse_loot(reply):
    out = []
    for m in LOOT_RE.finditer(reply or ""):
        item = {"iname": m.group(1), "name": clean(m.group(2)), "type": m.group(3)}
        if item not in out:
            out.append(item)
    return out


class BannerNotice(RuntimeError):
    """The game answered a banner with a message box (its OK pressed): .text is what it said."""

    def __init__(self, name, text):
        super().__init__(f'{name}: the game says "{text}"')
        self.text = text


def notice_button(els):
    """The OK of a message box with that one button (Win_Btn_Decide...), or None. Its place
    differs with the box: 0.67 of the way down, or 0.76 (seen 2026-12-22). 2.8: never the Confirm
    of a question (Win_Btn_DecideCancel...: Cancel / Confirm - 2.7.2 took it for this one's OK)."""
    ok = way_back.message_ok(els)
    return ok if ok and "Win_Btn_Decide" in ok["path"] else None


class EventScanner(ModClient):
    def __init__(self, log=print, stop=None, status=None):
        super().__init__(log, stop)
        self.status = status or (lambda text: None)

    def elements(self, usable=True):
        """Only what's on top and pressable, unless usable=False."""
        return super().elements(usable)

    def find(self, part, els=None, text=None):
        for e in (els if els is not None else self.elements()):
            if part in e["path"] and (text is None or clean(e.get("text", "")).startswith(text)):
                return e
        return None

    # ---------- where are we ----------
    def on_event_list(self):
        return bool(self.find(EVENT_SCREEN + EVENT_LIST + "/Bottom/back"))

    def on_quest_list(self):
        return bool(self.find(EVENT_SCREEN + QUEST_LIST + "/Bottom/back"))

    def detail_open(self):
        """Quest Details is up: its own dark background sits under the empty spot (only that
        is ever tapped to close it, so nothing behind the window gets pressed)."""
        return "QuestDetail" in self.send(f"probe {OUTSIDE[0]} {OUTSIDE[1]}")

    def close_detail(self):
        for _ in range(4):
            if not self.detail_open():
                return
            self.tap(OUTSIDE)
            self.sleep(1.2)
        raise RuntimeError("Quest Details didn't close")

    def back_to_event_list(self):
        for _ in range(6):
            if self.on_event_list():
                return
            if self.detail_open():
                self.close_detail()
            else:
                b = self.find(EVENT_SCREEN + QUEST_LIST + "/Bottom/back")
                if not b:
                    raise RuntimeError("not on an event screen - open Quest > Event first")
                self.tap((b["x"], b["y"]))
            self.sleep(2.0)
        raise RuntimeError("couldn't get back to the event list")

    # ---------- event list ----------
    def scroll_list(self, which, v):
        anchor = self.find(which + "/contents/viewport/list/")
        if anchor:
            self.send(f"scroll {anchor['x']:.4f} {anchor['y']:.4f} {v}")
            self.sleep(0.6)

    def visible_events(self):
        out = {}
        for e in self.elements():
            m = LIST_ENTRY.search(e["path"])
            if m and 0.2 < e["y"] < 0.92:
                out.setdefault(m.group(1), e)
        return out

    walk_at, walk_step = 1.0, 0.1   # where the last walk got to, and how far its stops were apart

    def walk_events(self, step=0.1, least=0.0125, start=1.0, end=0.0):
        """Scroll the event list from top to bottom: (scroll value, visible_events()) at each
        stop. 2.5.3: a stop that shows none of the banners of the one before went too far - on a
        long list (Event Quest, ~30 banners) a tenth of it is more than the screen shows, and a
        banner between two stops was never seen (two of the Featuring Soul Shards banners) - so
        it is made again half as far. Leaves the list at the top. start / end: only that part."""
        v, last = start, None
        while True:
            self.scroll_list(EVENT_LIST, v)
            here = self.visible_events()
            if last and here and not set(here) & set(last[1]) and step > least:
                step /= 2   # too far: the same stop again, half as far from the one before
                v = min(1.0, last[0] - step)
                continue
            for name in here:
                self.noted()[name] = v
            self.walk_at, self.walk_step = v, step
            yield v, here
            if v <= end:
                break
            last = (v, here) if here else last
            v = max(end, v - step)
        self.scroll_list(EVENT_LIST, 1)

    def noted(self):
        """{event id: the scroll value it was last seen at} (2.7)."""
        if "seen_at" not in self.__dict__:
            self.seen_at = {}
        return self.seen_at

    def stops_for(self, name):
        """Where to look for an event, the quickest first: what shows already, where it was seen
        last (each stage of the Daily run used to walk the ~30 banners again, 30 s a time), then
        the whole list."""
        yield None, self.visible_events()
        v = self.noted().get(name)
        if v is not None:
            for _ in range(2):   # 2.7.2: a list that has just filled jumps back to its top once
                self.scroll_list(EVENT_LIST, v)
                here = self.visible_events()
                if name in here:
                    break
                self.sleep(0.8)
            yield v, here
        # 2.7.2: on from where the last one was (the next stage's banner is usually just below it;
        # from the top each time was ~40 scrolls, 25 s a stage), then the part above
        at = self.walk_at
        yield from self.walk_events(step=self.walk_step, start=at)
        if at < 1:
            yield from self.walk_events(step=self.walk_step, end=at)

    def list_events(self):
        """Every event id in the list, top to bottom (the list is scrolled through)."""
        seen = []
        for _v, here in self.walk_events():
            for name, e in sorted(here.items(), key=lambda kv: kv[1]["y"]):
                if name not in seen:
                    seen.append(name)
        return seen

    def settled_event(self, name, hold=0.5, timeout=4.0):
        """The event's list entry once it stays in the same place for `hold` s (a list that has
        just opened, from the home screen say, is still sliding in), or None."""
        last, since, end = None, time.time(), time.time() + timeout
        while time.time() < end:
            e = self.visible_events().get(name)
            spot = (round(e["x"], 3), round(e["y"], 3)) if e else None
            if spot != last:
                last, since = spot, time.time()
            elif spot and time.time() - since >= hold:
                return e
            self.sleep(0.15)
        return self.visible_events().get(name)

    SLOW_OPEN = 15.0    # s more for a banner's quest list once the banner list has gone
    LIST_FILLS = 6.0    # s a list that has just come up gets to show its first banners

    def wait_banners(self):
        """The banners on screen once there are any. 2.7.2: back from a battle the list is open
        a moment before its banners are - searched right then it has nothing to scroll, and the
        stage was "not in the list" within a second (2026-12-21, after every stage played)."""
        self.wait_for(self.visible_events, self.LIST_FILLS)
        return self.visible_events()

    def notice(self, name):
        """2.7.2: a message box came up for the banner just pressed ("No attempts left for
        today."): read it, press its OK and raise BannerNotice."""
        ok = notice_button(self.elements())
        if not ok:
            return
        root = next(p for p in ok["path"].split("/") if "Win_Btn_Decide" in p)
        r = self.send(f"texts {root}") or ""
        try:
            text = clean(json.loads(r[3:])) if r.startswith("ok ") else ""
        except ValueError:
            text = ""
        text = re.sub(r"\s*\|\s*OK$", "", text) or "?"
        self.tap((ok["x"], ok["y"]))
        self.wait_for(lambda: not notice_button(self.elements()), 5)
        raise BannerNotice(name, text)

    def open_event(self, name, tries=3):
        self.back_to_event_list()
        self.wait_banners()
        for v, here in self.stops_for(name):   # 2.7: without gaps, as the scan (2.5.3)
            if name not in here:
                continue
            e = self.settled_event(name)
            if not e and v is None:   # it was sliding past as the list opened: look for it
                continue
            for _ in range(tries):
                e = e or self.settled_event(name)
                if not e:
                    break
                self.tap((e["x"], e["y"]))
                self.wait_for(lambda: self.on_quest_list() or notice_button(self.elements()), 8)
                self.notice(name)
                if self.on_quest_list():
                    self.sleep(1.0)
                    return
                if not self.on_event_list():
                    # 2.7.2: between the two lists on a slow PC: it gets longer to open
                    if self.wait_for(self.on_quest_list, self.SLOW_OPEN):
                        self.sleep(1.0)
                        return
                    self.notice(name)
                    break   # something else opened: not ours to retry
                e = None
            raise RuntimeError(f"{name}: the event's quest list didn't open")
        raise RuntimeError(f"{name}: not in the event list")

    # ---------- quest list ----------
    def visible_quests(self):
        """[(row, info button)] for the quest rows on screen."""
        els = self.elements()
        rows = [e for e in els if QUEST_LIST + "/contents/viewport/list/" in e["path"]
                and e["path"].endswith("(Clone)") and e.get("text")]
        infos = [e for e in els if QUEST_LIST in e["path"] and e["path"].endswith("btn_info")]
        out = []
        for r in rows:
            near = min(infos, key=lambda i: abs(i["y"] - r["y"]), default=None)
            if near is not None and abs(near["y"] - r["y"]) > 0.08:
                near = None
            out.append((r, near))
        return out

    def list_quests(self):
        """Every quest row of the open event, top to bottom: parsed text + kind of row."""
        seen, order = {}, []
        for step in range(21):
            self.scroll_list(QUEST_LIST, 1 - step / 20)
            for r, _ in sorted(self.visible_quests(), key=lambda q: q[0]["y"]):
                text = clean(r["text"])
                if text not in seen:
                    kind = re.search(r"/([^/]+)\(Clone\)$", r["path"]).group(1)
                    seen[text] = {**parse_quest_text(r["text"]), "row": kind, "text": text}
                    order.append(text)
            if step and not self.find(QUEST_LIST + "/contents/Down"):
                break
        self.scroll_list(QUEST_LIST, 1)
        return [seen[t] for t in order]

    def read_loot(self, text):
        """Open the quest row's magnifier, read its Loot, close it again."""
        for step in range(21):
            self.scroll_list(QUEST_LIST, 1 - step / 20)
            hit = next(((r, i) for r, i in self.visible_quests() if clean(r["text"]) == text), None)
            if hit and 0.2 < hit[0]["y"] < 0.88:
                break
        else:
            raise RuntimeError(f"quest row not found again: {text[:50]}")
        row, info = hit
        if not info:
            return None, "no magnifier on this row"
        opened = False
        for _ in range(3):
            self.tap((info["x"], info["y"]))
            if self.wait_for(self.detail_open, 5):
                opened = True
                break
        if not opened:
            return None, "Quest Details didn't open"
        self.sleep(0.8)
        self.send("scroll 0.5 0.5 0")
        self.sleep(1.0)
        loot, reply = [], ""
        for _ in range(3):
            reply = self.send("itemsof droplist", timeout=12)
            loot = parse_loot(reply)
            if loot:
                break
            self.sleep(1.0)
        self.close_detail()
        return loot, (None if loot else f"no loot read ({reply[:80]})")

    # ---------- scan here (the Dev page) ----------
    STANDARD = ("/contents/", "/Bottom/", "ChapterDetail", "Ranking", "OtherQuest", "BtnEventShop")

    def screen(self):
        """"detail" (Quest Details open), "quest_list" (an event's quests), "event_list" or None."""
        if self.detail_open():
            return "detail"
        if self.on_quest_list():
            return "quest_list"
        if self.on_event_list():
            return "event_list"
        return None

    def extras(self):
        """Buttons on the event screen that aren't the usual ones (e.g. a Normal / Hard switch):
        kept with a scan so a farm can find its way back to that place."""
        out = []
        for e in self.elements():
            if EVENT_SCREEN in e["path"] and not any(k in e["path"] for k in self.STANDARD):
                out.append({"path": e["path"], "text": clean(e.get("text", "")),
                            "x": round(e["x"], 3), "y": round(e["y"], 3)})
        return out

    def scan_open_list(self, tab=None, progress=None):
        """Every quest of the quest list that is open now, with its loot. tab: a label for this
        place (e.g. "Hard") when the event has more than one list."""
        if self.screen() != "quest_list":
            raise RuntimeError("open an event's quest list in the game first")
        extras = self.extras()
        quests = self.list_quests()
        out = []
        for i, q in enumerate(quests, 1):
            if progress:
                progress(f"{i}/{len(quests)} {q.get('title', '')}")
            loot, err = self.read_loot(q["text"])
            q = {k: v for k, v in q.items() if k != "text"}
            q["loot"] = loot or []
            if tab:
                q["tab"] = tab
            if err:
                q["error"] = err
            out.append(q)
        return out, extras

    def scan_open_detail(self):
        """The loot of the Quest Details that is open now (for screens the list scan doesn't know)."""
        if not self.detail_open():
            raise RuntimeError("open a quest's details (the magnifier) in the game first")
        self.send("scroll 0.5 0.5 0")
        self.sleep(1.0)
        for _ in range(3):
            loot = parse_loot(self.send("itemsof droplist", timeout=12))
            if loot:
                return loot
            self.sleep(1.0)
        raise RuntimeError("couldn't read the Loot of the open Quest Details")

    def event_choices(self, progress=None):
        """[(event id, its first quest's title)] for the event list, so events can be told
        apart (their banners are pictures). Ends back on the event list."""
        self.back_to_event_list()
        out = []
        for name in self.list_events():
            if progress:
                progress(name)
            self.open_event(name)
            rows = sorted(self.visible_quests(), key=lambda q: q[0]["y"])
            first = parse_quest_text(rows[0][0]["text"]).get("title", "") if rows else ""
            out.append((name, first))
            self.back_to_event_list()
        return out

    def scan_event(self, name, tab=None, progress=None):
        """Open an event from the list, scan its quest list, come back."""
        self.open_event(name)
        try:
            return self.scan_open_list(tab, progress)
        finally:
            self.back_to_event_list()

    # ---------- run ----------
    def run(self, only=(), survey=False, fresh=False):
        results = {} if fresh or not SCAN_FILE.exists() else \
            json.loads(SCAN_FILE.read_text(encoding="utf-8"))
        save = lambda: SCAN_FILE.write_text(json.dumps(results, indent=1, ensure_ascii=False),
                                            encoding="utf-8")
        try:
            self.back_to_event_list()
            events = self.list_events()
            self.log(f"{len(events)} events in the list: {', '.join(events)}")
            for name in events:
                if only and not any(o.lower() in name.lower() for o in only):
                    continue
                ev = results.setdefault(name, {"id": name})
                self.log(f"{name}")
                self.status(f"Scanning {name}")
                self.open_event(name)
                quests = self.list_quests()
                old = {q["text"]: q for q in ev.get("quests", [])}
                ev["quests"] = [{**q, **{k: old[q["text"]][k] for k in ("loot",)
                                         if k in old.get(q["text"], {})}} for q in quests]
                ev["scanned"] = time.strftime("%Y-%m-%d %H:%M")
                save()
                for q in ev["quests"]:
                    tag = f"  {q.get('title', q['text'][:40])}  ({q.get('ap', '?')} AP" + \
                          (f", {q['used']}/{q['max']}" if "max" in q else "") + ")"
                    if survey or q.get("loot"):
                        self.log(tag + (f"  - {len(q['loot'])} loot" if q.get("loot") else ""))
                        continue
                    loot, err = self.read_loot(q["text"])
                    if loot:
                        q["loot"] = loot
                        q.pop("error", None)
                    else:
                        q["error"] = err
                    coins = [x["name"] for x in loot or [] if x["type"].startswith("Event")]
                    self.log(tag + (f"  - {len(loot)} loot" + (f", event: {coins}" if coins else "")
                                    if loot else f"  [{err}]"))
                    save()
                self.back_to_event_list()
            self.log("Event scan finished.")
            return "Finished."
        except Stop:
            self.log("Event scan stopped.")
            return "Stopped."


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = sys.argv[1:]
    print(EventScanner().run(only=[a for a in args if not a.startswith("--")],
                             survey="--survey" in args, fresh="--fresh" in args))
