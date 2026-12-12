"""How a script counts its runs (1.9; rebuilt in 1.9.1.1). No drawing here: the Scripts page,
the Customize window and the farm loop all ask this module.

A run is one visit to a results screen. Evidence that a results screen is up:
- with the mod: the farm's own tap pressed something on the results screen (the mod's tap reply
  names the button: End Quest, Try Again, its EXP skip...), or the mod's list shows them (looked at every RESULT_POLL s, as a backup);
- the script's counter step was pressed, when that step is on the results screen ("back",
  "end quest" - any step that doesn't start a run).
2.1.3: a counter step picked in Customize > Runs wins, with the mod too: runs are counted on that
step's presses only (as without the mod). No step picked: results screens, with the mod.
Evidence within VISIT_GAP s of the last, with no run started in between, is the same visit: the
x2 taps on one screen, a level-up or Peddler popup between them, a screen that stays up.

A counter step that starts a run (Go, Try Again: script_store.is_start_step) can't say a run
finished, so a run that fails to start can count too; the player picked it. A start step pressed
again within START_MIN s of the last counted one (AP ran out: Go, leaf, Go) is the same run.
(Before 2.1.3 a start step only counted as a fallback when the mod ran: COUNTER_FALLBACK presses
with no results screen, or no reply for MOD_GONE s. Results mode now has no step, so that path
stays for the mod-gone case only.)
"""
import json
import time

import script_store

RESULT_ENDS = ("/btn_owaru", "/buttons/btn_retry")   # End Quest, Try Again! (results screen)
RESULT_WINDOW = "/BattleResult(Clone)/"   # any tap there (EXP skip, missions) is the results screen
RESULT_POLL = 1.0       # s between looks at the mod's list
VISIT_GAP = 6.0         # s between two pieces of evidence that are two results screens
START_MIN = 10.0        # s: a start step pressed again sooner is the same run (refused, x2)
COUNTER_FALLBACK = 3    # start-step presses with no results screen seen: count on the step
MOD_GONE = 15.0         # s of no reply from the mod: count on the start step instead
LEFTOVER = 5.0          # s: a results screen up this soon after Start was the last session's
RESULT_GAP = VISIT_GAP  # (1.9 name)


counter_step = script_store.counter_step
set_counter_step = script_store.set_counter_step
counter_names = script_store.counter_names
is_start_step = script_store.is_start_step


def describe(script, mod_on):
    """One line for the Scripts page / the log: how this script's runs are counted."""
    key = counter_step(script)
    if key:
        return f"runs counted when {key} is pressed"
    return "runs counted on results screens" if mod_on else "runs aren't counted"


def results_path(path):
    return bool(path) and str(path).endswith(RESULT_ENDS)


def results_showing(els):
    """True if the mod's list els shows a results screen (End Quest / Try Again!)."""
    return any(isinstance(e, dict) and e.get("on") and e.get("top", True)
               and results_path(e.get("path", "")) for e in els)


def tap_path(reply):
    """The pressed button's path from the mod's tap reply ("ok <path>"), else None."""
    if not reply or not str(reply).startswith("ok "):
        return None
    return str(reply)[3:].split(" (", 1)[0].strip() or None


class RunCounter:
    """Counts runs while a script plays. mode "results" (the mod is running) or "step"."""

    def __init__(self, script, mod_on, templates=None, send=None, say=print, start=None):
        self.names = counter_names(script, templates)
        self.key = counter_step(script)
        self.start_counter = bool(self.key) and is_start_step(self.key)
        # the picked step wins (2.1.3); results screens only when none is picked
        self.mode = "results" if mod_on and not self.names else "step"
        self.send = send          # gamewin.mod_send
        self.say = say
        self.poll_at = 0.0
        self.last_seen = None     # last evidence of a results screen
        self.started = True       # a run was started since (the next evidence is a new screen)
        self.last_start = None    # last start-step press that counted (step mode)
        self.start_presses = 0    # start-step presses (results mode: for the fallback)
        self.gone_since = None    # the mod stopped answering at
        self.results = 0          # results screens seen
        self.paths = {}           # step -> the path its last mod tap pressed (for the log)
        self.born = start or time.time()   # when the farm started
        self.ran = False          # a step that starts a run was pressed since Start

    def describe(self):
        if self.mode == "results":
            return "Runs: one results screen = one run"
        if not self.names:
            return "Runs: not counted - this script has no counter step (Customize > Runs)"
        if self.start_counter:
            return (f"Runs: counted when {self.key} is pressed. {self.key} starts a run, so a run "
                    "that fails to start can count too - a results-screen step is exact")
        return f"Runs: counted when {self.key} is pressed"

    # ---------- evidence ----------
    def _results_seen(self, now):
        """A results screen is up: 1 if it's a new one (a run), else 0. One already up when the
        farm started (stopped there last time) was counted then."""
        if not self.ran and now - self.born < LEFTOVER:
            self.last_seen, self.started = now, False
            return 0
        new = self.started or self.last_seen is None or now - self.last_seen >= VISIT_GAP
        self.last_seen, self.started = now, False
        if new:
            self.results += 1
        return int(new)

    def _start_counted(self, now):
        """Step mode, start-step counter: 1 unless it's the same run as the last press."""
        if self.last_start is not None and now - self.last_start < START_MIN:
            return 0
        self.last_start = now
        self.results += 1
        return 1

    def _fall_back(self, why):
        self.mode = "step"
        seen = ", ".join(f"{k} pressed {p}" for k, p in list(self.paths.items())[-6:])
        self.say(f"{why} - counting runs when {self.key} is pressed from now on"
                 + (f". (For a bug report: {seen})" if seen else ""))

    # ---------- what the farm tells it ----------
    def poll(self, now=None):
        """Results mode: one look at the mod's list (every RESULT_POLL s). 1 when a new
        results screen came up - one run - else 0."""
        if self.mode != "results" or self.send is None:
            return 0
        now = now or time.time()
        if now - self.poll_at < RESULT_POLL:
            return 0
        self.poll_at = now
        reply = self.send("list", timeout=5.0)
        if reply is None:
            self.gone_since = self.gone_since or now
            if self.start_counter and now - self.gone_since >= MOD_GONE:
                self._fall_back(f"The mod hasn't answered for {MOD_GONE:.0f} s")
            return 0
        self.gone_since = None
        if not any(end in reply for end in RESULT_ENDS):
            return 0
        try:
            els = json.loads(reply)
        except ValueError:
            return 0
        return self._results_seen(now) if results_showing(els) else 0

    def press(self, name, path=None, every=False, now=None):
        """A step was tapped (every tap, repeats too). path: the button the mod pressed (None
        for a touch tap). every: a button pressed in every script (popups) - never counts and
        never ends a visit. Returns how many runs that counts (0 or 1)."""
        if every:
            return 0
        now = now or time.time()
        if path:
            self.paths[name] = path
        if self.mode == "results" and (results_path(path) or RESULT_WINDOW in (path or "")):
            return self._results_seen(now)           # a tap on the results screen
        start = is_start_step(name)
        if name in self.names and not self.start_counter:
            return self._results_seen(now)           # the counter step is on the results screen
        if start:
            self.started = self.ran = True           # the next results screen is a new run
        if name not in self.names:
            return 0
        if self.mode == "step":
            return self._start_counted(now)
        self.start_presses += 1
        if not self.results and self.start_presses >= COUNTER_FALLBACK:
            self._fall_back(f"No results screen seen after {self.key} was pressed "
                            f"{self.start_presses} times")
            return self._start_counted(now)
        return 0

    def pressed(self, name):
        """(1.9 name) press() without a path."""
        return self.press(name)
