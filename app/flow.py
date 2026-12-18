"""The step engine (2.0): run anything in the game as steps that look at the screen first.

Every round it reads the mod's list once, checks which of the steps that may come next is on
screen, and acts on the first one found (MAA / MaaFramework's pipeline). Popups, loading and
server errors are interrupts: handled, then the task carries on waiting for what it wanted. A
step that doesn't show in time goes to its on_error steps, so a task never assumes it's where it
expects to be. Plans: docs/scanner-fault-tolerance-plan.md, docs/2.0-plan.md.

No UI and no game code of its own. It works through a client with elements(), tap((x, y)),
sleep(s) and a stop Event (mod_client.ModClient / genesis_farm.GenesisFarm, a test fake, or
Replay); optional: lag (waits stretch on a slow game), wait_if_paused(), probe((x, y)), log(msg),
now() (a test clock).

    steps = [Step("open", button("/btn_open"), next=("list", "other")),
             Step("list", on("ListWindow"), end=True),
             Step("other", any_screen, action=back, next=("[anchor]start",))]
    result = Run(farm, Flow("scan", steps, entry=("open",))).run()
"""
import collections
import dataclasses
import json
import time

import guard
from mod_client import Stop

POLL = 0.5             # s between rounds (a mod read takes ~20 ms)
STREAK = 12            # an interrupt this many times in a row, with no step between: give up
TRACE = 50             # events kept for an error report
AFTER_PRESS = 0.3      # s after a press before the next read (the screen starts to change)


class FlowError(RuntimeError):
    """A task that couldn't go on. .trace: its last events (dicts), for the log / a report.
    .step: the step it was about ("" = the task as a whole); .kind: what went wrong - "timeout"
    (nothing that may come next showed), "exceeded" (a step ran its max_tries), "repeated" (an
    interrupt kept coming), "total" (the whole task's time ran out), "refused" (the gem guard),
    "missing" (a button the task needs isn't in the game) or "failed" (an action gave up).
    Callers go by these, never by the message's words."""

    def __init__(self, msg, trace=(), step="", kind="failed"):
        super().__init__(msg)
        self.trace = list(trace)
        self.step, self.kind = step, kind


# ---------- the screen and checks on it ----------
def text_of(e):
    return guard.clean(e.get("text"))


class Screen:
    """One read of the mod's list."""

    def __init__(self, els):
        self.els = els
        self.top = [e for e in els if e.get("top")]

    def usable(self):
        return [e for e in self.top if e.get("on")]


def _alts(parts):
    out = []
    for p in parts:
        out += [a for a in str(p).split("|") if a]
    return tuple(out)


def on(*parts):
    """Something on top whose path contains one of `parts` ("a|b" works too)."""
    parts = _alts(parts)
    return lambda s: next((e for e in s.top if any(p in e["path"] for p in parts)), None)


def button(*ends):
    """A pressable thing on top whose path ends with one of `ends`."""
    ends = _alts(ends)
    return lambda s: next((e for e in s.usable() if e["path"].endswith(ends)), None)


def text(*texts, exact=True, usable=True):
    """Something on top whose text is (or, exact=False, contains) one of `texts`."""
    def check(s):
        for e in (s.usable() if usable else s.top):
            t = text_of(e)
            if t and any(t == x if exact else x in t for x in texts):
                return e
        return None
    return check


def gone(check):
    """Matches while `check` doesn't (a loading list gone, a window closed)."""
    return lambda s: None if check(s) else True


def all_of(*checks):
    """All of them match; the match is the first one's."""
    def check(s):
        got = [c(s) for c in checks]
        return got[0] if all(got) else None
    return check


def any_of(*checks):
    def check(s):
        return next((m for m in (c(s) for c in checks) if m), None)
    return check


def inside(check, *parts, up=1):
    """Something under what `check` matched (its path cut `up` parts short), whose path contains
    one of `parts`: the count inside a row, the Go button of the matched card."""
    parts = _alts(parts)

    def find(s):
        m = check(s)
        if not isinstance(m, dict):
            return None
        base = m["path"].rsplit("/", up)[0] + "/"
        return next((e for e in s.els if e["path"].startswith(base)
                     and any(p in e["path"][len(base):] for p in parts)), None)
    return find


def nothing_on_top(s):
    return None if s.top else True


def any_screen(s):
    """Anything at all on top (the step that catches "some other screen")."""
    return s.top[0] if s.top else None


