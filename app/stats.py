"""2.9: what the farms do, as one JSON line per event in stats/YYYY-MM-DD.jsonl (stages, shards,
refills, popups, stuck spots, timings), and its upload to the TACMonkey database.

- A session is one job (a farm, a script, one task of My Day): begin() ... event() ... end().
  Without a session event() does nothing, so the farms may call it anywhere.
- Nothing here may ever stop a farm: whatever goes wrong only loses the line.
- Never in a line: file paths, the Windows or PC name, error texts, pictures, chores, party names.
  Script, step, stage and item names are. The player is a random id made once per PC.
- Uploads go out after a session and a minute after TACMonkey opened, with a key that can only add
  rows (docs/stats-supabase.sql), unless Settings > Share farm stats is off.
- Run from source, or on another install's data (TACMONKEY_DATA), it writes to stats/dev and never
  uploads: tests and tries don't mix with the real ones.
"""
import json
import os
import re
import secrets
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

import app_config

FORMAT = 1
REAL = bool(getattr(sys, "frozen", False)) and not os.environ.get("TACMONKEY_DATA")
FOLDER = app_config.APP_DIR / "stats" / ("" if REAL else "dev")
BATCH = 200            # lines in one request
KEEP_DAYS = 60         # sent files older than this are deleted
TEXT_MOST = 160        # characters of one text
LINE_MOST = 3500       # bytes of one event's fields (the database takes 4000)
FIRST_UPLOAD = 60      # s after TACMonkey opened

_lock = threading.RLock()       # the session, and the files
_sending = threading.Lock()     # one upload at a time
_now = None                     # the running session
_player = None

PATHLIKE = re.compile(r"[A-Za-z]:[\\/]|\\\\|[\\/](?:users|home)[\\/]", re.I)


# ---------- writing ----------
def player():
    """This PC's random id, made the first time."""
    global _player
    with _lock:
        if _player is None:
            f = FOLDER / "id.json"
            try:
                got = json.loads(f.read_text(encoding="utf-8"))["player"]
                _player = got if re.fullmatch(r"p_[0-9a-f]{8}", got) else None
            except (OSError, ValueError, KeyError, TypeError):
                pass
            if _player is None:
                _player = "p_" + secrets.token_hex(4)
                FOLDER.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps({"player": _player}), encoding="utf-8")
        return _player


def clean(v, depth=0):
    """A value as it may be written: short, and no file path in it."""
    if v is None or isinstance(v, (bool, int)):
        return v
    if isinstance(v, float):
        return round(v, 3) if v == v and abs(v) != float("inf") else None
    if isinstance(v, dict) and depth < 3:
        return {str(clean(str(k))): clean(x, depth + 1) for k, x in list(v.items())[:40]}
    if isinstance(v, (list, tuple, set)) and depth < 3:
        return [clean(x, depth + 1) for x in list(v)[:40]]
    text = str(v).replace("\xa0", " ").strip()
    return "(path)" if PATHLIKE.search(text) else text[:TEXT_MOST]


def where(err):
    """Where an error came from, as a code ("genesis_farm.skip_stage:812"): never its text."""
    tb = traceback.extract_tb(err.__traceback__)
    own = [f for f in tb if Path(f.filename).stem != "mod_client"] or list(tb)
    return f"{Path(own[-1].filename).stem}.{own[-1].name}:{own[-1].lineno}" if own else \
        type(err).__name__


def _write(type_, fields):
    data = {k: clean(v) for k, v in fields.items() if v is not None}
    if len(json.dumps(data).encode()) > LINE_MOST:
        data = {"too_long": True}
    now = datetime.now(timezone.utc)
    _now["seq"] += 1
    line = {"v": FORMAT, "player": player(), "app": app_config.VERSION, "mod": _now["mod"],
            "session": _now["id"], "seq": _now["seq"],
            "ts": now.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "type": type_[:29], "data": data}
    FOLDER.mkdir(parents=True, exist_ok=True)
    with (FOLDER / f"{now:%Y-%m-%d}.jsonl").open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")


def event(type_, **fields):
    """One line, when a session is running."""
    try:
        with _lock:
            if _now is not None:
                _write(type_, fields)
    except Exception:
        pass


def begin(farm, **fields):
    """A job starts. One that was still open (it can't be: one job at a time) is closed first."""
    global _now
    try:
        end("replaced")
        with _lock:
            now = datetime.now(timezone.utc)
            _now = {"id": f"s_{now:%Y%m%d_%H%M%S}_{secrets.token_hex(2)}", "seq": 0, "mod": None,
                    "at": time.time(), "replies": 0, "slow": 0, "worst": 0.0, "failed": 0}
            _write("session_start", {"farm": farm, **fields})
    except Exception:
        pass


def end(outcome, **fields):
    """The job is over."""
    global _now
    try:
        with _lock:
            if _now is None:
                return
            try:
                s = _now
                _write("session_end", {
                    "outcome": outcome, "secs": round(time.time() - s["at"]), **fields,
                    "mod_replies": s["replies"], "mod_slow": s["slow"], "mod_none": s["failed"],
                    "mod_worst": round(s["worst"], 2)})
            finally:
                _now = None
    except Exception:
        pass


