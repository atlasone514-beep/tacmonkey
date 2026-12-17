"""Chores (2.5): a few presses in the game, recorded once from the player's own clicks and
played back every day by the step engine (Claim gifts, a daily login thing, ...).

Recording: mod 1.3.3 notes every press the player makes (gamewin.mod_clicks): the button's path,
its text, its picture, and for a press inside a list, that list and the row's text. Recording
turns those notes into steps:
  press   a button, found again by its path (then text, then nearest to where it was)
  press + row   a button in a list row, found by the row's text: the list is scrolled until
          that row shows (so the gift "Relief Selector" is found wherever it sits)
  scroll  a list moved to its end (a drag that isn't followed by a press in a row of that list)
A drag always comes after the press it started with: the two are one scroll, not a press.

The guard (guard.py) runs on every press, as for the farms. On top of it:
- a button the guard never allows (Buy, Summon, Exchange, Update ...) isn't recorded at all;
- an OK / Confirm / Yes / Use / Unlock / Recover the player pressed is recorded as an "answer":
  played back only on that exact button (its path), and only after reading the popup - one
  that mentions gems is refused, even though it was recorded (Zeni, coins and items may be
  spent: 2.5.2).

Played from the home screen (recording starts there too), with the standard interrupts (known
popups, menu dialogs, loading), so a Login Bonus in the way is closed and the chore goes on.
"""
import json
import re
import time
import uuid

import app_config
import flow
import guard

FOLDER = app_config.APP_DIR / "chores"
STEP_WAIT = 20.0          # s for a step's button to show (stretched on a slow game)
SAME_GAP = 1.0            # s before pressing the same button twice in a row (the screen changes)
SCROLL_STOPS = [round(1 - i / 10, 1) for i in range(11)]   # where a row search looks: top to end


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


def describe(st):
    """What a step does, in words for the page and the log."""
    if st.get("do") == "scroll":
        return f"scroll {_end(st.get('list'))} to the {'end' if st.get('to') == 0.0 else 'top'}"
    what = guard.clean(st.get("name")) or guard.clean(st.get("text")) or \
        button_name(st.get("path"))
    if st.get("row"):
        what += f" in the row '{row_name(st['row'])}'"
    return ("answer " if st.get("answer") else "press ") + what


def row_key(row):
    """Two row texts are the same row when they match without their numbers (a count or a date
    can change from day to day)."""
    return re.sub(r"\s+", " ", re.sub(r"[\d/:.,×xX]+", " ", guard.clean(row))).strip().lower()


# ---------- recording ----------
class NoMod(RuntimeError):
    """The mod isn't there, or is older than 1.3.3 (it can't see the player's clicks)."""


class Recording:
    """Turns the mod's click notes into chore steps. start() once, poll() every half second
    while the player plays, then steps() for what to save."""

    def __init__(self, clicks=None):
        if clicks is None:
            import gamewin
            clicks = gamewin.mod_clicks
        self.clicks = clicks
        self.last = 0
        self._steps = []
        self.skipped = []       # presses left out, with why (shown on the page)

    def start(self):
        notes = self.clicks(0)
        if notes is None:
            raise NoMod("recording needs the game running with TAC Auto Tap 1.3.3")
        self.last = max((n.get("n", 0) for n in notes), default=0)

    def poll(self):
        """New steps since the last poll (may also take one back: a press that became a scroll).
        None: the mod stopped answering."""
        notes = self.clicks(self.last)
        if notes is None:
            return None
        for n in sorted(notes, key=lambda n: n.get("n", 0)):
            if n.get("n", 0) <= self.last:
                continue
            self.last = n["n"]
            self._add(n)
        return self.steps()

    def _add(self, n):
        if n.get("kind") == "drag":
            prev = self._steps[-1] if self._steps else None
            if prev and prev.get("_n") == n["n"] - 1 and prev["do"] == "press":
                self._steps.pop()        # the press that started this drag
            if self.skipped and self.skipped[-1][0] == n["n"] - 1:
                self.skipped.pop()
            dx, dy = n.get("x", 0) - n.get("fx", 0), n.get("y", 0) - n.get("fy", 0)
            # dragging up (or left) shows what's further down (or right)
            to = (0.0 if dy < 0 else 1.0) if abs(dy) >= abs(dx) else (1.0 if dx < 0 else 0.0)
            st = {"do": "scroll", "list": n.get("list") or "", "x": n.get("fx"), "y": n.get("fy"),
                  "to": to, "_n": n["n"]}
            if not st["list"]:
                return
            if self._steps and self._steps[-1]["do"] == "scroll" and \
                    self._steps[-1]["list"] == st["list"]:
                self._steps[-1] = st     # one scroll per list, to where it ended up
            else:
                self._steps.append(st)
            return
        if n.get("kind") != "down":
            return
        path, text = n.get("path") or "", n.get("text") or ""
        if not path:
            self.skipped.append((n["n"], "a tap on nothing pressable"))
            return
        e = {"path": path, "text": text}
        why = guard.refuse(e)
        if why and guard.refuse(e, (path,)):
            self.skipped.append((n["n"], f"{text or button_name(path)} (chores never press what "
                                         f"could spend something)"))
            return
        self._steps.append({"do": "press", "path": path, "full": n.get("full") or path,
                            "text": text, "pic": n.get("pic") or "", "list": n.get("list") or "",
                            "row": n.get("row") or "", "x": n.get("x"), "y": n.get("y"),
                            "answer": bool(why), "_n": n["n"]})

    def steps(self):
        """The steps so far, tidied: a scroll that only got a row on screen is left out (playback
        looks for the row itself), and so is a scroll at the very end."""
        out = []
        for i, st in enumerate(self._steps):
            if st["do"] == "scroll":
                nxt = self._steps[i + 1] if i + 1 < len(self._steps) else None
                if nxt is None or (nxt["do"] == "press" and nxt.get("row")
                                   and nxt.get("list") == st["list"]):
                    continue
            out.append({k: v for k, v in st.items() if k != "_n"})
        return out

    def skipped_text(self):
        return [why for _, why in self.skipped]


