"""Scripts: their folders, button images, steps and settings, the shared pool of buttons,
run counters, buttons pressed in every script and the built-in actions.
"""

import json
import re
import sys
from pathlib import Path

from app_config import (
    BUTTON_DIR, COUNT_BUTTON, DEFAULT_SCRIPT, EVERY_FILE, REF_FILE, SCRIPTS_DIR, SCRIPT_FILE,
    WINDOW_TITLE, cv2, np)
from gamewin import capture, find_window

BAD_CHARS = set('\\/:*?"<>|')   # not allowed in a script or button name (file names)


def list_scripts():
    """Default plus every folder in scripts/."""
    extra = sorted(d.name for d in SCRIPTS_DIR.iterdir() if d.is_dir()) if SCRIPTS_DIR.is_dir() else []
    return [DEFAULT_SCRIPT] + extra


def script_dir(script=None):
    return SCRIPTS_DIR / script if script and script != DEFAULT_SCRIPT else BUTTON_DIR


NUMBERED = re.compile(r"^(\d+)_")


def group_key(name, steps=None):
    """The step an image belongs to (images of one step are variants of one button): the step
    the script assigns it (script.json "steps"), else an old-style number prefix (07_skip and
    07_talk are step 07), else the image is a step of its own. x_ markers are their own name."""
    if steps and name in steps:
        return steps[name]
    if name.startswith("x_"):
        return name
    m = NUMBERED.match(name)
    return m.group(1) if m else name


# What a step does besides "tap it when seen". Old numbered buttons get these by number (01 =
# topmost + new quest, 10 = topmost, 08 = empty spot); any step can have them set in Customize.
STEP_OPTIONS = {
    "top": "Tap the highest one (the newest quest or act is at the top)",
    "spot": "Tap an empty spot first (screens that close on a tap anywhere)",
    "quest": "It's the new-quest button (tells when an act is finished)",
}
OLD_OPTIONS = {"01": {"top", "quest"}, "10": {"top"}, "08": {"spot"}}
EMPTY_SPOT = (0.5, 0.93)   # where "tap an empty spot" taps: below the Quest Missions panel


# The usual order of a story run, for steps without a priority list: a step whose name starts
# with one of these words sorts at that place. Numbered steps keep their number order.
STARTER_ORDER = (("quest", "new quest"), ("skip",), ("hire",), ("wind",), ("merc",),
                 ("confirm",), ("go",), ("auto",), ("talk",), ("missions",),
                 ("end quest", "endquest", "try again", "tryagain"), ("act", "next act"))


# Steps that start another run (a script that counts runs on Go has only just started its last
# quest at the limit: "finish, then home" lets it finish and stops at the next of these)
START_WORDS = ("go", "try again", "tryagain", "retry", "again")
FINISH_WAIT = 20 * 60   # s: the last quest gets this long to finish before the script stops


def is_start_step(key):
    low = key.lower()
    return any(low == w or low.startswith(w + " ") or low.startswith(w + "_") for w in START_WORDS)


def step_rank(key):
    if key.isdigit():
        return (0, int(key), "")
    low = key.lower()
    for i, words in enumerate(STARTER_ORDER):
        if any(low == w or low.startswith(w + " ") or low.startswith(w + "_") for w in words):
            return (1, i, low)
    return (2, 0, low)


def step_sort(keys):
    """Steps in their default priority order (see STARTER_ORDER)."""
    return sorted(keys, key=step_rank)


def step_options(script=None):
    """{step: set of STEP_OPTIONS keys}: what the script set in Customize, plus the old
    numbered defaults for steps it never set."""
    raw = script_settings(script).get("options", {})
    out = {k: {o for o in v if o in STEP_OPTIONS} for k, v in raw.items()
           if isinstance(k, str) and isinstance(v, list)} if isinstance(raw, dict) else {}
    for key, opts in OLD_OPTIONS.items():
        out.setdefault(key, set(opts))
    return out


def set_step_option(script, key, option, on):
    settings = script_settings(script)
    raw = settings.get("options") if isinstance(settings.get("options"), dict) else {}
    opts = step_options(script).get(key, set())
    opts = opts | {option} if on else opts - {option}
    raw[key] = sorted(opts)
    settings["options"] = dict(sorted(raw.items()))
    _write_settings(script, settings)


def step_map(script=None):
    """{image name: step} the script assigns by hand (variants grouped in Customize)."""
    steps = script_settings(script).get("steps", {})
    return {k: v for k, v in steps.items() if isinstance(k, str) and isinstance(v, str)} \
        if isinstance(steps, dict) else {}


