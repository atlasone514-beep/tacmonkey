"""The 2.0 window's page state without any window: settings, Box events / Genesis picks, Daily
stages, Leaves. Ported from the Tk mixins (farm_ui_box, farm_ui_genesis, farm_ui_daily) so the
WebView pages (app/web) and api.py work from the same data and files as the Tk window:
ui_settings.json keeps the same keys, so either window can be opened on the same folder.
"""
import json
import re

import app_config
import box_farm
import daily_farm
import daily_model
import genesis_farm
import live_data
import shard_day
from party import KEEP

SETTINGS = app_config.APP_DIR / "ui_settings.json"
KIND_NAMES = {"event": "Events", "archive": "Archive", "genesis": "Genesis"}


# ---------- settings (shared with the Tk window) ----------
class Settings(dict):
    """ui_settings.json as a dict. save() writes it back, keeping keys it doesn't know."""

    def __init__(self, path=None):
        super().__init__()
        self.path = path or SETTINGS
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                self.update(d)
        except (OSError, ValueError):
            pass

    def save(self):
        try:
            self.path.write_text(json.dumps(dict(self), indent=2),   # ASCII: the 1.9 window reads it too
                                 encoding="utf-8")
        except OSError:
            pass

    def flag(self, key, default=False):
        return bool(self.get(key, default))


def leaf_settings(s):
    return genesis_farm.leaf_settings(s.get("leaf_per"), s.get("leaf_most"), s.get("leaf_floor"),
                                      s.get("leaf_item"))


def fmt_wait(secs):
    h, m = secs // 3600, secs // 60 % 60
    return f"{h} h {m:02d} m" if h else f"{m} min"


