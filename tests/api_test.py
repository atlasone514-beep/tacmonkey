"""Tests of the 2.0 window's Python side (app/api.py, app/web_models.py, app/web_bridge.py) on a
throwaway data folder, with pretend farms: no game, no mod, no window.

    python tests/api_test.py
"""
import json
import os
import pathlib
import shutil
import sys
import tempfile
import threading
import time
import traceback
import urllib.request

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
DATA = pathlib.Path(tempfile.mkdtemp(prefix="tacmonkey_api_"))
shutil.copy(APP / "box_events.json", DATA / "box_events.json")
os.environ["TACMONKEY_DATA"] = str(DATA)   # before app_config is imported
sys.path.insert(0, str(APP))

import api  # noqa: E402
import unattended  # noqa: E402
assert api.QUEUE is True, "2.5: the routine (My Day) is on"
import web_models  # noqa: E402


def fake(steps=3, reason="Finished.", sleep=0.05):
    def work(r):
        for n in range(steps):
            while r.pause.is_set() and not r.stop.is_set():
                time.sleep(0.01)
            if r.stop.is_set():
                return "Stopped."
            r.log(f"step {n + 1}")
            r.runs = n + 1
            time.sleep(sleep)
        return reason
    return work


class Fake(api.Api):
    """Daily finishes, the shop scan fails, everything else finishes; steps can be slowed."""
    slow = 0.02

    homes = 0

    def _task_work(self, t):
        return fake(3, "error: coin shop list not found" if t["kind"] == "shops" else "Finished.",
                    self.slow)

    def _q_home(self, r):   # never the real game (go_home talks to the mod if the game is open)
        self.homes += 1
        return True


def fresh(cls=Fake):
    p = DATA / "ui_settings.json"
    if p.exists():
        p.unlink()
    (DATA / "my_day.json").unlink(missing_ok=True)
    return cls(web_models.Settings(p))


def wait_idle(a, limit=10):
    end = time.time() + limit
    while a._runner.busy() and time.time() < end:
        time.sleep(0.02)
    assert not a._runner.busy(), "still running"


def t_queue_defaults():
    a = fresh()
    kinds = [t["kind"] for t in a.queue_tasks()]
    assert kinds == ["daily", "box", "ex", "shops", "wishlist"], kinds   # 2.5.3: no VCR
    assert a.today()["name"] == "My day" and a.today()["end"] == "home"


def t_queue_failure_goes_on():
    a = fresh()
    for tid in ("daily", "shops", "ex"):
        a.queue_set(tid, "on", True)
    a.queue_set("box", "on", False)
    assert a.queue_start()
    wait_idle(a)
    st = {t["id"]: t["st"] for t in a.today()["tasks"]}
    assert st["daily"] == "done" and st["shops"] == "out" and st["ex"] == "done", st
    assert st["box"] == "off" and st["wishlist"] == "off", st
    out = next(t for t in a.today()["tasks"] if t["id"] == "shops")
    assert "coin shop" in out["note"], out
    foot = a.poll()["foot"]
    assert foot["done"] == 2 and foot["out"] == 1, foot
    last = [e for e in a._runner.events if e["kind"] == "done"][-1]
    assert last["reason"].startswith("Finished: 2 done, 1 stopped"), last


def t_my_day_is_still_there_after_reopening():
    """2.7.2: "reopening the app will unregister the daily progress"."""
    import box_farm
    a = fresh()
    for tid in ("daily", "shops", "ex"):
        a.queue_set(tid, "on", True)
    a.queue_set("box", "on", False)
    assert a.queue_start()
    wait_idle(a)
    was = {t["id"]: (t["st"], t["note"], t["took"]) for t in a.today()["tasks"]}
    again = lambda: Fake(web_models.Settings(DATA / "ui_settings.json"))
    b = again()
    v = b.today()
    assert {t["id"]: (t["st"], t["note"], t["took"]) for t in v["tasks"]} == was
    assert v["started"] and v["started"] == a.today()["started"]
    assert b.poll()["foot"]["done"] == 2
    b.queue_run_one("shops")                       # one task again: kept too
    wait_idle(b)
    assert {t["id"]: t["st"] for t in again().today()["tasks"]}["daily"] == "done"
    # closed in the middle of a task: stopped, not running for ever
    b._q_state["ex"] = {"st": "run", "start": time.time() - 60}
    b._q_state["daily"] = {"st": "later"}
    b._day_save()
    st = {t["id"]: t for t in again().today()["tasks"]}
    assert st["ex"]["st"] == "stopped" and "closed" in st["ex"]["note"] and 55 < st["ex"]["took"] < 70
    assert st["daily"]["st"] == "later"
    # the next game day starts empty, in an open window and a new one
    real = box_farm.game_day
    box_farm.game_day = lambda now=None: "2099-01-01"
    try:
        for x in (b, again()):
            v = x.today()
            assert v["started"] is None and all(t["st"] in ("later", "off") for t in v["tasks"]), v
    finally:
        box_farm.game_day = real
    (DATA / "my_day.json").write_text("[1, 2", encoding="utf-8")   # a broken file: just empty
    assert again().today()["started"] is None
    (DATA / "my_day.json").unlink()


def t_daily_with_skipped_stages_is_yellow():
    """2.7.3 (Asha): the task was green though stages were left out."""
    a = fresh()
    a._q_state["daily"] = {"st": "done", "start": time.time() - 9, "end": time.time(), "why": "done",
                           "note": "Finished, but 1 stage skipped: Vision Clear Quest."}
    t = next(t for t in a.today()["tasks"] if t["id"] == "daily")
    assert t["st"] == "done" and t["part"] is True, t
    assert not api.Api.FAILED_WORDS.search(t["note"]) and api.done_tag(t["note"]) == "warn"
    a._q_state["daily"]["note"] = "Finished."
    assert next(t for t in a.today()["tasks"] if t["id"] == "daily")["part"] is False


def t_the_pc_stays_awake_while_something_runs():
    """2.8: asked for when a job starts and given back when it ends, whichever way it does."""
    asked, real = [], api.keep_awake
    api.keep_awake = asked.append
    try:
        r = api.Runner()
        for work in (lambda r: "Finished.", lambda r: 1 / 0):
            assert r.start("script", "x", work, keys=False)
            r.worker.join(5)
    finally:
        api.keep_awake = real
    assert asked == [True, False, True, False], asked
    api.keep_awake(True)                     # Windows takes it
    api.keep_awake(False)


def t_one_time_per_log_line():
    """2.7.2: the script farm puts the time in its lines; the log had it twice."""
    r = api.Runner()
    r.log("13:34:06 nothing recognised for 30s")
    r.log("Uses 12:30:00 as is")
    texts = [e["text"] for e in r.events if e["kind"] == "log"]
    assert texts == ["nothing recognised for 30s", "Uses 12:30:00 as is"], texts
    last = sorted(api.LOG_DIR.glob("*.txt"))[-1].read_text(encoding="utf-8").splitlines()[-2]
    assert last[8:] == " nothing recognised for 30s" and last[2] == ":", last


def t_queue_stop_ends_it():
    a = fresh()
    a.slow = 0.2
    for tid in ("daily", "ex"):
        a.queue_set(tid, "on", True)
    assert a.queue_start()
    time.sleep(0.15)
    assert a.stop() in ("stopping", "idle")
    wait_idle(a)
    st = {t["id"]: t["st"] for t in a.today()["tasks"] if t["on"]}
    assert st["daily"] == "stopped" and st["ex"] == "later", st
    assert not a._q_running


def t_retry_runs_one_task():
    a = fresh()
    a.queue_set("shops", "on", True)
    a.queue_set("daily", "on", False)
    a.queue_start()
    wait_idle(a)
    assert {t["id"]: t["st"] for t in a.today()["tasks"]}["shops"] == "out"
    a._task_work = lambda t: fake(1)   # the second time it works
    assert a.queue_retry("shops")
    wait_idle(a)
    assert {t["id"]: t["st"] for t in a.today()["tasks"]}["shops"] == "done"


def t_one_job_at_a_time():
    a = fresh()
    a.slow = 0.1
    a.queue_set("daily", "on", True)
    assert a.queue_start()
    assert not a.queue_start()
    assert not a._runner.start("x", "X", fake())
    a.stop()
    wait_idle(a)


