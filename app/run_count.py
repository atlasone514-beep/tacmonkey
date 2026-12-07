"""How a script counts its runs (1.9). No drawing here: the Scripts page, the Customize window
and the farm loop all ask this module.

- With the mod: one results screen = one run. The results screen is found in the mod's list by
  its End Quest / Try Again! buttons; a new one counts when none was showing for RESULT_GAP s.
- Without the mod: the script's one counter step ("count a run when [step] is pressed"),
  stored in script.json as "count_step" (script_store.counter_step). It replaces the
  per-picture "Counts as a run" ticks (script.json "count"), read once to find the step.
- With the mod, if a script presses its counter step COUNTER_FALLBACK times and no results screen
  was seen, the farm says so and counts on the step instead (a screen this file doesn't know).
"""
import json
import time

import script_store

RESULT_ENDS = ("/btn_owaru", "/buttons/btn_retry")   # End Quest, Try Again! (results screen)
RESULT_POLL = 1.0       # s between looks at the mod's list
RESULT_GAP = 8.0        # s with no results screen before the next one is a new run
COUNTER_FALLBACK = 3    # counter-step presses with no results screen seen: count on the step


counter_step = script_store.counter_step
set_counter_step = script_store.set_counter_step
counter_names = script_store.counter_names


def describe(script, mod_on):
    """One line for the Scripts page / the log: how this script's runs are counted."""
    key = counter_step(script)
    if mod_on:
        return "runs counted on results screens"
    return f"runs counted when {key} is pressed" if key else "runs aren't counted"


def results_showing(els):
    """True if the mod's list els shows a results screen (End Quest / Try Again!)."""
    return any(isinstance(e, dict) and e.get("on") and e.get("top", True)
               and str(e.get("path", "")).endswith(RESULT_ENDS) for e in els)


class RunCounter:
    """Counts runs while a script plays. mode "results" (the mod) or "step"."""

    def __init__(self, script, mod_on, templates=None, send=None, say=print):
        self.names = counter_names(script, templates)
        self.key = counter_step(script)
        self.mode = "results" if mod_on else "step"
        self.send = send          # gamewin.mod_send
        self.say = say
        self.poll_at = 0.0
        self.seen_at = 0.0        # last time a results screen was showing
        self.step_presses = 0     # counter-step presses (results mode: for the fallback)
        self.results = 0

    def describe(self):
        if self.mode == "results":
            return ("Runs: one results screen = one run" +
                    (f" (if none shows, counted when {self.key} is pressed)" if self.names else ""))
        if self.names:
            return f"Runs: counted when {self.key} is pressed"
        return "Runs: not counted - this script has no counter step (Customize > Runs)"

    def poll(self, now=None):
        """Results mode: one look at the mod's list (every RESULT_POLL s). True when a new
        results screen came up - one run."""
        if self.mode != "results" or self.send is None:
            return False
        now = now or time.time()
        if now - self.poll_at < RESULT_POLL:
            return False
        self.poll_at = now
        reply = self.send("list", timeout=5.0)
        if not reply or not any(end in reply for end in RESULT_ENDS):
            return False
        try:
            els = json.loads(reply)
        except ValueError:
            return False
        if not results_showing(els):
            return False
        new = now - self.seen_at > RESULT_GAP
        self.seen_at = now
        if new:
            self.results += 1
        return new

    def pressed(self, name):
        """A picture was pressed (first tap of a streak). How many runs that counts: 1 in step
        mode; in results mode 0 - or, the moment it falls back to the step, every press of it
        so far."""
        if name not in self.names:
            return 0
        if self.mode == "step":
            return 1
        self.step_presses += 1
        if not self.results and self.step_presses >= COUNTER_FALLBACK:
            self.mode = "step"
            self.say(f"No results screen seen after {self.key} was pressed {self.step_presses} "
                     f"times - counting runs when {self.key} is pressed instead")
            return self.step_presses
        return 0