def set_step(script, name, key):
    """Put image `name` into step `key` for this script (None = its own default step)."""
    before = rank_steps(script_steps(script), priority_order(script))
    settings = script_settings(script)
    steps = step_map(script)
    if key is None or key == group_key(name):
        steps.pop(name, None)
    else:
        steps[name] = key
    if steps:
        settings["steps"] = dict(sorted(steps.items()))
    else:
        settings.pop("steps", None)
    _write_settings(script, settings)
    added = [k for k in script_steps(script) if k not in before]
    if added and before:  # a step split off goes to the bottom of the priority
        set_priority_order(script, [k for k in before if k in script_steps(script)] + added)


def script_steps(script=None):
    """The steps this script's picked images make up (markers and built-ins left out), in plain
    sort order - the starting point that priority_order reorders."""
    steps = step_map(script)
    names = [i.split("/", 1)[1] for i in used_ids(script) if i not in ACTIONS]
    return step_sort({group_key(n, steps) for n in names if not n.startswith("x_")})


def load_refs(folder=BUTTON_DIR):
    ref_file = folder / REF_FILE.name
    return json.loads(ref_file.read_text()) if ref_file.exists() else {}


def grab(name, script=None):
    """Drag a box on a fresh capture of the game and save it as <name>.png in the script's folder."""
    hwnd, region = find_window()
    if not region:
        sys.exit(f"Window '{WINDOW_TITLE}' not found or minimized.")
    frame = capture(hwnd, region)
    if frame is None:
        sys.exit("Captured a black frame - make sure the game is open and not minimized.")
    x, y, w, h = cv2.selectROI("Drag a box around the button, ENTER to save, C to cancel",
                               frame, showCrosshair=False)
    cv2.destroyAllWindows()
    if w == 0 or h == 0:
        sys.exit("Cancelled.")
    out = save_image(script, name, frame[y:y + h, x:x + w], frame.shape[1])
    print(f"Saved {out} (grabbed at window width {frame.shape[1]})")
    return out


def save_image(script, name, img, ref_width):
    """Save a button image into a script folder, with the window width it was cut at."""
    folder = script_dir(script)
    folder.mkdir(parents=True, exist_ok=True)
    if img.ndim == 3 and img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    out = folder / f"{name}.png"
    cv2.imwrite(str(out), img)
    refs = load_refs(folder)
    refs[name] = int(ref_width)
    (folder / REF_FILE.name).write_text(json.dumps(refs, indent=2))
    return out


def remove_image(script, name):
    """Take an image out of a script (moved to its _old folder, not deleted)."""
    folder = script_dir(script)
    old = folder / "_old"
    old.mkdir(exist_ok=True)
    (folder / f"{name}.png").replace(old / f"{name}.png")
    refs = load_refs(folder)
    refs.pop(name, None)
    (folder / REF_FILE.name).write_text(json.dumps(refs, indent=2))


def script_settings(script=None):
    f = script_dir(script) / SCRIPT_FILE
    try:
        settings = json.loads(f.read_text())
    except (OSError, ValueError):
        return {}
    return settings if isinstance(settings, dict) else {}   # e.g. a hand-edited "[]"


def way_back(script=None):
    """2.8: the chore that brings the game back to this script's quest after the title screen
    (its id), or None."""
    v = script_settings(script).get("way_back")
    return v if isinstance(v, str) and v else None


def set_way_back(script, chore):
    settings = script_settings(script)
    if chore:
        settings["way_back"] = str(chore)
    else:
        settings.pop("way_back", None)
    _write_settings(script, settings)


def new_script_settings(script):
    """A new script starts with nothing picked (a folder without script.json would use every
    Default image, the old behaviour kept for scripts made before the pool existed)."""
    _write_settings(script, {"use": []})


def _write_settings(script, settings):
    folder = script_dir(script)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / SCRIPT_FILE).write_text(json.dumps(settings, indent=2))


IMPORT_SKIP = {"_old", "_original", "__pycache__"}


