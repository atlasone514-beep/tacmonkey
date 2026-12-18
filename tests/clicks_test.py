"""Tests of reading the player's own presses from mod 1.3.3 (gamewin.mod_clicks), with a
pretend mod: no game.

    python tests/clicks_test.py
"""
import os
import pathlib
import sys
import tempfile
import traceback

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
os.environ.setdefault("TACMONKEY_DATA", tempfile.mkdtemp(prefix="tacmonkey_clicks_"))
sys.path.insert(0, str(APP))

import gamewin  # noqa: E402

# as the mod wrote them in the live test (2026-12-16): the gift box, a drag on its list
REPLY = ('ok [{"n":3,"kind":"down","frame":3201,"t":12.5,"x":0.0300,"y":0.3000,'
         '"path":"HomeBG/HomeBGUI/CanvasBoundsPanel/menu/gift","full":"HomeBG/HomeBGUI/'
         'CanvasBoundsPanel/menu/gift","text":"","pic":"icon_gift","list":"","row":""},'
         '{"n":4,"kind":"drag","frame":3709,"t":20.1,"x":0.41,"y":0.68,'
         '"list":"ModalCanvas/Mailbox2(Clone)/CanvasBoundsPanel/window/list","fx":0.41,'
         '"fy":0.83},{"n":5,"kind":"other"},{"n":6,"kind":"stop","x":0,"y":0,'
         '"list":"ModalCanvas/Mailbox2(Clone)/CanvasBoundsPanel/window/list","pos":0.4200},'
         '{"n":7,"kind":"hold","x":0.7,"y":0.5,"secs":1.6123},{"n":8,"kind":"key","key":"back"}]')


def t_reads_presses_and_drags():
    asked = []

    def send(cmd, timeout=None):
        asked.append(cmd)
        return REPLY
    notes = gamewin.mod_clicks(2, send=send)
    assert asked == ["clicks 2"], asked
    assert [n["kind"] for n in notes] == ["down", "drag", "stop", "hold", "key"], notes   # not "other"
    assert notes[0]["path"].endswith("menu/gift") and notes[0]["pic"] == "icon_gift"
    assert notes[1]["list"].endswith("window/list") and notes[1]["fy"] == 0.83


def t_none_when_the_mod_cant_say():
    assert gamewin.mod_clicks(send=lambda c, timeout=None: None) is None          # not running
    assert gamewin.mod_clicks(send=lambda c, timeout=None: "nohandler x") is None  # odd reply
    assert gamewin.mod_clicks(send=lambda c, timeout=None: "ok [broken") is None
    assert gamewin.mod_clicks(send=lambda c, timeout=None: "ok []") == []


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