def t_pause_holds():
    a = fresh()
    assert a._runner.start("x", "Job", fake(20, sleep=0.03), keys=False)
    time.sleep(0.1)
    assert a.pause() == "paused"
    time.sleep(0.05)
    n = a._runner.runs
    time.sleep(0.2)
    assert a._runner.runs == n, "ran while paused"
    assert a.pause() == "live"
    time.sleep(0.15)
    assert a._runner.runs > n
    a.stop()
    wait_idle(a)


def t_poll_only_new():
    a = fresh()
    a._runner.log("one")
    p = a.poll(0)
    assert [e["text"] for e in p["events"] if e["kind"] == "log"] == ["one"]
    a._runner.log("two")
    p2 = a.poll(p["seq"])
    assert [e["text"] for e in p2["events"]] == ["two"], p2["events"]
    assert a.poll(p2["seq"])["events"] == []


def t_queue_edit():
    a = fresh()
    a.queue_add("script", "Default", 5)
    t = a.queue_tasks()[-1]
    assert t["kind"] == "script" and t["runs"] == 5 and t["on"]
    a.queue_move(t["id"], -1)
    assert a.queue_tasks()[-2]["id"] == t["id"]
    a.queue_remove(t["id"])
    assert all(x["id"] != t["id"] for x in a.queue_tasks())
    a.queue_remove("daily")                 # built-in tasks are only switched off
    assert next(x for x in a.queue_tasks() if x["id"] == "daily")["on"] is False
    a.queue_end("home")
    assert web_models.Settings(DATA / "ui_settings.json")["queue"]["end"] == "home"


def t_daily_ticks_saved():
    a = fresh()
    key = a._daily.specs()[0]["key"]
    a.daily_tick(key, False)
    a.daily_party(key, "Boss")
    b = Fake(web_models.Settings(DATA / "ui_settings.json"))
    row = next(r for r in b.daily_view()["rows"] if r["key"] == key)
    assert row["on"] is False and row["party"] == "Boss", row
    a.daily_party(key, "Keep current")
    assert "party" not in a._s["daily"] or key not in a._s["daily"]["party"]


def t_daily_runs_per_stage():
    """Runs a day set per stage (2.6.1): the window's number wins below the game's limit, never
    above it; blank goes back to the game's count; the farm gets it with the ticked rows."""
    a = fresh()
    key = a._daily.specs()[0]["key"]
    a.daily_tick(key, True)
    a._daily.set_counts({key: (1, 7)})          # read from the game today: 1 of 7
    row = lambda: next(r for r in a.daily_view()["rows"] if r["key"] == key)
    assert row()["a"] == 7 and row()["runs"] is None and row()["limit"] == 7
    a.daily_runs(key, 3)
    assert row()["a"] == 3 and row()["runs"] == 3 and not row()["full"], row()
    assert next(r for r in a._daily.rows() if r["key"] == key)["runs"] == 3
    a._daily.set_counts({key: (3, 7)})
    assert row()["full"] is True                # 3 of the 3 wanted: done today
    a.daily_runs(key, 20)
    assert row()["a"] == 7                      # never past the game's 7
    b = Fake(web_models.Settings(DATA / "ui_settings.json"))
    assert next(r for r in b.daily_view()["rows"] if r["key"] == key)["runs"] == 20
    a.daily_runs(key, None)
    assert row()["runs"] is None and row()["a"] == 7
    assert key not in (a._s["daily"].get("runs") or {})
    a.daily_runs(key, "x")                      # junk: the game's count
    assert row()["runs"] is None
    a.daily_runs(key, 500)
    assert row()["runs"] == 99
    a.daily_runs(key, None)


def t_daily_event_counts_and_stars():
    """2.7.2: a count over the whole event, or none: the window goes by the runs played today."""
    import daily_log
    daily_log.FILE.unlink(missing_ok=True)
    a = fresh()
    key = a._daily.specs()[0]["key"]
    a.daily_tick(key, True)
    a.daily_runs(key, 1)
    row = lambda: next(r for r in a.daily_view()["rows"] if r["key"] == key)
    log = daily_log.RunLog()
    log.note(key, 2, 7, False)                  # "Available 2/7", the same for days
    a._daily.set_counts({key: (2, 7)})
    r = row()
    assert (r["used"], r["a"], r["full"], r["total"], r["limit"]) == (0, 1, False, 2, 7), r
    log.add(key)
    log.note(key, 3, 7, False)
    r = row()
    assert (r["used"], r["full"], r["total"], r["out"]) == (1, True, 3, False), r
    log.note(key, 7, 7, False)
    assert row()["out"] and row()["full"], row()
    a.daily_runs(key, None)
    log.note(key, 3, 7, False)
    log.close(key)                              # "No attempts left for today."
    r = row()
    assert r["full"] and not r["out"] and r["total"] == 3 and r["limit"] == 7, r
    log._closed = []
    a.daily_runs(key, 1)
    log.note(key, 0, None, False)               # stars only: no count in the game
    r = row()
    assert r["limit"] is None and r["total"] is None and not r["out"] and r["full"], r
    a.daily_runs(key, None)
    daily_log.FILE.unlink(missing_ok=True)


def t_box_ticks_and_order():
    a = fresh()
    units = list(a._box.units)
    if not units:
        return   # no live events in the shipped file
    a.box_tick("box", units[0], True)
    assert units[0] in a._s["box_units"]
    v = a.box_view()
    assert any(r["unit"] == units[0] and r["on"] for g in v["groups"] for r in g["rows"])
    a.box_order("genesis,archive,event")
    assert a._box.order() == ["genesis", "archive", "event"]
    a.box_order("nonsense")
    assert a._s["box_order"] == []


def t_settings_clamped():
    a = fresh()
    assert a.set("threshold", 2)["threshold"] == 0.99
    assert a.set("threshold", "0.8")["threshold"] == 0.8
    assert a.set("leaf_most", "")["leaf_most"] is None
    assert a.set("leaf_per", 0)["leaf_per"] == api.genesis_farm.AP_PCS
    assert a.set("leaf_floor", "30")["leaf_floor"] == 30
    assert a.set("not_a_setting", 1) is False


def t_box_play_switch():
    a = fresh()
    assert a.box_view()["play"] is False and a.settings_view()["box_play"] is False
    assert a.set("box_play", True)["box_play"] is True
    assert a.box_view()["play"] is True, "the Box events page doesn't show the switch on"
    assert web_models.Settings(DATA / "ui_settings.json").flag("box_play"), "not saved"
    a.set("box_play", False)


def t_queue_held_out():
    api.QUEUE = False
    try:
        a = fresh()
        info = a.info()
        assert info["queue"] is False and info["page"] == "scripts", info
        assert a.queue_start() is False, "queue_start ran with the queue off"
        assert not a._runner.busy()
    finally:
        api.QUEUE = True


def t_bridge():
    import web_bridge
    web_bridge.API = fresh()
    from http.server import ThreadingHTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web_bridge.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        req = urllib.request.Request(base + "/api/info", data=b"[]", method="POST")
        info = json.loads(urllib.request.urlopen(req).read())
        assert info["version"], info
        html = urllib.request.urlopen(base + "/").read().decode()
        assert "window.BRIDGE = 1" in html
        for bad in ("_s", "_task_work", "nothing"):
            try:
                urllib.request.urlopen(urllib.request.Request(base + "/api/" + bad, data=b"[]"))
                raise AssertionError(f"{bad} was callable")
            except urllib.error.HTTPError as e:
                assert e.code == 404
    finally:
        srv.shutdown()


def t_scripts_new_and_delete():
    import script_store
    a = fresh()
    assert a.script_new("x:y")["error"]
    v = a.script_new("Fire merc")
    assert v["cur"] == "Fire merc" and (script_store.script_dir("Fire merc") / "script.json").exists()
    assert "already exists" in a.script_new("fire MERC")["error"]
    assert "act_switch" in v
    a.queue_add("script", "Fire merc", 3)
    a.queue_add("script", "Default", 1)
    assert a.script_delete("Default")["error"]
    v = a.script_delete("Fire merc")
    assert "error" not in v, v
    assert v["cur"] == "Default" and "Fire merc" not in [s["name"] for s in v["scripts"]]
    assert not script_store.script_dir("Fire merc").exists()        # in the Recycle Bin now
    assert [t.get("script") for t in a.queue_tasks() if t["kind"] == "script"] == ["Default"]


def t_daily_add_scan_and_remove():
    import daily_farm
    import daily_model
    a = fresh()
    if daily_model.SCAN_FILE.exists():
        daily_model.SCAN_FILE.unlink()
    assert a.daily_picker()["empty"]
    banner = daily_model.make_banner("chap_x", "event", [
        {"title": "Crystal Quest", "ap": 15, "per_day": 3, "sub": "Fire"},
        {"title": "Crystal Quest", "ap": 15, "per_day": 3, "sub": "Water"}], "Crystal Quest")
    seen = {}

    def scan(self, only=None):
        seen["only"] = only
        self.on_scan(banner)
        return "Read."
    old = daily_farm.DailyFarm.scan_banners
    daily_farm.DailyFarm.scan_banners = scan
    try:
        assert a.run("daily_scan")
        wait_idle(a)
        assert seen["only"] is None
        p = a.daily_picker("chap_x")
        assert not p["empty"] and [s["short"] for s in p["banner"]["stages"]] == ["Fire", "Water"]
        assert a.run("daily_scan", "chap_x")      # one banner again
        wait_idle(a)
        assert seen["only"] == ("chap_x", "event"), seen
    finally:
        daily_farm.DailyFarm.scan_banners = old
    keys = [s["key"] for s in p["banner"]["stages"]]
    v = a.daily_add(keys)
    mine = [r for r in v["rows"] if r["custom"]]
    assert [r["title"] for r in mine] == ["Crystal Quest - Fire", "Crystal Quest - Water"], mine
    assert all(r["on"] and r["group"] == "My stages" for r in mine), mine
    assert all(s["on_list"] for s in a.daily_picker("chap_x")["banner"]["stages"])
    assert len([r for r in a.daily_add(keys)["rows"] if r["custom"]]) == 2   # not twice
    v = a.daily_remove([keys[0]])
    assert [r["title"] for r in v["rows"] if r["custom"]] == ["Crystal Quest - Water"]
    a2 = Fake(web_models.Settings(DATA / "ui_settings.json"))   # saved
    assert [r["title"] for r in a2.daily_view()["rows"] if r["custom"]] == ["Crystal Quest - Water"]


def t_customize_edits():
    """2.2's Customize page: add, move, when seen, options, run counter, undo, remove."""
    import numpy as np
    import script_store
    a = fresh()
    for n, color in (("go", 40), ("ok", 120), ("back", 200)):
        script_store.save_image("Default", n, np.full((30, 90, 3), color, "uint8"), 2405)
    a.script_new("T")
    v = a.cz_view("T")
    assert v["script"] == "T" and v["steps"] == [] and not v["can_undo"]
    lib = a.cz_library("T")
    assert lib["homes"][0]["home"] == "Default" and len(lib["homes"][0]["items"]) == 3
    for b in ("go", "ok", "back"):
        v = a.cz_add("T", f"Default/{b}")
    assert [s["key"] for s in v["steps"]] == ["go", "ok", "back"], v["steps"]
    assert v["what"] == "Added back" and v["steps"][0]["looks"][0]["pic"].startswith("data:image/png")
    assert all(b["here"] for b in a.cz_library("T")["homes"][0]["items"])
    v = a.cz_move("T", "back", 0)
    assert [s["key"] for s in v["steps"]] == ["back", "go", "ok"] and v["custom_order"]
    v = a.cz_when("T", "go", "top")
    assert next(s for s in v["steps"] if s["key"] == "go")["when"] == "top"
    v = a.cz_when("T", "ok", "other", "Default/go")
    ok = next(s for s in v["steps"] if s["key"] == "ok")
    assert ok["when"] == "other" and ok["target"] == "go", ok
    v = a.cz_option("T", "go", "spot", True)
    assert next(s for s in v["steps"] if s["key"] == "go")["options"] == ["spot"]
    v = a.cz_counter("T", "ok")
    assert v["counter"] == "ok" and next(s for s in v["steps"] if s["key"] == "ok")["counter"]
    v = a.cz_add("T", "Default/back", "go")   # a look of go... back is a step: it moves in
    assert [l["name"] for l in next(s for s in v["steps"] if s["key"] == "go")["looks"]] == ["back", "go"]
    v = a.cz_move_look("T", "back", None)
    assert any(s["key"] == "back" for s in v["steps"])
    for _ in range(3):
        v = a.cz_undo("T")
    assert v["what"].startswith("Undid") and v["counter"] is None, v["counter"]
    v = a.cz_remove_step("T", "back")
    assert "back" not in [s["key"] for s in v["steps"]]
    v = a.cz_every("T", "Default/ok", True)
    assert [b["name"] for b in v["every"]] == ["ok"] and "ok" not in [s["key"] for s in v["steps"]]
    v = a.cz_every("T", "Default/ok", False)
    assert v["every"] == []
    v = a.cz_reset_order("T")
    assert not v["custom_order"]
    assert a.cz_file("T", "x")["error"].startswith("Picking a file")   # no window in tests
    assert a.cz_capture("T", "")["error"].startswith("Give the new button a name")
    script_store.save_image("T", "mine", np.full((30, 90, 3), 9, "uint8"), 2405)
    assert a.cz_capture("T", "mine")["error"].endswith("pick another name")   # taken: no capture opens
    v = a.cz_delete_picture("T", "Default/ok")
    assert "ok" not in [b["name"] for h in a.cz_library("T")["homes"] for b in h["items"]]
    a.script_delete("T")


def t_dev_archive_spend():
    """2.6.2: spending owned Archive Accesses is off by default, needs the Dev page, 1 a day."""
    import live_data
    a = fresh()
    v = a.dev_view()
    assert not v["archive_spend"] and v["archive_spend_max"] == 1 and v["archive_spent"] == 0
    assert a._archive_spend() is None
    a.set("archive_spend", True)
    had = live_data.DEV_FILE.exists()
    try:
        live_data.DEV_FILE.write_text("{}", encoding="utf-8")
        assert a._archive_spend().most == 1
        for typed, kept in (("3", 3), ("0", 0), ("-4", 0), ("500", 99), ("", 1), ("x", 1)):
            a.set("archive_spend_max", typed)
            assert a._archive_spend().most == a.dev_view()["archive_spend_max"] == kept, typed
        live_data.DEV_FILE.unlink()
        assert a._archive_spend() is None   # no Dev page to turn it off on: never spent
    finally:
        if had:
            live_data.DEV_FILE.write_text("{}", encoding="utf-8")


def t_dev_publish():
    """2.2's Dev page: a draft from a rename, publish (GitHub replaced), order, token."""
    import live_data
    a = fresh()
    eid = next(iter(a._box.live["events"]))
    v = a.dev_view()
    assert v["event"]["eid"] == v["sel"] and v["event"]["state"] == "live" and not v["token"]
    assert a.dev_publish(eid)["error"].startswith("Save your GitHub token")
    v = a.dev_name(eid, "Renamed")
    assert v["event"]["name"] == "Renamed" and v["event"]["state"] == "changed" and v["event"]["draft"]
    v = a.dev_main(eid, v["event"]["units"][-1]["name"])
    assert a.dev_token("tok")["token"] and live_data.dev_settings()["token"] == "tok"
    sent = {}

    def publish_events(token, add=None, remove=()):
        sent.update(token=token, add=add, remove=list(remove))
        data = json.loads(json.dumps(a._box.live))
        data["events"].update({k: {**e, "id": k} for k, e in (add or {}).items()})
        return "https://example/commit", data
    real, live_data.publish_events = live_data.publish_events, publish_events
    try:
        assert a.dev_publish(eid)["ok"]
        wait_idle(a)
    finally:
        live_data.publish_events = real
    assert sent["token"] == "tok" and sent["add"][eid]["name"] == "Renamed", sent
    v = a.dev_view(eid)
    assert v["event"]["state"] == "live" and v["event"]["name"] == "Renamed" and not v["event"]["draft"]
    assert any(e["kind"] == "dev" for e in a._runner.events)
    v = a.dev_order_move("genesis", -2)
    assert [o["k"] for o in v["order"]][0] == "genesis" and not v["order_live"]
    v = a.dev_token("")
    assert not v["token"]
    assert a.dev_old_scan("event")["error"].startswith("Pick the event")



