"""Talking to TAC Auto Tap, the mod inside the game: one command at a time (farm.mod_send), with
the patience a slow game needs. Shared by every farm (genesis_farm.GenesisFarm and the ones built
on it) and the event scanner, so they all send, read the screen and wait the same way.

Commands (normalized window fractions, 0-1): list, tap X Y, probe X Y, inspect X Y, scroll X Y V,
itemsof NAME, ... - see the mod's README.
"""
import json
import re
import threading
import time

import gamewin

# Grace period (built in): a slow game stretches every wait, up to LAG_MAX times
LAG_MAX = 3.0
SLOW_REPLY = 1.5     # s: a mod reply slower than this is a sign the game is lagging
# Waits poll the game instead of sleeping a fixed time: a mod reply takes ~20 ms, so every wait
# ends as soon as the screen has changed
POLL = 0.12


class Stop(Exception):
    """Stop (or F9) was pressed."""


class ModClient:
    def __init__(self, log=print, stop=None):
        self.log = log
        self.stop = stop or threading.Event()
        self.lag = 1.0            # patience: waits are stretched this much (grows when slow)

    def send(self, cmd, timeout=8.0):
        """One mod command. "err timeout" means the game was busy (e.g. loading): a read is asked
        again; a tap, click or scroll is already queued in the game, so it isn't sent twice."""
        busy = False
        for _ in range(8):
            if self.stop.is_set():
                raise Stop()
            start = time.time()
            r = gamewin.mod_send(cmd, timeout=timeout, force=True)
            if r is None:
                busy = gamewin.mod_error() == "slow"
                if busy:
                    self.note_speed(slow=True)
                time.sleep(1)
                continue
            self.note_speed(slow=r.startswith("err timeout") or time.time() - start > SLOW_REPLY)
            if r.startswith("err timeout"):
                if cmd.startswith(("tap", "click", "scroll")):
                    self.sleep(1.5)   # it runs when the game catches up
                    return "ok (late - the game was busy)"
                busy = True
                self.sleep(1.5)
                continue
            return r
        raise RuntimeError("the game isn't answering (busy, paused or frozen?)" if busy else
                           "TAC Auto Tap mod not reachable - is the game running with the mod?")

    def note_speed(self, slow):
        """Grace period: each slow reply raises the patience a step; fast ones lower it slowly."""
        before = self.lag
        self.lag = min(LAG_MAX, self.lag + 0.5) if slow else max(1.0, self.lag - 0.02)
        if before < 2.0 <= self.lag:
            self.log("  The game is slow right now - waiting longer before calling anything stuck")

    def tap(self, p):
        return self.send(f"tap {p[0]:.4f} {p[1]:.4f}")

    def probe(self, p):
        return self.send(f"probe {p[0]:.4f} {p[1]:.4f}")

    def inspect(self, p):
        return self.send(f"inspect {p[0]:.4f} {p[1]:.4f}", timeout=10)

    def elements(self, usable=False):
        """The mod's list of pressable things on screen (entries checked: path, x, y; text, top
        and on default to empty / False). usable: only the ones on top that can be pressed."""
        r = ""
        for _ in range(3):
            r = self.send("list", timeout=10)
            try:
                els = json.loads(r)
            except ValueError:
                els = None
            if isinstance(els, list):
                out = []
                for e in els:
                    if isinstance(e, dict) and isinstance(e.get("path"), str) and \
                            isinstance(e.get("x"), (int, float)) and isinstance(e.get("y"), (int, float)):
                        e = {**e, "text": str(e.get("text") or ""),
                             "top": bool(e.get("top")), "on": bool(e.get("on"))}
                        if not usable or (e["top"] and e["on"]):
                            out.append(e)
                return out
            self.sleep(1.0)
        raise RuntimeError(f"the mod's list came back unreadable: {r[:60]!r}")

    @staticmethod
    def texts(reply):
        return [t.replace("\xa0", " ").strip() for t in re.findall(r"text:([^,\]]*)", reply)]

    def sleep(self, s):
        if self.stop.wait(s):
            raise Stop()

    def wait_for(self, fn, timeout=12.0, every=POLL):
        """fn() until it's truthy, for up to timeout s - stretched while the game is slow.
        Asked often (a mod reply takes ~20 ms): it moves on as soon as the game has."""
        end = time.time() + timeout * self.lag
        while time.time() < end:
            v = fn()
            if v:
                return v
            self.sleep(every)
        return None
