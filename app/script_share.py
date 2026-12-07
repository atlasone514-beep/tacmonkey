"""Script files: share a script as one file, import one, and tidy numbered button names
(tidy_buttons).
"""

import json
import re
import time
from pathlib import Path

from app_config import (
    APP_DIR, BUTTON_DIR, DEFAULT_SCRIPT, EVERY_FILE, FLOW_FILE, REF_FILE, SCRIPTS_DIR,
    SCRIPT_FILE, SPOTS_FILE, VERSION, cv2, np)
from script_store import (
    ACTIONS, NUMBERED, STEP_OPTIONS, _write_settings, counter_names, every_script_ids, group_key,
    library, list_scripts, load_refs, priority_order, rank_steps, script_dir, script_settings,
    step_map, step_options, step_sort, used_ids)
from item_goal import add_goal, goal_image_path, load_goals, set_goal_image
from flow_data import load_flow, load_spots, press_targets


# ---------- sharing a script as one file ----------
SHARE_EXT = ".tacscript"   # a zip: manifest.json + images/<name>.png
SHARE_FORMAT = 1
SHARE_MAX_IMAGES = 400
SHARE_MAX_IMAGE_BYTES = 5_000_000
SHARE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,80}$")


class ShareError(Exception):
    pass


def export_script(script, path):
    """Write one script to a .tacscript file: the images it uses (wherever they live), their
    capture widths, its run counter, tap spots and built-in actions.

    Returns (images written, names renamed {old: new}, ids missing on disk)."""
    import zipfile
    want = used_ids(script)
    actions = [i for i in want if i in ACTIONS]
    pool = {bid: (name, home) for bid, name, home, _, _ in library()}
    counters = counter_names(script)
    src_steps = step_map(script)
    images, renamed, missing, out_steps = {}, {}, [], {}
    files, out_of, press_images = {}, {}, {}
    targets = press_targets(script)   # 'When seen, press' buttons travel along, unpicked
    extra = sorted({t["image"] for t in targets.values() if "image" in t} - set(want))
    for bid in sorted(i for i in want if i not in ACTIONS) + extra:
        if bid not in pool:
            missing.append(bid)
            continue
        name, home = pool[bid]
        src = script_dir(home) / f"{name}.png"
        data = src.read_bytes()
        out = name
        if out in files and files[out] != data:  # same name from two folders: keep both
            n = 2
            while f"{name}_{n}" in files:
                n += 1
            out = f"{name}_{n}"
            renamed[f"{home}/{name}"] = out
        out_of[bid] = out
        if out in files:
            continue  # the very same image twice
        files[out] = data
        if bid in extra:   # only pressed through 'When seen, press': kept apart from "images"
            press_images[out] = {"ref": load_refs(script_dir(home)).get(name)}
            continue       # so versions before it don't make it a step of its own
        images[out] = {"ref": load_refs(script_dir(home)).get(name),
                       "count": name in counters}
        step = group_key(name, src_steps)
        if step != group_key(out):
            out_steps[out] = step
    if not files and not actions:
        raise ShareError("This script has no buttons picked - nothing to export.")
    pairs, _ = load_flow(script)  # the learned arrows travel along (renamed images left out)
    flow = {f"{a}>{b}": n for (a, b), n in pairs.items() if a in images and b in images and
            a not in renamed.values() and b not in renamed.values()}
    manifest = {"format": SHARE_FORMAT, "app_version": VERSION, "name": script,
                "images": images, "actions": actions, "flow": flow,
                "order": priority_order(script), "steps": out_steps,
                "options": {k: sorted(v) for k, v in step_options(script).items()
                            if any(group_key(n, out_steps) == k for n in images)},
                "spots": {k: list(v) for k, v in load_spots(script).items()}}
    press_as = {}
    for name, t in targets.items():
        if name not in images or name in renamed.values():
            continue
        if "spot" in t:
            press_as[name] = {"spot": list(t["spot"])}
        elif t["image"] in out_of:
            press_as[name] = {"image": out_of[t["image"]]}
    if press_as:
        manifest["press_as"] = press_as
        manifest["press_images"] = {k: v for k, v in press_images.items()
                                    if any(t.get("image") == k for t in press_as.values())}
    goals = [g for g in load_goals(script) if g["name"] or g["img"] is not None]
    if goals:   # 1.8.4: the list; "goal" (the first with a picture) is for older versions
        manifest["goals"] = [{"id": g["id"], "count": g["count"], "ref": g["ref"],
                              "name": g["name"], "image": g["img"] is not None} for g in goals]
        first = next((g for g in goals if g["img"] is not None), None)
        if first:
            manifest["goal"] = {"count": first["count"], "ref": first["ref"],
                                "name": first["name"], "id": first["id"]}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        for name, data in files.items():
            if name in images:
                z.writestr(f"images/{name}.png", data)
            elif name in manifest.get("press_images", {}):
                z.writestr(f"press/{name}.png", data)
        for g in manifest.get("goals", []):
            if g["image"]:
                z.write(goal_image_path(script, g["id"]), f"goals/{g['id']}.png")
        if "goal" in manifest:
            z.write(goal_image_path(script, manifest["goal"].pop("id")), "goal/item.png")
    return len(images) + len(manifest.get("press_images", {})), renamed, missing