def t_box_trims_parties_and_shards():
    """2.2: trim a unit, one party for every box stage, today's shards by where they're from."""
    import shard_day
    a = fresh()
    box = a._box
    unit = next(u for u, qs in box.units.items() if len(qs) > 1)
    most = len(box.units[unit])
    a.box_tick("box", unit, True)
    v = a.box_count("box", unit, 1)
    row = next(r for g in v["groups"] for r in g["rows"] if r["unit"] == unit and r["mode"] == "box")
    assert row["count"] == 1 and row["most"] == most, row
    assert a._s.get("box_counts")[unit] == 1
    v = a.box_count("box", unit, most + 3)   # at its most: all again, nothing saved
    assert unit not in (a._s.get("box_counts") or {})
    # one party for every box event and Genesis stage (not per event)
    eid = next(iter(box.live["events"]))
    a._s["parties"] = ["General", "Boss"]
    v = a.box_view()
    assert v["party"] == "Keep current" and v["parties"] == ["Keep current", "General", "Boss"]
    v = a.box_party("Boss")
    assert v["party"] == "Boss" and box.party_for(f"{eid}|Hard|x") == "Boss"
    assert box.party_for("genesis|19-1") == "Boss" and "Boss" in box.party_text()
    assert next(g for g in v["groups"] if g.get("eid"))["party"] == ""   # 2.7: an event's own
    a.box_party("Keep current")
    assert a._s.get("box_party") is None and box.party_for("genesis|1-1") == "Keep current"
    assert a.box_shards()["sources"] == [] and a.box_view()["shards_today"] == 0
    shard_day.add("A Roar", {"Orion": 3, "Langhao": 2})
    shard_day.add("A Roar", {"Orion": 3})
    shard_day.add("Genesis · X", {"Mira": 4})
    v = a.box_shards()
    assert v["total"] == 12 and [x["name"] for x in v["sources"]] == ["A Roar", "Genesis · X"]
    assert v["sources"][0]["units"][0] == {"unit": "Orion", "n": 6, "pic": box.pics.get("Orion")}
    assert a.box_view()["shards_today"] == 12
    old = json.loads(shard_day.FILE.read_text(encoding="utf-8"))
    old["day"] = "2000-01-01"
    shard_day.FILE.write_text(json.dumps(old), encoding="utf-8")
    assert a.box_shards()["sources"] == []   # a new game day starts empty
    shard_day.FILE.unlink()


def t_box_ex_stages_tile():
    """2.2.1: an event's EX stages are one tile of their own (not in the units' counts), ticked
    by event id, and the farm gets them as ex."""
    import live_data
    shard = lambda u: {"name": f"{u}'s Soul Shard", "type": "UnitPiece", "iname": "IT_" + u}
    live = {"format": 1, "events": {"evx": {"name": "Ex Event", "list": "boss battle list", "quests": [
        {"title": "Hard 1", "tab": "Hard", "max": 3, "loot": [shard("Orion")]},
        {"title": "EX 1", "tab": "Extra", "max": 3, "loot": [shard("Orion")]},
        {"title": "EX 2", "tab": "Extra", "max": 3, "loot": []}]}}}
    a = fresh()
    a._box.reload(live)
    assert [q["title"] for q in a._box.units["Orion"]] == ["Hard 1"], a._box.units
    g = next(g for g in a.box_view()["groups"] if g.get("eid") == "evx")
    ex = [r for r in g["rows"] if r["mode"] == "boxex"]
    assert len(ex) == 1 and ex[0]["key"] == "evx" and ex[0]["of"] == 2 and not ex[0]["on"], ex
    orion = next(r for r in g["rows"] if r["unit"] == "Orion")
    assert orion["of"] == 1 and orion["most"] == 1, orion
    assert a._box.jobs() == []
    v = a.box_tick("boxex", "evx", True)
    assert a._s["box_ex"] == ["evx"] and a._box.jobs() == [("box", "evx", [])]
    assert next(r for g in v["groups"] for r in g["rows"] if r["mode"] == "boxex")["on"]
    assert v["left"] == 2, v["left"]
    plan = api.box_farm.plan(live, [], None, False, {"evx"})
    assert [q["title"] for _, q in plan] == ["EX 1", "EX 2"], plan
    plan = api.box_farm.plan(live, ["Orion"], None, False, ())
    assert [q["title"] for _, q in plan] == ["Hard 1"], plan
    assert live_data.is_ex({"tab": "EX"}) and not live_data.is_ex({"tab": "Hard"})
    a.box_tick("boxex", "evx", False)
    assert a._s["box_ex"] == []
    a._box.reload()


def t_leaf_choice_and_rows():
    import genesis_farm
    a = fresh()
    assert a.settings_view()["leaf_item"] == "drops"
    assert a.set("leaf_item", "mini_first")["leaf_item"] == "mini_first"
    assert a.set("leaf_item", "nonsense")["leaf_item"] == "drops"
    assert genesis_farm.leaf_settings(7, None, None, "mini")["item"] == "mini"
    els = [{"top": True, "on": True, "path": "x/HealAPItemList/a", "text": "@ | 803 | Alchemy Drops | 120 | AP Replenished"},
           {"top": True, "on": True, "path": "x/HealAPItemList/b", "text": "@ | 40 | Alchemy Droplets | 30 | AP Replenished"}]
    rows = genesis_farm.heal_rows(els)
    assert [(r[1], r[2], r[3]) for r in rows] == [(803, "Alchemy Drops", 120), (40, "Alchemy Droplets", 30)]


def t_dev_category():
    a = fresh()
    eid = next(iter(a._box.live["events"]))
    v = a.dev_list(eid, "archive" if a._box.live["events"][eid].get("list") != "archive" else "boss battle list")
    assert v["event"]["state"] == "changed" and v["event"]["draft"], v["event"]["state"]
    assert a.dev_list(eid, "nowhere")["error"]
    a.dev_clear(eid)



# ----- 2.5: the routine runs on its own -----
class GiveUpFake(Fake):
    """Daily needs the player (a popup it doesn't know); everything else finishes."""

    def _task_work(self, t):
        if t["kind"] != "daily":
            return super()._task_work(t)

        def work(r):
            raise unattended.GiveUp("a popup the farm doesn't know is up", "popup")
        return work


def t_queue_give_up_goes_home_and_on():
    a = fresh(GiveUpFake)
    a.queue_end("idle")                   # (only the trip home between tasks is counted)
    for tid in ("daily", "ex"):
        a.queue_set(tid, "on", True)
    assert a.queue_start()
    wait_idle(a)
    tasks = {t["id"]: t for t in a.today()["tasks"]}
    assert tasks["daily"]["st"] == "out" and tasks["ex"]["st"] == "done", tasks
    assert a._q_state["daily"]["why"] == "popup", a._q_state["daily"]
    assert a.homes == 1, a.homes          # home after the failed task, before the next one
    assert not unattended.on(), "unattended left on after the routine"


def t_queue_words_and_kinds():
    a = fresh()
    r = api.Runner()
    for reason, why in (("Finished.", "done"), ("error: coin shop list not found", "failed"),
                        ("Couldn't get to the event list", "failed"),
                        ("All 3 runs done, no errors", "done")):
        a._task_work = lambda t, reason=reason: (lambda r: reason)
        assert a._q_run(r, {"kind": "daily"}) == (reason, why), (reason, why)

    def fails(r):
        raise api.Failed("the shop scan needs TAC Auto Tap 1.3.2")
    a._task_work = lambda t: fails
    assert a._q_run(r, {"kind": "shops"})[1] == "failed"


def t_queue_time_limit():
    a = fresh()
    a._task_work = lambda t: fake(200, "Finished.", 0.01)
    reason, why = a._q_run(api.Runner(), {"kind": "script", "mins": 0.002})   # 0.12 s
    assert why == "time" and "time limit" in reason, (reason, why)
    assert a._q_limit({"kind": "script"}) == 60 * 60          # no run count: an hour
    assert a._q_limit({"kind": "script", "runs": 5}) == 180 * 60
    assert a._q_limit({"kind": "daily", "mins": "30"}) == 30 * 60


