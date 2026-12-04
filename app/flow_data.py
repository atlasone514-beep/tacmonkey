"""What the customizer shows and keeps: which button follows which (the flow), the library list,
fixed tap spots and press targets.
"""

import json
import sys

from app_config import BUTTON_DIR, FLOW_FILE, SPOTS_FILE, WINDOW_TITLE, cv2
from gamewin import capture, find_window, game_frame
from script_store import (
    ACTIONS, ACTION_HOME, _write_settings, action_badge, counter_names, every_script_ids,
    group_key, library, priority_order, rank_steps, script_dir, script_settings, step_map,
    step_sort, used_ids)
from vision import find_button


def describe_library(script=None):
    """Every pool entry for the customizer, in priority order: dicts with id, name, home, img,
    ref, used (this script uses it), counter, spot, marker, action (built-in, no image)."""
    used = set(used_ids(script))
    every = set(every_script_ids())
    counters = counter_names(script)
    spots = load_spots(script)
    steps = step_map(script)
    targets = press_targets(script)
    out = [{"id": aid, "name": name, "home": ACTION_HOME, "img": action_badge("AP refill\nAlch. Drops"),
            "ref": None, "used": aid in used, "counter": False, "marker": False, "spot": None,
            "press": None, "action": True, "every": False, "about": about} for aid, (name, about) in ACTIONS.items()]
    for button_id, name, home, tpl, ref in sorted(library(), key=lambda b: (b[1], b[2])):
        marker = name.startswith("x_")
        out.append({"id": button_id, "name": name, "home": home, "img": tpl, "ref": ref,
                    "used": button_id in used, "counter": name in counters, "marker": marker,
                    "spot": None if marker else spots.get(group_key(name, steps)),
                    "press": None if marker else targets.get(name),
                    "step": group_key(name, steps), "action": False,
                    "every": button_id in every})
    return out


# ---------- the flow: which button follows which (drawn by the customizer) ----------
def load_flow(script=None):
    """({(a, b): times b was pressed right after a}, {name: times pressed}) from runs."""
    try:
        data = json.loads((script_dir(script) / FLOW_FILE).read_text())
        pairs = {tuple(k.split(">", 1)): int(v) for k, v in data.get("pairs", {}).items()
                 if ">" in k}
        return pairs, {k: int(v) for k, v in data.get("pressed", {}).items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}, {}


def reset_flow(script=None):
    (script_dir(script) / FLOW_FILE).unlink(missing_ok=True)


class FlowRecorder:
    """Counts, during a run, which button was pressed after which. Repeat taps of the same
    button are one step. Saved every few presses and at the end."""

    def __init__(self, script):
        self.script = script
        self.pairs, self.pressed = load_flow(script)
        self.prev, self.unsaved = None, 0

    def press(self, name):
        self.pressed[name] = self.pressed.get(name, 0) + 1
        if self.prev and self.prev != name:
            self.pairs[(self.prev, name)] = self.pairs.get((self.prev, name), 0) + 1
        self.prev = name
        self.unsaved += 1
        if self.unsaved >= 5:
            self.save()

    def save(self):
        if not self.unsaved:
            return
        try:
            folder = script_dir(self.script)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / FLOW_FILE).write_text(json.dumps(
                {"pairs": {f"{a}>{b}": n for (a, b), n in sorted(self.pairs.items())},
                 "pressed": dict(sorted(self.pressed.items()))}, indent=2))
            self.unsaved = 0
        except OSError:
            pass


def flow_model(script=None):
    """What the customizer draws: this script's buttons grouped like the farm groups them
    (same number = variants of one step), in the order runs went through them.

    {"groups": {key: [entries]}, "order": [keys], "pairs": {(ka, kb): n}, "pressed": {key: n},
     "learned": bool, "actions": [entries], "markers": [entries], "every": [entries]} - entries
    as describe_library ("every": buttons pressed in every script that this one doesn't pick)."""
    library_entries = describe_library(script)
    entries = [b for b in library_entries if b["used"]]
    every = [b for b in library_entries if b["every"] and not b["used"]]
    actions = [b for b in entries if b["action"]]
    markers = [b for b in entries if not b["action"] and b["marker"]]
    groups = {}
    for b in sorted((b for b in entries if not b["action"] and not b["marker"]),
                    key=lambda b: (b["step"], b["name"], b["home"])):
        groups.setdefault(b["step"], []).append(b)
    key_of = {b["name"]: k for k, bs in groups.items() for b in bs}
    pairs, pressed = load_flow(script)
    gpairs, gpressed = {}, {}
    for (a, b), n in pairs.items():
        if a in key_of and b in key_of and key_of[a] != key_of[b]:
            gpairs[(key_of[a], key_of[b])] = gpairs.get((key_of[a], key_of[b]), 0) + n
    for name, n in pressed.items():
        if name in key_of:
            gpressed[key_of[name]] = gpressed.get(key_of[name], 0) + n
    own = priority_order(script)
    priority = rank_steps(step_sort(groups), own)
    return {"groups": groups, "order": flow_order(priority, gpairs, gpressed),
            "priority": priority, "custom_priority": bool(own),
            "pairs": gpairs, "pressed": gpressed, "learned": bool(gpairs),
            "actions": actions, "markers": markers, "every": every}