def free_script_name(name):
    """name, or 'name (2)', 'name (3)' ... whichever isn't taken yet."""
    taken = {s.lower() for s in list_scripts()}
    out, n = name, 2
    while out.lower() in taken:
        out, n = f"{name} ({n})", n + 1
    return out


def import_script(path, name=None):
    """Make a new script from a .tacscript file. Nothing that's already here is touched: the
    images go into the new script's own folder. Returns (script name, images, notes)."""
    import zipfile
    try:
        z = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as e:
        raise ShareError(f"Not a TACMonkey script file ({e}).") from e
    with z:
        try:
            manifest = json.loads(z.read("manifest.json").decode("utf-8"))
        except (KeyError, ValueError, UnicodeDecodeError) as e:
            raise ShareError("Not a TACMonkey script file (no readable manifest).") from e
        if not isinstance(manifest, dict) or manifest.get("format") != SHARE_FORMAT:
            raise ShareError("This script file is from a different TACMonkey version - "
                             "update TACMonkey and try again.")
        images = manifest.get("images") or {}
        if not isinstance(images, dict) or len(images) > SHARE_MAX_IMAGES:
            raise ShareError("The script file's image list is broken.")
        notes = []
        decoded, press_decoded = {}, {}   # press_*: 'When seen, press' pictures (1.6+)
        press_images = manifest.get("press_images") or {}
        if not isinstance(press_images, dict) or \
                len(images) + len(press_images) > SHARE_MAX_IMAGES:
            press_images = {}
        for folder_name, listed, into in (("images", images, decoded),
                                          ("press", press_images, press_decoded)):
            for img_name, meta in listed.items():
                if not isinstance(img_name, str) or not SHARE_NAME.match(img_name) or \
                        not isinstance(meta, dict) or img_name in decoded:
                    raise ShareError(f"Unsafe image name in the script file: {img_name!r}")
                try:
                    info = z.getinfo(f"{folder_name}/{img_name}.png")
                except KeyError:
                    notes.append(f"{img_name} is listed but missing from the file - skipped")
                    continue
                if info.file_size > SHARE_MAX_IMAGE_BYTES:
                    raise ShareError(f"{img_name}.png is too large to be a button image.")
                img = cv2.imdecode(np.frombuffer(z.read(info), np.uint8), cv2.IMREAD_COLOR)
                if img is None:
                    raise ShareError(f"{img_name}.png isn't a readable image.")
                into[img_name] = (img, meta)
        raw_actions = manifest.get("actions")
        actions = [a for a in raw_actions if isinstance(a, str) and a in ACTIONS] \
            if isinstance(raw_actions, list) else []
        if not decoded and not actions:
            raise ShareError("The script file has no buttons in it.")
        spots = {}
        raw_spots = manifest.get("spots")
        for key, val in (raw_spots.items() if isinstance(raw_spots, dict) else []):
            try:
                x, y = float(val[0]), float(val[1])
            except (TypeError, ValueError, IndexError, KeyError):
                continue
            if isinstance(key, str) and SHARE_NAME.match(key) and 0 <= x <= 1 and 0 <= y <= 1:
                spots[key] = [x, y]
        goals = []   # the item goals: pictures and settings, checked like the buttons

        def goal_image(member):
            try:
                info = z.getinfo(member)
            except KeyError:
                notes.append("An item goal's picture is missing from the file - skipped")
                return None
            if info.file_size > SHARE_MAX_IMAGE_BYTES:
                return None
            return cv2.imdecode(np.frombuffer(z.read(info), np.uint8), cv2.IMREAD_COLOR)

        def goal_fields(raw):
            count, ref, gname = raw.get("count"), raw.get("ref"), raw.get("name")
            return (count if isinstance(count, int) and 0 < count < 10**9 else 0,
                    ref if isinstance(ref, int) and 100 <= ref <= 10000 else None,
                    gname[:80] if isinstance(gname, str) and gname.strip() else None)
        raw_goals = manifest.get("goals")
        if isinstance(raw_goals, list):   # 1.8.4 and later
            for raw in raw_goals[:50]:
                if not isinstance(raw, dict) or not re.fullmatch(r"[a-z0-9]{1,12}",
                                                                 str(raw.get("id"))):
                    continue
                img = goal_image(f"goals/{raw['id']}.png") if raw.get("image") else None
                count, ref, gname = goal_fields(raw)
                if img is not None or gname:
                    goals.append((img, count, ref, gname))
        elif isinstance(manifest.get("goal"), dict):   # one goal, before 1.8.4
            img = goal_image("goal/item.png")
            if img is not None:
                goals.append((img, *goal_fields(manifest["goal"])))
        flow = {}
        raw_flow = manifest.get("flow") or {}
        for key, n in (raw_flow.items() if isinstance(raw_flow, dict) else []):
            a, _, b = str(key).partition(">")
            if a in decoded and b in decoded and isinstance(n, int) and 0 < n < 10**7:
                flow[f"{a}>{b}"] = n

    wanted = str(name or manifest.get("name") or Path(path).stem)
    wanted = "".join(c for c in wanted if c not in '\\/:*?"<>|').strip(" .") or "Imported"
    if wanted == DEFAULT_SCRIPT:
        wanted = "Imported"
    script = free_script_name(wanted[:60])
    folder = script_dir(script)
    folder.mkdir(parents=True)
    refs = {}
    for img_name, (img, meta) in {**decoded, **press_decoded}.items():
        cv2.imwrite(str(folder / f"{img_name}.png"), img)  # re-encoded: only pixels come in
        ref = meta.get("ref")
        if isinstance(ref, int) and 100 <= ref <= 10000:
            refs[img_name] = ref
    (folder / REF_FILE.name).write_text(json.dumps(refs, indent=2))
    if spots:
        (folder / SPOTS_FILE).write_text(json.dumps(spots, indent=2))
    if flow:
        (folder / FLOW_FILE).write_text(json.dumps({"pairs": flow, "pressed": {}}, indent=2))
    settings = {
        "use": sorted([f"{script}/{n}" for n in decoded] + actions),
        "count": sorted(n for n, (_, meta) in decoded.items() if meta.get("count") is True)}
    raw_steps = manifest.get("steps")
    step_of = {n: k for n, k in (raw_steps.items() if isinstance(raw_steps, dict) else [])
               if n in decoded and isinstance(k, str) and SHARE_NAME.match(k)}
    if step_of:
        settings["steps"] = dict(sorted(step_of.items()))
    steps = {group_key(n, step_of) for n in decoded}
    raw_order = manifest.get("order")
    order = [k for k in raw_order if isinstance(k, str) and k in steps] \
        if isinstance(raw_order, list) else []
    if order:
        settings["order"] = order
    raw_opts = manifest.get("options")
    opts = {k: sorted({o for o in v if o in STEP_OPTIONS})
            for k, v in (raw_opts.items() if isinstance(raw_opts, dict) else [])
            if isinstance(k, str) and k in steps and isinstance(v, list)}
    if opts:
        settings["options"] = dict(sorted(opts.items()))
    press_as = {}   # 'When seen, press': only to pictures that came in this file
    raw_press = manifest.get("press_as")
    for n, t in (raw_press.items() if isinstance(raw_press, dict) else []):
        if n not in decoded or not isinstance(t, dict):
            continue
        if isinstance(t.get("image"), str) and t["image"] != n and \
                (t["image"] in decoded or t["image"] in press_decoded):
            press_as[n] = {"image": f"{script}/{t['image']}"}
            continue
        try:
            x, y = float(t["spot"][0]), float(t["spot"][1])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if 0 <= x <= 1 and 0 <= y <= 1:
            press_as[n] = {"spot": [x, y]}
    if press_as:
        settings["press_as"] = dict(sorted(press_as.items()))
    _write_settings(script, settings)
    for img, count, ref, gname in goals:
        gid = add_goal(script, name=gname, count=count or None, ref=ref)
        if img is not None:
            set_goal_image(script, img, ref or 0, gid)
    if manifest.get("app_version") and manifest["app_version"] != VERSION:
        notes.append(f"made with TACMonkey {manifest['app_version']} (you have {VERSION})")
    return script, len(decoded) + len(press_decoded), notes


