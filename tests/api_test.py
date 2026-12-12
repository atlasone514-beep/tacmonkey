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
api.QUEUE = True   # the queue is held out of the 2.0 window, but its code is still tested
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

    def _task_work(self, t):
        return fake(3, "error: coin shop list not found" if t["kind"] == "shops" else "Finished.",
                    self.slow)


def fresh(cls=Fake):
    p = DATA / "ui_settings.json"
    if p.exists():
        p.unlink()
    return cls(web_models.Settings(p))


def wait_idle(a, limit=10):
    end = time.time() + limit
    while a._runner.busy() and time.time() < end:
        time.sleep(0.02)
    assert not a._runner.busy(), "still running"


def t_queue_defaults():
    a = fresh()
    kinds = [t["kind"] for t in a.queue_tasks()]
    assert kinds == ["daily", "box", "ex", "shops", "vcr"], kinds
    assert a.today()["name"] == "Morning routine"


def t_queue_failure_goes_on():
    a = fresh()
    for tid in ("daily", "shops", "vcr"):
        a.queue_set(tid, "on", True)
    a.queue_set("box", "on", False)
    assert a.queue_start()
    wait_idle(a)
    st = {t["id"]: t["st"] for t in a.today()["tasks"]}
    assert st["daily"] == "done" and st["shops"] == "out" and st["vcr"] == "done", st
    assert st["box"] == "off" and st["ex"] == "off", st
    out = next(t for t in a.today()["tasks"] if t["id"] == "shops")
    assert "coin shop" in out["note"], out
    foot = a.poll()["foot"]
    assert foot["done"] == 2 and foot["out"] == 1, foot
    last = [e for e in a._runner.events if e["kind"] == "done"][-1]
    assert last["reason"].startswith("Finished: 2 done, 1 stopped"), last


def t_queue_stop_ends_it():
    a = fresh()
    a.slow = 0.2
    for tid in ("daily", "vcr"):
        a.queue_set(tid, "on", True)
    assert a.queue_start()
    time.sleep(0.15)
    assert a.stop() in ("stopping", "idle")
    wait_idle(a)
    st = {t["id"]: t["st"] for t in a.today()["tasks"] if t["on"]}
    assert st["daily"] == "stopped" and st["vcr"] == "later", st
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