def flow_order(keys, pairs, pressed):
    """Steps in the order runs go through them: from the first pressed step (in priority
    order), always on to its most frequent next step not placed yet; never-pressed steps go
    last. Without any runs it's simply the priority order (keys as given)."""
    if not pairs:
        return list(keys)
    nxt = {}
    for (a, b), n in pairs.items():
        nxt.setdefault(a, []).append((n, b))
    seen_pressed = [k for k in keys if pressed.get(k) or any(k in p for p in pairs)]
    order, placed = [], set()
    current = seen_pressed[0] if seen_pressed else None
    while current is not None:
        order.append(current)
        placed.add(current)
        options = sorted((o for o in nxt.get(current, []) if o[1] not in placed),
                         key=lambda o: (-o[0], keys.index(o[1])))
        current = options[0][1] if options else next(
            (k for k in seen_pressed if k not in placed), None)
    return order + [k for k in keys if k not in placed]


def load_spots(script=None):
    """Fixed tap spots: {"04": (0.12, 0.35)} = when button 04's image is seen, tap that spot
    (fractions of the window width/height) instead of the image. Read from taps.json in
    buttons/ and then the script folder (the script wins)."""
    spots = {}
    for folder in (BUTTON_DIR, script_dir(script)):
        f = folder / SPOTS_FILE
        if f.exists():
            spots.update({k: tuple(v) for k, v in json.loads(f.read_text()).items()})
    return spots


PRESS_AS_WAIT = 5   # s: X seen but its "press" button Y isn't: say so after this long


def press_targets(script=None):
    """'When seen, press' (Scripts page): {image name: {"image": button id}} = when that image
    is seen, find that other button and tap it instead; {image name: {"spot": (x, y)}} = tap
    that spot (fractions of the window). Images without an entry are tapped themselves."""
    raw = script_settings(script).get("press_as")
    out = {}
    for name, val in (raw.items() if isinstance(raw, dict) else []):
        if not isinstance(name, str) or not isinstance(val, dict):
            continue
        if isinstance(val.get("image"), str) and val["image"]:
            out[name] = {"image": val["image"]}
            continue
        try:
            x, y = float(val["spot"][0]), float(val["spot"][1])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if 0 <= x <= 1 and 0 <= y <= 1:
            out[name] = {"spot": (x, y)}
    return out


def set_press_target(script, name, target):
    """target: {"image": button id}, {"spot": (x, y)}, or None = press the image itself."""
    settings = script_settings(script)
    targets = press_targets(script)
    if target:
        targets[name] = target
    else:
        targets.pop(name, None)
    if targets:
        settings["press_as"] = {k: ({"spot": [round(v["spot"][0], 4), round(v["spot"][1], 4)]}
                                    if "spot" in v else v) for k, v in sorted(targets.items())}
    else:
        settings.pop("press_as", None)
    _write_settings(script, settings)


def target_templates(targets):
    """{button id: (name, image, capture width)} for the buttons press targets point at."""
    want = {v["image"] for v in targets.values() if "image" in v}
    return {bid: (name, tpl, ref) for bid, name, _, tpl, ref in library() if bid in want}         if want else {}


def describe_target(target):
    """'next button' / 'a fixed spot (50% across, 93% down)' / '' for a press target."""
    if not target:
        return ""
    if "spot" in target:
        return f"a fixed spot ({target['spot'][0]:.0%} across, {target['spot'][1]:.0%} down)"
    return target["image"].rsplit("/", 1)[-1]


def press_point(button, hit, frame, size, spots, targets, target_tpls):
    """Where to tap for a hit: (x, y, note). x is None when the image's 'When seen, press'
    button isn't on screen (then nothing is tapped)."""
    target = targets.get(hit[0])
    if target and "spot" in target:
        return int(size[0] * target["spot"][0]), int(size[1] * target["spot"][1]), " -> fixed spot"
    if target:
        label = describe_target(target)
        tpl = target_tpls.get(target["image"])
        if tpl is None:
            return None, None, f" -> {label}, but that picture is gone"
        found = find_button(frame, [tpl], False)
        if not found:
            return None, None, f" -> {label} isn't on screen"
        return found[2], found[3], f" -> {found[0]} ({found[1]:.2f})"
    return tap_point(button, hit, size, spots)


def pick_spot():
    """Drag a small box on a fresh capture of the game: its centre as (x, y) fractions of the
    window, or None if cancelled."""
    hwnd, region = find_window()
    if not region:
        sys.exit(f"Window '{WINDOW_TITLE}' not found or minimized.")
    frame = capture(hwnd, region)
    if frame is None:   # Windows' picture black: the game's own (mod 1.3)
        frame = game_frame(region)
    if frame is None:
        sys.exit("Captured a black frame - make sure the game is open and not minimized.")
    x, y, w, h = cv2.selectROI("Drag a small box on the spot to press, ENTER to save, C to cancel",
                               frame, showCrosshair=True)
    cv2.destroyAllWindows()
    if w == 0 or h == 0:
        return None
    return (x + w / 2) / frame.shape[1], (y + h / 2) / frame.shape[0]


def tap_point(button, hit, size, spots):
    """Where to tap for a hit: its fixed spot if the button has one, else the image centre."""
    if button in spots:
        return int(size[0] * spots[button][0]), int(size[1] * spots[button][1]), " (fixed spot)"
    return hit[2], hit[3], ""
