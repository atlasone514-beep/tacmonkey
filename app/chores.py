"""Chores (2.5, reworked in 2.6): a few presses in the game, recorded once from the player's own
clicks and played back every day by the step engine (Claim gifts, a daily login thing, ...).

Recording: the mod notes everything the player does (gamewin.mod_clicks). Recording turns those
notes into steps:
  press   a button, found again by its path (then text, then nearest to where it was); in a list
          row, by the row: its game id (mod 1.3.4) or its text, the list searched without gaps
  hold    a press held down for a while (a long press, a + that counts while held; 1.3.4);
          letting go clicks, as a finger does (mod 1.3.5)
  scroll  a list moved: to where it came to rest (mid-list too), unless it only brought the row
          of the next press on screen (playback looks for that row itself)
  slide   a slider set to a value (1.3.4); one in a list row keeps that row (2.7.1)
  type    text typed into a field (1.3.4)
  back    the game's Back key (Escape): played as the Back / close button on top
A drag always comes after the press it started with: the two are one scroll, not a press.
Each step also keeps the gap before it (how long the game took) and the screen it was on, so
playback waits about as long as the game needs and says which screen it expected on a failure.

Per step, set on the steps window:
  find      how it's found again: auto, row id, text, spot (the place on screen)
  pick      a row step: the recorded row, or the first / last one with the button free
  optional  only if it shows (a popup that comes some days): skipped when it doesn't
  repeat    pressed again while it's still there, up to N times (claim each until none)
  fail      when it doesn't work: stop (default), skip it, or wait for it once more (retry)
  allow     a Buy / Exchange-type button the player allowed by hand: pressed only after its
            popup was read and says nothing of gems (never set by recording or by a file)
  delay     seconds to wait before the step, once its button is there (2.7)

The guard (guard.py) runs on every press, as for the farms. On top of it:
- a button the guard never allows (Buy, Summon, Exchange, Update ...) is recorded as a step that
  needs the player's OK: playback refuses it until it's allowed on the steps window;
- an OK / Confirm / Yes / Use / Unlock / Recover the player pressed is recorded as an "answer":
  played back only on that exact button (its path), and only after reading the popup - one
  that mentions gems is refused, even though it was recorded (Zeni, coins and items may be
  spent: 2.5.2).

Played from the home screen (recording starts there too) or, for a chore set to start where you
are ("start": "here", 2.7 - upgrading the rune that's open, say), from the screen showing, which
has to be the one its first step was recorded on. With the standard interrupts (known
popups, menu dialogs, loading), so a Login Bonus in the way is closed and the chore goes on.
"""
import json
import re
import threading
import time
import uuid

import app_config
import flow
import guard

FOLDER = app_config.APP_DIR / "chores"
STEP_WAIT = 20.0          # s for a step's button to show (stretched on a slow game)
MAX_WAIT = 90.0           # s at most, however long the game took while recording
AGAIN_AFTER = 3.0         # s with nothing changed before a press that should change the screen
                          # goes again (it landed while the screen was still fading in)
AGAIN_MAX = 2             # at most this many times
AGAIN = " (again)"
SAME_GAP = 1.0            # s before pressing the same button twice in a row (the screen changes)
HOLD_MIN, HOLD_MAX = 0.6, 10.0
MAX_DELAY = 120.0         # s: the longest wait a step can be given
STEADY = 0.8              # s a screen's buttons must stay put before a press by place (2.7)
STEADY_MAX = 10.0         # s at most for that (a screen that never stops moving)
STILL = 0.3               # s a button must stay in one place before it's pressed
STARTS = ("home", "here")
BAR = re.compile(r"scroll[ _]?bar|/Sliding[ _]Area", re.I)   # a list's scroll bar
WALK_STEP, WALK_LEAST = 0.1, 0.0125   # a row search's stops through a list (halved on a gap)
MOD_FOR = "1.3.4"         # holds, sliders, typing, rows by id

KINDS = ("press", "hold", "scroll", "slide", "type", "back")
FINDS = ("auto", "id", "text", "spot")
PICKS = ("", "first", "last")
FAILS = ("stop", "skip", "retry")
BACK_ENDS = ("/btn_back", "/back", "/Back", "Btn_Close", "/close", "/btn_close")


# ---------- what a step is called ----------
def _end(path):
    return str(path or "").rsplit("/", 1)[-1]


def button_name(path):
    """A button with no text, by the end of its path: "btn_close" -> "close"."""
    end = re.sub(r"^(btn|button)[_\-]?", "", _end(path), flags=re.I) or _end(path)
    return re.sub(r"\(Clone\)$", "", end).replace("_", " ").strip() or _end(path)


def row_name(row):
    """A row's text without the bits that are the same in every row ("Claim", dates)."""
    parts = [p.strip() for p in str(row or "").split("|")]
    parts = [p for p in parts if p and not re.fullmatch(r"[\d/:.\s-]+", p)]
    return " · ".join(parts) or str(row or "").strip()


def _pct(v):
    return f"{round(float(v) * 100)}%"


def _what(st):
    return guard.clean(st.get("name")) or guard.clean(st.get("text")) or \
        button_name(st.get("path"))


def describe(st):
    """What a step does, in words for the page and the log."""
    do = st.get("do")
    if do == "scroll":
        to = st.get("to")
        where = "the end" if to == 0.0 else "the top" if to in (1.0, None) else _pct(1 - to)
        return f"scroll {_end(st.get('list'))} to {where}"
    if do == "back":
        return guard.clean(st.get("name")) or "press Back"
    if do == "slide":
        where = f" in the row '{row_name(st['row'])}'" if st.get("row") else ""
        return f"set {_what(st)}{where} to {_pct(st.get('v') or 0)}"
    if do == "type":
        field = guard.clean(st.get("name")) or button_name(st.get("path")) or "the field"
        return f"type '{str(st.get('text') or '')[:30]}' in {field}"
    what = _what(st)
    if st.get("pick") == "first":
        what += " in the first free row"
    elif st.get("pick") == "last":
        what += " in the last free row"
    elif st.get("row"):
        what += f" in the row '{row_name(st['row'])}'"
    if do == "hold":
        return f"hold {what} for {float(st.get('secs') or 1):.1f} s"
    return ("answer " if st.get("answer") else "press ") + what


