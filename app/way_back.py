"""2.8: the one way back after the game threw a farm out - a message box, the title screen, the
daily reset. Every farm uses these through GenesisFarm (mind_reset, back_on_track); a script
(which only knows its buttons' pictures) through at_title and its own way back, a chore.

At 00:00 GMT the game says "A new day has begun. Returning to the title screen." (its
NetworkErrorWindow, with only an OK) and drops whatever was on. Seen 2026-12-20: a script sat on
that message for five hours."""
import json
import re

import gamewin
import unattended

# message boxes: they say something and have one button. With a second button there's a choice
# (which may cost something), and that's never made here
BOXES = ("Win_Btn_Decide", "NetworkErrorWindow")
TITLE = "SRPG_TITLE"


def message_ok(els):
    """The only button of a message box on top, or None."""
    for box in BOXES:
        mine = [e for e in els if e.get("top") and box in e["path"]]
        on = [e for e in mine if e.get("on")]
        if len(on) == 1:
            return on[0]
    return None


def message_text(btn, send=None):
    """What the message box of this button says ("" when the mod can't read it)."""
    root = next((p for p in btn["path"].split("/") if any(b in p for b in BOXES)), None)
    r = (send or gamewin.mod_send)(f"texts {root}") if root else None
    try:
        text = json.loads(r[3:]) if r and r.startswith("ok ") else ""
    except ValueError:
        text = ""
    return re.sub(r"\s*\|\s*(OK|ＯＫ)$", "", re.sub(r"\s+", " ", str(text))).strip()


def at_title(els=None):
    """The game shows its title screen (asked through the mod)."""
    if els is None:
        reply = gamewin.mod_send("list", timeout=5.0)
        try:
            els = json.loads(reply) if reply else None
        except ValueError:
            els = None
    return isinstance(els, list) and any(TITLE in str(e.get("path")) for e in els
                                         if isinstance(e, dict))


def reset_due():
    """The daily reset is close enough that nothing new should start - for a farm started by
    hand (in the day's routine, My Day stops and restarts its tasks itself)."""
    return not unattended.on() and unattended.reset_window()