# ---------- steps and flows ----------
@dataclasses.dataclass
class Step:
    name: str
    check: object = None       # fn(Screen) -> match or None; None: always matches
    action: object = "press"   # "press" the match, None, or fn(run, match)
    next: tuple = ()           # steps that may come next, tried in order ([anchor]name too)
    on_error: tuple = ()       # where to go when none of next shows in time
    timeout: float = 20.0      # s for one of next to show (stretched by the game's lag)
    max_tries: int = 0         # times it may run in a task (interrupts: in all; 0 = no limit)
    exceeded: tuple = ()       # where to go once max_tries is used up (none: the task fails)
    settle: float = 0.0        # s the match must stay in one place before it's pressed
    anchor: str = ""           # remembered under this name once it has run
    end: bool = False          # the task is done when it runs
    allow: tuple = ()          # OK / Confirm-type buttons it may press (path ends or texts)
    max_streak: int = 0        # interrupts: times in a row before giving up (0: STREAK)
    max_wait: float = 0.0      # interrupts: s in a row before giving up, stretched by the game's
    #                            lag (replaces max_streak when set: loading on a slow game)
    pre_delay: float = 0.0
    post_delay: float = 0.0
    note: str = ""             # the log line when it runs ("" = none)
    fallback: bool = False     # a catch-all: tried only after the interrupts (any_screen is)


class Flow:
    def __init__(self, name, steps, entry, interrupts=(), on_error=(), timeout=600.0,
                 entry_timeout=20.0):
        self.name = name
        self.steps = {s.name: s for s in steps}
        self.interrupts = list(interrupts)
        self.entry, self.on_error = tuple(entry), tuple(on_error)
        self.timeout, self.entry_timeout = timeout, entry_timeout
        if len(self.steps) != len(steps):
            raise ValueError(f"{name}: two steps share a name")
        for s in [*steps, *self.interrupts]:
            for target in (*s.next, *s.on_error, *s.exceeded):
                self._known(target, s.name)
        for target in (*self.entry, *self.on_error):
            self._known(target, "entry")

    def _known(self, target, where):
        if not target.startswith("[anchor]") and target not in self.steps:
            raise ValueError(f"{self.name}: step {where} names {target!r}, which isn't a step")