# ---------- Box events + Genesis Hard ----------
class Box:
    """The live box events and Genesis Hard units, with the player's ticks from the settings."""

    def __init__(self, settings, live=None):
        self.s = settings
        self.reload(live)

    def reload(self, live=None):
        self.live = live if live is not None else live_data.load()
        self.units = live_data.units(self.live)          # {unit: [quests]} (no EX stages)
        self.exev = {eid: live_data.ex_quests(ev)         # {event id: its EX stages}, 2.2.1
                     for eid, ev in self.live.get("events", {}).items() if live_data.ex_quests(ev)}
        self.owners = box_farm.quest_owners(self.live)
        self.mains = box_farm.main_events(self.live)
        self.pics = live_data.portraits(self.live)
        try:
            self.gdata = genesis_farm.load_data("hard")      # {unit: {"stages": [...]}}
        except (OSError, ValueError):
            self.gdata = {}
        self.gowners = genesis_farm.shared_owners(self.gdata) if self.gdata else {}
        codes = live_data.portrait_codes()   # Genesis units: the portrait from the shard's id
        self.gpics = {u: live_data.guess_portrait(d.get("item", ""), codes)
                      for u, d in self.gdata.items()}
        try:
            ex = json.loads(app_config.RES_DIR.joinpath("genesis_extra.json")
                            .read_text(encoding="utf-8"))
        except (OSError, ValueError):
            ex = {}
        self.exdata = dict(sorted(((k, v) for k, v in ex.items() if k.startswith("ch")),
                                  key=lambda kv: -int(kv[0][2:])))   # newest chapter first

    # ticks: units ("box"), Genesis units ("hard"), events whose EX stages are ticked ("boxex")
    PICK_KEYS = {"box": "box_units", "hard": "genesis_units", "boxex": "box_ex"}

    def picks(self, mode="box"):
        have = {"box": self.units, "boxex": self.exev}.get(mode, self.gdata)
        return [u for u in self.s.get(self.PICK_KEYS.get(mode, "genesis_units")) or []
                if u in have]

    def set_pick(self, mode, unit, on):
        key = self.PICK_KEYS.get(mode, "genesis_units")
        cur = [u for u in self.s.get(key, []) if u != unit]
        if on:
            cur.append(unit)
        self.s[key] = cur
        self.s.save()

    def counts(self, mode="box"):
        """{pick: quests / stages to farm}: a saved count at its most (or none) means all."""
        have = self.units if mode == "box" else self.gdata
        saved = self.s.get("box_counts" if mode == "box" else "genesis_counts") or {}
        out = {}
        for k, v in have.items():
            n = len(v) if mode == "box" else len(v["stages"])
            c = saved.get(k)
            out[k] = n if not isinstance(c, int) or c >= n else max(1, c)
        return out

    def set_count(self, mode, unit, n):
        """Trim a unit: farm only its first n quests / stages (n at its most, or none: all)."""
        have = self.units if mode == "box" else self.gdata
        if unit not in have:
            return
        most = len(have[unit]) if mode == "box" else len(have[unit]["stages"])
        key = "box_counts" if mode == "box" else "genesis_counts"
        saved = dict(self.s.get(key) or {})
        try:
            n = int(n)
        except (TypeError, ValueError):
            n = most
        if n >= most:
            saved.pop(unit, None)
        else:
            saved[unit] = max(1, n)
        self.s[key] = saved
        self.s.save()

    # the party played with on auto (2.2): ONE for every box event and Genesis stage (the user,
    # 2026-12-13: not per event)
    def party(self):
        p = self.s.get("box_party")
        return p if isinstance(p, str) and p else "Keep current"

    def set_party(self, name):
        self.s["box_party"] = name if isinstance(name, str) and name and name != "Keep current" else None
        self.s.save()

    def party_for(self, key):
        """The party for any box stage (its day key isn't needed: one party for all)."""
        return self.party()

    def party_text(self):
        p = self.party()
        return f"party {p}" if p != "Keep current" else "the party the game has"

    def solo_now(self):
        return True if self.s.flag("box_solo") else frozenset(self.s.get("box_solo_events") or ())

    def set_solo(self, eid, on):
        """Solo stages only for every event (eid "*") or for one event (its header's switch, as
        the 1.9 window): all events ticked one by one turns the all-events switch on."""
        every = set(self.live.get("events", {}))
        if eid == "*":
            self.s["box_solo"], self.s["box_solo_events"] = bool(on), []
        else:
            evs = box_farm.solo_events(self.live, self.solo_now())
            (evs.add if on else evs.discard)(eid)
            allon = bool(every) and every <= evs
            self.s["box_solo"] = allon
            self.s["box_solo_events"] = [] if allon else sorted(evs)
        self.s.save()

    def main_only(self):
        return self.s.flag("box_main_only")

    def skipped(self, eid, unit):
        """Main event only leaves this ticked unit out of this event."""
        return self.main_only() and box_farm.off_main(self.live, eid, unit, self.mains)

    def order(self):
        return live_data.clear_order(self.live, self.s.get("box_order") or None)

    def order_text(self, order=None):
        return " › ".join(KIND_NAMES[k] for k in (order or self.order()))

    def events_in_order(self):
        order = self.order()
        evs = list(self.live.get("events", {}).items())
        return sorted(evs, key=lambda kv: order.index(live_data.event_kind(kv[1])))

    def unit_quests(self, unit):
        return box_farm.unit_quests(self.live, unit, self.picks("box"), self.solo_now(),
                                    self.units, self.owners)

    def jobs(self):
        """[(kind, event id, units)] in the clearing order (as farm_ui_box.box_jobs)."""
        picks, gpicks, ex = self.picks("box"), self.picks("hard"), set(self.picks("boxex"))
        jobs = []
        for eid, _ev in self.events_in_order():
            here = [u for u in picks if any(q["event"] == eid for q in self.unit_quests(u))
                    and not self.skipped(eid, u)]
            if here or eid in ex:   # an event with only its EX stages ticked: units []
                jobs.append(("box", eid, here))
        if gpicks:
            jobs.append(("genesis", None, list(gpicks)))
        order = self.order()
        rank = lambda j: order.index("genesis" if j[0] == "genesis"
                                     else live_data.event_kind(self.live["events"][j[1]]))
        return sorted(jobs, key=rank)

    # Ex Genesis: one pick per chapter, skip-ticketing its Extra stages
    def ex_picks(self):
        return [k for k in self.s.get("ex_units") or [] if k in self.exdata]

    def set_ex(self, key, on):
        if key == "*":   # all, or none when all are ticked already
            cur = [] if len(self.ex_picks()) == len(self.exdata) else list(self.exdata)
        else:
            cur = [k for k in self.ex_picks() if k != key] + ([key] if on else [])
        self.s["ex_units"] = [k for k in self.exdata if k in cur]
        self.s.save()

    def ex_view(self):
        picks = set(self.ex_picks())
        rows = []
        for k, d in self.exdata.items():
            ch = int(k[2:])
            units = sorted({u for u, g in self.gdata.items()
                            for st in g["stages"] if st["chapter"] == ch}, key=str.lower)
            rows.append({"key": k, "title": chapter_title(d.get("name", k)), "units": units,
                         "stages": len(d.get("stages") or []), "on": k in picks})
        on = [r for r in rows if r["on"]]
        return {"rows": rows, "ticked": len(on), "stages": sum(r["stages"] for r in on)}

    def view(self):
        """What the Box events page shows: groups in the clearing order, each with its rows
        (quest counts left today) and the unit tiles."""
        c = box_farm.DayCounter()
        picks, gpicks = set(self.picks("box")), set(self.picks("hard"))
        expicks = set(self.picks("boxex"))
        groups, total_left = [], 0
        counts, gcounts = self.counts("box"), self.counts("hard")
        for kind in self.order():
            if kind == "genesis":
                if not self.gdata:
                    continue
                rows = []
                for u in sorted(self.gdata, key=str.lower):   # A to Z, as the 1.9 window
                    sts = genesis_farm.unit_stages(self.gdata, u, gpicks,
                                                   self.s.flag("genesis_solo"), self.gowners)
                    left = sum(1 for st in sts
                               if not c.finished(f"genesis|{st['stage']}", genesis_farm.SKIPS))
                    on = u in gpicks
                    total_left += left if on else 0
                    rows.append({"mode": "hard", "unit": u, "title": u, "on": on,
                                 "count": gcounts.get(u), "most": len(self.gdata[u]["stages"]),
                                 "sub": "Hard " + ", ".join(st["stage"] for st in sts[:2])
                                 + (" …" if len(sts) > 2 else ""),
                                 "left": left, "of": len(sts), "pic": self.gpics.get(u)})
                groups.append({"kind": kind, "name": "Genesis (Hard)", "rows": rows})
                continue
            for eid, ev in self.events_in_order():
                if live_data.event_kind(ev) != kind:
                    continue
                rows, mains = [], set(live_data.main_units(ev))
                solo_here = eid in box_farm.solo_events(self.live, self.solo_now())
                for u, qs in self.units.items():
                    mine = [q for q in self.unit_quests(u) if q["event"] == eid]
                    if not mine:
                        continue
                    left = sum(1 for q in mine if not c.finished(box_farm.quest_key(eid, q),
                                                                 q.get("max") or 1))
                    on, skip = u in picks, self.skipped(eid, u)
                    total_left += left if on and not skip else 0
                    rows.append({"mode": "box", "unit": u, "title": ev.get("name") or eid,
                                 "count": counts.get(u), "most": len(self.units[u]),
                                 "on": on, "left": left, "of": len(mine), "skip": skip,
                                 "sub": "Main unit" if u in mains else
                                 ("main event only" if skip else ""), "main": u in mains,
                                 "pic": self.pics.get(u)})
                exq = self.exev.get(eid)
                if exq:   # 2.2.1: the EX stages, one tile next to the units, skip tickets only
                    left = sum(1 for q in exq if not c.finished(box_farm.quest_key(eid, q),
                                                                q.get("max") or 1))
                    on = eid in expicks
                    total_left += left if on else 0
                    rows.append({"mode": "boxex", "unit": "EX stages", "key": eid,
                                 "title": ev.get("name") or eid, "on": on, "left": left,
                                 "of": len(exq), "skip": False, "sub": "skip tickets",
                                 "main": False, "pic": None})
                if rows:
                    left, total = box_farm.left_today(self.live, c, eid)
                    groups.append({"kind": kind, "eid": eid, "name": ev.get("name") or eid,
                                   "group": KIND_NAMES[kind], "left": left, "total": total,
                                   "solo": solo_here, "rows": rows})
        return {"groups": groups, "left": total_left, "order": self.order(),
                "order_text": self.order_text(), "mine": bool(self.s.get("box_order")),
                "solo": self.s.flag("box_solo"), "main_only": self.main_only(),
                "multi": any(len([g for g in groups if g.get("eid") and
                                  any(r["unit"] == u for r in g["rows"])]) > 1
                             for u in self.mains),
                "leaves": self.s.flag("vcr_leaves", True),
                "play": self.s.flag("box_play"),
                "party": self.party(),
                "parties": ["Keep current"] + [n for n in self.s.get("parties") or []
                                               if isinstance(n, str)],
                "shards_today": sum(sum(r.values()) for r in shard_day.load()["rows"].values()),
                "archive_unlock": self.s.flag("archive_unlock", True),
                "reset": fmt_wait(box_farm.until_reset()),
                "events": len(self.live.get("events", {}))}


