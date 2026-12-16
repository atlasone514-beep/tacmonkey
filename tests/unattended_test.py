"""Tests of app/unattended.py (2.5: the routine runs with nobody there): giving up instead of
pausing, the daily reset clock, a task's own Stop and its watch. No game, no mod.

    python tests/unattended_test.py
"""
import datetime
import os
import pathlib
import sys
import tempfile
import threading
import time
import traceback

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
os.environ.setdefault("TACMONKEY_DATA", tempfile.mkdtemp(prefix="tacmonkey_unatt_"))
sys.path.insert(0, str(APP))

import unattended as U  # noqa: E402

UTC = datetime.timezone.utc


def at(h, m, s=0):
    return datetime.datetime(2026, 12, 16, h, m, s, tzinfo=UTC)


def t_stuck_only_when_unattended():
    U.end()
    U.stuck("a popup", "popup")            # by hand: nothing, the farm pauses as before
    U.start()
    try:
        U.stuck("a popup", "popup")
        raise AssertionError("no GiveUp")
    except U.GiveUp as e:
        assert e.kind == "popup" and str(e) == "a popup"
    finally:
        U.end()


def t_reset_clock():
    assert U.until_reset(at(23, 58)) == 120
    assert U.since_reset(at(0, 1)) == 60
    assert U.reset_window(at(23, 58))                  # 120 s before: inside the margin
    assert not U.reset_window(at(23, 57))              # 180 s before: fine
    assert U.reset_window(at(0, 1))                    # 60 s after: still waiting
    assert not U.reset_window(at(0, 2))                # 120 s after: go
    assert not U.reset_window(at(12, 0))


def t_wait_reset_waits_until_after():
    clock = [at(23, 59)]
    slept = []

    def sleep(s):
        slept.append(s)
        clock[0] += datetime.timedelta(seconds=30)
    assert U.wait_reset(threading.Event(), now=lambda: clock[0], sleep=sleep)
    assert clock[0] >= at(0, 1, 30), clock[0]
    assert not U.wait_reset(threading.Event(), now=lambda: at(12, 0), sleep=sleep)
    stop = threading.Event()
    stop.set()
    clock[0] = at(23, 59)
    n = len(slept)
    U.wait_reset(stop, now=lambda: clock[0], sleep=sleep)
    assert len(slept) == n, "waited after Stop"


def t_task_run_keeps_its_own_stop():
    class R:
        def __init__(self):
            self.stop, self.runs, self.logged = threading.Event(), 0, []

        def log(self, m, tag=None):
            self.logged.append(m)
    r = R()
    tr = U.TaskRun(r)
    tr.runs = 4                          # the run count still reaches the window
    tr.log("hello")
    tr.stop.set()
    assert r.runs == 4 and r.logged == ["hello"]
    assert not r.stop.is_set(), "a task's Stop stopped the routine"


def t_watch_reasons():
    def watch(stop=None, limit=None, now=None):
        task = U.TaskRun(object())
        w = U.Watch(stop or threading.Event(), task, limit, now=now, tick=0.01)
        end = time.time() + 2
        while not task.stop.is_set() and time.time() < end:
            time.sleep(0.01)
        w.done()
        return w.why, task.stop.is_set()

    stop = threading.Event()
    stop.set()
    assert watch(stop=stop, now=lambda: at(12, 0)) == ("you", True)
    assert watch(limit=0.05, now=lambda: at(12, 0)) == ("time", True)
    assert watch(now=lambda: at(23, 59)) == ("reset", True)

    task = U.TaskRun(object())
    w = U.Watch(threading.Event(), task, None, now=lambda: at(12, 0), tick=0.01)
    time.sleep(0.05)
    w.done()
    assert w.why is None and not task.stop.is_set()


def t_unknown_popup_gives_up_unattended():
    import genesis_farm
    import popup_watch
    keep = popup_watch.handle
    popup_watch.handle = lambda els, press, log: "unknown"
    f = genesis_farm.GenesisFarm.__new__(genesis_farm.GenesisFarm)
    U.start()
    try:
        f.unknown_popup([])
        raise AssertionError("no GiveUp")
    except U.GiveUp as e:
        assert e.kind == "popup", e.kind
    finally:
        U.end()
        popup_watch.handle = keep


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
    print(f"\n{len(tests) - bad} of {len(tests)} passed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