# ---------- running a flow ----------
class Run:
    def __init__(self, client, flow, on_event=None, recorder=None, poll=POLL):
        self.c, self.flow = client, flow
        self.on_event, self.recorder, self.poll = on_event, recorder, poll
        self.now = getattr(client, "now", time.time)
        self.data = {}                 # the flow's own state, for its actions
        self.anchors = {}
        self.hits = collections.Counter()
        self.streak = collections.Counter()
        self.streak_since = {}         # interrupt -> when its streak began (max_wait)
        self.trace = collections.deque(maxlen=TRACE)
        self.rounds = self.presses = 0
        self.screen = None
        self.current = None            # the step acting now (an action's fail() is about it)

    # ----- what the actions use -----
    def lag(self):
        return max(1.0, float(getattr(self.c, "lag", 1.0) or 1.0))

    def log(self, msg):
        fn = getattr(self.c, "log", None)
        if fn:
            fn(msg)

    def sleep(self, s):
        self.c.sleep(s)

    def read(self):
        """A fresh read of the screen (the round's own read is self.screen)."""
        self.screen = Screen(self.c.elements())
        if self.recorder:
            self.recorder.round(self.rounds, self.screen.els)
        return self.screen

    def press(self, e, step=None, what=None, spend_ok=False):
        """Press an element of the list - through the gem guard, always. spend_ok: a Buy-type
        button the player allowed for this chore step (its popup was read for gems first)."""
        why = guard.refuse(e, step.allow if step else (), spend_ok)
        label = what or text_of(e) or e["path"].rsplit("/", 1)[-1]
        if why:
            self.emit("refused", step, f"{label}: {why}")
            raise FlowError(f"{self.flow.name}: refused to press {label} - {why}", self.trace,
                            step.name if step else "", "refused")
        self.c.tap((e["x"], e["y"]))
        self.presses += 1
        if self.recorder:
            self.recorder.action(self.rounds, "press", e["path"], step.name if step else "")
        return True

    def tap_at(self, p, step=None, what="a spot"):
        """Tap a spot (no element to go by): the mod says what's under it first, if it can."""
        probe = getattr(self.c, "probe", None)
        why = guard.refuse_probe(probe(p)) if probe else None
        if why:
            self.emit("refused", step, f"{what}: {why}")
            raise FlowError(f"{self.flow.name}: refused to tap {what} - {why}", self.trace,
                            step.name if step else "", "refused")
        self.c.tap(p)
        self.presses += 1
        if self.recorder:
            self.recorder.action(self.rounds, "tap", f"{p[0]:.4f} {p[1]:.4f}",
                                 step.name if step else "")

    def emit(self, kind, step=None, why=""):
        name = step.name if isinstance(step, Step) else (step or "")
        ev = {"t": round(self.now(), 2), "flow": self.flow.name, "kind": kind,
              "step": name, "why": why, "round": self.rounds}
        self.trace.append(ev)
        if self.on_event:
            self.on_event(ev)
        return ev

    def fail(self, msg, step=None, kind="failed"):
        """End the task. step: the step it's about (a Step or its name; "" = the whole task;
        None = the step acting now, for an action that gives up)."""
        if step is None:
            step = self.current
        name = step.name if isinstance(step, Step) else (step or "")
        self.emit("failed", name, msg)
        if self.recorder:
            self.recorder.error(self.rounds, self.screen.els if self.screen else [], msg,
                                list(self.trace))
        raise FlowError(f"{self.flow.name}: {msg}", self.trace, name, kind)

    # ----- the loop -----
    def resolve(self, names):
        out = []
        for n in names:
            if n.startswith("[anchor]"):
                n = self.anchors.get(n[len("[anchor]"):])
                if not n:
                    continue
            out.append(self.flow.steps[n])
        return out

    @staticmethod
    def match(steps, screen):
        for s in steps:
            m = s.check(screen) if s.check else True
            if m:
                return s, m
        return None

    def settle(self, step, m):
        """The match once it has stayed in one place for step.settle s (a list still sliding
        in), or None if it went away."""
        if not step.settle or not isinstance(m, dict) or "x" not in m:
            return m
        spot, since = (round(m["x"], 3), round(m["y"], 3)), self.now()
        end = since + max(3.0, step.settle * 6) * self.lag()
        while self.now() < end:
            self.sleep(min(0.15, step.settle / 2))
            m2 = step.check(self.read())
            if not m2:
                return None
            if not isinstance(m2, dict) or "x" not in m2:
                return m2   # still there, but with no place to hold still (a screen, not a button)
            s2 = (round(m2["x"], 3), round(m2["y"], 3))
            if s2 != spot:
                spot, since = s2, self.now()
            elif self.now() - since >= step.settle:
                return m2
            m = m2
        return m

    def act(self, step, m):
        self.current = step
        if step.pre_delay:
            self.sleep(step.pre_delay)
        before = self.presses
        if step.action == "press":
            if isinstance(m, dict) and "x" in m:
                self.press(m, step)
        elif callable(step.action):
            step.action(self, m)
        if step.note:
            self.log(step.note)
        if step.post_delay or self.presses > before:
            self.sleep(step.post_delay or AFTER_PRESS)

    def run(self):
        """Run the flow to an end step. Returns that step's name; raises FlowError when it
        can't go on, Stop on Stop / F9."""
        f = self.flow
        start = self.now()
        waiting, came_from = self.resolve(f.entry), None
        deadline = start + f.entry_timeout * self.lag()
        in_error = False
        self.emit("start", None, ", ".join(s.name for s in waiting))
        while True:
            if getattr(self.c, "stop", None) is not None and self.c.stop.is_set():
                raise Stop()
            pause = getattr(self.c, "wait_if_paused", None)
            if pause and pause():          # the game may have been used meanwhile: look again
                deadline = self.now() + self.wait_for(came_from)
            if self.now() - start > f.timeout * self.lag():
                self.fail(f"the whole task took over {f.timeout * self.lag() / 60:.0f} min", "",
                          "total")
            self.rounds += 1
            try:
                screen = self.read()
            except Stop:
                raise
            except RuntimeError as e:      # the mod stopped answering
                self.emit("lost", None, str(e))
                raise

            # the steps waited for, then interrupts (popups, loading), then catch-alls - so a
            # "some other screen" step never swallows a popup
            hit = self.match([s for s in waiting if not self.is_fallback(s)], screen)
            irq = None if hit else self.match(f.interrupts, screen)
            if not hit and not irq:
                hit = self.match([s for s in waiting if self.is_fallback(s)], screen)
            if hit:
                step, m = hit
                self.hits[step.name] += 1
                self.streak.clear()
                self.streak_since.clear()
                in_error = False
                if step.max_tries and self.hits[step.name] > step.max_tries:
                    self.emit("exceeded", step, f"ran {step.max_tries} times")
                    if not step.exceeded:
                        self.fail(f"{step.name} came {step.max_tries} times without getting on",
                                  step, "exceeded")
                    waiting, came_from = self.resolve(step.exceeded), step
                    deadline = self.now() + self.wait_for(step)
                    continue
                m = self.settle(step, m)
                if not m:
                    continue
                self.act(step, m)
                self.emit("step", step, self.describe(m))
                if step.anchor:
                    self.anchors[step.anchor] = step.name
                waiting, came_from = self.resolve(step.next), step
                if step.end or not waiting:
                    self.emit("done", step)
                    return step.name
                deadline = self.now() + self.wait_for(step)
                continue

            if irq:
                step, m = irq
                self.hits[step.name] += 1
                self.streak[step.name] += 1
                since = self.streak_since.setdefault(step.name, self.now())
                if step.max_tries and self.hits[step.name] > step.max_tries:
                    self.fail(f"{step.name} came {step.max_tries} times", step, "exceeded")
                if step.max_wait:
                    if self.now() - since > step.max_wait * self.lag():
                        self.fail(f"{step.name} went on for over "
                                  f"{step.max_wait * self.lag():.0f} s", step, "repeated")
                elif self.streak[step.name] > (step.max_streak or STREAK):
                    self.fail(f"{step.name} keeps coming back", step, "repeated")
                self.act(step, m)
                self.emit("interrupt", step, self.describe(m))
                deadline = self.now() + self.wait_for(came_from)   # the screen was busy
                self.sleep(self.poll)
                continue

            if self.now() > deadline:
                names = ", ".join(s.name for s in waiting) or "nothing"
                where = f" after {came_from.name}" if came_from else ""
                self.emit("timeout", came_from, f"waited for {names}{where}")
                if self.recorder:
                    self.recorder.error(self.rounds, screen.els, f"waited for {names}{where}",
                                        list(self.trace))
                errs = self.resolve(came_from.on_error if came_from else f.on_error)
                if in_error or not errs:
                    self.fail(f"{names} didn't show{where}", came_from or "", "timeout")
                waiting, in_error = errs, True
                deadline = self.now() + self.wait_for(came_from)
                continue
            self.sleep(self.poll)

    @staticmethod
    def is_fallback(step):
        return step.fallback or step.check is any_screen

    def wait_for(self, came_from):
        return (came_from.timeout if came_from else self.flow.entry_timeout) * self.lag()

    @staticmethod
    def describe(m):
        if isinstance(m, dict) and "path" in m:
            return text_of(m) or m["path"].rsplit("/", 1)[-1]
        if isinstance(m, tuple) and m and isinstance(m[0], str):
            return m[0]
        return ""