# ---------- saved chores ----------
def _file(cid):
    if not re.fullmatch(r"[0-9a-f]{8}", str(cid or "")):
        raise ValueError(f"not a chore id: {cid!r}")
    return FOLDER / f"{cid}.json"


def save(name, steps, cid=None, tried=None):
    """Save a chore; returns its id. tried: it has been played once with the player saying yes
    to each press (None: as it was)."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    cid = cid or uuid.uuid4().hex[:8]
    old = load(cid) if _file(cid).exists() else {}
    data = {"v": 1, "name": guard.clean(name) or "Chore", "steps": list(steps),
            "made": old.get("made") or time.strftime("%Y-%m-%d %H:%M"),
            "tried": bool(old.get("tried")) if tried is None else bool(tried)}
    tmp = _file(cid).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_file(cid))
    return cid


class EditError(ValueError):
    """An edit that can't be made (a step that isn't there, a move past the end ...)."""


# edits that change what is pressed: the chore has to be tried again before My Day plays it
CHANGES_PLAY = {"remove", "move", "append"}


def edit(cid, op, i=None, value=None):
    """Change a saved chore; returns it. op:
      rename  value = the chore's new name
      label   step i gets its own name (value; "" goes back to the button's)
      remove  step i goes
      move    step i moves by value (-1 up, +1 down)
      append  value = more steps (recorded with "Record more"), added at the end
    remove / move / append make it untried: Try it again before My Day plays it."""
    d = load(cid)
    steps = list(d["steps"])

    def step(i):
        try:
            i = int(i)
        except (TypeError, ValueError):
            raise EditError(f"no step {i!r}")
        if not 0 <= i < len(steps):
            raise EditError(f"no step {i + 1}")
        return i

    name = d["name"]
    if op == "rename":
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
    else:
        raise EditError(f"unknown edit {op!r}")
    save(name, steps, cid, tried=False if op in CHANGES_PLAY else None)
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
    """[{id, name, steps (count), tried}] by name."""
    out = []
    if FOLDER.is_dir():
        for f in FOLDER.glob("*.json"):
            try:
                d = load(f.stem)
            except (OSError, ValueError):
                continue
            out.append({"id": d["id"], "name": d["name"], "steps": len(d["steps"]),
                        "tried": bool(d.get("tried"))})
    return sorted(out, key=lambda c: c["name"].lower())


# ---------- sharing (2.5.1): a chore as a file, for friends ----------
EXT = ".tacchore"
MAX_FILE = 512 * 1024     # a chore file is a few KB; anything this big isn't one
MAX_STEPS = 200


class ChoreFileError(ValueError):
    """A file that isn't a chore TACMonkey can use."""


def export(cid, path):
    """Write the chore to path (a .tacchore file). Who tried it doesn't go with it: the friend
    who imports it presses Try first, like for one they recorded."""
    d = load(cid)
    data = {"tacmonkey_chore": 1, "name": d["name"], "steps": d["steps"]}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def clean_steps(steps):
    """Steps from a file, checked as if they had just been recorded: only presses and scrolls,
    only known fields, a press the guard never allows is left out, and "answer" is worked out
    again here (never taken from the file). Returns (steps, left out)."""
    out, left = [], []
    for st in steps if isinstance(steps, list) else []:
        if not isinstance(st, dict):
            continue
        s = lambda k: str(st.get(k) or "")[:300]   # noqa: E731
        if st.get("do") == "scroll" and s("list"):
            out.append({"do": "scroll", "list": s("list"), "x": _num(st.get("x")),
                        "y": _num(st.get("y")), "to": 0.0 if st.get("to") == 0 else 1.0})
        elif st.get("do") == "press" and s("path"):
            e = {"path": s("path"), "text": s("text")}
            why = guard.refuse(e)
            if why and guard.refuse(e, (e["path"],)):
                left.append(s("text") or button_name(e["path"]))
                continue
            p = {"do": "press", "path": e["path"], "full": s("full") or e["path"], "text": e["text"],
                 "pic": s("pic"), "list": s("list"), "row": s("row"), "x": _num(st.get("x")),
                 "y": _num(st.get("y")), "answer": bool(why)}
            name = guard.clean(st.get("name"))[:40]
            if name:
                p["name"] = name
            out.append(p)
        if len(out) >= MAX_STEPS:
            break
    return out, left


def import_file(path):
    """A chore from a .tacchore file, saved untried. Returns (id, name, left out)."""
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
    return save(name, steps, tried=False), name, left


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


def row_at(client, e):
    """{list, row} of the list row under an element, or None."""
    r = client.send(f"rowat {e['x']:.4f} {e['y']:.4f}")
    if not r or not r.startswith("ok "):
        return None
    try:
        d = json.loads(r[3:])
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def _matches(screen, st):
    return [e for e in screen.usable() if e["path"] == st["path"]]


def _nearest(es, st):
    text = guard.clean(st.get("text"))
    same = [e for e in es if flow.text_of(e) == text] or es
    x, y = st.get("x"), st.get("y")
    if x is None or y is None:
        return same[0]
    return min(same, key=lambda e: (e["x"] - x) ** 2 + (e["y"] - y) ** 2)


def _find_row(run, st, es):
    want = row_key(st["row"])

    def look(cands):
        for e in cands:
            got = row_at(run.c, e)
            if got and row_key(got.get("row")) == want:
                return e
        return None

    hit = look(es)
    if hit:
        return hit
    x, y = st.get("x"), st.get("y")
    for v in SCROLL_STOPS:
        run.c.send(f"scroll {x:.4f} {y:.4f} {v}")
        run.sleep(0.4)
        hit = look(_matches(run.read(), st))
        if hit:
            return hit
    run.fail(f"no row '{row_name(st['row'])}' in the list", run.current, "missing")


def _check(st):
    if st["do"] == "scroll":
        return flow.any_screen
    return lambda s: _matches(s, st) or None


def _action(st, ask):
    def act(run, m):
        if st["do"] == "scroll":
            run.c.send(f"scroll {st['x']:.4f} {st['y']:.4f} {st['to']}")
            run.sleep(0.5)
            return
        e = _find_row(run, st, m) if st.get("row") else _nearest(m, st)
        if st.get("answer"):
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
        if ask and not ask(describe(st), st):
            from mod_client import Stop
            raise Stop()
        run.press(e, run.current, describe(st))
    return act


def flow_of(chore, ask=None, interrupts=None):
    """The chore as a step-engine flow. ask(what, step) -> bool before each press (the first
    try asks the player); interrupts: the standard ones unless given (tests)."""
    steps = chore["steps"]
    if not steps:
        raise ValueError(f"{chore.get('name')}: no steps recorded")
    names = [f"{i + 1}. {describe(st)}" for i, st in enumerate(steps)]
    out = []
    for i, st in enumerate(steps):
        last = i == len(steps) - 1
        same = i and st["do"] == "press" and steps[i - 1].get("path") == st.get("path")
        out.append(flow.Step(
            names[i], _check(st), _action(st, ask),
            next=() if last else (names[i + 1],), end=last, timeout=STEP_WAIT,
            allow=(st["path"],) if st.get("answer") else (),
            pre_delay=SAME_GAP if same or st["do"] == "scroll" else 0.0,   # a scroll: let the
            note=f"  {names[i]}"))                                           # list show first
    return flow.Flow(chore.get("name") or "Chore", out, entry=(names[0],),
                     interrupts=flow.standard_interrupts() if interrupts is None else interrupts,
                     timeout=10 * 60, entry_timeout=STEP_WAIT)


def play(chore, client, ask=None, interrupts=None, recorder=None):
    """Play a chore on client (a farm with send). Returns the last step's name; FlowError when it
    can't go on (kind "refused" for the guard / a price, "missing", "timeout" ...)."""
    return flow.Run(client, flow_of(chore, ask, interrupts), recorder=recorder).run()
