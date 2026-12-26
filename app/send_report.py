"""2.9: "Send report" - one zip to hand over when something went wrong: the last days' log,
errors.log, the settings, the end reports, and the newest pictures of stuck screens and popups.

Nothing is uploaded: the zip lands in the reports folder and you send it yourself. Left out:
dev.json (it holds a token), chores (what was typed is in them), button pictures. Windows' user
name is taken out of every text (tidy).
"""
import json
import os
import re
import time
import zipfile

import app_config

FOLDER = app_config.APP_DIR / "reports"
DAYS = 2                     # today and the day before (a night's run starts the day before)
MOST = 9_000_000             # bytes: chats take 10 MB
LOG_MOST, ERR_MOST = 3_000_000, 200_000   # of one log / errors.log: its end
PIC_SIDE, PIC_QUALITY = 1280, 70
KEEP = 10                    # older zips are cleared
SECRET = re.compile(r"token|key$|secret|password|webhook", re.I)
SETTINGS = ("ui_settings.json", "daily_done.json", "my_day.json", "box_done.json", "install.json")


def tidy(text, home=None):
    """text without the Windows user name: C:\\Users\\<name> in any spelling of the path."""
    home = home or os.path.expanduser("~")
    name = re.escape(os.path.basename(home.rstrip("\\/")))
    return re.sub(rf"(?i)((?:users|home)(?:\\\\|\\|/)){name}(?![\w-])", r"\1you", text)


def _plain(v, k=""):
    """Settings without anything secret in them."""
    if isinstance(v, dict):
        return {a: _plain(b, str(a)) for a, b in v.items()}
    if isinstance(v, list):
        return [_plain(b, k) for b in v]
    # (key_pause and key_stop are hotkeys)
    return "(left out)" if SECRET.search(k) and isinstance(v, str) else v


def _tail(path, most):
    with path.open("rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - most))
        data = f.read().decode("utf-8", "replace")
    return data if size <= most else "(the start is left out)\n" + data.split("\n", 1)[-1]


def _picture(path):
    """A saved picture as a small jpeg, or None."""
    cv2, np = app_config.cv2, app_config.np
    try:
        im = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if im is None:
            return None
        k = PIC_SIDE / max(im.shape[:2])
        if k < 1:
            im = cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, PIC_QUALITY])
        return buf.tobytes() if ok else None
    except (OSError, cv2.error):
        return None


def _newest(folder, patterns, since):
    got = []
    for p in patterns:
        for f in folder.glob(p) if folder.is_dir() else []:
            try:
                t = f.stat().st_mtime
            except OSError:
                continue
            if t >= since:
                got.append((t, f))
    return [f for _, f in sorted(got, key=lambda a: a[0], reverse=True)]


def build(checks=(), now=None, root=None, script=None):
    """Write the zip. checks: health.check()'s rows. -> (its path, what's in it as one line)."""
    root = root or app_config.APP_DIR
    folder = root / "reports"
    now = now or time.time()
    since = now - DAYS * 86400
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / time.strftime("TACMonkey-report-%Y%m%d-%H%M%S.zip", time.localtime(now))
    tmp, used, pics, logs = path.with_suffix(".tmp"), 0, 0, 0
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        def add(name, data):
            nonlocal used
            data = data.encode("utf-8") if isinstance(data, str) else data
            z.writestr(name, data)
            used += z.getinfo(name).compress_size
        info = [f"TACMonkey {app_config.VERSION}, mod {app_config.MOD_VERSION} shipped with it",
                time.strftime("Made %Y-%m-%d %H:%M:%S (UTC%z)", time.localtime(now)), ""]
        info += [f"[{c['st']}] {c['title']}: {c['text']}" for c in checks]
        add("info.txt", tidy("\n".join(info)))
        err = root / "errors.log"
        if err.exists():
            add("errors.log", tidy(_tail(err, ERR_MOST)))
        for f in _newest(root / "logs", ["*.txt"], since)[:DAYS + 1]:
            add(f"logs/{f.name}", tidy(_tail(f, LOG_MOST)))
            logs += 1
        for name in SETTINGS:
            try:
                d = json.loads((root / name).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            add(f"settings/{name}", tidy(json.dumps(_plain(d), ensure_ascii=False, indent=1)))
        if script:                        # the picked script: its settings, and which pictures
            home = app_config.BUTTON_DIR if script == app_config.DEFAULT_SCRIPT else \
                app_config.SCRIPTS_DIR / script
            try:
                files = sorted(f.name for f in home.iterdir())
                s = home / app_config.SCRIPT_FILE
                add("settings/script.txt", tidy(f"{script}\n" + "\n".join(files) + "\n\n" +
                    (s.read_text(encoding="utf-8") if s.exists() else "")))
            except (OSError, ValueError):
                pass
        for f in _newest(root / "stats", ["????-??-??.jsonl"], since)[:DAYS + 1]:
            add(f"stats/{f.name}", tidy(_tail(f, LOG_MOST)))
        for f in _newest(folder, ["*_*.txt"], since)[:3]:
            add(f"reports/{f.name}", tidy(_tail(f, ERR_MOST)))
        # the pictures and notes last, newest first, as far as there's room
        rest = _newest(root / "stuck", ["*.png", "*.jpg", "*.txt"], since)[:20] + \
            _newest(root / "popups", ["*.jpg", "*.json"], since)[:20] + \
            _newest(root / "traces", ["*.jsonl"], since)[:10]
        for f in rest:
            pic = f.suffix in (".png", ".jpg")
            try:
                data = _picture(f) if pic else tidy(_tail(f, ERR_MOST)).encode("utf-8")
            except OSError:
                continue
            if data and used + len(data) <= MOST:
                add(f"{f.parent.name}/{f.stem}.jpg" if pic else f"{f.parent.name}/{f.name}", data)
                pics += pic
    tmp.replace(path)
    for old in sorted(folder.glob("TACMonkey-report-*.zip"))[:-KEEP]:
        try:
            old.unlink()
        except OSError:
            pass
    n = lambda k, w: f"{k} {w}{'' if k == 1 else 's'}"
    return path, f"{n(logs, 'log')}, {n(pics, 'picture')}, {path.stat().st_size / 1e6:.1f} MB"