# ---------- interrupts every flow wants ----------
def _known_popup(s):
    import gamewin
    return gamewin.known_popup(s.els)


def _answer_popup(run, hit):
    import gamewin
    name, answer, btn = hit
    if name == gamewin.SERVER_ERROR:
        if getattr(run.c, "server_retry", None):     # a farm: Retry, or pause when out of tries
            run.c.server_retry(btn)
            return
        if not gamewin.server_retry_allowed():
            run.fail(f"{gamewin.SERVER_ERROR} came back {gamewin.SERVER_RETRIES} times")
        n = gamewin.server_retry_pressed()
        run.press(btn, POPUP_STEP, "Retry")
        run.log(f"  {name} - Retry ({n}/{gamewin.SERVER_RETRIES})")
        run.sleep(gamewin.SERVER_GAP)
        return
    run.press(btn, POPUP_STEP, answer)
    run.log(f"  {name} popped up - {answer}")
    run.sleep(1.0)


def _map_dialog(s):
    import popup_watch
    got = popup_watch.known_dialog(s.els)
    return got if got and got[1] else None


def _close_dialog(run, got):
    name, btn = got
    run.press(btn, DIALOG_STEP, "close")
    run.log(f"  {name} - closed")
    run.sleep(0.6)


def _popup_allow():
    import gamewin
    return tuple(end for _, _, end, _ in gamewin.KNOWN_POPUPS) + gamewin.SERVER_RETRY_TEXTS


POPUP_STEP = Step("known popup", _known_popup, _answer_popup, max_streak=6)
DIALOG_STEP = Step("menu dialog", _map_dialog, _close_dialog, max_streak=6)
# nothing on top: a loading screen. Up to 90 s in a row (more on a slow game: logging in again
# after the title screen takes a while), then the task gives up
LOADING_STEP = Step("loading", nothing_on_top, None, max_wait=90.0)