TIDY_WORDS = {"endquest": "end quest", "tryagain": "try again"}


def tidy_name(name):
    """06_go -> go, 01_quest_new_4 -> quest new 4, 09_endquest -> end quest (others unchanged)."""
    base = NUMBERED.sub("", name)
    if base == name:
        return name
    out = re.sub(r"\s+", " ", base.replace("_", " ")).strip()
    for a, b in TIDY_WORDS.items():
        out = re.sub(rf"\b{a}\b", b, out, flags=re.I)
    return out or name


def numbered_images():
    """Pool ids of button images that still have an old number prefix (x_ markers aren't)."""
    return [bid for bid, name, _, _, _ in library() if NUMBERED.match(name)]


def tidy_buttons():
    """Rename every numbered button image (06_go -> go) in buttons/ and every script, and
    rewrite what points at them, so each script runs exactly as before: picks, run counter,
    variant grouping, priority (the old number order is written out as the script's list),
    step options (01 / 10 / 08), tap spots, learned arrows, every-script buttons.
    A zip of buttons/ and scripts/ is saved first. Returns (images renamed, backup path)."""
    import zipfile
    homes = [h for h in list_scripts() if script_dir(h).is_dir()]
    plan = {}   # home -> {old name: new name}
    for home in homes:
        names = [f.stem for f in script_dir(home).glob("*.png")]
        taken = {n.lower() for n in names if not NUMBERED.match(n)}
        renames = {}
        for old in sorted(n for n in names if NUMBERED.match(n)):
            new = base = tidy_name(old)
            n = 2
            while new.lower() in taken:
                new, n = f"{base} {n}", n + 1
            taken.add(new.lower())
            renames[old] = new
        if renames:
            plan[home] = renames
    if not plan:
        return 0, None
    backup = APP_DIR / f"buttons-backup-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    with zipfile.ZipFile(backup, "w", zipfile.ZIP_DEFLATED) as z:
        for top in (BUTTON_DIR, SCRIPTS_DIR):
            if top.is_dir():
                for f in sorted(top.rglob("*")):
                    if f.is_file() and "_old" not in f.relative_to(top).parts:
                        z.write(f, f.relative_to(APP_DIR).as_posix())

    def new_id(bid):
        home, _, name = bid.partition("/")
        return f"{home}/{plan.get(home, {}).get(name, name)}" if home in plan else bid

    key_maps = {}
    for script in homes:
        settings = script_settings(script)
        used = used_ids(script)
        old_steps = step_map(script)
        name_map = {}
        for bid in used:
            if bid not in ACTIONS:
                home, _, name = bid.partition("/")
                name_map[name] = plan.get(home, {}).get(name, name)
        groups = {}
        for bid in sorted(used):
            name = bid.split("/", 1)[1]
            if bid not in ACTIONS and not name.startswith("x_"):
                groups.setdefault(group_key(name, old_steps), []).append(name)
        key_map = {k: name_map[sorted(v)[0]] for k, v in groups.items() if k.isdigit()}
        key_maps[script] = key_map
        if not used and not (script_dir(script) / SCRIPT_FILE).exists():
            continue
        new_steps = {}
        for key, names in groups.items():
            nk = key_map.get(key, key)
            for n in names:
                if group_key(name_map[n]) != nk:
                    new_steps[name_map[n]] = nk
        old_order = rank_steps(step_sort(groups), priority_order(script))
        opts = {key_map.get(k, k): sorted(v) for k, v in step_options(script).items()
                if k in groups and (v or k in (settings.get("options") or {}))}
        settings["use"] = sorted(new_id(i) for i in used)
        settings.pop("off", None)
        if "count_step" in settings:
            settings["count_step"] = key_map.get(settings["count_step"], settings["count_step"])
        else:
            settings["count"] = sorted(name_map.get(n, n) for n in counter_names(script))
        if new_steps:
            settings["steps"] = dict(sorted(new_steps.items()))
        else:
            settings.pop("steps", None)
        if old_order:
            settings["order"] = [key_map.get(k, k) for k in old_order]
        if opts:
            settings["options"] = dict(sorted(opts.items()))
        _write_settings(script, settings)
        flow_file = script_dir(script) / FLOW_FILE
        if flow_file.exists():
            pairs, pressed = load_flow(script)
            flow_file.write_text(json.dumps({
                "pairs": {f"{name_map.get(a, a)}>{name_map.get(b, b)}": n
                          for (a, b), n in pairs.items()},
                "pressed": {name_map.get(k, k): n for k, n in pressed.items()}}, indent=2))
    for home in homes:   # tap spots (keyed by step) and capture widths (keyed by image)
        folder = script_dir(home)
        spots_file = folder / SPOTS_FILE
        if spots_file.exists():
            spots = json.loads(spots_file.read_text())
            km = key_maps.get(home, {})
            spots_file.write_text(json.dumps({km.get(k, k): v for k, v in spots.items()},
                                             indent=2))
        if home in plan:
            refs = load_refs(folder)
            (folder / REF_FILE.name).write_text(json.dumps(
                {plan[home].get(k, k): v for k, v in refs.items()}, indent=2))
    every = every_script_ids()
    if every:
        EVERY_FILE.write_text(json.dumps(sorted(new_id(i) for i in every), indent=2),
                              encoding="utf-8")
    count = 0
    for home, renames in plan.items():
        folder = script_dir(home)
        for old, new in renames.items():
            (folder / f"{old}.png").rename(folder / f"{new}.png")
            count += 1
    return count, backup