def chapter_title(name):
    """'Chapter 8, Part 2: Pride Illuminates the World' from the game's chapter name (as the 1.9
    window's Ex list)."""
    head = re.match(r"\s*(Final Chapter|Chapter\s*\d+)", name)
    title = re.search(r'"([^"]+)"', name)
    part = re.search(r"\((?:Part\s*)?(One|Two|Three|\d)\)", name)
    num = {"One": "1", "Two": "2", "Three": "3"}.get(part.group(1), part.group(1)) if part else None
    h = head.group(1) if head else ""
    t = title.group(1) if title else re.sub(r"\(.*?\)", "", name[len(h):]).strip(' :"')
    return (f"{h}, Part {num}: {t}" if num else f"{h}: {t}") if h else name


# ---------- Daily ----------
class Daily:
    """Daily stages: the built-in ones and the player's own, ticks, parties, today's counts."""

    def __init__(self, settings):
        self.s = settings

    def _d(self):
        d = self.s.get("daily")
        if not isinstance(d, dict):
            d = self.s["daily"] = {}
        return d

    def specs(self):
        d = self._d()
        custom = [daily_farm.custom_spec(c) for c in d.get("custom") or []
                  if isinstance(c, dict) and c.get("id") and c.get("title")]
        return daily_farm.builtin_specs() + custom

    def ticked(self):
        d, keys = self._d(), [s["key"] for s in self.specs()]
        if not isinstance(d.get("ticked"), list):
            return set(keys)
        known = d.get("known") if isinstance(d.get("known"), list) else keys
        return {k for k in keys if k in d["ticked"] or k not in known}   # new built-ins: on

    def party(self, key):
        return (self._d().get("party") or {}).get(key, KEEP)

    RUNS_MAX = 99

    def runs(self, key):
        """The player's own runs a day for a stage (None: the game's count)."""
        n = (self._d().get("runs") or {}).get(key)
        return n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else None

    def set_runs(self, key, n):
        r = self._d().setdefault("runs", {})
        try:
            n = int(n) if n not in (None, "") else 0
        except (TypeError, ValueError):
            n = 0
        if n <= 0:
            r.pop(key, None)                    # blank / 0: back to the game's count
        else:
            r[key] = min(n, self.RUNS_MAX)
        self.s.save()

    CUSTOM_KEYS = ("id", "list", "title", "ap", "per_day", "nth", "banner", "sub")   # as the 1.9 window saves them

    def custom(self):
        return [daily_farm.custom_spec(c) for c in self._d().get("custom") or []
                if isinstance(c, dict) and c.get("id") and c.get("title")]

    def _save_custom(self, specs):
        self._d()["custom"] = [{x: s.get(x) for x in self.CUSTOM_KEYS} for s in specs]
        self.s.save()

    def add(self, specs):
        """New stages from the "+ Add stages" picker, each after its own banner's (ticked)."""
        self._save_custom(daily_model.insert_specs(self.custom(), specs))

    def remove(self, keys):
        keys = set(keys)
        gone = [s for s in self.custom() if s["key"] in keys]
        self._save_custom([s for s in self.custom() if s["key"] not in keys])
        party, runs = self._d().get("party") or {}, self._d().get("runs") or {}
        for s in gone:
            party.pop(s["key"], None)
            runs.pop(s["key"], None)
        self.s.save()
        return gone

    def counts(self):
        c = self._d().get("counts") or {}
        return c.get("c", {}) if c.get("day") == box_farm.game_day() else {}

    def rows(self):
        on = self.ticked()
        return [{**spec, "party": self.party(spec["key"]), "runs": self.runs(spec["key"])}
                for spec in self.specs() if spec["key"] in on]

    def set_tick(self, key, on):
        d, keys = self._d(), [s["key"] for s in self.specs()]
        t = self.ticked()
        (t.add if on else t.discard)(key)
        d["ticked"], d["known"] = [k for k in keys if k in t], keys
        self.s.save()

    def set_party(self, key, name):
        p = self._d().setdefault("party", {})
        if name == KEEP:
            p.pop(key, None)
        else:
            p[key] = name
        self.s.save()

    def set_counts(self, counts):
        d, day = self._d(), box_farm.game_day()
        c = d.get("counts") if isinstance(d.get("counts"), dict) else {}
        if c.get("day") != day:
            c = {"day": day, "c": {}}
        c["c"].update({k: list(v) for k, v in counts.items()})
        d["counts"] = c
        self.s.save()

    def view(self):
        on, c = self.ticked(), self.counts()
        rows, ap_day, runs_day, left = [], 0, 0, 0
        for spec in self.specs():
            k, ap = spec["key"], spec.get("ap") or 0
            used, limit = c.get(k, (None, spec.get("per_day")))
            runs = self.runs(k)
            goal = daily_farm.goal_of(limit, runs)
            a = goal or 1
            full = bool(goal) and used is not None and used >= goal
            if k in on:
                ap_day += ap * a
                runs_day += a
                left += not full
            group = "My stages" if spec.get("custom") else (
                "Event Quest" if spec.get("list") == "event" else "Daily Quests")
            rows.append({"key": k, "title": (spec.get("name") if spec.get("custom") else None) or spec.get("title") or k, "ap": ap, "a": a,
                         "runs": runs, "limit": limit, "custom": bool(spec.get("custom")),
                         "used": used, "on": k in on, "full": full, "group": group,
                         "party": self.party(k)})
        d = self._d()
        return {"rows": rows, "ticked": len(on), "ap": ap_day, "runs": runs_day, "left": left,
                "read": bool(c), "home": d.get("home", True), "restore": d.get("restore", True),
                "leaves": d.get("leaves", False), "reset": fmt_wait(box_farm.until_reset()),
                "parties": [KEEP] + [p for p in self.s.get("parties") or [] if isinstance(p, str)]}


__all__ = ["Settings", "Box", "Daily", "leaf_settings", "fmt_wait", "KIND_NAMES"]
