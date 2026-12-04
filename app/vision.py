"""Finding buttons on a screenshot: load a script's images and match them (a fast half-size search
first, then full size), with a colour check on top of the shape.
"""

import sys

import app_config
from app_config import COLOR_TOL, DEFAULT_SCRIPT, cv2, np
from script_store import library, script_dir, used_ids


def load_templates(script=None):
    """The images a script uses (see used_ids), from the shared pool, in priority order."""
    if script and script != DEFAULT_SCRIPT and not script_dir(script).is_dir():
        sys.exit(f"Script folder not found: {script_dir(script)}")
    want = set(used_ids(script))
    templates = sorted(((name, tpl, ref) for button_id, name, _, tpl, ref in library()
                        if button_id in want), key=lambda t: t[0])
    if not templates:
        sys.exit("This script has no buttons picked - tick some in Customize "
                 "(or capture images with: python farm.py grab <name>)")
    return templates


def color_ok(frame, tpl, x, y):
    """True if the screen at top-left (x, y) has the image's colours, not just its shape.

    The match score mostly ignores colour, so e.g. the Fire tab icon scores 0.82-0.87 on a
    selected (bright) tab or behind a dimmed popup. Real matches differ by ~11/255 at most.
    """
    return color_diff(frame, tpl, x, y) <= COLOR_TOL


def color_diff(frame, tpl, x, y):
    """Mean colour difference (0-255) between the image and the screen at top-left (x, y).

    Both are blurred a little first. An image grabbed at another window size is resized to
    match, which softens its edges; compared pixel by pixel, those soft edges counted as wrong
    colours (an enlarged "Try Again!" read ~13 against the limit of 14 and was sometimes
    skipped). Blurring compares the colours themselves; a dimmed or brighter screen still differs.
    """
    h, w = tpl.shape[:2]
    patch = frame[y:y + h, x:x + w]
    if patch.shape[:2] != (h, w):
        return 255.0
    a = cv2.GaussianBlur(patch, (5, 5), 0).astype(np.int16)
    b = cv2.GaussianBlur(tpl, (5, 5), 0).astype(np.int16)
    return float(np.abs(a - b).mean())


def score_and_colour(frame, tpl, ref_width):
    """(shape score, colour difference) of the best match - what Check screen shows."""
    t, spots = _search(frame, tpl, ref_width)
    if not spots:
        return 0.0, None
    score, x, y = spots[0]
    return score, color_diff(frame, t, x, y)


# Fast search: look on a half-size copy of the screen first (about 4x less work), then
# re-check only the promising spots at full size, so scores and positions stay exact.
COARSE = 0.5       # size of the quick first look
COARSE_THR = 0.6   # quick-look score a spot needs before it's checked at full size
COARSE_PAD = 8     # pixels around a quick-look spot searched at full size
_scaled_cache = {}            # id(template) -> (template, frame width, full-size copy, half-size copy)
_small_frame = [None, None]   # [frame, its half-size copy] for the frame being scanned


def _small(frame):
    if _small_frame[0] is not frame:
        _small_frame[:] = [frame, cv2.resize(frame, None, fx=COARSE, fy=COARSE,
                                             interpolation=cv2.INTER_AREA)]
    return _small_frame[1]