def options_text(st):
    """The step's own settings in a few words ("" for none): shown under it on the page."""
    out = []
    if st.get("delay"):
        out.append(f"waits {st['delay']:g} s first")
    if st.get("optional"):
        out.append("only if it shows")
    if st.get("repeat"):
        out.append(f"again while it's there (up to {st['repeat']})")
    if st.get("fail") == "skip":
        out.append("skipped if it fails")
    elif st.get("fail") == "retry":
        out.append("tried again once if it fails")
    if st.get("find") == "text":
        out.append("found by its text")
    elif st.get("find") == "spot":
        out.append("pressed at its place")
    elif st.get("find") == "id":
        out.append("row found by its id")
    if st.get("spends"):
        out.append("allowed to spend (never gems)" if st.get("allow") else "needs your OK")
    return " · ".join(out)


def row_key(row):
    """Two row texts are the same row when they match without their numbers (a count or a date
    can change from day to day, and so can "1h ago")."""
    row = AGO.sub(" ", guard.clean(row))
    return re.sub(r"\s+", " ", re.sub(r"[\d/:.,×xX]+", " ", row)).strip().lower()


AGO = re.compile(r"\b(\d+\s*[a-z]{1,7}\.?\s+ago|just now)\b", re.I)


def screen_of(els):
    """A name for the screen showing: the menu map's name for it, else the popup on top (its
    "(Clone)" window), else "" - for "expected X, the game shows Y"."""
    if not els:
        return ""
    try:
        import navigator
        got = navigator.Navigator(None).where(els)
        if got:
            return got
    except Exception:   # the map unreadable: go by the popup
        pass
    counts = {}
    for e in els:
        if not e.get("top"):
            continue
        clones = [p for p in str(e.get("path") or "").split("/") if p.endswith("(Clone)")]
        if clones:
            counts[clones[-1]] = counts.get(clones[-1], 0) + 1
    if not counts:
        return ""
    return max(counts, key=counts.get).replace("(Clone)", "")


# ---------- recording ----------
class NoMod(RuntimeError):
    """The mod isn't there, or is older than 1.3.3 (it can't see the player's clicks)."""


class EditError(ValueError):
    """An edit that can't be made (a step that isn't there, a move past the end ...)."""


def read_screen():
    """The mod's element list for the recorder (which screen each step was on), or None."""
    try:
        import mod_client
        return mod_client.ModClient(log=lambda m: None).elements()
    except Exception:
        return None


class Recording:
    """Turns the mod's click notes into chore steps. start() once, poll() every half second
    while the player plays, then steps() for what to save. screen(): the element list now (the
    screen each step was on); None: not noted."""

    def __init__(self, clicks=None, screen=None):
        if clicks is None:
            import gamewin
            clicks = gamewin.mod_clicks
        self.clicks = clicks
        self.screen = screen
        self.last = 0
        self.last_t = None
        self.where = ""         # the screen seen at the last poll (the next note's screen)
        self.pos = {}           # list -> where it was left (the last scroll's rest)
        self._steps = []
        self.skipped = []       # presses left out, with why (shown on the page)
        self.lock = threading.RLock()   # the page edits while the recording thread polls

    def start(self):
        notes = self.clicks(0)
        if notes is None:
            raise NoMod("recording needs the game running with TAC Auto Tap 1.3.3")
        self.last = max((n.get("n", 0) for n in notes), default=0)
        self.last_t = None
        self._look()

    def _look(self):
        if self.screen:
            try:
                self.where = screen_of(self.screen() or [])
            except Exception:
                self.where = ""

    def poll(self):
        """New steps since the last poll (may also take one back: a press that became a scroll).
        None: the mod stopped answering."""
        notes = self.clicks(self.last)
        if notes is None:
            return None
        new = False
        with self.lock:
            for n in sorted(notes, key=lambda n: n.get("n", 0)):
                if n.get("n", 0) <= self.last:
                    continue
                self.last = n["n"]
                self._add(n)
                new = True
        if new or not self.where:
            self._look()
        return self.steps()

    def _gap(self, n):
        t = n.get("t")
        if not isinstance(t, (int, float)):
            return None
        gap = None if self.last_t is None else max(0.0, round(t - self.last_t, 1))
        self.last_t = t
        return gap

    def _prev(self, n, do=None):
        """The step made from note n-1 (the press a drag / hold / slide started with)."""
        prev = self._steps[-1] if self._steps else None
        if prev and prev.get("_n") == n["n"] - 1 and (do is None or prev["do"] == do):
            return prev
        return None

    def _add(self, n):
        kind = n.get("kind")
        if kind == "stop":
            # where a dragged list came to rest: its scroll goes there (mid-list too)
            lst, pos = n.get("list") or "", n.get("pos")
            if isinstance(pos, (int, float)):
                self.pos[lst] = round(float(pos), 3)
                last = self._steps[-1] if self._steps else None
                if last and last["do"] == "scroll" and last["list"] == lst:
                    last["to"] = round(float(pos), 3)
            return
        if kind == "drag":
            prev = self._prev(n, "press")
            if prev:
                self._steps.pop()        # the press that started this drag
                gap = prev.get("gap")
            else:
                gap = self._gap(n)
            if self.skipped and self.skipped[-1][0] == n["n"] - 1:
                self.skipped.pop()
            dx, dy = n.get("x", 0) - n.get("fx", 0), n.get("y", 0) - n.get("fy", 0)
            # dragging up (or left) shows what's further down (or right)
            to = (0.0 if dy < 0 else 1.0) if abs(dy) >= abs(dx) else (1.0 if dx < 0 else 0.0)
            st = {"do": "scroll", "list": n.get("list") or "", "x": n.get("fx"), "y": n.get("fy"),
                  "to": to, "gap": gap, "screen": self.where, "_n": n["n"]}
            if not st["list"]:   # it moved no list (a scroll bar dragged, a map): can't be played
                self.skipped.append((n["n"], "a drag that moved no list (drag the list itself)"))
                return
            self.pos[st["list"]] = to
            if self._steps and self._steps[-1]["do"] == "scroll" and \
                    self._steps[-1]["list"] == st["list"]:
                st["gap"] = self._steps[-1].get("gap")
                self._steps[-1] = st     # one scroll per list, to where it ended up
            else:
                self._steps.append(st)
            return
        if kind == "hold":
            prev = self._prev(n, "press")
            if prev:
                prev["do"] = "hold"
                prev["secs"] = round(min(HOLD_MAX, max(HOLD_MIN, float(n.get("secs") or 1))), 1)
                prev["_n"] = n["n"]
            return
        if kind == "slide":
            prev = self._prev(n, "press")
            if prev:
                self._steps.pop()
                gap = prev.get("gap")
            else:
                gap = self._gap(n)
            st = {"do": "slide", "path": n.get("path") or "", "x": n.get("x"),
                  "y": n.get("y"), "v": round(float(n.get("v") or 0), 3),
                  "gap": gap, "screen": self.where, "_n": n["n"]}
            # 2.7.1: a slider in a list row (one per row, all with the same path) keeps its row
            d = getattr(self, "_down", None)
            if d and d.get("n") == n["n"] - 1 and d.get("row"):
                st.update(list=d.get("list") or "", row=d["row"])
                if d.get("rowid"):
                    st["rowid"] = str(d["rowid"])
            self._steps.append(st)
            return
        if kind == "key":
            if n.get("key") == "back":
                self._steps.append({"do": "back", "gap": self._gap(n), "screen": self.where,
                                    "_n": n["n"]})
            return
        if kind == "type":
            prev = self._steps[-1] if self._steps else None
            if prev and prev["do"] == "press" and prev.get("path") == n.get("path"):
                self._steps.pop()        # the press that opened the field
            self._steps.append({"do": "type", "path": n.get("path") or "", "x": n.get("x"),
                                "y": n.get("y"), "text": str(n.get("text") or "")[:200],
                                "gap": self._gap(n), "screen": self.where, "_n": n["n"]})
            return
        if kind != "down":
            return
        self._down = n                   # a slide takes its list row from here (2.7.1)
        gap = self._gap(n)
        path, text = n.get("path") or "", n.get("text") or ""
        if not path:
            self.skipped.append((n["n"], "a tap on nothing pressable"))
            return
        e = {"path": path, "text": text}
        spends = bool(guard.hard(e))
        why = None if spends else guard.refuse(e)
        st = {"do": "press", "path": path, "full": n.get("full") or path,
              "text": text, "pic": n.get("pic") or "", "list": n.get("list") or "",
              "row": n.get("row") or "", "x": n.get("x"), "y": n.get("y"),
              "answer": bool(why), "gap": gap, "screen": self.where, "_n": n["n"]}
        if n.get("rowid"):
            st["rowid"] = str(n["rowid"])
        if st["list"] and st["list"] in self.pos:
            st["at"] = self.pos[st["list"]]     # where the list was: a row search starts there
        if spends:
            st["spends"] = True                 # refused until the player allows it by hand
        self._steps.append(st)

    def steps(self, keep_n=False):
        """The steps so far, tidied: a scroll that only got a row on screen is left out (playback
        looks for the row itself), and so is a scroll at the very end. keep_n: with each step's
        note number ("_n", what undo / edits during recording go by)."""
        out = []
        with self.lock:
            steps = [dict(st) for st in self._steps]
        for i, st in enumerate(steps):
            if st["do"] == "scroll":
                nxt = steps[i + 1] if i + 1 < len(steps) else None
                if nxt is None or (nxt["do"] in ("press", "hold") and nxt.get("row")
                                   and nxt.get("list") == st["list"]):
                    continue
            out.append({k: v for k, v in st.items()
                        if (keep_n or k != "_n") and not (k in ("gap", "screen") and v in (None, ""))})
        return out

    def skipped_text(self):
        return [why for _, why in self.skipped]

    # ----- changes while recording (the live list) -----
    def _at(self, n):
        for st in self._steps:
            if st.get("_n") == n:
                return st
        raise EditError("that step is gone")

    def undo(self):
        """Take back the last step (a press made by mistake)."""
        with self.lock:
            if not self._steps:
                raise EditError("nothing to take back")
            self._steps.pop()

    def remove(self, n):
        with self.lock:
            self._steps.remove(self._at(n))

    def label(self, n, name):
        with self.lock:
            st = self._at(n)
            st.pop("name", None)
            name = guard.clean(name)[:40]
            if name:
                st["name"] = name

    def set(self, n, key, value):
        with self.lock:
            _set(self._at(n), key, value)


