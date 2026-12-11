"""The 2.0 window's page state without any window: settings, Box events / Genesis picks, Daily
stages, Leaves. Ported from the Tk mixins (farm_ui_box, farm_ui_genesis, farm_ui_daily) so the
WebView pages (app/web) and api.py work from the same data and files as the Tk window:
ui_settings.json keeps the same keys, so either window can be opened on the same folder.
"""
import json

import app_config
import box_farm
import daily_farm
import genesis_farm
import live_data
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
    return genesis_farm.leaf_settings(s.get("leaf_per"), s.get("leaf_most"), s.get("leaf_floor"))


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
        self.units = live_data.units(self.live)          # {unit: [quests]}
        self.owners = box_farm.quest_owners(self.live)
        self.pics = live_data.portraits(self.live)
        try:
            self.gdata = genesis_farm.load_data("hard")      # {unit: {"stages": [...]}}
        except (OSError, ValueError):
            self.gdata = {}
        self.gowners = genesis_farm.shared_owners(self.gdata) if self.gdata else {}

    # ticks
    def picks(self, mode="box"):
        have = self.units if mode == "box" else self.gdata
        return [u for u in self.s.get("box_units" if mode == "box" else "genesis_units", [])
                if u in have]

    def set_pick(self, mode, unit, on):
        key = "box_units" if mode == "box" else "genesis_units"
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

    def solo_now(self):
        return True if self.s.flag("box_solo") else frozenset(self.s.get("box_solo_events") or ())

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
        picks, gpicks = self.picks("box"), self.picks("hard")
        jobs = []
        for eid, _ev in self.events_in_order():
            here = [u for u in picks if any(q["event"] == eid for q in self.unit_quests(u))]
            if here:
                jobs.append(("box", eid, here))
        if gpicks:
            jobs.append(("genesis", None, list(gpicks)))
        order = self.order()
        rank = lambda j: order.index("genesis" if j[0] == "genesis"
                                     else live_data.event_kind(self.live["events"][j[1]]))
        return sorted(jobs, key=rank)

    def view(self):
        """What the Box events page shows: groups in the clearing order, each with its rows
        (quest counts left today) and the unit tiles."""
        c = box_farm.DayCounter()
        picks, gpicks = set(self.picks("box")), set(self.picks("hard"))
        groups, total_left = [], 0
        for kind in self.order():
            if kind == "genesis":
                if not self.gdata:
                    continue
                rows = []
                for u in sorted(self.gdata, key=lambda u: (-max(s["chapter"] for s in
                                                                 self.gdata[u]["stages"]), u)):
                    sts = genesis_farm.unit_stages(self.gdata, u, gpicks,
                                                   self.s.flag("genesis_solo"), self.gowners)
                    left = sum(1 for st in sts
                               if not c.finished(f"genesis|{st['stage']}", genesis_farm.SKIPS))
                    on = u in gpicks
                    total_left += left if on else 0
                    rows.append({"mode": "hard", "unit": u, "title": u, "on": on,
                                 "sub": "Hard " + ", ".join(st["stage"] for st in sts[:2])
                                 + (" …" if len(sts) > 2 else ""),
                                 "left": left, "of": len(sts), "pic": None})
                groups.append({"kind": kind, "name": "Genesis (Hard)", "rows": rows})
                continue
            for eid, ev in self.events_in_order():
                if live_data.event_kind(ev) != kind:
                    continue
                rows = []
                for u, qs in self.units.items():
                    mine = [q for q in self.unit_quests(u) if q["event"] == eid]
                    if not mine:
                        continue
                    left = sum(1 for q in mine if not c.finished(box_farm.quest_key(eid, q),
                                                                 q.get("max") or 1))
                    on = u in picks
                    total_left += left if on else 0
                    rows.append({"mode": "box", "unit": u, "title": ev.get("name") or eid,
                                 "on": on, "left": left, "of": len(mine),
                                 "sub": "Main unit" if u in live_data.main_units(ev) else "",
                                 "pic": self.pics.get(u)})
                if rows:
                    left, total = box_farm.left_today(self.live, c, eid)
                    groups.append({"kind": kind, "eid": eid, "name": ev.get("name") or eid,
                                   "group": KIND_NAMES[kind], "left": left, "total": total,
                                   "rows": rows})
        return {"groups": groups, "left": total_left, "order": self.order(),
                "order_text": self.order_text(), "mine": bool(self.s.get("box_order")),
                "solo": self.s.flag("box_solo"), "leaves": self.s.flag("vcr_leaves", True),
                "archive_unlock": self.s.flag("archive_unlock", True),
                "reset": fmt_wait(box_farm.until_reset()),
                "events": len(self.live.get("events", {}))}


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

    def counts(self):
        c = self._d().get("counts") or {}
        return c.get("c", {}) if c.get("day") == box_farm.game_day() else {}

    def rows(self):
        on = self.ticked()
        return [{**spec, "party": self.party(spec["key"])} for spec in self.specs()
                if spec["key"] in on]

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
            a = limit or 1
            full = bool(limit) and used is not None and used >= limit
            if k in on:
                ap_day += ap * a
                runs_day += a
                left += not full
            group = "Event Quest" if spec.get("list") == "event" else (
                "My stages" if spec.get("custom") else "Daily Quests")
            rows.append({"key": k, "title": spec.get("title") or k, "ap": ap, "a": a,
                         "used": used, "on": k in on, "full": full, "group": group,
                         "party": self.party(k)})
        d = self._d()
        return {"rows": rows, "ticked": len(on), "ap": ap_day, "runs": runs_day, "left": left,
                "read": bool(c), "home": d.get("home", True), "restore": d.get("restore", True),
                "leaves": d.get("leaves", False), "reset": fmt_wait(box_farm.until_reset()),
                "parties": [KEEP] + [p for p in self.s.get("parties") or [] if isinstance(p, str)]}


__all__ = ["Settings", "Box", "Daily", "leaf_settings", "fmt_wait", "KIND_NAMES"]