def _scaled(tpl, ref_width, frame_width):
    """The template resized to this window width, plus its half-size copy (cached)."""
    hit = _scaled_cache.get(id(tpl))
    if hit and hit[0] is tpl and hit[1] == frame_width:
        return hit[2], hit[3]
    t = tpl
    if ref_width and frame_width != ref_width:
        s = frame_width / ref_width
        t = cv2.resize(tpl, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    small = cv2.resize(t, None, fx=COARSE, fy=COARSE, interpolation=cv2.INTER_AREA)
    if len(_scaled_cache) > 500:
        _scaled_cache.clear()
    _scaled_cache[id(tpl)] = (tpl, frame_width, t, small)  # holding tpl keeps its id unique
    return t, small


def _full_res(frame, t, x0, y0, x1, y1):
    """Full-size score map for top-left positions in [x0, x1] x [y0, y1]: (map, x offset, y offset)."""
    h, w = t.shape[:2]
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(frame.shape[1] - w, x1), min(frame.shape[0] - h, y1)
    if x1 < x0 or y1 < y0:
        return None
    crop = frame[y0:y1 + h, x0:x1 + w]
    return cv2.matchTemplate(crop, t, cv2.TM_CCOEFF_NORMED), x0, y0


def _search(frame, tpl, ref_width, all_above=None):
    """Find a template. Returns (scaled template, spots) where spots is [(score, x, y)] (top-left):
    the single best spot, or with all_above=thr every full-size position scoring >= thr."""
    t, ts = _scaled(tpl, ref_width, frame.shape[1])
    if t.shape[0] > frame.shape[0] or t.shape[1] > frame.shape[1]:
        return t, []
    if min(ts.shape[:2]) < 12:  # too small to look at half size: search at full size
        found = _full_res(frame, t, 0, 0, frame.shape[1], frame.shape[0])
    else:
        quick = cv2.matchTemplate(_small(frame), ts, cv2.TM_CCOEFF_NORMED)
        if all_above is None:
            _, s, _, loc = cv2.minMaxLoc(quick)
            if s < COARSE_THR:  # nothing promising: report the quick score
                return t, [(s, int(loc[0] / COARSE), int(loc[1] / COARSE))]
            xs, ys = np.array([loc[0]]), np.array([loc[1]])
        else:
            ys, xs = np.where(quick >= COARSE_THR)
            if not len(ys):
                return t, []
        found = _full_res(frame, t, int(xs.min() / COARSE) - COARSE_PAD,
                          int(ys.min() / COARSE) - COARSE_PAD,
                          int(xs.max() / COARSE) + COARSE_PAD, int(ys.max() / COARSE) + COARSE_PAD)
    if found is None:
        return t, []
    res, ox, oy = found
    if all_above is None:
        _, s, _, loc = cv2.minMaxLoc(res)
        return t, [(s, ox + loc[0], oy + loc[1])]
    ys, xs = np.where(res >= all_above)
    return t, [(float(res[y, x]), ox + x, oy + y) for y, x in zip(ys, xs)]


def match(frame, tpl, ref_width):
    """Return (score, center_x, center_y) of the best match in frame coordinates (shape only)."""
    t, spots = _search(frame, tpl, ref_width)
    if not spots:
        return 0.0, 0, 0
    score, x, y = spots[0]
    return score, x + t.shape[1] // 2, y + t.shape[0] // 2


def find_button(frame, variants, topmost):
    """Return (name, score, x, y) to click for one button, or None.

    Normal buttons: the first variant that matches. Topmost buttons: the highest match on
    screen across all variants (the story map lists the newest quest at the top).
    A match also has to pass the colour check.
    """
    hits = []
    for name, tpl, ref in variants:
        if not topmost:
            t, spots = _search(frame, tpl, ref)
            if spots:
                score, x, y = spots[0]
                if score >= app_config.THRESHOLD and color_ok(frame, t, x, y):
                    return name, score, x + t.shape[1] // 2, y + t.shape[0] // 2
            continue
        t, spots = _search(frame, tpl, ref, all_above=app_config.THRESHOLD)
        hits += [(name, score, x, y, t) for score, x, y in spots]
    while hits:
        # best-scoring point of the topmost match (its top edge only just clears the threshold)
        top = min(hit[3] for hit in hits)
        cluster = [hit for hit in hits if hit[3] - top < 20]
        name, score, x, y, tpl = max(cluster, key=lambda hit: hit[1])
        if color_ok(frame, tpl, x, y):
            return name, score, x + tpl.shape[1] // 2, y + tpl.shape[0] // 2
        hits = [hit for hit in hits if hit[3] - top >= 20]  # wrong colours: try the next one down
    return None
