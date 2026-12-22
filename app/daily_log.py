"""2.7.2: what the Daily farm did itself today, and the last count read from each stage's row.

Some rows count runs over the whole event, not a day ("Available 2/7" on Featuring Soul Shards
stayed 2/7 for days, 2026-12-18..22): the player's Runs a day is compared with the runs played
here today instead. The last count read tells rows apart whose text dropped a number (the mod
drops repeats: "3/3 stars, Available 3/7" and "3/3 stars, Available 7/7" read the same).

daily_done.json: {"day", "mine": {stage key: runs today},
                  "closed": [stage keys the game had no attempts left for today],
                  "seen": {stage key: {"used", "limit", "daily", "day"}}}"""
import json
import os

import app_config
from shard_day import game_day

FILE = app_config.APP_DIR / "daily_done.json"


def _count(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


class RunLog:
    def __init__(self, path=None):
        self.path = path or FILE
        self.day, self._mine, self._seen, self._closed = game_day(), {}, {}, []
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(d, dict):
            return
        if d.get("day") == self.day and isinstance(d.get("mine"), dict):
            self._mine = {k: v for k, v in d["mine"].items() if _count(v)}
            self._closed = [k for k in d.get("closed") or [] if isinstance(k, str)] \
                if isinstance(d.get("closed"), list) else []
        if isinstance(d.get("seen"), dict):
            self._seen = {k: v for k, v in d["seen"].items()
                          if isinstance(v, dict) and _count(v.get("used")) is not None}

    def _roll(self):
        if game_day() != self.day:
            self.day, self._mine, self._closed = game_day(), {}, []

    def _save(self):
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            tmp.write_text(json.dumps({"day": self.day, "mine": self._mine,
                                       "closed": self._closed, "seen": self._seen},
                                      indent=1, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass                       # kept in memory for this run

    def mine(self, key):
        """Runs of a stage played by the Daily farm today."""
        self._roll()
        return self._mine.get(key, 0)

    def add(self, key):
        self._roll()
        self._mine[key] = self._mine.get(key, 0) + 1
        self._save()

    def close(self, key):
        """The game has no attempts left for the stage today (also when played by hand)."""
        self._roll()
        if key not in self._closed:
            self._closed.append(key)
            self._save()

    def closed(self, key):
        self._roll()
        return key in self._closed

    def seen(self, key):
        """The stage's count when last read, or None. A daily count from another day is gone."""
        self._roll()
        s = self._seen.get(key)
        if s and s.get("daily") and s.get("day") != self.day:
            return {**s, "used": 0}
        return s

    def note(self, key, used, limit, daily):
        self._roll()
        new = {"used": int(used), "limit": limit, "daily": bool(daily), "day": self.day}
        if self._seen.get(key) != new:
            self._seen[key] = new
            self._save()