# ---------- saved chores ----------
def _file(cid):
    if not re.fullmatch(r"[0-9a-f]{8}", str(cid or "")):
        raise ValueError(f"not a chore id: {cid!r}")
    return FOLDER / f"{cid}.json"


def save(name, steps, cid=None, tried=None, start=None):
    """Save a chore; returns its id. tried: it has been played once with the player saying yes
    to each press (None: as it was). start: "home" or "here" (None: as it was)."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    cid = cid or uuid.uuid4().hex[:8]
    old = load(cid) if _file(cid).exists() else {}
    data = {"v": 2, "name": guard.clean(name) or "Chore", "steps": list(steps),
            "made": old.get("made") or time.strftime("%Y-%m-%d %H:%M"),
            "tried": bool(old.get("tried")) if tried is None else bool(tried)}
    if (start or old.get("start")) == "here":
        data["start"] = "here"
    tmp = _file(cid).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_file(cid))
    return cid


# edits that change what is pressed: the chore has to be tried again before My Day plays it
CHANGES_PLAY = {"remove", "move", "append", "set", "start"}
SETTABLE = ("find", "pick", "optional", "repeat", "fail", "allow", "delay")


def _set(st, key, value):
    """One of a step's own settings (SETTABLE); EditError when it doesn't fit the step."""
    row = bool(st.get("row") or st.get("list"))
    if key == "find":
        if value not in FINDS or st.get("do") not in ("press", "hold"):
            raise EditError("that step can't be found another way")
        if value == "id" and not st.get("rowid"):
            raise EditError("only a step in a list row with a game id (mod 1.3.4) has one")
        if value == "spot" and (st.get("answer") or st.get("spends")):
            raise EditError("an OK or a Buy is only ever pressed by its own button")
        if value == "auto":
            st.pop("find", None)
        else:
            st["find"] = value
    elif key == "pick":
        if value not in PICKS or st.get("do") not in ("press", "hold") or not row:
            raise EditError("only a step in a list row can pick its row")
        if value and (st.get("answer") or st.get("spends")):
            raise EditError("an OK or a Buy is only ever pressed on its own row")
        if value:
            st["pick"] = value
        else:
            st.pop("pick", None)
    elif key == "optional":
        if value:
            st["optional"] = True
        else:
            st.pop("optional", None)
    elif key == "repeat":
        try:
            n = int(value or 0)
        except (TypeError, ValueError):
            raise EditError("repeat is a number of times")
        if n and (st.get("do") not in ("press", "hold") or st.get("answer") or st.get("spends")):
            raise EditError("only a plain press can be repeated")
        if n:
            st["repeat"] = max(1, min(50, n))
        else:
            st.pop("repeat", None)
    elif key == "fail":
        if value not in FAILS:
            raise EditError(f"unknown choice {value!r}")
        if value == "stop":
            st.pop("fail", None)
        else:
            st["fail"] = value
    elif key == "delay":
        try:
            n = float(value or 0)
        except (TypeError, ValueError):
            raise EditError("the wait is a number of seconds")
        if not n >= 0:   # (not a number either)
            raise EditError("the wait is a number of seconds")
        n = round(min(MAX_DELAY, n), 1)
        if n:
            st["delay"] = n
        else:
            st.pop("delay", None)
    elif key == "allow":
        if not st.get("spends"):
            raise EditError("that step doesn't spend anything")
        if value:
            st["allow"] = True
        else:
            st.pop("allow", None)
    else:
        raise EditError(f"unknown setting {key!r}")


def edit(cid, op, i=None, value=None, key=None):
    """Change a saved chore; returns it. op:
      rename  value = the chore's new name
      label   step i gets its own name (value; "" goes back to the button's)
      remove  step i goes
      move    step i moves by value (-1 up, +1 down)
      append  value = more steps (recorded with "Record more"), added at the end
      set     step i's setting `key` (SETTABLE) becomes value
      start   where it starts: value "home" or "here"
    remove / move / append / set / start make it untried: Try it again before My Day plays it
    (not a step's wait: that changes nothing it presses)."""
    d = load(cid)
    steps = [dict(s) for s in d["steps"]]

    def step(i):
        try:
            i = int(i)
        except (TypeError, ValueError):
            raise EditError(f"no step {i!r}")
        if not 0 <= i < len(steps):
            raise EditError(f"no step {i + 1}")
        return i

    name, start = d["name"], None
    if op == "start":
        if value not in STARTS:
            raise EditError(f"unknown start {value!r}")
        start = value
    elif op == "rename":
        name = guard.clean(value)[:40]
        if not name:
            raise EditError("a chore needs a name")
    elif op == "label":
        i = step(i)
        label = guard.clean(value)[:40]
        steps[i] = {k: v for k, v in steps[i].items() if k != "name"}
        if label:
            steps[i]["name"] = label
    elif op == "remove":
        steps.pop(step(i))
        if not steps:
            raise EditError("that's its only step: delete the chore instead")
    elif op == "move":
        i = step(i)
        j = i + (1 if int(value or 0) > 0 else -1)
        if not 0 <= j < len(steps):
            raise EditError("it's already at the end")
        steps[i], steps[j] = steps[j], steps[i]
    elif op == "append":
        more = [s for s in (value or []) if isinstance(s, dict) and s.get("do")]
        if not more:
            raise EditError("nothing was recorded to add")
        steps += more
    elif op == "set":
        _set(steps[step(i)], key, value)
    else:
        raise EditError(f"unknown edit {op!r}")
    save(name, steps, cid, start=start,
         tried=False if op in CHANGES_PLAY and not (op == "set" and key == "delay") else None)
    return load(cid)


def load(cid):
    d = json.loads(_file(cid).read_text(encoding="utf-8"))
    if not isinstance(d, dict) or not isinstance(d.get("steps"), list):
        raise ValueError(f"chore {cid} is unreadable")
    return {**d, "id": cid}


def mark_tried(cid):
    d = load(cid)
    save(d["name"], d["steps"], cid, tried=True)


def delete(cid):
    try:
        _file(cid).unlink()
    except FileNotFoundError:
        pass


def all_chores():
    """[{id, name, steps (count), tried, here (starts where you are)}] by name."""
    out = []
    if FOLDER.is_dir():
        for f in FOLDER.glob("*.json"):
            try:
                d = load(f.stem)
            except (OSError, ValueError):
                continue
            out.append({"id": d["id"], "name": d["name"], "steps": len(d["steps"]),
                        "tried": bool(d.get("tried")), "here": d.get("start") == "here"})
    return sorted(out, key=lambda c: c["name"].lower())


# ---------- sharing (2.5.1): a chore as a file, for friends ----------
EXT = ".tacchore"
MAX_FILE = 512 * 1024     # a chore file is a few KB; anything this big isn't one
MAX_STEPS = 200


class ChoreFileError(ValueError):
    """A file that isn't a chore TACMonkey can use."""


def export(cid, path):
    """Write the chore to path (a .tacchore file). Who tried it doesn't go with it: the friend
    who imports it presses Try first, like for one they recorded. Nor does an allowed spend:
    the friend allows it again themselves."""
    d = load(cid)
    steps = [{k: v for k, v in s.items() if k != "allow"} for s in d["steps"]]
    data = {"tacmonkey_chore": 2, "name": d["name"], "steps": steps}
    if d.get("start") == "here":
        data["start"] = "here"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _frac(v):
    n = _num(v)
    return None if n is None else max(0.0, min(1.0, n))


def clean_steps(steps):
    """Steps from a file, checked as if they had just been recorded: only known kinds and
    fields, "answer" and "spends" worked out again here, and "allow" never taken from the file
    (the player allows a spend by hand). Returns (steps, notes on what was left out or needs
    the player)."""
    out, left = [], []
    for st in steps if isinstance(steps, list) else []:
        if not isinstance(st, dict):
            continue
        s = lambda k, most=300: str(st.get(k) or "")[:most]   # noqa: E731
        do = st.get("do")
        p = None
        if do == "scroll" and s("list"):
            to = _frac(st.get("to"))
            p = {"do": "scroll", "list": s("list"), "x": _num(st.get("x")),
                 "y": _num(st.get("y")), "to": 1.0 if to is None else to}
        elif do in ("press", "hold") and s("path"):
            e = {"path": s("path"), "text": s("text")}
            spends = bool(guard.hard(e))
            why = None if spends else guard.refuse(e)
            p = {"do": do, "path": e["path"], "full": s("full") or e["path"], "text": e["text"],
                 "pic": s("pic"), "list": s("list"), "row": s("row"), "x": _num(st.get("x")),
                 "y": _num(st.get("y")), "answer": bool(why)}
            if spends:
                p["spends"] = True
                left.append(f"{e['text'] or button_name(e['path'])} (needs your OK before it plays)")
            if do == "hold":
                p["secs"] = round(min(HOLD_MAX, max(HOLD_MIN, _num(st.get("secs")) or 1.0)), 1)
            if s("rowid", 120):
                p["rowid"] = s("rowid", 120)
            if _frac(st.get("at")) is not None:
                p["at"] = _frac(st.get("at"))
        elif do == "slide" and (s("path") or _num(st.get("x")) is not None):
            p = {"do": "slide", "path": s("path"), "x": _num(st.get("x")), "y": _num(st.get("y")),
                 "v": _frac(st.get("v")) or 0.0}
            if s("row"):
                p.update(list=s("list"), row=s("row"))
                if s("rowid", 120):
                    p["rowid"] = s("rowid", 120)
        elif do == "type" and (s("path") or _num(st.get("x")) is not None):
            p = {"do": "type", "path": s("path"), "x": _num(st.get("x")), "y": _num(st.get("y")),
                 "text": s("text", 200)}
        elif do == "back":
            p = {"do": "back"}
        if p is None:
            continue
        gap = _num(st.get("gap"))
        if gap is not None:
            p["gap"] = max(0.0, min(600.0, gap))
        if s("screen", 80):
            p["screen"] = s("screen", 80)
        name = guard.clean(st.get("name"))[:40]
        if name:
            p["name"] = name
        for key in ("find", "pick", "optional", "repeat", "fail", "delay"):
            if key in st:
                try:
                    _set(p, key, st[key])
                except EditError:
                    pass
        out.append(p)
        if len(out) >= MAX_STEPS:
            break
    return out, left


def import_file(path):
    """A chore from a .tacchore file, saved untried. Returns (id, name, notes)."""
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_FILE + 1)
    except OSError as e:
        raise ChoreFileError(f"couldn't read the file ({e.strerror or e})")
    if len(raw) > MAX_FILE:
        raise ChoreFileError("that file is too big to be a chore")
    try:
        d = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        raise ChoreFileError("that isn't a chore file")
    if not isinstance(d, dict) or "tacmonkey_chore" not in d:
        raise ChoreFileError("that isn't a chore file")
    steps, left = clean_steps(d.get("steps"))
    if not steps:
        raise ChoreFileError("the chore in that file has no steps TACMonkey can press")
    name = guard.clean(d.get("name"))[:40] or "Chore"
    have = {c["name"].lower() for c in all_chores()}
    base, n = name, 2
    while name.lower() in have:
        name, n = f"{base[:35]} ({n})", n + 1
    start = "here" if d.get("start") == "here" else None
    return save(name, steps, tried=False, start=start), name, left


def file_name(name):
    """A file name for the chore: its name without the characters Windows won't take."""
    return (re.sub(r'[\\/:*?"<>|]+', " ", name).strip() or "chore") + EXT


# ---------- playing ----------
def popup_of(path):
    """The object to read a popup's words from: the last "(Clone)" part of the button's path (the
    popup the game made), else its first part."""
    parts = [p for p in str(path or "").split("/") if p]
    clones = [p for p in parts if p.endswith("(Clone)")]
    return clones[-1] if clones else (parts[0] if parts else "")


def popup_says(client, path):
    """What the popup around a button says (one text), or None when the mod can't tell."""
    name = popup_of(path)
    r = client.send(f"texts {name}") if name else None
    if not r or not r.startswith("ok "):
        return None
    try:
        return str(json.loads(r[3:]))
    except ValueError:
        return None


def _ok_json(r):
    if not r or not r.startswith("ok "):
        return None
    try:
        return json.loads(r[3:])
    except ValueError:
        return None


def row_at(client, e):
    """{list, row} of the list row under an element, or None."""
    d = _ok_json(client.send(f"rowat {e['x']:.4f} {e['y']:.4f}"))
    return d if isinstance(d, dict) else None


def list_rows(client, x, y):
    """mod 1.3.4: {list, h, pos, rows: [{i, id, name, text}]} of the list at (x, y) - every row,
    on screen or not. None on an older mod or no list there."""
    d = _ok_json(client.send(f"rows {x:.4f} {y:.4f}"))
    return d if isinstance(d, dict) and isinstance(d.get("rows"), list) else None


def _needs_mod(run, st, reply):
    if not reply or reply.startswith("err"):
        run.fail(f"{describe(st)} needs TAC Auto Tap {MOD_FOR} (update the mod)", run.current,
                 "missing")


def _matches(screen, st):
    if st.get("find") == "text" and st.get("text"):
        text = guard.clean(st["text"])
        return [e for e in screen.usable() if e["path"] == st["path"] or flow.text_of(e) == text]
    return [e for e in screen.usable() if e["path"] == st["path"]]


def _back_button(screen):
    """The Back button on top, else a close (in BACK_ENDS order)."""
    usable = screen.usable()
    for end in BACK_ENDS:
        e = next((e for e in usable if e["path"].endswith(end)), None)
        if e:
            return e
    return None


def _nearest(es, st):
    text = guard.clean(st.get("text"))
    same = [e for e in es if flow.text_of(e) == text] or es
    x, y = st.get("x"), st.get("y")
    if x is None or y is None:
        return same[0]
    return min(same, key=lambda e: (e["x"] - x) ** 2 + (e["y"] - y) ** 2)


def _picked(es, st):
    """pick first / last: the free button highest / lowest in the list (leftmost / rightmost
    when the buttons sit in a row: a sideways list)."""
    sideways = len({round(e["y"], 2) for e in es}) == 1 and len(es) > 1
    key = (lambda e: (e["x"], e["y"])) if sideways else (lambda e: (e["y"], e["x"]))
    return (min if st.get("pick") == "first" else max)(es, key=key)


def _find_row(run, st, es):
    """The step's button in its recorded row: by the row's game id when the mod lists rows
    (1.3.4: straight to it), else by the row's text, the list walked without gaps."""
    want = row_key(st["row"])
    x, y = st.get("x"), st.get("y")

    def look(cands, key=want):
        for e in cands:
            got = row_at(run.c, e)
            if got and row_key(got.get("row")) == key:
                return e
        return None

    if st.get("find") != "id" or not st.get("rowid"):
        hit = look(es)
        if hit:
            return hit
    if x is None or y is None:
        run.fail(f"no row '{row_name(st['row'])}' on screen", run.current, "missing")
    listed = list_rows(run.c, x, y)
    if listed is not None:
        rows = listed["rows"]
        mine = None
        if st.get("rowid"):
            mine = next((r for r in rows if r.get("id") == st["rowid"]), None)
        if mine is None and st.get("find") != "id":
            mine = next((r for r in rows if row_key(r.get("text")) == want), None)
        if mine is None:
            run.fail(f"no row '{row_name(st['row'])}' in the list", run.current, "missing")
        key = row_key(mine.get("text"))
        hit = look(es, key)
        if hit:
            return hit
        run.c.send(f"showrow {x:.4f} {y:.4f} {int(mine['i'])}")
        run.sleep(0.4)
        hit = look(_matches(run.read(), st), key)
        if hit:
            return hit
        run.fail(f"the row '{row_name(st['row'])}' is in the list but its button didn't show",
                 run.current, "missing")
    for hit in walk_stops(run, st, look):
        if hit:
            return hit
    run.fail(f"no row '{row_name(st['row'])}' in the list", run.current, "missing")


def walk_stops(run, st, look):
    """A row search without gaps (an older mod: no "rows"). Scrolls to where the list was when
    the press was recorded, then from the top down, WALK_STEP at a time; when a stop shares no
    row with the one before, the stop is halved (down to WALK_LEAST) so no row is jumped over.
    Yields the button once found (and ends), else None after each stop."""
    x, y = st["x"], st["y"]

    def at(v):
        run.c.send(f"scroll {x:.4f} {y:.4f} {v:.4f}")
        run.sleep(0.4)
        cands = _matches(run.read(), st)
        hit = look(cands)
        keys = set()
        if not hit:
            for e in cands:
                got = row_at(run.c, e)
                if got:
                    keys.add(row_key(got.get("row")))
        return hit, keys

    hint = st.get("at")
    if isinstance(hint, (int, float)) and 0 < hint < 1:
        hit, _ = at(float(hint))
        yield hit
        if hit:
            return
    v, step, before = 1.0, WALK_STEP, None
    for _ in range(400):
        hit, keys = at(v)
        if hit:
            yield hit
            return
        if before and keys and before[1] and not (keys & before[1]) and step > WALK_LEAST:
            step /= 2                 # a gap: go back and take a smaller stop
            v = max(0.0, round(before[0] - step, 4))
            continue
        before = (v, keys or (before[1] if before else set()))
        yield None
        if v <= 0:
            return
        v = max(0.0, round(v - step, 4))


def _spend_check(run, st, e):
    """An allowed Buy-type press: its popup / window is read first, and anything that mentions
    gems (in its words or its pictures) is refused - as is one that can't be read."""
    if not st.get("allow"):
        run.emit("refused", run.current, "needs your OK")
        run.fail(f"didn't {describe(st)}: it could spend something - open the chore's steps "
                 "and allow it first", run.current, "refused")
    says = popup_says(run.c, e["path"])
    try:   # the button and what's around it: its pictures (a price may be a gem icon only)
        pics = run.c.send(f"inspect {e['x']:.4f} {e['y']:.4f}") or ""
    except RuntimeError:
        pics = ""
    if says is None and not str(pics).startswith("ok"):
        run.emit("refused", run.current, "couldn't read what it costs")
        run.fail(f"didn't {describe(st)}: couldn't read what it costs", run.current, "refused")
    word = guard.spends_gems(says or "") or guard.gem_picture(pics) or guard.spends_gems(pics)
    if word:
        run.emit("refused", run.current, f"it mentions '{word}'")
        run.fail(f"didn't {describe(st)}: it mentions '{word}' (never gems)", run.current,
                 "refused")


def _answer_check(run, st, e):
    says = popup_says(run.c, e["path"])
    if says is None:
        run.emit("refused", run.current, "couldn't read the popup")
        run.fail(f"didn't {describe(st)}: couldn't read what the popup says",
                 run.current, "refused")
    word = guard.spends_gems(says)   # 2.5.2: anything but gems (Zeni, coins, items ...)
    if word:
        run.emit("refused", run.current, f"the popup says '{word}'")
        run.fail(f"didn't {describe(st)}: the popup mentions '{word}' ({says[:80]})",
                 run.current, "refused")


def _ready(st):
    """A scroll / slide / type (or a press by spot) waits for its own field on screen, else for
    the screen it was recorded on: done too soon it lands on the screen before."""
    want = st.get("screen")

    def check(s):
        es = s.els or []
        if st.get("path"):
            e = next((e for e in es if e["path"] == st["path"]), None)
            if e:
                return e
        if not want or screen_of(es) == want:
            return flow.any_screen(s)
        return None
    return check


def _send_until(run, st, cmd):
    """Send a scroll / slide / type, again while the game says there's nothing there yet (a
    window still opening), for a few s."""
    end = time.time() + min(limit(st), 8.0)
    while True:
        r = run.c.send(cmd) or ""
        if not r.startswith("notfound") or time.time() > end:
            return r
        run.sleep(0.4)


def _check(st):
    do = st.get("do")
    if do in ("scroll", "slide", "type") or st.get("find") == "spot":
        return _ready(st)
    if do == "back":
        return _back_button
    return lambda s: _matches(s, st) or None


def _steady(run, st):
    """2.7: before a press by its place - wait until the screen has stopped changing (the same
    buttons in the same places for STEADY s) and, when the button that was there while recording
    is known, until it's up. A page still loading has its frame already, so the screen's name
    alone came too soon. Gives up waiting after STEADY_MAX s and presses anyway, unless nothing
    at all can be pressed (a loading screen)."""
    began = since = run.now()
    last = None
    end = began + STEADY_MAX * max(1.0, run.lag())
    while True:
        els = run.read().usable()
        seen = {(e["path"], round(e["x"], 2), round(e["y"], 2)) for e in els}
        if seen != last:
            last, since = seen, run.now()
        there = not st.get("path") or any(e["path"] == st["path"] for e in els)
        if els and there and run.now() - since >= STEADY:
            return
        if run.now() > end:
            if not els:
                run.fail(f"couldn't {describe(st)}: the screen was still loading", run.current,
                         "missing")
            return
        run.sleep(0.2)


def _still(run, st, m):
    """2.7: the step's buttons once the one to press has stayed in one place for STILL s (a page
    sliding in takes the press with it). The last ones seen if it never stops."""
    spot, since = None, run.now()
    end = since + 4.0 * max(1.0, run.lag())
    while run.now() < end:
        e = _nearest(m, st)
        here = (round(e["x"], 3), round(e["y"], 3))
        if here != spot:
            spot, since = here, run.now()
        elif run.now() - since >= STILL:
            break
        run.sleep(0.15)
        m = _matches(run.read(), st) or m
    return m


def _waited(run, st, m):
    """The step's own wait, then a fresh look: what it matched may have moved or gone."""
    if not st.get("delay"):
        return m
    run.sleep(float(st["delay"]))
    check = _check(st)
    end = run.now() + 5.0 * max(1.0, run.lag())
    while True:
        m = check(run.read())
        if m:
            return m
        if run.now() > end:
            run.fail(f"couldn't {describe(st)}: it was gone after the {st['delay']:g} s wait",
                     run.current, "missing")
        run.sleep(0.3)


def _ask(ask, st):
    if ask and not ask(describe(st), st):
        from mod_client import Stop
        raise Stop()


def _slider_row(run, st, on):
    """The slider / field (of several with one path) in the step's recorded row. Rows the same
    but for a number ("Hard Stage 2" / "Hard Stage 3") are told apart: the row's game id or its
    exact text first, then its text without numbers (nearest the recorded spot), else the list
    is searched for it as for a press."""
    want = st["row"]
    x, y = st.get("x"), st.get("y")
    if st.get("rowid") and x is not None and y is not None:
        listed = list_rows(run.c, x, y)
        mine = next((r for r in (listed or {}).get("rows", []) if r.get("id") == st["rowid"]),
                    None)
        if mine and mine.get("text"):
            want = mine["text"]
    got = [(e, (row_at(run.c, e) or {}).get("row") or "") for e in on]
    exact = [e for e, r in got if guard.clean(r) == guard.clean(want)]
    if len(exact) == 1:
        return exact[0]
    like = exact or [e for e, r in got if row_key(r) == row_key(want)]
    if like:
        return _nearest(like, {"x": x, "y": y}) if x is not None and y is not None else like[0]
    return _find_row(run, st, on)


def _spot(run, st):
    """(x, y, note) of a slider / text field: its element by path, else the recorded spot.
    2.7.1: when several share the path (a slider in every row of a list), the one in the
    recorded row, else the one nearest the recorded spot. note says which, for the log."""
    es = [e for e in (run.screen.els if run.screen else []) if st.get("path") and
          e["path"] == st["path"]]
    if len(es) > 1 or (es and st.get("row")):
        on = [e for e in es if e.get("on", True)] or es
        if st.get("row"):
            e = _slider_row(run, st, on)
            return e["x"], e["y"], f"the one in the row '{row_name(st['row'])}'"
        if st.get("x") is not None and st.get("y") is not None:
            e = _nearest(on, {"x": st["x"], "y": st["y"]})
            k = sorted(on, key=lambda e: (e["y"], e["x"])).index(e) + 1
            return e["x"], e["y"], f"no. {k} of {len(on)} on screen, the nearest to where it was set"
        return on[0]["x"], on[0]["y"], f"the first of {len(on)} on screen"
    if es:
        return es[0]["x"], es[0]["y"], ""
    return st["x"], st["y"], ""


def _action(st, ask, again=None):
    def act(run, m):
        do = st.get("do")
        m = _waited(run, st, m)
        if do == "scroll":
            _ask(ask, st)
            r = _send_until(run, st, f"scroll {st['x']:.4f} {st['y']:.4f} {st['to']}")
            if r.startswith("notfound"):
                run.fail(f"couldn't {describe(st)} ({r[:60]})", run.current, "missing")
            run.sleep(0.5)
            return
        if do in ("slide", "type"):
            _ask(ask, st)
            x, y, which = _spot(run, st)
            if which:
                run.log(f"    ({'slider' if do == 'slide' else 'field'}: {which})")
            if do == "slide":
                r = _send_until(run, st, f"slide {x:.4f} {y:.4f} {float(st.get('v') or 0):.4f}")
            else:
                r = _send_until(run, st, f"type {x:.4f} {y:.4f} "
                                         f"{json.dumps(str(st.get('text') or ''))}")
            _needs_mod(run, st, r)
            if not r.startswith("ok"):
                run.fail(f"couldn't {describe(st)} ({r[:60]})", run.current, "missing")
            run.sleep(0.4)
            return
        if do == "back":
            _ask(ask, st)
            run.press(m, run.current, "Back")
            return
        if st.get("find") == "spot" or _on_bar(st):
            _steady(run, st)
            _ask(ask, st)
            run.tap_at((st["x"], st["y"]), run.current, describe(st))
            return
        m = _still(run, st, m)
        if st.get("pick") and isinstance(m, list):
            e = _picked(m, st)
        elif st.get("row"):
            e = _find_row(run, st, m)
        else:
            e = _nearest(m, st)
        spend = bool(guard.hard(e))
        if spend:
            if not st.get("spends"):        # recorded as something else: never pressed
                run.emit("refused", run.current, "could spend something")
                run.fail(f"didn't {describe(st)}: it could spend something", run.current,
                         "refused")
            _spend_check(run, st, e)
        elif st.get("answer"):
            _answer_check(run, st, e)
        _ask(ask, st)
        if do == "hold":
            why = guard.refuse(e, run.current.allow if run.current else (), spend)
            if why:
                run.emit("refused", run.current, why)
                run.fail(f"refused to {describe(st)} - {why}", run.current, "refused")
            r = run.c.send(f"hold {e['x']:.4f} {e['y']:.4f} {float(st.get('secs') or 1):.2f}")
            _needs_mod(run, st, r)
            if not str(r).startswith("ok"):        # 2.7.1: a hold that missed fails the step
                run.fail(f"couldn't {describe(st)} ({str(r)[:60]})", run.current, "missing")
            run.presses += 1
            return
        run.press(e, run.current, describe(st), spend_ok=spend)
        if again is not None:
            again.update(run=run, at=run.now(), n=0, path=e["path"], x=e["x"], y=e["y"],
                         screen=screen_of(run.screen.els if run.screen else []))
    return act


def _on_bar(st):
    """A press on a list's scroll bar: pressed where the player pressed it - the middle of the
    bar is another place in the list (2.7)."""
    return (st.get("do") == "press" and bool(BAR.search(str(st.get("path") or "")))
            and st.get("x") is not None and st.get("y") is not None)


def start_screen(chore):
    """The screen a "start where you are" chore has to be started on ("" if not known)."""
    return next((st["screen"] for st in chore["steps"][:1] if st.get("screen")), "")


def here_problem(chore, els):
    """Why a "start where you are" chore can't start on this screen, or ""."""
    st = chore["steps"][0]
    screen = flow.Screen(els)
    if st.get("find") != "spot" and st.get("do") in ("press", "hold") and _matches(screen, st):
        return ""
    want, got = start_screen(chore), screen_of(els)
    if want and got == want:
        return ""
    if not want and st.get("do") not in ("press", "hold"):
        return ""   # nothing to go by
    return (f"it starts from {want or 'the screen with ' + describe(st)[6:]}"
            + (f", the game shows {got}" if got else "") + ": open that first")


def _can_again(steps, i):
    """A plain press recorded on one screen with the next step on another: if nothing changes,
    it can go again. Never a tab / toggle (same screen), a spend, an answer or a repeat."""
    st, nx = steps[i], steps[i + 1] if i + 1 < len(steps) else None
    return bool(nx and st.get("do") == "press" and not st.get("answer") and not st.get("spends")
                and not st.get("repeat") and st.get("find") != "spot" and not nx.get("optional")
                and st.get("screen") and nx.get("screen") and st["screen"] != nx["screen"])


def _again(st, state):
    """The press again, once AGAIN_AFTER s have gone with the same screen and the button still
    where it was."""
    def check(s):
        run = state.get("run")
        if not run or state.get("n", 0) >= AGAIN_MAX:
            return None
        if run.now() - state["at"] < AGAIN_AFTER * run.lag():
            return None
        if screen_of(s.els or []) != state["screen"]:
            return None
        e = next((e for e in s.usable() if e["path"] == state["path"]), None)
        if not e or abs(e["x"] - state["x"]) > 0.01 or abs(e["y"] - state["y"]) > 0.01:
            return None
        return e

    def act(run, e):
        state["n"] += 1
        state["at"] = run.now()
        run.press(e, run.current, describe(st) + " again")
    return check, act


def limit(st):
    """s to wait for a step: from the gap recorded before it (the game took that long, plus
    room), never under STEP_WAIT nor over MAX_WAIT; an optional step waits less."""
    gap = st.get("gap")
    if st.get("optional"):
        return max(4.0, min(gap * 1.5 + 2, 15.0)) if isinstance(gap, (int, float)) else 6.0
    if not isinstance(gap, (int, float)):
        return STEP_WAIT
    return max(STEP_WAIT, min(gap * 2 + 5, MAX_WAIT))


DONE = "done"


def flow_of(chore, ask=None, interrupts=None, start=0):
    """The chore as a step-engine flow. ask(what, step) -> bool before each press (the first
    try asks the player); interrupts: the standard ones unless given (tests); start: the step it
    starts at (a skip / retry goes on from there)."""
    steps = chore["steps"]
    if not steps:
        raise ValueError(f"{chore.get('name')}: no steps recorded")
    names = [f"{i + 1}. {describe(st)}" for i, st in enumerate(steps)]
    n = len(steps)
    need_done = bool(steps[-1].get("optional") or steps[-1].get("repeat"))

    def after(i):
        if i + 1 >= n:
            return (DONE,) if need_done else ()
        return (names[i + 1],)

    def skip_to(i):
        """When optional step i doesn't show: the steps after it, up to the first that isn't
        optional."""
        out = []
        for j in range(i + 1, n):
            out.append(names[j])
            if not steps[j].get("optional"):
                return tuple(out)
        return tuple(out) + ((DONE,) if need_done else ())

    out = []
    for i, st in enumerate(steps):
        nxt = after(i)
        same = i and st.get("do") == "press" and steps[i - 1].get("path") == st.get("path")
        on_err = skip_to(i + 1) if i + 1 < n and steps[i + 1].get("optional") else ()
        rep = int(st.get("repeat") or 0)
        exceeded = ()
        if rep:
            exceeded = nxt or (DONE,)
            nxt = (names[i],) + exceeded
        again = {} if _can_again(steps, i) else None
        if again is not None:
            nxt = nxt + (names[i] + AGAIN,)
        out.append(flow.Step(
            names[i], _check(st), _action(st, ask, again),
            next=nxt, end=not nxt, on_error=on_err,
            timeout=limit(steps[i + 1]) if i + 1 < n else STEP_WAIT,
            max_tries=rep + 1 if rep else 0, exceeded=exceeded,
            allow=(st["path"],) if st.get("answer") else (),
            pre_delay=SAME_GAP if same or rep or st.get("do") in ("scroll", "slide", "type")
            else 0.0,                                     # let the list / screen show first
            note=f"  {names[i]}"))
        if again is not None:
            check, act = _again(st, again)
            out.append(flow.Step(names[i] + AGAIN, check, act, next=nxt, fallback=True,
                                 timeout=limit(steps[i + 1]), note=f"  {names[i]} again"))
    if need_done:
        out.append(flow.Step(DONE, None, None, end=True))
    f_err = skip_to(start) if steps[start].get("optional") else ()
    return flow.Flow(chore.get("name") or "Chore", out, entry=(names[start],), on_error=f_err,
                     interrupts=flow.standard_interrupts() if interrupts is None else interrupts,
                     timeout=10 * 60, entry_timeout=limit(steps[start]))


def _failed_at(e, names, start):
    """The index of the step a FlowError is about: for a timeout, the step that didn't show
    (the one after e.step); else the step that gave up. None: the whole task's."""
    step = e.step[:-len(AGAIN)] if e.step and e.step.endswith(AGAIN) else e.step
    if e.kind == "timeout":
        if not step:
            return start
        return names.index(step) + 1 if step in names else None
    return names.index(step) if step in names else None


def play(chore, client, ask=None, interrupts=None, recorder=None, on_fail=None):
    """Play a chore on client (a farm with send). Returns the last step's name; FlowError when it
    can't go on (kind "refused" for the guard / a price, "missing", "timeout" ...).
    A failed step does what it's set to (skip it, retry once, or stop); on_fail(why, step) ->
    "retry" / "skip" / "stop" asks the player instead (a Try). A refusal always stops."""
    steps = chore["steps"]
    names = [f"{i + 1}. {describe(st)}" for i, st in enumerate(steps)]
    start, retried = 0, set()
    while True:
        run = flow.Run(client, flow_of(chore, ask, interrupts, start), recorder=recorder)
        try:
            return run.run()
        except flow.FlowError as e:
            k = _failed_at(e, names, start)
            if k is None or k >= len(steps) or e.kind == "refused":
                raise
            st = steps[k]
            why = str(e).split(": ", 1)[-1]
            if e.kind == "timeout":
                got = screen_of(run.screen.els if run.screen else [])
                want = st.get("screen")
                why = (f"step {k + 1} ({describe(st)}) didn't come" +
                       (f": expected {want}" if want else "") +
                       (f", the game shows {got}" if got and got != want else
                        "" if got else ", the game shows a screen TACMonkey doesn't know"))
            choice = st.get("fail") or "stop"
            if on_fail:
                choice = on_fail(why, st) or "stop"
            if choice == "retry" and k not in retried:
                retried.add(k)
                start = k                  # wait for it (and press it) once more
                run.log(f"  step {k + 1} didn't work: trying it again")
                continue
            if choice == "skip":
                run.log(f"  step {k + 1} didn't work: skipped ({why})")
                if k + 1 >= len(steps):
                    return names[k]
                start = k + 1
                continue
            raise flow.FlowError(f"{chore.get('name') or 'Chore'}: {why}", e.trace, e.step,
                                 e.kind)
