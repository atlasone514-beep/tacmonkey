"""Tests of the farm stats (stats.py): what is written, and the upload against a pretend database
that behaves as the real one does (seen on events_test, 2026-12-26). Nothing goes online.

    python tests/stats_test.py
"""
import http.server
import json
import os
import pathlib
import sys
import tempfile
import threading
import time
import traceback

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
DATA = pathlib.Path(tempfile.mkdtemp(prefix="tacmonkey_stats_"))
os.environ["TACMONKEY_DATA"] = str(DATA)   # before app_config is imported
sys.path.insert(0, str(APP))

import api  # noqa: E402
import app_config  # noqa: E402
import genesis_farm  # noqa: E402
import stats  # noqa: E402
import web_models  # noqa: E402

COLUMNS = {"v", "player", "app", "mod", "session", "seq", "ts", "type", "data"}


class Table(http.server.BaseHTTPRequestHandler):
    """The events table: all of a request's rows or none, 409 for one it has, 400 for a bad one."""
    rows, posts, broken, lose = {}, [], None, 0

    def log_message(self, *_):
        pass

    def answer(self, code, body=b""):
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        got = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        T = Table
        T.posts.append(len(got))
        if T.broken:
            return self.answer(T.broken, b'{"code":"PGRST204"}')
        assert self.path == "/rest/v1/events" and self.headers["apikey"] == "k"
        keys = [(r["player"], r["session"], r["seq"]) for r in got]
        if any(k in T.rows for k in keys):
            return self.answer(409, b'{"code":"23505"}')
        if any(set(r) != COLUMNS or r["type"] == "bad" for r in got):
            return self.answer(400, b'{"code":"23514"}')
        T.rows.update(zip(keys, got))
        if T.lose:                 # stored, but the answer never arrives
            T.lose -= 1
            self.close_connection = True
            return self.connection.close()
        self.answer(201)


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Table)
threading.Thread(target=server.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{server.server_port}"


def fresh():
    stats.end("done")
    for f in stats.FOLDER.glob("*") if stats.FOLDER.is_dir() else []:
        f.unlink()
    stats._player = None
    Table.rows, Table.posts, Table.broken, Table.lose = {}, [], None, 0


def lines():
    return [json.loads(x) for f in stats._files() for x in f.read_text("utf-8").splitlines()]


def session(n=3, **kw):
    stats.begin("script", job="Script: farming")
    for i in range(n):
        stats.event("script_run", n=i + 1, **kw)
    stats.end("done", runs=n)


def up():
    return stats.upload(URL, "k")


def test_never_uploads_from_source():
    assert stats.REAL is False and stats.FOLDER == DATA / "stats" / "dev"
    before = threading.active_count()
    stats.upload_soon(lambda: 1 / 0)
    assert threading.active_count() == before


def test_lines():
    fresh()
    stats.event("stage", stage="1-1")          # no session: nothing
    assert lines() == []
    session()
    got = lines()
    assert [g["type"] for g in got] == ["session_start"] + ["script_run"] * 3 + ["session_end"]
    assert [g["seq"] for g in got] == [1, 2, 3, 4, 5]
    assert all(set(g) == COLUMNS and g["session"] == got[0]["session"] for g in got)
    assert got[0]["data"] == {"farm": "script", "job": "Script: farming"}
    assert got[0]["ts"].endswith("Z") and got[-1]["data"]["outcome"] == "done"
    who = got[0]["player"]
    stats._player = None                        # TACMonkey opened again: the same id
    session()
    assert {g["player"] for g in lines()} == {who} and len({g["session"] for g in lines()}) == 2


def test_nothing_private():
    fresh()
    stats.begin("box")
    home = os.path.expanduser("~")
    stats.event("x", a=home, b=f"in {home}\\x.png", c="/home/me/x", d=r"\\PC\share", e="x" * 999,
                f={"k": home}, g=[home, 1.23456, None], h=float("nan"), i=object)
    d = lines()[-1]["data"]
    assert d["a"] == d["b"] == d["c"] == d["d"] == d["f"]["k"] == d["g"][0] == "(path)", d
    assert len(d["e"]) == stats.TEXT_MOST and d["g"][1] == 1.235 and d["h"] is None
    assert os.path.basename(home) not in json.dumps(lines())
    stats.event("y", a=["x" * 200] * 40)
    assert lines()[-1]["data"] == {"too_long": True}
    try:
        genesis_farm.GenesisFarm(log=lambda *a: None).got_shards(None, 5)
    except Exception as e:
        w = stats.where(e)
        assert w.startswith("genesis_farm.got_shards:") and "int" not in w, w
    stats.end("done")


def test_a_full_disk_stops_nothing():
    fresh()
    folder, stats.FOLDER = stats.FOLDER, DATA / "a_file"
    stats.FOLDER.write_text("x")
    try:
        session()
        stats.tidy_up()
        stats.skip_unsent()
    finally:
        stats.FOLDER = folder
    assert stats._now is None


def test_upload():
    fresh()
    session(500)
    assert up() == 502 and len(Table.rows) == 502
    assert Table.posts == [200, 200, 102]
    assert up() == 0 and len(Table.posts) == 3        # nothing new: nothing asked
    session(2)
    assert up() == 4 and len(Table.rows) == 506


def test_offline_then_back():
    fresh()
    session()
    for code in (401, 404, 429, 500, 400):   # 400 PGRST204: a column is missing, not a bad row
        Table.broken = code
        try:
            up()
            raise AssertionError(code)
        except stats.Later as e:
            assert str(code) in str(e)
    try:
        stats.upload("http://127.0.0.1:9", "k")
        raise AssertionError
    except stats.Later:
        pass
    assert stats._sent() == {}
    Table.broken = None
    assert up() == 5 and len(Table.rows) == 5


def test_the_answer_got_lost():
    fresh()
    session(10)
    Table.lose = 1
    try:
        up()
        raise AssertionError
    except stats.Later:
        pass
    assert len(Table.rows) == 12
    session(3)                                         # new lines join the ones sent before
    assert up() == 5 and len(Table.rows) == 17
    (stats.FOLDER / "sent.json").unlink()              # and with sent.json gone: nothing twice
    session(1)
    assert up() == 3 and len(Table.rows) == 20


def test_bad_lines():
    fresh()
    stats.begin("box")
    stats.event("bad")
    stats.event("good")
    stats.end("done")
    f = stats._files()[0]
    with f.open("a", encoding="utf-8") as h:
        h.write('{"v": 1, "pla\n[1]\n')
    assert up() == 3 and sorted(r["type"] for r in Table.rows.values()) == \
        ["good", "session_end", "session_start"]
    with f.open("a", encoding="utf-8") as h:
        h.write('{"half')                              # being written right now: left for later
    size = stats._sent()[f.name]
    assert up() == 0 and stats._sent()[f.name] == size == f.stat().st_size - 6


def test_old_files():
    fresh()
    session()
    old = stats._files()[0].rename(stats.FOLDER / "2026-01-01.jsonl")
    os.utime(old, (time.time() - 90 * 86400,) * 2)
    stats.tidy_up()
    assert old.exists()                                # not sent yet
    up()
    os.utime(old, (time.time() - 90 * 86400,) * 2)
    stats.tidy_up()
    assert not old.exists() and stats._sent() == {}


def test_switch():
    fresh()
    a = api.Api(settings=web_models.Settings(DATA / "s.json"))
    assert a.settings_view()["share_stats"] is True    # on by default
    a.set("share_stats", False)
    session()
    a.set("share_stats", True)                         # what was written while off stays here
    session(1)
    assert up() == 3


def run_job(kind, name, work):
    fresh()
    r = api.Runner()
    assert r.start(kind, name, work, keys=False)
    r.worker.join(10)
    return lines()


def test_jobs():
    def boom(r):
        raise ValueError("secret text")

    def cant(r):
        raise api.Failed("couldn't")

    def stopped(r):
        r.stop.set()
        return "Stopped."
    for work, want in ((lambda r: "Finished.", "done"), (boom, "error"), (cant, "failed"),
                       (stopped, "you"), (lambda r: "Leaf limit: 5 per session reached", "leaf_limit"),
                       (lambda r: "Stopped (F9).", "you"),
                       (lambda r: "Lost a battle on auto - stopped.", "lost")):
        got = run_job("box", "Box events", work)
        assert got[-1]["data"]["outcome"] == want, (want, got)
        assert "secret" not in json.dumps(got)
    assert got[0]["data"] == {"farm": "box", "job": "Box events", "day": False}
    assert run_job("box", "Box", boom)[-1]["data"]["cause"].startswith("stats_test.boom:")
    assert "job" not in run_job("chore", "Chore: my private name", lambda r: "Done")[0]["data"]
    assert run_job("queue", "My day", lambda r: "Finished.") == []


def test_day_tasks():
    fresh()
    a = api.Api(settings=web_models.Settings(DATA / "s.json"))
    a._task_work = lambda t: lambda r: "Finished."
    assert a._q_run(api.Runner(), {"kind": "daily", "id": "d"}) == ("Finished.", "done")
    got = lines()
    assert got[0]["data"]["day"] is True and got[-1]["data"]["outcome"] == "done"


def test_farm_hooks():
    fresh()
    f = genesis_farm.GenesisFarm(log=lambda *a: None)
    stats.begin("ex")
    f.source, f.stage_from = "Genesis · Slothstein", time.time() - 30
    f.got_shards("3-2", {"Zahar": 6})
    f.got_shards("3-3", {})
    f.miss("3-4", "Some text the game showed")
    f.miss("3-5", "couldn't skip")
    stats.end("done")
    got = [g["data"] for g in lines() if g["type"] == "stage"]
    assert [g["outcome"] for g in got] == ["done", "none", "notice", "cant_skip"]
    assert got[0]["got"] == {"Zahar": 6} and 29 < got[0]["secs"] < 32 and got[1]["secs"] < 2
    assert "Some text" not in json.dumps(got)


if __name__ == "__main__":
    bad = 0
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_")]
    for n, f in tests:
        try:
            f()
        except Exception:
            bad += 1
            print("FAILED", n)
            traceback.print_exc()
    print(f"{len(tests) - bad} of {len(tests)} passed")
    sys.exit(bool(bad))