def reply(cmd, answer, secs):
    """The mod answered a command (None: it didn't) after secs."""
    try:
        s = _now
        if s is None:
            return
        if answer is None:
            s["failed"] += 1
            return
        s["replies"] += 1
        s["slow"] += secs > 1.5
        s["worst"] = max(s["worst"], secs)
        if cmd == "ping" and s["mod"] is None:
            m = re.search(r"\d+(?:\.\d+)+", answer)
            s["mod"] = m.group(0) if m else None
    except Exception:
        pass


# ---------- uploading ----------
class Later(Exception):
    """It didn't go through now: the same lines are sent again next time."""


def _sent():
    try:
        d = json.loads((FOLDER / "sent.json").read_text(encoding="utf-8"))
        return {k: v for k, v in d.items() if isinstance(v, int)} if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_sent(sent):
    tmp = FOLDER / "sent.tmp"
    tmp.write_text(json.dumps(sent), encoding="utf-8")
    tmp.replace(FOLDER / "sent.json")


def _files():
    return sorted(FOLDER.glob("????-??-??.jsonl")) if FOLDER.is_dir() else []


def _post(rows, url, key, table):
    """"ok", "there" (one of them is stored already), or "bad" (a row the table refuses)."""
    import urllib.error     # when it's time: they take a moment to load
    import urllib.request
    req = urllib.request.Request(
        f"{url}/rest/v1/{table}", data=json.dumps(rows).encode(), method="POST",
        headers={"apikey": key, "Content-Type": "application/json", "Prefer": "return=minimal",
                 "User-Agent": "TACMonkey"})
    try:
        with urllib.request.urlopen(req, timeout=20):
            return "ok"
    except urllib.error.HTTPError as e:
        try:
            code = str(json.loads(e.read()).get("code"))
        except (OSError, ValueError, AttributeError):
            code = ""
        if e.code == 409 and code == "23505":
            return "there"
        if e.code == 400 and (code.startswith("22") or code in ("23502", "23514")):
            return "bad"
        raise Later(f"{e.code} {code}") from None
    except (OSError, ValueError) as e:
        raise Later(type(e).__name__) from None


def _row(raw):
    try:
        d = json.loads(raw)
        return d if isinstance(d, dict) and d.get("session") else None
    except ValueError:
        return None      # half a line (the PC went off while it was written)


def _send_file(f, sent, url, key, table):
    """Send what's new in one day's file; how far it got is saved after every request."""
    n = 0
    while True:
        at = sent.get(f.name, 0)
        with f.open("rb") as h:
            h.seek(at)
            raws = [r for r in (h.readline() for _ in range(BATCH)) if r.endswith(b"\n")]
        if not raws:
            return n
        rows = [_row(r) for r in raws]
        good = [r for r in rows if r]
        got = _post(good, url, key, table) if good else "ok"
        if got == "ok":
            n += len(good)
        else:
            # the whole request was refused. Some of it was stored before (its answer got lost),
            # or one row is bad: line by line - this key can't ask which, or skip them itself
            for raw, row in zip(raws, rows):
                if row and _post([row], url, key, table) == "ok":
                    n += 1
                at += len(raw)
                sent[f.name] = at
                _save_sent(sent)
            continue
        sent[f.name] = at + sum(map(len, raws))
        _save_sent(sent)


def upload(url=None, key=None, table="events"):
    """Send every line not sent yet. How many went out; raises Later if it didn't work."""
    url, key = url or app_config.STATS_URL, key or app_config.STATS_KEY
    with _sending:
        sent, n = _sent(), 0
        for f in _files():
            n += _send_file(f, sent, url, key, table)
        return n


def tidy_up(share=True):
    """Delete files older than KEEP_DAYS, once sent (with sharing off: anyway)."""
    try:
        with _sending:
            sent, old = _sent(), time.time() - KEEP_DAYS * 86400
            for f in _files():
                st = f.stat()
                if st.st_mtime < old and (not share or sent.get(f.name, 0) >= st.st_size):
                    f.unlink()
                    sent.pop(f.name, None)
            if FOLDER.is_dir():
                _save_sent(sent)
    except OSError:
        pass


def skip_unsent():
    """Sharing was off and is on again: what was written meanwhile stays on this PC."""
    try:
        with _sending, _lock:
            _save_sent({f.name: f.stat().st_size for f in _files()})
    except OSError:
        pass


def upload_soon(share, log=None, wait=0):
    """Upload on a thread of its own. share(): is it on in Settings (asked when it's time)."""
    def job():
        time.sleep(wait)
        try:
            on = bool(share())
            if on:
                upload()
            tidy_up(on)
        except Later:
            if log:
                log("(stats upload failed - will try again later)", "muted")
        except Exception:
            app_config.log_error("stats upload")
    if REAL and app_config.STATS_URL:
        threading.Thread(target=job, daemon=True).start()