class ResetFake(Fake):
    """A script task the daily reset cuts short after 2 runs; the second go records its task."""
    seen = None

    def _task_work(self, t):
        if t["kind"] != "script":
            return super()._task_work(t)

        def work(r):
            if ResetFake.seen is None:
                ResetFake.seen = []
                r.runs = 2
                CLOCK["near"] = True        # the reset comes while it runs
                while not r.stop.is_set():
                    time.sleep(0.01)
                return "Stopped."
            ResetFake.seen.append(dict(t))
            return "Finished."
        return work


CLOCK = {"near": False, "waited": 0}


def t_queue_survives_the_reset():
    keep = (unattended.until_reset, unattended.reset_window, unattended.wait_reset)
    unattended.until_reset = lambda now=None: 60 if CLOCK["near"] else 50000
    unattended.reset_window = lambda now=None: CLOCK["near"]

    def wait(stop, now=None, sleep=None):
        CLOCK["waited"] += 1
        CLOCK["near"] = False
        return True
    unattended.wait_reset = wait
    try:
        a = fresh(ResetFake)
        a.queue_end("idle")
        for tid in ("daily", "box", "ex", "shops"):
            a.queue_set(tid, "on", False)
        a.queue_add("script", "Default", 5)
        assert a.queue_start()
        wait_idle(a)
        st = [t for t in a.today()["tasks"] if t["on"]]
        assert [t["st"] for t in st] == ["done"], st
        assert ResetFake.seen and ResetFake.seen[0]["runs"] == 3, ResetFake.seen   # 5 - 2 done
        assert CLOCK["waited"] == 1 and a.homes == 1, (CLOCK, a.homes)   # waited, then home
    finally:
        unattended.until_reset, unattended.reset_window, unattended.wait_reset = keep



# ----- 2.5: the Shops wish list and time limits on My Day -----
class WishFake(api.Api):
    """The real wish-list task, with pretend shops and a pretend buyer."""
    bought = None

    def _shop_buy_work(self, r, key):
        WishFake.bought.append(key)
        return "Bought 1 item."


def wish_shops(a, ticked):
    item = {"iname": "IT_A", "name": "Soul A", "price": 10, "num": 1, "bought": 0, "max": 5,
            "sold_out": False, "unlimited": False, "left": 5}
    a._shops = {"v": 1, "scanned": None, "ticks": {k: ["IT_A"] for k in ticked}, "hidden": [],
                "shops": [{"key": k, "title": k, "coin_name": "Coin", "coins": 100,
                           "items": [dict(item)]} for k in ("s1", "s2", "s3")]}


def t_wishlist_task():
    a = fresh(WishFake)
    r = api.Runner()
    wish_shops(a, ["s1", "s3"])
    try:
        a._wishlist_work(r)
        raise AssertionError("bought with Buy switched off")
    except api.Failed as e:
        assert "switched off" in str(e)
    a._s["shop_buy"] = True
    WishFake.bought = []
    reason = a._wishlist_work(r)
    assert WishFake.bought == ["s1", "s3"], WishFake.bought   # only shops with ticks, in order
    assert reason.count("Bought 1 item.") == 2, reason
    a._shops["hidden"] = ["s3"]
    WishFake.bought = []
    a._wishlist_work(r)
    assert WishFake.bought == ["s1"], WishFake.bought          # a hidden shop is left alone
    wish_shops(a, [])
    assert a._wishlist_work(r) == "Nothing ticked to buy."
    t = next(t for t in a.today()["tasks"] if t["kind"] == "wishlist")
    assert t["detail"] == "nothing ticked to buy", t


def t_queue_time_limit_setting():
    a = fresh()
    a.queue_add("script", "Default", 0)
    sid = a.queue_tasks()[-1]["id"]
    t = next(t for t in a.today()["tasks"] if t["id"] == sid)
    assert t["mins"] == 60 and not t["own_mins"] and t["detail"] == "up to 60 min", t
    a.queue_set(sid, "mins", 30)
    t = next(t for t in a.today()["tasks"] if t["id"] == sid)
    assert t["mins"] == 30 and t["own_mins"] and t["detail"] == "up to 30 min", t
    a.queue_set(sid, "mins", 0)                                   # back to the default
    assert "mins" not in a.queue_tasks()[-1]
    a.queue_set("daily", "mins", 99999)
    assert next(t for t in a.queue_tasks() if t["id"] == "daily")["mins"] == 24 * 60



def t_old_queue_upgraded_once():
    p = DATA / "ui_settings.json"
    old = {"queue": {"name": "Morning routine", "end": "idle", "tasks": [
        {"id": "daily", "kind": "daily", "on": True}, {"id": "shops", "kind": "shops", "on": False},
        {"id": "vcr", "kind": "vcr", "on": False}]}}
    p.write_text(json.dumps(old), encoding="utf-8")
    a = Fake(web_models.Settings(p))
    d = a.today()
    assert d["name"] == "My day" and d["end"] == "home", d
    assert [t["kind"] for t in a.queue_tasks()] == ["daily", "shops", "wishlist"]   # VCR dropped
    a.queue_end("idle")                    # the player's own choice afterwards stays
    a2 = Fake(web_models.Settings(p))
    assert a2.today()["end"] == "idle"


# ---------- chores (2.5) ----------
class ChoreFake(api.Api):
    """Real queue and chore code; the game is a list of pretend click notes, never the mod."""
    notes = []

    def _q_home(self, r):
        return True

    def _new_recording(self):
        import chores
        return chores.Recording(lambda after=0: [n for n in self.notes if n["n"] > after])

    def _go_home(self, r):
        r.log("home")

    def _chore_play(self, d, r, ask, on_fail=None):
        import chores
        from mod_client import Stop
        self.played = getattr(self, "played", [])
        for st in d["steps"]:
            if on_fail and getattr(self, "fail_once", False):   # 2.6: a step that didn't come
                self.fail_once = False
                got = on_fail(f"step 1 ({chores.describe(st)}) didn't come", st)
                if got == "stop":
                    raise Stop()
                if got == "skip":
                    continue
            if ask and not ask(chores.describe(st), st):
                raise Stop()
            self.played.append(chores.describe(st))


def t_chore_record_try_and_play():
    import chores
    import shutil
    shutil.rmtree(chores.FOLDER, ignore_errors=True)
    a = fresh(ChoreFake)
    a.notes = [{"n": 1, "kind": "down", "path": "Title/UI/Play"}]       # before: not recorded
    assert a.chore_record()["rec"]["live"] is True
    for _ in range(100):
        if a._runner.status.startswith("recording"):
            break
        time.sleep(0.02)
    a.notes = a.notes + [
        {"n": 2, "kind": "down", "path": "HomeBG/menu/gift", "text": ""},
        {"n": 3, "kind": "down", "path": "Mailbox2(Clone)/window/btn_all", "text": "Claim All"},
        {"n": 4, "kind": "down", "path": "CommonDialog(Clone)/window/btn_ok", "text": "OK"}]
    for _ in range(100):
        if len(a._rec.steps()) == 3:
            break
        time.sleep(0.02)
    assert a.chore_save("x").get("error"), "saved while still recording"
    a.chore_record_stop()
    wait_idle(a)
    v = a.today()["rec"]
    assert v["live"] is False and [s["text"] for s in v["steps"]] == ["press gift", "press Claim All", "answer OK"], v
    assert a.chore_save("Claim gifts")["saved"]
    d = a.today()
    assert d["rec"] is None
    t = next(t for t in d["tasks"] if t["kind"] == "chore")
    assert t["title"] == "Claim gifts" and t["on"] and "try it once first" in t["detail"], t
    cid = t["chore"]

    # My Day leaves an untried chore alone (it can't ask anyone)
    for x in d["tasks"]:
        if x["kind"] != "chore":
            a.queue_set(x["id"], "on", False)
    assert a.queue_start()
    wait_idle(a)
    t = next(t for t in a.today()["tasks"] if t["kind"] == "chore")
    assert t["st"] == "out" and "Try" in t["note"], t

    # the first try asks before each press: a no stops it, still untried
    a.chore_try(cid)
    for _ in range(100):
        if a._ask:
            break
        time.sleep(0.02)
    assert a.today()["ask"] == "press gift"
    a.chore_answer(False)
    wait_idle(a)
    assert not chores.load(cid)["tried"]

    # yes to each press: tried, and My Day plays it from then on
    a.chore_try(cid)
    seen = []
    for _ in range(300):
        if a._ask and a._ask not in seen[-1:]:
            seen.append(a._ask)
            a.chore_answer(True)
        if not a._runner.busy():
            break
        time.sleep(0.01)
    wait_idle(a)
    assert seen == ["press gift", "press Claim All", "answer OK"], seen
    assert chores.load(cid)["tried"] is True
    a.played = []
    assert a.queue_start()
    wait_idle(a)
    t = next(t for t in a.today()["tasks"] if t["kind"] == "chore")
    assert t["st"] == "done" and a.played == seen, (t, a.played)

    # deleting it takes it off My Day too
    a.chore_delete(cid)
    assert not any(t["kind"] == "chore" for t in a.today()["tasks"])
    assert chores.all_chores() == []


def t_chore_record_needs_the_new_mod():
    a = fresh(ChoreFake)
    a._new_recording = lambda: __import__("chores").Recording(lambda after=0: None)
    a.chore_record()
    wait_idle(a)
    assert a.today()["rec"] is None
    assert any("1.3.3" in m["text"] for m in a._runner.messages()), a._runner.messages()


def t_chore_live_edits_settings_and_play_button():
    """2.6: the live list while recording (undo, rename, settings), a step's settings on a
    saved chore (allow a Buy), ▶ on an untried chore asks before each press, and a failed
    step asks Retry / Skip / Stop."""
    import chores
    a = fresh(ChoreFake)
    a.notes = []
    a.chore_record()
    for _ in range(100):
        if a._runner.status.startswith("recording"):
            break
        time.sleep(0.02)
    a.notes = [{"n": 1, "kind": "down", "path": "HomeBG/menu/gift", "text": ""},
               {"n": 2, "kind": "down", "path": "Shop(Clone)/window/btn_buy", "text": "Buy"},
               {"n": 3, "kind": "down", "path": "Town/btn_x", "text": ""}]
    for _ in range(100):
        if len(a._rec.steps()) == 3:
            break
        time.sleep(0.02)
    v = a.today()["rec"]
    assert [s["text"] for s in v["steps"]] == ["press gift", "press Buy", "press x"], v
    assert v["steps"][1]["spends"] and v["steps"][1]["opts"] == "needs your OK"
    assert a.chore_rec_edit("undo")["rec"]["steps"][-1]["text"] == "press Buy"
    n0 = v["steps"][0]["n"]
    assert a.chore_rec_edit("label", n0, "Gifts")["rec"]["steps"][0]["text"] == "press Gifts"
    assert a.chore_rec_edit("set", n0, True, "optional")["rec"]["steps"][0]["optional"]
    assert a.chore_rec_edit("set", n0, True, "allow")["error"]       # gift spends nothing
    assert a.chore_rec_edit("jump")["error"]
    a.chore_record_stop()
    wait_idle(a)
    cid = a.chore_save("Shop")["saved"]
    r = a.chore_edit(cid, "set", 1, True, "allow")
    assert r["chore"]["steps"][1]["allow"] and r["chore"]["steps"][1]["opts"].startswith("allowed")
    assert a.chore_edit(cid, "set", 0, "x", "fail")["error"]
    assert chores.load(cid)["steps"][1]["allow"] is True
    t = next(t for t in a.queue_tasks() if t.get("chore") == cid)
    # ▶ on an untried chore: a Try (asks first), and a failed step asks what to do
    a.fail_once = True
    assert a.queue_run_one(t["id"])
    for _ in range(200):
        if a._ask_choices:
            break
        time.sleep(0.02)
    d = a.today()
    assert d["ask_choices"] == ["retry", "skip", "stop"] and "didn't come" in d["ask"], d["ask"]
    a.chore_answer("skip")
    seen = []
    for _ in range(300):
        if a._ask and not a._ask_choices and a._ask not in seen[-1:]:
            seen.append(a._ask)
            a.chore_answer(True)
        if not a._runner.busy():
            break
        time.sleep(0.01)
    wait_idle(a)
    assert seen == ["press Buy"], seen              # the first step was skipped
    assert not chores.load(cid)["tried"], "a Try with a skipped step isn't a full try"
    st = next(x for x in a.today()["tasks"] if x.get("chore") == cid)
    assert "skipped" in st["note"], st
    chores.delete(cid)


def t_chore_edit_and_record_more():
    import chores
    a = fresh(ChoreFake)
    cid = chores.save("Quests", [{"do": "press", "path": "HomeBG/quest/event", "text": ""},
                                 {"do": "press", "path": "Town/back", "text": "Back"}], tried=True)
    r = a.chore_edit(cid, "label", 0, "Quests")
    st = r["chore"]["steps"][0]
    assert (st["text"], st["own"], st["answer"], st["do"]) == ("press Quests", True, False,
                                                               "press"), r["chore"]
    assert a.chore_edit(cid, "append", None, [{"do": "press"}])["error"]   # not from the page
    assert a.chore_edit(cid, "move", 1, 1)["error"]                       # already last
    assert a.chore_edit("deadbeef", "rename", None, "x")["error"]
    # Record more: the new steps go on its end, and it needs a Try again
    a.notes = [{"n": 1, "kind": "down", "path": "Title/UI/Play"}]
    assert a.chore_record("deadbeef")["error"]
    a.chore_record(cid)
    for _ in range(100):
        if a._runner.status.startswith("recording"):
            break
        time.sleep(0.02)
    a.notes = a.notes + [{"n": 2, "kind": "down", "path": "HomeBG/menu/gift", "text": ""}]
    for _ in range(100):
        if a._rec.steps():
            break
        time.sleep(0.02)
    assert a.today()["rec"]["into"] == "Quests"
    a.chore_record_stop()
    wait_idle(a)
    r = a.chore_save()
    assert r["saved"] == cid and [s["text"] for s in r["chore"]["steps"]] == \
        ["press Quests", "press Back", "press gift"], r["chore"]
    assert r["chore"]["tried"] is False and a.today()["rec"] is None
    assert sum(1 for c in chores.all_chores() if c["name"] == "Quests") == 1     # no new chore
    chores.delete(cid)


def t_end_report():
    import day_report
    import shutil
    shutil.rmtree(day_report.FOLDER, ignore_errors=True)
    a = fresh()                                     # daily finishes, the shop scan fails
    for tid in ("daily", "shops", "ex"):
        a.queue_set(tid, "on", True)
    for tid in ("box", "wishlist"):
        a.queue_set(tid, "on", False)
    assert a.report() is None
    assert a.queue_start()
    wait_idle(a)
    rep = a.today()["report"]
    assert [(r["title"], r["st"]) for r in rep["tasks"]] == \
        [("Daily stages", "done"), ("Ex Genesis", "done"), ("Shop scan", "out")], rep["tasks"]
    assert rep["counts"] == {"done": 2, "stopped": 0, "out": 1, "later": 0}, rep["counts"]
    assert rep["summary"] == "Finished: 2 done, 1 left early", rep["summary"]
    assert rep["tasks"][2]["why_text"] == "couldn't do it" and "coin shop" in rep["tasks"][2]["note"]
    files = sorted(day_report.FOLDER.glob("*"))
    assert [f.suffix for f in files] == [".json", ".txt"], files
    txt = files[1].read_text(encoding="utf-8")
    assert "[!!] Shop scan" in txt and "[OK] Daily stages" in txt, txt
    b = fresh()                                     # a new start reads it back from disk
    assert b.report()["summary"] == rep["summary"]


def t_end_report_when_stopped():
    import day_report
    a = fresh()
    a.slow = 0.3
    for tid in ("daily", "ex"):
        a.queue_set(tid, "on", True)
    assert a.queue_start()
    time.sleep(0.3)
    a.stop()
    wait_idle(a)
    rep = a.report()
    sts = {r["title"]: r["st"] for r in rep["tasks"]}
    assert sts["Daily stages"] == "stopped" and sts["Ex Genesis"] == "later", sts
    assert rep["how"] == "stopped by you" and "not reached" in rep["summary"], rep
    assert "not reached" in day_report.text(rep)
    old = day_report.KEEP
    try:                                            # only the last KEEP reports are kept
        day_report.KEEP = 1
        rep2 = dict(rep, started="23:59")
        day_report.save(rep2)
        assert len(list(day_report.FOLDER.glob("*.json"))) == 1
    finally:
        day_report.KEEP = old



