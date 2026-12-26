"""Serve the 2.0 pages (app/web) to a normal browser, with api.Api behind POST /api/<method>.

For building and testing the pages without WebView2: the page's call() uses
window.pywebview.api when it's there, else this. Localhost only.

    python web_bridge.py [port] [--fake]

--fake: pretend farms that only wait and log (the game is never touched).
TACMONKEY_DATA=<folder> uses another data folder.
"""
import json
import sys
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import api as api_mod

WEB = Path(__file__).parent / "web"
API = None
DUMP = False


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(WEB), **kw)

    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path.split("?")[0] in ("/", "/index.html"):   # tell the page it's in a browser
            body = (WEB / "index.html").read_bytes().replace(
                b"<script src=", b"<script>window.BRIDGE = 1</script>\n<script src=", 1)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self):
        if self.path.startswith("/dump/") and DUMP:   # --fake only: save a drawn page to check
            name = "".join(c for c in self.path[6:] if c.isalnum())[:30] or "page"
            n = int(self.headers.get("Content-Length") or 0)
            api_mod.app_config.APP_DIR.joinpath("dom").mkdir(exist_ok=True)
            api_mod.app_config.APP_DIR.joinpath("dom", name + ".html").write_bytes(self.rfile.read(n))
            self.send_response(204)
            self.end_headers()
            return
        if not self.path.startswith("/api/"):
            return self.send_error(404)
        name = self.path[5:]
        fn = getattr(API, name, None)
        if name.startswith("_") or not callable(fn):
            return self.send_error(404)
        n = int(self.headers.get("Content-Length") or 0)
        args = json.loads(self.rfile.read(n) or b"[]")
        try:
            body = json.dumps(fn(*args)).encode()
            code = 200
        except Exception as e:
            body, code = json.dumps({"error": repr(e)}).encode(), 500
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def fake_work(title, steps=6, fail=False):
    """A pretend farm for --fake: logs a step a second, obeys Pause and Stop, never touches
    the game."""
    import time

    def work(r):
        for n in range(1, steps + 1):
            while r.pause.is_set() and not r.stop.is_set():
                time.sleep(0.1)
            if r.stop.is_set():
                return "Stopped."
            r.set_status(f"step {n} of {steps}")
            r.runs = n
            r.log(f"{title}: step {n} of {steps}")
            time.sleep(1)
        if fail:
            return "error: the coin shop list didn't open (60 s)"
        return "Finished."
    return work


class FakeApi(api_mod.Api):
    def _task_work(self, t):
        return fake_work(self._task_title(t), 4 if t["kind"] != "box" else 6,
                         fail=t["kind"] == "shops")

    @staticmethod
    def _show_file(path):   # 2.9: no Explorer window from a preview
        pass

    def _q_home(self, r):   # 2.5: the routine goes home between tasks - pretend, never the game
        r.log("(pretend) going to the home screen")
        return True

    # 2.5 chores: a pretend player pressing Gifts, a row's Claim (after scrolling), holding +,
    # Claim All, OK, a Buy and Close, one every 2 s (2.6: kinds and settings to look at)
    @staticmethod
    def _new_recording():
        import chores
        box = "ModalCanvas/Mailbox2(Clone)/CanvasBoundsPanel/window/"
        lst = box + "list"
        row = "Mailbox2(Clone)/CanvasBoundsPanel/window/list/content/item(Clone)/btn_claim"
        plan = [{"kind": "down", "path": "HomeBG/HomeBGUI/CanvasBoundsPanel/menu/gift", "text": ""},
                {"kind": "down", "path": row, "text": "Claim", "list": lst},
                {"kind": "drag", "list": lst, "fx": 0.5, "fy": 0.7},
                {"kind": "stop", "list": lst, "pos": 0.4},
                {"kind": "down", "path": "ModalCanvas/Sort(Clone)/btn_sort", "text": "Sort"},
                {"kind": "down", "path": row, "text": "Claim", "list": lst,
                 "row": "Claim | Relief Selector×1pcs | 2026/12/18", "rowid": "gift_relief"},
                {"kind": "down", "path": "ModalCanvas/Amount(Clone)/btn_plus", "text": ""},
                {"kind": "hold", "secs": 1.6},
                {"kind": "down", "path": box + "btn_all", "text": "Claim All"},
                {"kind": "down", "path": "ModalCanvas/CommonDialog(Clone)/window/btn_ok", "text": "OK"},
                {"kind": "down", "path": "ModalCanvas/ShopBuyWindow(Clone)/window/btn_buy", "text": ""},
                {"kind": "key", "key": "back"}]
        t0 = [None]

        def clicks(after=0):
            if t0[0] is None:
                t0[0] = time.time()
            n = min(len(plan), int((time.time() - t0[0]) / 1.5))
            return [{"n": i + 1, "x": 0.5, "y": 0.5 + 0.02 * i, "t": 100.0 + 2 * i, **p}
                    for i, p in enumerate(plan[:n]) if i + 1 > after]
        return chores.Recording(clicks, screen=lambda: [
            {"path": "ModalCanvas/Mailbox2(Clone)/CanvasBoundsPanel/window/btn_close", "x": 0.8,
             "y": 0.1, "top": True, "on": True, "text": ""}])

    def _go_home(self, r):
        r.log("(pretend) going to the home screen")

    def _chore_play(self, d, r, ask, on_fail=None):
        import chores
        from mod_client import Stop
        for i, st in enumerate(d["steps"]):
            # pretend the first row press doesn't show the first time (a failure to answer)
            if on_fail and st.get("row") and not getattr(self, "_pretend_failed", False):
                self._pretend_failed = True
                got = on_fail(f"step {i + 1} ({chores.describe(st)}) didn't come: expected "
                              "gift box, the game shows home", st)
                if got == "stop":
                    raise Stop()
                if got == "skip":
                    continue
            if ask and not ask(chores.describe(st), st):
                raise Stop()
            r.log(f"  (pretend) {chores.describe(st)}")
            if r.stop.wait(1.0):
                raise Stop()

    # 2.5.1: a browser has no file dialog - a chore is exported to a scratch folder, and the
    # import "picks" the last one exported
    _shared = None

    def _cz_dialog(self, kind, **kw):
        import os
        import tempfile
        if "chore" not in " ".join(kw.get("file_types") or ()):
            return super()._cz_dialog(kind, **kw)
        if kind == "save":
            folder = os.path.join(tempfile.gettempdir(), "tacmonkey_fake_files")
            os.makedirs(folder, exist_ok=True)
            FakeApi._shared = os.path.join(folder, kw.get("save_filename") or "chore.tacchore")
            return [FakeApi._shared]
        return [FakeApi._shared] if FakeApi._shared else []

    def run(self, kind, script=None, runs=0):
        name = f"Script: {script}" if kind == "script" else api_mod.TASK_NAMES.get(kind, kind)
        return self._runner.start(kind, name, fake_work(name, int(runs or 0) or 5), keys=False)


def main(port=8766, fake=False):
    global API, DUMP
    DUMP = fake
    API = FakeApi() if fake else api_mod.Api()
    print(f"TACMonkey pages on http://127.0.0.1:{port}/", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--fake"]
    main(int(args[0]) if args else 8766, "--fake" in sys.argv)