def import_buttons(src):
    """Copy button images and scripts from another copy of this program (a folder holding
    buttons/ and/or scripts/, or a buttons folder itself). Files already here are kept.
    Returns (images copied, scripts touched, files skipped because they already exist)."""
    import shutil
    src = Path(src)
    if src.name.lower() == "buttons" and not (src / "buttons").is_dir():
        pairs = [(src, BUTTON_DIR)]
    else:
        pairs = [(src / "buttons", BUTTON_DIR)]
        if (src / "scripts").is_dir():
            pairs += [(d, SCRIPTS_DIR / d.name) for d in sorted((src / "scripts").iterdir())
                      if d.is_dir() and d.name not in IMPORT_SKIP]
    images = skipped = 0
    scripts = set()
    for frm, to in pairs:
        if not frm.is_dir() or frm.resolve() == to.resolve():
            continue
        for f in sorted(frm.iterdir()):
            if not f.is_file() or f.suffix.lower() not in (".png", ".json"):
                continue
            out = to / f.name
            if out.exists():
                skipped += 1
                continue
            to.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, out)
            if f.suffix.lower() == ".png":
                images += 1
            scripts.add(DEFAULT_SCRIPT if to == BUTTON_DIR else to.name)
    return images, sorted(scripts), skipped


def library():
    """Every captured button image, whichever script it was captured in:
    [(id, name, home, image, ref width)] with id "<home>/<name>" and home = Default (buttons/)
    or the script folder it lives in."""
    out = []
    for home in list_scripts():
        folder = script_dir(home)
        if folder.is_dir():
            out += [(f"{home}/{name}", name, home, tpl, ref) for name, tpl, ref in _load_folder(folder)]
    return out


def used_ids(script=None):
    """Pool ids this script uses: its pick list (script.json "use"). A script not edited since
    the pool was added keeps what it used before: the Default images, with the script's own
    images replacing those with the same number, minus any it had turned off."""
    settings = script_settings(script)
    if "use" in settings:
        use = settings["use"]
        return [i for i in use if isinstance(i, str) and "/" in i] if isinstance(use, list) else []
    ids = [f"{DEFAULT_SCRIPT}/{f.stem}" for f in sorted(BUTTON_DIR.glob("*.png"))]
    if script and script != DEFAULT_SCRIPT:
        own = [f.stem for f in sorted(script_dir(script).glob("*.png"))]
        replaced = {group_key(name) for name in own}
        ids = [i for i in ids if group_key(i.split("/", 1)[1]) not in replaced]
        ids += [f"{script}/{name}" for name in own]
    off = set(settings.get("off", []))
    return [i for i in ids if i.split("/", 1)[1] not in off]


def freeze_use(script=None):
    """Write the script's current picks to its script.json, so later additions don't change them."""
    settings = script_settings(script)
    if "use" not in settings:
        settings["use"] = sorted(used_ids(script))
        settings.pop("off", None)
        _write_settings(script, settings)


def set_used(script, button_id, on):
    """Pick (or un-pick) one pool image for this script. A new step goes to the bottom of the
    priority (not wherever its name would sort)."""
    freeze_use(script)
    before = rank_steps(script_steps(script), priority_order(script))
    settings = script_settings(script)
    ids = set(settings["use"])
    ids = ids | {button_id} if on else ids - {button_id}
    settings["use"] = sorted(ids)
    _write_settings(script, settings)
    added = [k for k in script_steps(script) if k not in before]
    if on and added and before:
        set_priority_order(script, before + added)


def counter_step(script=None):
    """The step whose press counts one run when the mod isn't running (1.9: one setting per
    script, script.json "count_step"), or None. Before 1.9 each picture had its own "Counts as
    a run" tick (script.json "count": picture names): those give the step until it's picked."""
    settings = script_settings(script)
    if "count_step" in settings:
        return settings["count_step"] or None
    steps = step_map(script)
    old = settings.get("count")
    if isinstance(old, list):
        keys = [group_key(n, steps) for n in old if isinstance(n, str)]
        return keys[0] if keys else None
    names = [i.split("/", 1)[1] for i in used_ids(script) if i not in ACTIONS]
    return next((COUNT_BUTTON for n in names if group_key(n, steps) == COUNT_BUTTON), None)


def set_counter_step(script, key):
    """Pick the counter step (None: runs aren't counted without the mod). The old per-picture
    ticks are dropped, so the two can't disagree."""
    settings = script_settings(script)
    settings["count_step"] = key or ""
    settings.pop("count", None)
    _write_settings(script, settings)


def counter_names(script=None, templates=None):
    """The pictures of the counter step (counter_step): a press of one counts a run."""
    key = counter_step(script)
    if not key:
        return set()
    if templates is not None:
        names = [name for name, _, _ in templates]
    else:  # from the picks, not load_templates(): that stops on a script with nothing picked
        names = [i.split("/", 1)[1] for i in used_ids(script) if i not in ACTIONS]
    steps = step_map(script)
    return {name for name in names if group_key(name, steps) == key}