# ---------- 2.5.1: Daily in My Day, a task on its own, My Day's name, chore files ----------
def t_run_one_task_on_its_own():
    a = fresh()
    a.queue_set("daily", "on", False)          # not ticked: ▶ still runs it
    assert a.queue_run_one("daily")
    assert not a.queue_run_one("box"), "one job at a time"
    wait_idle(a)
    st = {t["id"]: t["st"] for t in a.today()["tasks"]}
    assert st["daily"] == "done" and st["box"] == "off", st
    assert a.today()["started"] is None, "a task on its own isn't a day"
    assert a.queue_run_one("shops")            # its farm says it couldn't
    wait_idle(a)
    t = next(t for t in a.today()["tasks"] if t["id"] == "shops")
    assert t["st"] == "out" and t["why"] == "failed", t

    def boom(r):
        raise api.Failed("press Try first")
    a._task_work = lambda t: boom
    assert a.queue_run_one("ex")
    wait_idle(a)
    t = next(t for t in a.today()["tasks"] if t["id"] == "ex")
    assert t["st"] == "out" and "Try" in t["note"], t
    assert not a.queue_run_one("nope")


def t_rename_my_day():
    a = fresh()
    assert a.queue_rename("  Grind  ")["name"] == "Grind"
    assert a.info()["day"] == "Grind"
    assert a.queue_rename("x" * 50)["name"] == "x" * 30
    assert a.queue_rename("")["name"] == "My day" and a.info()["day"] == "My day"


def t_daily_task_always_there():
    p = DATA / "ui_settings.json"
    old = {"queue": {"v": 2, "name": "Mine", "end": "home", "tasks": [
        {"id": "box", "kind": "box", "on": True}, {"id": "vcr", "kind": "vcr", "on": False}]}}
    p.write_text(json.dumps(old), encoding="utf-8")
    a = Fake(web_models.Settings(p))
    assert [t["kind"] for t in a.queue_tasks()] == ["daily", "box"]
    assert a.today()["name"] == "Mine"
    assert next(t for t in a.queue_tasks() if t["kind"] == "daily")["on"] is False
    a.queue_remove("daily")                    # unticks it, never removes it
    a2 = Fake(web_models.Settings(p))
    assert [t["kind"] for t in a2.queue_tasks()] == ["daily", "box"]


def t_chore_export_and_import():
    import chores
    for c in chores.all_chores():
        chores.delete(c["id"])
    a = fresh(ChoreFake)
    cid = chores.save("Claim gifts", [{"do": "press", "path": "menu/gift", "text": ""}], tried=True)
    out = DATA / "shared" / "Claim gifts.tacchore"
    out.parent.mkdir(exist_ok=True)
    a._cz_dialog = lambda kind, **kw: [str(out)[:-len(".tacchore")]]   # the extension is added
    r = a.chore_export(cid)
    assert r["ok"] and r["file"] == "Claim gifts.tacchore" and out.exists(), r
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["tacmonkey_chore"] == 2 and "tried" not in data
    a._cz_dialog = lambda kind, **kw: [str(out)]
    v = a.chore_import()
    assert v["imported"]["name"] == "Claim gifts (2)", v["imported"]
    nid = v["imported"]["id"]
    assert not chores.load(nid)["tried"], "a friend's chore is tried here first"
    assert any(t.get("chore") == nid and t["on"] for t in a.queue_tasks())
    a._cz_dialog = lambda kind, **kw: []
    assert a.chore_import() == {"cancel": True}
    bad = DATA / "shared" / "bad.tacchore"
    bad.write_text("{not json", encoding="utf-8")
    assert "isn't a chore file" in a._chore_import_file(str(bad))["error"]
    a._cz_dialog = lambda kind, **kw: None     # no window (a plain browser)
    assert "window" in a.chore_export(cid)["error"]


def t_a_refusal_is_not_a_crash():
    """api.Failed says why a job couldn't go on: the log says it, errors.log doesn't get it."""
    a = fresh()
    log = api.app_config.APP_DIR / "errors.log"
    before = log.read_text(encoding="utf-8") if log.exists() else ""

    def no(r):
        raise api.Failed("soul port: didn't answer Replenish: the popup mentions 'Gems'")
    assert a._runner.start("chore", "Trying a chore", no)
    wait_idle(a)
    after = log.read_text(encoding="utf-8") if log.exists() else ""
    assert after == before, "a refusal went into errors.log"
    assert any("mentions 'Gems'" in m["text"] for m in a._runner.messages()), a._runner.messages()[-3:]



def t_box_events_opened_and_ticked():
    """2.7: the clear order list - an event unticked is left out with its units kept, its stages
    can be picked one by one, with a team for the event or for one stage."""
    shard = lambda u: {"name": f"{u}'s Soul Shard", "type": "UnitPiece", "iname": "IT_" + u}  # noqa: E731
    quest = lambda t, *us, tab="Hard": {"title": t, "tab": tab, "max": 3, "ap": 10,  # noqa: E731
                                        "loot": [shard(u) for u in us]}
    live = {"format": 1, "events": {
        "e1": {"name": "One", "list": "boss battle list", "quests": [
            quest("A", "Orion"), quest("B", "Orion", "Mira"), quest("X", "Orion", tab="Extra")]},
        "e2": {"name": "Two", "list": "boss battle list", "quests": [quest("C", "Vettel")]}}}
    a = fresh()
    a._box.reload(live)
    grp = lambda v, e: next(g for g in v["groups"] if g.get("eid") == e)  # noqa: E731
    on = lambda g: [s["title"] for s in g["stages"] if s["on"]]  # noqa: E731
    g = grp(a.box_tick("box", "Orion", True), "e1")
    assert on(g) == ["A", "B"] and g["on"] and not g["own"] and g["todo"] == 2, g
    assert a._box.jobs() == [("box", "e1", ["Orion"])]
    v = a.box_event("e1", False)
    assert a._box.jobs() == [] and v["left"] == 0 and not grp(v, "e1")["on"]
    assert a._s["box_units"] == ["Orion"]                        # the units' ticks are kept
    assert a.box_event("e1", True)["left"] == 2
    # an event without a ticked unit: ticking it picks its stages (not the EX ones)
    assert on(grp(a.box_event("e2", True), "e2")) == ["C"]
    assert ("box", "e2", []) in a._box.jobs()
    # one stage at a time
    key = {s["title"]: s["key"] for s in g["stages"]}
    g = grp(a.box_stage("e1", key["A"], False), "e1")
    assert g["own"] and on(g) == ["B"] and g["picked"] == 1, g
    g = grp(a.box_stage("e1", key["X"], True), "e1")
    assert on(g) == ["B", "X"] and a._box.own()["e1"] == {key["B"], key["X"]}
    assert on(grp(a.box_stage("e1", "*", True), "e1")) == ["A", "B", "X"]
    assert on(grp(a.box_stage("e1", "*", False), "e1")) == [] and a._box.jobs() == [("box", "e2", [])]
    g = grp(a.box_follow("e1"), "e1")
    assert on(g) == ["A", "B"] and not g["own"]
    # teams: the stage's, else its event's, else the one for all
    a.box_party("General")
    a.box_team("e1", "Boss")
    v = a.box_team(key["A"], "Team 4")
    assert [s["party"] for s in grp(v, "e1")["stages"]] == ["Team 4", "", ""]
    pf = a._box.party_for
    e2 = grp(v, "e2")["stages"][0]["key"]
    assert (pf(key["A"]), pf(key["B"]), pf(e2)) == ("Team 4", "Boss", "General")
    a.box_team("e1", "")
    assert pf(key["B"]) == "General"
    a.box_team("genesis", "VCR")
    assert pf("genesis|19-1") == "VCR"
    # what's saved about an event that's over does no harm
    a._s["box_own"] = {"gone": ["x"], "e1": "bad"}
    a._s["box_teams"] = {"gone": 3}
    assert a._box.own() == {} and a._box.teams() == {} and a.box_view()
    a._box.reload()


def t_genesis_solo_switch_is_in_the_view():
    a = fresh()
    g = next(g for g in a.box_view()["groups"] if g["kind"] == "genesis")
    assert g["solo"] is False
    a.set("genesis_solo", True)
    assert next(g for g in a.box_view()["groups"] if g["kind"] == "genesis")["solo"] is True