def standard_interrupts():
    """Known popups (Peddler Shop, Login Bonus, Level Up, server error ...), the menu map's
    dialogs, and loading. Unknown popups aren't here: they're looked at on error only."""
    POPUP_STEP.allow = _popup_allow()
    import navigator   # the menu map's dialogs: their "safe" button was picked by hand (a one-OK
    DIALOG_STEP.allow = tuple(d["safe"] for d in navigator.load_map()[1].values())   # notice)
    return [POPUP_STEP, DIALOG_STEP, LOADING_STEP]


def unknown_popup_step(name="unknown popup", next=()):
    """An on_error step for "something no step knows is up": popup_watch closes it through
    Close / Cancel / Back (saved first), or the farm pauses (GenesisFarm.unknown_popup)."""
    def act(run, _):
        handler = getattr(run.c, "unknown_popup", None)
        if not handler or not handler(run.screen.els if run.screen else None):
            run.fail("a screen no step knows is up, with no safe way out")
    return Step(name, None, act, next=next)


# ---------- record and replay ----------
MAX_RECORDING = 10 * 1024 * 1024   # bytes of screens in one recording; presses and errors go on


class Recorder:
    """Saves each round's list (only when the screen changed) and every press as JSON lines, to
    replay a run without the game; errors keep their trace. One file per run. The file is opened
    for each line (nothing stays open when a job ends early), screens stop being saved once the
    file holds MAX_RECORDING bytes, and a file that can't be written turns recording off: it
    never stops a farm."""

    def __init__(self, path, limit=MAX_RECORDING):
        self.path = path
        self.last = None
        self.size, self.limit, self.broken = 0, limit, False

    def _write(self, rec):
        if self.broken:
            return
        line = json.dumps(rec, ensure_ascii=False) + "\n"
        try:
            if not self.size:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            self.broken = True
            return
        self.size += len(line.encode("utf-8"))

    def round(self, n, els):
        key = json.dumps(els, sort_keys=True, ensure_ascii=False)
        if key != self.last:
            self.last = key
            if self.size < self.limit:
                self._write({"t": round(time.time(), 2), "n": n, "els": els})

    def action(self, n, kind, what, step):
        self._write({"t": round(time.time(), 2), "n": n, "act": kind, "what": what,
                     "step": step})

    def error(self, n, els, why, trace):
        self._write({"t": round(time.time(), 2), "n": n, "error": why, "els": els,
                     "trace": trace})

    def close(self):
        """Nothing stays open between lines; kept for the callers."""


def recorder_for(name, folder=None, keep=20):
    """A Recorder in the traces folder (app/traces), keeping the newest `keep` files."""
    import app_config
    folder = folder or app_config.APP_DIR / "traces"
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name)
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{safe}.jsonl"
    if folder.exists():
        old = sorted(folder.glob("*.jsonl"))
        for p in old[:max(0, len(old) - keep + 1)]:
            try:
                p.unlink()
            except OSError:
                pass
    return Recorder(path)


class Replay:
    """A client that plays a recording back, without the game: each read returns the next screen
    recorded after as many presses as the engine has made so far (staying on the last one). Its
    clock moves only when the engine sleeps or reads."""

    def __init__(self, path, log=None):
        import threading
        self.screens = collections.defaultdict(list)   # presses made before it -> [els, ...]
        self.recorded = []                              # the recording's presses: (kind, what)
        for line in open(path, encoding="utf-8"):
            rec = json.loads(line)
            if "act" in rec:
                self.recorded.append((rec["act"], rec["what"]))
            elif "els" in rec and "error" not in rec:
                self.screens[len(self.recorded)].append(rec["els"])
        self.taps, self.seen = [], collections.Counter()
        self.clock, self.lag, self.log = 0.0, 1.0, log
        self.stop = threading.Event()

    def now(self):
        return self.clock

    def sleep(self, s):
        self.clock += s

    def elements(self):
        self.clock += 0.02
        done = len(self.taps)
        n = max((k for k in self.screens if k <= done), default=None)
        if n is None:
            return []
        shots = self.screens[n]
        i = min(self.seen[n], len(shots) - 1) if n == done else len(shots) - 1
        self.seen[n] += 1
        return shots[i]

    def tap(self, p):
        self.taps.append(p)