# Buttons pressed in every script, e.g. "View Later" on the Peddler Shop popup that can show
# up after any quest. They're checked before the script's own steps, and aren't part of any
# script's steps, priority or flow.
EVERY_PREFIX = "*"   # their step keys in the farm loop, so they never clash with a script's steps


def every_script_ids():
    """Pool ids ("<home>/<name>") pressed in every script."""
    try:
        ids = json.loads(EVERY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [i for i in ids if isinstance(i, str) and "/" in i] if isinstance(ids, list) else []


def set_every_script(button_id, on):
    ids = set(every_script_ids())
    ids = ids | {button_id} if on else ids - {button_id}
    BUTTON_DIR.mkdir(parents=True, exist_ok=True)
    EVERY_FILE.write_text(json.dumps(sorted(ids), indent=2), encoding="utf-8")


def every_script_templates(script=None):
    """[(name, image, ref)] of the every-script buttons this script doesn't pick itself."""
    own = set(used_ids(script))
    want = {i for i in every_script_ids() if i not in own}
    return sorted(((name, tpl, ref) for button_id, name, _, tpl, ref in library()
                   if button_id in want), key=lambda t: t[0])


def every_script_groups(templates):
    """{"*view later": [(name, image, ref)]}: one step each, checked before the script's."""
    return {EVERY_PREFIX + name: [(name, tpl, ref)] for name, tpl, ref in templates}


# Built-in actions: pool entries with no image, done through the TAC Auto Tap mod. A script
# picks them in Customize like any button. They're checked before the images on every scan.
ACTION_HOME = "Built-in"
AP_REFILL = f"{ACTION_HOME}/ap_refill"
ACTIONS = {AP_REFILL: ("AP refill - Alchemy Drops",
                       "When the Replenish AP window is open: picks Alchemy Drops, sets the "
                       "amount from the main window's AP refill row (7 unless changed; fewer if "
                       "the game caps it), OK, OK. Stops the farm when a leaf limit is reached. "
                       "Needs the mod.")}
ACTION_CHECK = 1.0  # seconds between checks for an action's screen
REFILL_TRIES = 3    # AP refills in a row that may fail before the run ends


def action_badge(text):
    """A small picture for an action in the customizer (it has no captured image)."""
    img = np.full((60, 180, 3), (60, 40, 25), np.uint8)
    for i, line in enumerate(text.split("\n")):
        cv2.putText(img, line, (8, 24 + 24 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                    (255, 230, 170), 1, cv2.LINE_AA)
    return img


def used_actions(script=None):
    return [i for i in used_ids(script) if i in ACTIONS]


def _load_folder(folder):
    refs = load_refs(folder)
    return [(f.stem, cv2.imread(str(f)), refs.get(f.stem)) for f in sorted(folder.glob("*.png"))]


def group_templates(templates, order=None, steps=None):
    """Group clickable templates into steps (see group_key): {"01": [variants], "go": [...]}.
    The dict order is the priority (checked first to last): plain sort order of the steps, or
    the script's own priority list (see priority_order) when it has one.

    x_ marker images are left out (see split_markers).
    """
    groups = {}
    for name, tpl, ref in templates:
        if not name.startswith("x_"):
            groups.setdefault(group_key(name, steps), []).append((name, tpl, ref))
    return {k: groups[k] for k in rank_steps(step_sort(groups), order)}


def rank_steps(keys, order=None):
    """keys (in number order) in priority order: the ones in the script's priority list in that
    order, then any others (e.g. added since) in number order after them."""
    if not order:
        return list(keys)
    listed = [k for k in order if k in keys]
    return listed + [k for k in keys if k not in listed]


def priority_order(script=None):
    """The script's own priority list of steps ([] = plain number order)."""
    order = script_settings(script).get("order", [])
    return [k for k in order if isinstance(k, str)] if isinstance(order, list) else []


def set_priority_order(script, keys):
    """Save the step priority for this script; the default order is stored as no list."""
    settings = script_settings(script)
    if list(keys) == step_sort(keys) or not keys:
        settings.pop("order", None)
    else:
        settings["order"] = list(keys)
    _write_settings(script, settings)


def split_markers(templates):
    return {name: (tpl, ref) for name, tpl, ref in templates if name.startswith("x_")}