def t_no_method_is_defined_twice():
    """2.8: a second box_pics quietly replaced the one that loads the unit pictures."""
    import ast
    import collections
    app = pathlib.Path(api.__file__).parent
    for f in sorted(app.glob("*.py")) + sorted(app.glob("*.pyw")):
        for c in [n for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))) if isinstance(n, ast.ClassDef)]:
            names = collections.Counter(n.name for n in c.body if isinstance(n, ast.FunctionDef)
                                        and not n.decorator_list)
            twice = [k for k, v in names.items() if v > 1]
            assert not twice, (f.name, c.name, twice)


def t_genesis_tick_all_and_pictures():
    a = fresh()
    units = list(a._box.gdata)
    v = a.box_tick_all(True)
    rows = next(g for g in v["groups"] if g["kind"] == "genesis")["rows"]
    assert units and all(r["on"] for r in rows) and len(rows) == len(units)
    v = a.box_tick_all(False)
    assert not any(r["on"] for r in next(g for g in v["groups"] if g["kind"] == "genesis")["rows"])
    assert v["pics"] == "big" and a.box_pic_size("small")["pics"] == "small"
    assert a.box_pic_size("rubbish")["pics"] == "big"


def t_finish_home_is_off_once():
    """2.8: off by default - also for one that came along from the old window - then as you set it."""
    p = DATA / "ui_settings.json"
    p.write_text(json.dumps({"finish_home": True}), encoding="utf-8")
    a = Fake(web_models.Settings(p))
    assert not a._s.flag("finish_home")
    a.set("finish_home", True)
    assert Fake(web_models.Settings(p))._s.flag("finish_home")
    p.unlink()


def _goal_script(script, **goal):
    import item_goal
    import script_store
    script_store.script_dir(script).mkdir(parents=True, exist_ok=True)
    for g in item_goal.load_goals(script):
        item_goal.remove_goal(script, g["id"])
    return item_goal, item_goal.add_goal(script, **goal)


def t_goal_number_while_paused():
    """2.8: a goal's number can be changed while the script is paused, and counts at once."""
    a = fresh()
    ig, gid = _goal_script("GoalPause", name="Apple", count=100)
    a._s["script"] = "GoalPause"
    w = ig.GoalWatch("GoalPause", "pong 1.3.5", lambda m: None, None)
    assert [g["count"] for g in w.named] == [100] and w.reload() is False
    state = ["live"]
    a._runner.busy, a._runner.state = (lambda: True), (lambda: state[0])
    a.goal_count(gid, 50)
    assert ig.load_goals("GoalPause")[0]["count"] == 100          # running: not touched
    state[0] = "paused"
    a.goal_count(gid, 50)
    assert w.reload() is True and [g["count"] for g in w.named] == [50]
    a.goal_count(gid, 0)
    assert w.reload() is True and not w.on()
    a.goal_count(gid, 70)
    assert w.reload() is True and [g["count"] for g in w.named] == [70]


def t_average_a_run():
    """2.8: what a run gives on average this session, runs without the item included."""
    ig, gid = _goal_script("GoalAvg", name="Apple", count=100)
    real, clock, drops = (ig.time, ig.results_drops), [1000.0], [None]
    import types
    ig.time = types.SimpleNamespace(time=lambda: clock[0], localtime=time.localtime, strftime=time.strftime)
    ig.results_drops = lambda: drops[0]
    try:
        w = ig.GoalWatch("GoalAvg", "pong 1.3.5", lambda m: None, None)
        owned = 10
        for got in (4, 0, 6, 0, 0, 2):
            owned += got
            drops[0] = [{"name": "Zeni", "got": 1, "owned": 5}] + (
                [{"name": "Apple", "got": got, "owned": owned}] if got else [])
            for _ in range(4):                    # the same results screen, looked at again
                clock[0] += ig.GOAL_POLL + 0.01
                assert w.look(None, (0, 0, 1, 1)) is None
            clock[0] += ig.GOAL_GAP + 5
        g = ig.load_goals("GoalAvg")[0]
        assert (g["runs"], g["sum"]) == (6, 12), g
        text = ig.goal_view(ig.load_goals("GoalAvg"), clock[0])[0]["more_text"]
        assert "2 a run" in text and "about 39 runs to go" in text, text    # 78 left, 2 a run
        ig.GoalWatch("GoalAvg", "pong 1.3.5", lambda m: None, None)          # only a new reading
        assert ig.load_goals("GoalAvg")[0]["runs"] == 6                      # starts it afresh
    finally:
        ig.time, ig.results_drops = real


def t_shop_favourites():
    a = fresh()
    wish_shops(a, ["s1", "s2"])
    keys = [s["key"] for s in a._shops["shops"]]
    a.shops_view(keys[0])
    v = a.shop_fav(keys[1], True)
    assert {s["key"]: s["fav"] for s in v["shops"]}[keys[1]] is True and v["key"] == keys[0]
    import shop_model
    assert shop_model.load()["favs"] == [keys[1]]                # saved
    assert not any(s["fav"] for s in a.shop_fav(keys[1], False)["shops"])
    a.shop_fav("not there", True)
    a.shop_fav(keys[1], True)
    a.shop_remove(keys[1])                                       # deleted: out of there too
    assert a._shops["favs"] == []


def t_shop_delete():
    import shop_model
    a = fresh()
    wish_shops(a, ["s1", "s2"])
    keep = [s["key"] for s in a._shops["shops"]]
    key = keep.pop(0)
    shop_model.hide(a._shops, key, True)
    v = a.shop_remove(key)
    assert [s["key"] for s in a._shops["shops"]] == keep and key not in json.dumps(v["shops"])
    assert v["shop"] and v["key"] in keep, v["key"]              # the next one opens
    assert key not in a._shops["ticks"] and key not in a._shops.get("hidden", [])
    a.shop_remove("not there")


def t_chore_that_starts_where_you_are():
    """2.7: recorded and played without going home, with its own button - never in the day's run."""
    import chores
    import shutil
    shutil.rmtree(chores.FOLDER, ignore_errors=True)
    a = fresh(ChoreFake)
    homes, problem = [], [""]
    a._go_home = lambda r: homes.append(1)
    a._here_problem = lambda d, r: problem[0]
    a.notes = []
    assert a.chore_record(None, True)["rec"]["here"] is True
    for _ in range(100):
        if a._runner.status.startswith("recording"):
            break
        time.sleep(0.02)
    a.notes = [{"n": 1, "kind": "down", "path": "Rune(Clone)/btn_up", "text": "Upgrade"}]
    for _ in range(100):
        if len(a._rec.steps()) == 1:
            break
        time.sleep(0.02)
    a.chore_record_stop()
    wait_idle(a)
    assert a.chore_save("Upgrade rune")["saved"] and homes == []
    t = next(t for t in a.today()["tasks"] if t["kind"] == "chore")
    assert not t["on"] and "starts where you are" in t["detail"], t
    assert not next(x for x in a.queue_set(t["id"], "on", True)["tasks"] if x["id"] == t["id"])["on"]
    chores.mark_tried(t["chore"])
    a.played = []
    assert a.queue_run_one(t["id"])
    wait_idle(a)
    assert a.played == ["press Upgrade"] and homes == [], (a.played, homes)
    problem[0] = "it starts from Rune: open that first"
    a.played = []
    assert a.queue_run_one(t["id"])
    wait_idle(a)
    t = next(t for t in a.today()["tasks"] if t["kind"] == "chore")
    assert a.played == [] and "open that first" in t["note"], t
    # set back to the home screen, it can be in the day again
    r = a.chore_edit(t["chore"], "start", None, "home")
    assert not r["chore"]["here"], r
    assert next(x for x in a.queue_set(t["id"], "on", True)["tasks"] if x["id"] == t["id"])["on"]
    a.chore_delete(t["chore"])


def main():
    tests = [(n, f) for n, f in globals().items() if n.startswith("t_") and callable(f)]
    bad = 0
    for name, fn in tests:
        try:
            fn()
            print(f"pass  {name}")
        except Exception:
            bad += 1
            print(f"FAIL  {name}")
            traceback.print_exc()
    shutil.rmtree(DATA, ignore_errors=True)
    print(f"\n{len(tests) - bad} of {len(tests)} passed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
