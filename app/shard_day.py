"""Today's box farm shards (2.2): every stage's shards with the event or Genesis chapter they came
from, kept for the game's day (it changes at 00:00 GMT). The Box events page's Shards popup reads
it; a new day starts it empty.

    {"day": "2026-12-13", "rows": {"<source>": {"<unit>": shards}}}
"""
import datetime
import json
import threading

import app_config

FILE = app_config.APP_DIR / "box_shards.json"
_lock = threading.Lock()


def game_day(now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return now.strftime("%Y-%m-%d")


def load(path=None):
    path = path or FILE
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    if not isinstance(d, dict) or d.get("day") != game_day() or not isinstance(d.get("rows"), dict):
        return {"day": game_day(), "rows": {}}
    return d


def add(source, got, path=None):
    """Add a stage's {unit: shards} under source (an event's name, "Genesis ch19 ...")."""
    got = {u: n for u, n in (got or {}).items() if isinstance(n, int) and n > 0}
    if not got:
        return
    path = path or FILE
    with _lock:
        d = load(path)
        row = d["rows"].setdefault(source or "Other", {})
        for u, n in got.items():
            row[u] = row.get(u, 0) + n
        try:
            path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass
