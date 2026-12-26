"""2.5: the day's routine runs with nobody there to answer.

- stuck(): where a farm would pause and wait for the player (a popup it doesn't know, the server
  error out of Retry tries), a task the routine runs ends instead (GiveUp), so the routine can go
  home and go on with the next task. Run by hand, the farm still pauses and asks, as before.
- TaskRun + Watch: each task gets its own Stop, set by the routine's Stop, the task's time limit,
  or the daily reset coming. At 00:00 GMT the game throws everyone back to its title, so the
  running task is stopped a little before, nothing new starts until a little after, and the task
  that was cut short is started again once the game is back on its home screen.
"""
import datetime
import threading
import time

RESET_MARGIN = 150   # s before 00:00 GMT: the running task is stopped and nothing new starts
RESET_AFTER = 90     # s after 00:00 GMT before going back in (the game's own new-day popups)
TICK = 0.5           # how often the watch looks
GONE_LOOK, GONE_FOR = 5, 30   # s between looks for the game's window; no window for so long: closed

_on = threading.Event()


class GiveUp(Exception):
    """A task can't go on without the player: `kind` says why ("popup", "server")."""

    def __init__(self, msg, kind):
        super().__init__(msg)
        self.kind = kind


def on():
    """True while the routine runs (nobody there to answer)."""
    return _on.is_set()


def start():
    _on.set()


def end():
    _on.clear()


def stuck(msg, kind):
    """A farm is about to pause and wait for the player: unattended, give up on the task instead.
    By hand this does nothing, and the farm pauses as it always has."""
    if _on.is_set():
        raise GiveUp(msg, kind)


def _utc(now=None):
    return now or datetime.datetime.now(datetime.timezone.utc)


def until_reset(now=None):
    """Seconds until the next 00:00 GMT (the game's new day)."""
    now = _utc(now)
    nxt = (now + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return (nxt - now).total_seconds()


def since_reset(now=None):
    """Seconds since the last 00:00 GMT."""
    now = _utc(now)
    return (now - now.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds()


def reset_window(now=None):
    """True from RESET_MARGIN s before 00:00 GMT to RESET_AFTER s after: no task runs then."""
    return until_reset(now) <= RESET_MARGIN or since_reset(now) < RESET_AFTER


def wait_reset(stop, now=None, sleep=time.sleep):
    """If the reset is near or just past, wait until RESET_AFTER s after it (or Stop). True if it
    waited."""
    if not reset_window(now() if now else None):
        return False
    while not stop.is_set() and reset_window(now() if now else None):
        sleep(1.0)
    return True


class TaskRun:
    """The routine's runner as one task sees it: the same log, pause, status and run count, but
    its own Stop (so the routine can end one task and go on)."""

    _OWN = ("_r", "stop")

    def __init__(self, r):
        object.__setattr__(self, "_r", r)
        object.__setattr__(self, "stop", threading.Event())

    def __getattr__(self, k):
        return getattr(self._r, k)

    def __setattr__(self, k, v):
        if k in self._OWN:
            object.__setattr__(self, k, v)
        else:
            setattr(self._r, k, v)


class Watch:
    """Ends one task (sets its Stop) when the routine is stopped, its time limit is up, the
    daily reset is near, or (2.9) the game has closed: gone() True for GONE_FOR s. `why` says
    which: "you", "time", "reset", "game" or None."""

    def __init__(self, stop, task, limit=None, clock=time.monotonic, now=None, tick=TICK,
                 gone=None):
        self.gone, self._gone_since, self._gone_look = gone, None, clock()
        self.stop, self.task, self.limit = stop, task, limit
        self.clock, self.now, self.tick = clock, now, tick
        self.why = None
        self.started = clock()
        self._done = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def check(self):
        if self.stop.is_set():
            return "you"
        if self.limit and self.clock() - self.started >= self.limit:
            return "time"
        if until_reset(self.now() if self.now else None) <= RESET_MARGIN:
            return "reset"
        if self.gone and self.clock() - self._gone_look >= GONE_LOOK:
            self._gone_look = self.clock()
            if not self.gone():
                self._gone_since = None
            elif self._gone_since is None:
                self._gone_since = self.clock()
            elif self.clock() - self._gone_since >= GONE_FOR:
                return "game"
        return None

    def _run(self):
        while not self._done.is_set():
            why = self.check()
            if why:
                self.why = why
                self.task.stop.set()
                return
            self._done.wait(self.tick)

    def done(self):
        self._done.set()
        self._t.join(timeout=2)
