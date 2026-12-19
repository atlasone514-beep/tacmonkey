"""The Dev page of the 2.2 window (Api mixes this in): scan box events from the game, name them,
mark main units and pictures, publish them, the clearing order and scripts for everyone.

The same files as the old window's Dev page: box_draft.json (scanned, not published yet),
dev.json (the GitHub token, never sent to the page), the live box_events.json. Scans and
publishes run as a job on the Runner (Stop / F9 work, one thing at a time).
"""
import json
import tempfile
from pathlib import Path

import box_farm
import live_data
import script_store

LIST_NAMES = {"boss battle list": "Boss Battle Quest", "archive": "Event Archives",
              "genesis list": "Genesis", "event list": "Event Quest"}
KIND_NAMES = {"event": "Events", "archive": "Archive", "genesis": "Genesis"}
TABS = ("Hard", "Extra", "Normal")


def public(ev):
    """An event as it's published (without the scan's notes)."""
    return {**ev, "quests": [{k: v for k, v in q.items() if k not in ("error", "row", "note")}
                             for q in ev.get("quests", [])]}


class DevMixin:
    # ----- state -----
    def _draft(self):
        d = live_data.load_draft()
        d.setdefault("events", {})
        return d

    def _live(self):
        return self._box.live

    def _dev_state(self, eid, draft):
        """"live", "changed" (live, the draft differs) or "draft"."""
        dr = draft["events"].get(eid)
        live = self._live().get("events", {}).get(eid)
        if not live:
            return "draft"
        same = lambda ev: {k: v for k, v in public(ev).items() if k not in ("id", "added")}
        return "changed" if dr and same(dr) != same(live) else "live"

    def _dev_event(self, eid, draft, create=False):
        """The event as the page edits it: the draft, else what's live. create: start a draft
        (a copy of what's live) and return it."""
        ev = draft["events"].get(eid)
        if ev is None and create:
            live = self._live().get("events", {}).get(eid)
            ev = draft["events"][eid] = (json.loads(json.dumps(live)) if live else
                                         {"name": "", "quests": []})
        return ev if ev is not None else self._live().get("events", {}).get(eid)

    def _dev_order(self):
        if getattr(self, "_dorder", None) is None:
            self._dorder = list(live_data.clear_order(self._live()))
        return self._dorder

    def dev_view(self, eid=None):
        draft, live = self._draft(), self._live().get("events", {})
        ids = list(dict.fromkeys(list(draft["events"]) + list(live)))
        name = lambda e: ((draft["events"].get(e) or live.get(e) or {}).get("name") or e)
        ids.sort(key=lambda e: (e not in draft["events"] or self._dev_state(e, draft) == "live",
                                name(e).casefold()))
        events = []
        for e in ids:
            ev = draft["events"].get(e) or live.get(e) or {}
            qs = ev.get("quests", [])
            tabs = sorted({q.get("tab") or "" for q in qs} - {""})
            events.append({"eid": e, "name": name(e), "state": self._dev_state(e, draft),
                           "kind": LIST_NAMES.get(ev.get("list"), ev.get("list") or ""),
                           "stages": len(qs), "tabs": "/".join(tabs),
                           "units": len(live_data.units({"format": 1, "events": {e: ev}})),
                           "errors": sum(1 for q in qs if q.get("error"))})
        jump, self._dev_sel = getattr(self, "_dev_sel", None), None   # a scan just landed there
        eid = jump if jump in ids else eid
        sel = eid if eid in ids else (ids[0] if ids else None)
        d = live_data.dev_settings()
        lv = self._live()
        order = live_data.clear_order(lv)
        seen = dict(d.get("events_seen") or {})
        for e in ids:
            seen.setdefault(e, "")
        return {"events": events, "sel": sel, "event": self._dev_detail(sel, draft) if sel else None,
                "dev": live_data.DEV_FILE.exists(), "token": bool(d.get("token")),
                "order": [{"k": k, "name": KIND_NAMES[k]} for k in self._dev_order()],
                "live_order": [KIND_NAMES[k] for k in order],
                "order_live": self._dev_order() == list(order),
                "order_set": bool(lv.get("order")),
                "archive_unlock": self._s.flag("archive_unlock", True),
                "archive_spend": self._s.flag("archive_spend"),
                "archive_spend_max": box_farm.ArchiveSpend(self._s.get("archive_spend_max", 1)).most,
                "archive_spent": box_farm.ArchiveSpend(box_farm.SPEND_MAX).used(),
                "scripts": script_store.list_scripts(),
                "pushed": [{"sid": k, "name": s.get("name"), "version": s.get("version")}
                           for k, s in (lv.get("scripts") or {}).items()],
                "texts": len(lv.get("texts") or {}), "updated": lv.get("updated") or "",
                "live": len(live), "seen": [{"eid": e, "first": f} for e, f in seen.items()],
                "tabs": list(TABS), "messages": self._runner.messages()}

    def _dev_detail(self, eid, draft):
        ev = self._dev_event(eid, draft) or {}
        one = {"format": 1, "events": {eid: ev}}
        units, pics = live_data.units(one), live_data.portraits(one)
        mains = live_data.main_units(ev)
        out = []
        for u in sorted(units, key=lambda u: u not in mains):
            code = pics.get(u)
            path = live_data.PORTRAITS / f"{code}.png" if code else None
            from api import file_url
            out.append({"name": u, "main": u in mains, "code": code or "",
                        "pic": file_url(path, 92) if path and path.exists() else None})
        quests = [{"title": q.get("title") or "", "tab": q.get("tab") or "", "max": q.get("max"),
                   "ap": q.get("ap"), "error": q.get("error") or "",
                   "shards": ", ".join(live_data.quest_units(q)),
                   "loot": ", ".join(i.get("name", "") for i in q.get("loot", []))}
                  for q in ev.get("quests", [])]
        live = self._live().get("events", {}).get(eid) or {}
        return {"eid": eid, "name": ev.get("name") or "", "state": self._dev_state(eid, draft),
                "kind": LIST_NAMES.get(ev.get("list"), ev.get("list") or "not known yet"),
                "where": bool(ev.get("list")), "list": ev.get("list") or "",
                "lists": [[k, v] for k, v in LIST_NAMES.items()],
                "added": live.get("added") or "",
                "draft": eid in draft["events"], "units": out, "quests": quests}

    # ----- editing an event (the draft) -----
    def dev_name(self, eid, name):
        draft = self._draft()
        ev = self._dev_event(eid, draft, create=True)
        ev["name"] = str(name or "").strip()
        live_data.save_draft(draft)
        return self.dev_view(eid)

    def dev_list(self, eid, lst):
        """Change an event's category (2.2): the game list it's opened from - Boss Battle Quest
        and Event Quest clear with Events, Event Archives with Archive. The farm opens it there."""
        if lst not in LIST_NAMES:
            return {"error": "Pick one of the lists."}
        draft = self._draft()
        ev = self._dev_event(eid, draft, create=True)
        ev["list"] = lst
        live_data.save_draft(draft)
        return self.dev_view(eid)

    def dev_main(self, eid, unit):
        """Mark / unmark a main unit: players see the mains first, the others folded away."""
        draft = self._draft()
        ev = self._dev_event(eid, draft, create=True)
        mains = live_data.main_units(ev)
        mains = [u for u in mains if u != unit] if unit in mains else mains + [unit]
        if mains:
            ev["main"] = mains
        else:
            ev.pop("main", None)
        live_data.save_draft(draft)
        return self.dev_view(eid)

    def dev_portraits(self, q=""):
        """Portrait pictures to pick from (a search on their code, at most 120)."""
        from api import file_url
        want = str(q or "").strip().lower()
        codes = [c for c in live_data.portrait_codes() if want in c][:120]
        return [{"code": c, "pic": file_url(live_data.PORTRAITS / f"{c}.png", 64)} for c in codes]

    def dev_portrait(self, eid, unit, code):
        draft = self._draft()
        ev = self._dev_event(eid, draft, create=True)
        ev.setdefault("portraits", {})[unit] = code
        live_data.save_draft(draft)
        return self.dev_view(eid)

    def dev_clear(self, eid):
        """Forget the draft of an event (what's live stays)."""
        draft = self._draft()
        draft["events"].pop(eid, None)
        live_data.save_draft(draft)
        return self.dev_view(eid)

    def dev_token(self, token):
        token = str(token or "").strip()
        d = live_data.dev_settings()
        if token:
            d["token"] = token
        else:
            d.pop("token", None)
        try:
            live_data.save_dev_settings(d)
        except OSError as e:
            return {"error": f"Couldn't save the token ({e})"}
        self._runner.log("GitHub token saved on this PC (dev.json)." if token else
                         "GitHub token removed from this PC.", "good")
        return self.dev_view()

    def dev_order_move(self, kind, step):
        o = self._dev_order()
        if kind in o:
            i = o.index(kind)
            j = min(max(i + int(step), 0), len(o) - 1)
            o[i], o[j] = o[j], o[i]
        return self.dev_view()

    # ----- jobs: scans and publishes -----
    def _dev_job(self, what, work):
        """Run on the Runner: False if something is running already."""
        if self._runner.busy():
            return {"error": "Wait for the farm or scan that's running to finish first"}
        ok = self._runner.start("dev", what, work)
        return {"ok": True} if ok else {"error": "Something is running already"}

    def _need_token(self):
        return live_data.dev_settings().get("token", "")

    def _published(self, r, result):
        url, data = result
        self._box.reload(data)
        try:
            import texts
            texts.set_live(data.get("texts"))
        except Exception:
            pass
        seen = self._s.get("scripts_seen")
        seen = seen if isinstance(seen, dict) else {}
        seen.update({sid: sc["version"] for sid, sc in data.get("scripts", {}).items()
                     if seen.get(sid) != "never"})
        self._s["scripts_seen"] = seen
        self._s.save()
        self._dorder = None
        r.put("dev")
        r.log(f"Published. Everyone gets it on their next start or Check now. {url}", "good")
        return "Published."

    def dev_scan(self, tab="Hard", expect=None):
        """With an event's map open in the game: read every stage of the tab, then go Back to
        learn which list it's opened from (the old window's Scan the open map)."""
        tab = tab if tab in TABS else "Hard"

        def work(r):
            import genesis_farm
            import map_scan
            c = self._common(r)
            log = lambda s: r.log(f"  {s}")
            f = genesis_farm.GenesisFarm(log=c["log"], stop=r.stop, status=r.set_status)
            ms = map_scan.MapScanner(f, log=log)
            event, quests = ms.scan(tab, log)
            if not event:
                raise RuntimeError("couldn't read the event's id from its map")
            origin = ms.learn_origin(event, f.navigator, map_scan.event_names(ms.map_name, quests))
            origin["banner"] = ms.map_name
            draft = self._draft()
            ev = self._dev_event(event, draft, create=True)
            ev.update({"kind": "map", "chapter": event, "list": origin["list"]})
            ev["name"] = ev.get("name") or origin.get("banner") or origin.get("name") or event
            known = {map_scan.norm_name(n) for n in map_scan.event_names(ev["name"], quests)}
            if origin.get("list") == "archive" and origin.get("name") and \
                    map_scan.norm_name(origin["name"]) not in known:
                ev["archive_name"] = origin["name"]
            ev["quests"] = live_data.merge_quests(ev.get("quests", []), quests)
            live_data.save_draft(draft)
            self._dev_sel = event
            r.put("dev")
            found = sorted({u for q in quests for u in live_data.quest_units(q)})
            r.log(f"Scanned {len(quests)} {tab} stages of {ev['name']}"
                  + (f": {', '.join(found)}" if found else " (no unit shards in their loot)"),
                  "good")
            if expect and expect != event:
                r.log(f"That was {event}, not {expect}: it was saved as its own event.", "warn")
            if not origin.get("list") or not origin.get("found"):
                r.log("Couldn't tell which list this event is opened from - the farm won't find "
                      "its way there. Open it from Quest > Event > Boss Battle Quest, the Event "
                      "Archives' Boss Battle Quest tab or the Genesis list, and scan again.", "warn")
                return f"{ev['name']}: {len(quests)} {tab} stages, but not where it's opened from."
            where = LIST_NAMES.get(origin.get("list"), origin.get("list"))
            return f"{ev['name']}: {len(quests)} {tab} stages, {len(found)} units, opened from {where}."
        return self._dev_job(f"Dev: scanning the open map ({tab})", work)

    def dev_old_scan(self, what, eid=None, place=None, title=None):
        """The older list-style scans: read the event list, scan a whole event, the open list,
        or the open Quest Details (into the event eid)."""
        import event_scan
        place = (place or "").strip() or None

        def add(r, quests):
            draft = self._draft()
            ev = self._dev_event(eid, draft, create=True)
            ev["quests"] = live_data.merge_quests(ev.get("quests", []), quests)
            live_data.save_draft(draft)
            self._dev_sel = eid
            r.put("dev")
            found = sorted({u for q in quests for u in live_data.quest_units(q)})
            return f"Scanned {len(quests)} quests" + (f": {', '.join(found)}" if found else
                                                      " (no unit shards in their loot)")

        def work(r):
            sc = event_scan.EventScanner(log=lambda m: r.log(m), stop=r.stop, status=r.set_status)
            log = lambda s: r.log(f"  {s}")
            if what == "read":
                choices = sc.event_choices(log)
                d = live_data.dev_settings()
                d["events_seen"] = {e: first for e, first in choices}
                live_data.save_dev_settings(d)
                r.put("dev")
                return f"Event list: {len(choices)} events"
            if what == "event":
                return add(r, sc.scan_event(eid, place, log)[0])
            if what == "list":
                return add(r, sc.scan_open_list(place, log)[0])
            quest = {"title": (title or "").strip(), **({"tab": place} if place else {})}
            return add(r, [{**quest, "loot": sc.scan_open_detail()}])
        if what != "read" and not eid:
            return {"error": "Pick the event first (Read event list, with the game on Quest > Event)"}
        if what == "detail" and not (title or "").strip():
            return {"error": "Give the quest's name"}
        names = {"read": "reading the event list", "event": f"scanning {eid}",
                 "list": "scanning the open list", "detail": "reading the open Quest Details"}
        if what not in names:
            return {"error": "unknown scan"}
        return self._dev_job("Dev: " + names[what], work)

    def dev_publish(self, eid):
        token = self._need_token()
        if not token:
            return {"error": "Save your GitHub token first (right column)"}
        draft = self._draft()
        ev = self._dev_event(eid, draft)
        if not ev or not ev.get("quests"):
            return {"error": "Scan the event first"}
        event = public({**ev, "name": ev.get("name") or eid})

        def work(r):
            result = live_data.publish_events(token, {eid: event})
            d = self._draft()
            d["events"].pop(eid, None)   # it's live now
            live_data.save_draft(d)
            return self._published(r, result)
        return self._dev_job(f"Dev: publishing {event['name']}", work)

    def dev_take_off(self, eid):
        token = self._need_token()
        if not token:
            return {"error": "Save your GitHub token first (right column)"}
        if eid not in self._live().get("events", {}):
            return {"error": "That event isn't live"}
        return self._dev_job(f"Dev: taking {eid} off", lambda r: self._published(
            r, live_data.publish_events(token, remove=[eid])))

    def dev_order_publish(self):
        token = self._need_token()
        if not token:
            return {"error": "Save your GitHub token first (right column)"}
        order = list(self._dev_order())
        if self._live().get("order") == order:
            return {"error": "That order is already live"}
        return self._dev_job("Dev: publishing the clearing order", lambda r: self._published(
            r, live_data.publish_order(token, order)))

    def dev_push(self, script, note=""):
        """Offer a script to everyone (each player is asked whether to add it)."""
        import script_share
        token = self._need_token()
        if not token:
            return {"error": "Save your GitHub token first (right column)"}
        if script not in script_store.list_scripts():
            return {"error": f"There's no script '{script}'"}

        def work(r):
            folder = Path(tempfile.mkdtemp(prefix="tacmonkey-push-"))
            path = folder / f"{live_data.script_id(script)}{script_share.SHARE_EXT}"
            _count, _renamed, missing = script_share.export_script(script, str(path))
            if missing:
                r.log(f"  (left out, not on disk: {', '.join(missing)})", "warn")
            return self._published(r, live_data.publish_script(token, script, str(note or "").strip(),
                                                               path.read_bytes()))
        return self._dev_job(f"Dev: pushing {script}", work)

    def dev_unpush(self, sid):
        token = self._need_token()
        if not token:
            return {"error": "Save your GitHub token first (right column)"}
        if sid not in (self._live().get("scripts") or {}):
            return {"error": "That script isn't pushed"}
        return self._dev_job("Dev: removing a pushed script", lambda r: self._published(
            r, live_data.remove_script(token, sid)))


__all__ = ["DevMixin", "LIST_NAMES", "public"]
