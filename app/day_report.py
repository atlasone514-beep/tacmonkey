"""The end report (2.5): what My Day did, task by task, once it has ended - finished, stopped by
you, or left early. Shown on My Day and kept as files in the reports folder (a readable .txt and
the same as .json for the page), the last KEEP days.
"""
import json
import time

import app_config

FOLDER = app_config.APP_DIR / "reports"
KEEP = 30

# why a task ended (api._q_run), in words
WHY = {"done": "done", "you": "stopped by you", "time": "its time limit was up",
       "reset": "cut short by the daily reset", "popup": "a popup it didn't know",
       "server": "server errors kept coming", "game": "the game closed", "failed": "couldn't do it",
       "error": "an error in TACMonkey"}
MARK = {"done": "OK", "stopped": "--", "out": "!!", "later": "  "}


def hm(ts):
    return time.strftime("%H:%M", time.localtime(ts)) if ts else ""


def took(secs):
    if secs is None:
        return ""
    secs = int(secs)
    h, m = divmod(secs // 60, 60)
    return f"{h} h {m:02d} m" if h else f"{m} m {secs % 60:02d} s" if m else f"{secs} s"


def build(name, started, ended, tasks, stopped=False):
    """tasks: [{title, st (done / stopped / out / later), why, note, start, end, runs}] in the
    order they were queued. Returns the report (a dict, as saved)."""
    rows = []
    for t in tasks:
        st = t.get("st") or "later"
        secs = (t["end"] - t["start"]) if t.get("start") and t.get("end") else None
        rows.append({"title": t.get("title") or "?", "st": st,
                     "why": t.get("why") or "", "why_text": WHY.get(t.get("why"), "")
                     if st != "later" else "not reached",
                     "note": str(t.get("note") or ""), "start": hm(t.get("start")),
                     "took": took(secs), "secs": secs, "runs": int(t.get("runs") or 0)})
    n = {k: sum(r["st"] == k for r in rows) for k in ("done", "stopped", "out", "later")}
    how = "stopped by you" if stopped else "finished"
    return {"v": 1, "name": name, "date": time.strftime("%Y-%m-%d", time.localtime(started)),
            "day": time.strftime("%a %d %b", time.localtime(started)),
            "started": hm(started), "ended": hm(ended), "took": took(ended - started),
            "how": how, "counts": n, "tasks": rows, "summary": summary(n, how)}


def summary(n, how):
    parts = [f"{n['done']} done"]
    if n["out"]:
        parts.append(f"{n['out']} left early")
    if n["stopped"]:
        parts.append(f"{n['stopped']} stopped")
    if n["later"]:
        parts.append(f"{n['later']} not reached")
    return f"{how.capitalize()}: " + ", ".join(parts)


def text(rep):
    """The report as plain text (the .txt file)."""
    out = [f"{rep['name']} - {rep['day']}",
           f"{rep['started']} to {rep['ended']} ({rep['took']}) - {rep['summary']}", ""]
    for r in rep["tasks"]:
        line = f"[{MARK.get(r['st'], '  ')}] {r['title']}"
        if r["start"]:
            line += f"  {r['start']}, {r['took']}"
        if r["runs"]:
            line += f", {r['runs']} runs"
        out.append(line)
        if r["st"] == "later":
            out.append("     not reached")
        else:
            out.append(f"     {r['why_text']}" + (f": {r['note']}" if r["note"] else ""))
    return "\n".join(out) + "\n"


def save(rep, folder=None):
    """Write the report as .txt and .json (named by when it started); keep the last KEEP."""
    folder = folder or FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{rep['date']}_{rep['started'].replace(':', '')}"
    (folder / f"{stem}.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1),
                                         encoding="utf-8")
    (folder / f"{stem}.txt").write_text(text(rep), encoding="utf-8")
    old = sorted(folder.glob("*.json"))[:-KEEP]
    for f in old:
        for p in (f, f.with_suffix(".txt")):
            try:
                p.unlink()
            except OSError:
                pass
    return folder / f"{stem}.txt"


def latest(folder=None):
    """The newest saved report, or None."""
    folder = folder or FOLDER
    for f in sorted(folder.glob("*.json"), reverse=True) if folder.is_dir() else []:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("tasks"), list):
                return d
        except (OSError, ValueError):
            continue
    return None
