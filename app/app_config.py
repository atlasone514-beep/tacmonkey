"""Settings shared by the whole app: the version, its folders, how closely a button must match,
the error log - and OpenCV / numpy, loaded the first time they're used.
"""

import os
import sys
import time
from pathlib import Path


class _Lazy:
    """A module that's imported the first time something of it is used: OpenCV and numpy
    take ~0.3 s (and read ~100 MB) to load, and most pages never need them."""
    def __init__(self, load):
        self._load, self._mod = load, None

    def __getattr__(self, name):
        if self._mod is None:
            self._mod = self._load()
        return getattr(self._mod, name)


def _cv2():
    import cv2   # a plain import, so PyInstaller still packs it
    return cv2


def _numpy():
    import numpy
    return numpy


cv2 = _Lazy(_cv2)
np = _Lazy(_numpy)
VERSION = "2.9.0"     # TACMonkey release (the setup and the window show it)
MOD_VERSION = "1.3.5"  # TAC Auto Tap version shipped with this release (release/build.py checks it)
WINDOW_TITLE = "The Alchemist Code"
# 2.9: where the farm stats go (stats.py). A publishable key, made to sit in an app: it can add rows
# and nothing else (docs/stats-supabase.sql).
STATS_URL = "https://ybiloricyhzuxadnnjsj.supabase.co"
STATS_KEY = "sb_publishable_ejHRWxSp508R2q8moJaztw_l7wW6qJ6"


# APP_DIR holds your buttons, scripts and settings; RES_DIR the files shipped with the program.
# Run from source both are this folder; as the installed TACMonkey.exe, APP_DIR is the exe's
# folder and RES_DIR the bundled files.
if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).parent
    RES_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
else:
    APP_DIR = RES_DIR = Path(__file__).parent
if os.environ.get("TACMONKEY_DATA"):   # tests and the 2.0 page bridge: someone else's data folder
    APP_DIR = Path(os.environ["TACMONKEY_DATA"])
BUTTON_DIR = APP_DIR / "buttons"
REF_FILE = BUTTON_DIR / "_ref_width.json"   # frame width each template was grabbed at
SCRIPTS_DIR = APP_DIR / "scripts"  # one folder per extra script (see load_templates)
DEFAULT_SCRIPT = "Default"                       # the buttons/ folder on its own
SPOTS_FILE = "taps.json"                         # optional fixed tap spots (see load_spots)
EVERY_FILE = BUTTON_DIR / "_every_script.json"   # buttons pressed in every script (see every_script_ids)
FLOW_FILE = "flow.json"                          # which button followed which in runs (FlowRecorder)
SCRIPT_FILE = "script.json"                      # per-script settings: {"use": [...], "count": [...]}
THRESHOLD = 0.85        # match confidence 0-1. Lower it if a button is missed.
COLOR_TOL = 14          # max mean colour difference (0-255) between an image and the screen
SCAN_INTERVAL = 0.25    # seconds between scans
CLICK_COOLDOWN = 2.0    # seconds before the same button can be clicked again
STALL_WARNING = 30      # warn if nothing matched for this many seconds
TOPMOST_BUTTONS = {"01", "10"}  # click the highest match (newest quest / act is at the top)
QUEST_BUTTON = "01"
DONE_MARKER, BACK_MARKER = "x_quest_done", "x_back"
COUNT_BUTTON = "09"  # default run counter (number prefix); each script can pick its own


def is_hire(name):
    """The Hire slot image(s): the only thing left untapped when skipping the merc. Without a
    Hire tap the merc list and its 'Hire for 1 Zeni?' popup never open, so the Wind tab, merc
    and Confirm images stay usable for other screens (Confirm also closes 'Skip this cutscene?')."""
    return "hire" in name.lower()


# Screens that close on a tap anywhere: tap this empty spot (fraction of the window) first, and
# alternate with the matched image if it's still up. The spot is pressable through the mod; the
# matched image (e.g. the "Quest Missions" title) often isn't: then the spot is tried again.
TAP_ANYWHERE = {"08": (0.5, 0.93)}  # Quest Missions: black area below the panel
STUCK_REPEAT = 4  # same button tapped this many times in a row -> log it and save a screenshot


# Buttons that normally take extra taps: the results screen plays its EXP/item motions first and
# ignores End Quest / Try Again! until they finish.
STUCK_REPEAT_FOR = {"09": 10}
RESULTS_REPEAT = 10
STUCK_DIR = APP_DIR / "stuck"
ERROR_LOG = APP_DIR / "errors.log"   # full details of unexpected errors (newest last)


def log_error(where):
    """Append the current exception's full traceback to errors.log; returns the file's name.
    Call it inside an except block."""
    import traceback
    if type(sys.exc_info()[1]).__name__ == "Stop":   # Stop pressed: not an error
        return None
    try:
        with ERROR_LOG.open("a", encoding="utf-8") as f:
            f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} {where} (TACMonkey {VERSION}) ---\n")
            f.write(traceback.format_exc() + "\n")
        return ERROR_LOG.name
    except OSError:
        return None
