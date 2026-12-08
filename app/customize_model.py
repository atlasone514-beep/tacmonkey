"""The Customize window's data and changes, with no drawing (1.9). The Tk window (customizer.py)
shows what view() returns and calls the change methods; a WebView front end can call the same
methods and draw the same dicts as HTML.

Every change saves at once and can be undone: before it, the files it may touch (the script's
script.json and taps.json, and the every-script list) are kept as they were, and undo() puts the
last ones back. Captures and deleting a picture from the library aren't undone (they move image
files; Delete asks first).
"""
import flow_data
import script_store
from app_config import EVERY_FILE, SPOTS_FILE
from script_store import ACTIONS, STEP_OPTIONS

WHEN = ("tap", "top", "other", "spot")   # what a step does when seen (one choice per step)
WHEN_TEXT = {"tap": "Tap it", "top": "Tap the highest one",
             "other": "Tap another button…", "spot": "Tap a fixed spot…"}
EXTRA_OPTIONS = {"spot": "Tap an empty spot first", "quest": "It's the new-quest button"}
UNDO_DEPTH = 30
SIDE_MIN = 0.05   # share of a step's next presses a side path needs to be listed


def pretty(name):
    """'quest new' from 01_quest_new: an old-style number prefix isn't part of the name."""
    return script_store.NUMBERED.sub("", name).replace("_", " ").strip() or name


class CustomizeModel:
    def __init__(self, script):
        self.script = script
        self.undo_stack = []      # [(what, {path: text or None})]
        self._view = None

    # ---------- reading ----------
    def files(self):
        folder = script_store.script_dir(self.script)
        return [folder / script_store.SCRIPT_FILE, folder / SPOTS_FILE, EVERY_FILE]

    def view(self, fresh=False):
        """Everything the window shows (cached until a change, or fresh=True):
        {"script", "steps": [step], "builtins": [entry], "markers": [entry], "every": [entry],
         "counter": step key or None, "learned": bool, "can_undo": bool}
        step = {"key", "title", "looks": [entry], "pressed": n, "never": bool, "counter": bool,
                "when": WHEN key, "target": text for other / spot, "options": {"spot", "quest"}}
        entry = flow_data.describe_library's dict (id, name, home, img, ref, ...)."""
        if self._view is not None and not fresh:
            return self._view
        m = flow_data.flow_model(self.script)
        opts = script_store.step_options(self.script)
        spots = flow_data.load_spots(self.script)
        counter = script_store.counter_step(self.script)
        steps = []
        for key in m["priority"]:
            looks = m["groups"][key]
            pressed = m["pressed"].get(key, 0)
            when, target = self._when(key, looks, opts.get(key, set()), spots)
            steps.append({"key": key, "title": pretty(looks[0]["name"]), "looks": looks,
                          "pressed": pressed, "never": m["learned"] and not pressed,
                          "counter": key == counter, "when": when, "target": target,
                          "options": opts.get(key, set()) & set(EXTRA_OPTIONS)})
        self._view = {"script": self.script, "steps": steps, "counter": counter,
                      "builtins": [{"id": aid, "name": name, "about": about,
                                    "on": any(a["id"] == aid for a in m["actions"])}
                                   for aid, (name, about) in ACTIONS.items()],
                      "markers": m["markers"], "every": self.every_entries(),
                      "learned": m["learned"], "can_undo": bool(self.undo_stack),
                      "flow": m}
        return self._view

    @staticmethod
    def _when(key, looks, opts, spots):
        presses = [b.get("press") for b in looks if b.get("press")]
        if any("image" in p for p in presses):
            p = next(p for p in presses if "image" in p)
            return "other", pretty(flow_data.describe_target(p))
        if presses:
            return "spot", flow_data.describe_target(presses[0])
        if key in spots:
            return "spot", flow_data.describe_target({"spot": spots[key]})
        if "top" in opts:
            return "top", ""
        return "tap", ""

    def every_entries(self):
        every = set(script_store.every_script_ids())
        return [b for b in flow_data.describe_library(self.script)
                if b["id"] in every and not b["action"]]

    def step(self, key):
        return next((s for s in self.view()["steps"] if s["key"] == key), None)

    def users(self, button_id):
        """The scripts that use a library picture (and "every script")."""
        out = [s for s in script_store.list_scripts() if button_id in script_store.used_ids(s)]
        if button_id in script_store.every_script_ids():
            out.append("every script")
        return out

    def addable(self, search=""):
        """Library pictures this script doesn't use, for the Add button picker: entries with
        "used_in" (the scripts that use each)."""
        word = search.strip().lower()
        used = {s: set(script_store.used_ids(s)) for s in script_store.list_scripts()}
        out = []
        for b in flow_data.describe_library(self.script):
            if b["used"] or b["action"] or b["marker"]:
                continue
            if word and word not in b["name"].lower() and word not in b["home"].lower():
                continue
            out.append({**b, "used_in": [s for s, ids in used.items() if b["id"] in ids]})
        return sorted(out, key=lambda b: (not b["used_in"], b["name"].lower(), b["home"]))

    def usual_order(self):
        """The view-only Usual order: {"runs": n presses of the first step, "chain": [{"key",
        "title", "look", "share"}] (share: of the previous step's next presses), "loop": share
        back to the first step, "side": [{"title", "after", "share", "look"}], "never":
        [titles]} - empty chain until the script has run."""
        v = self.view()
        m = v["flow"]
        by_key = {s["key"]: s for s in v["steps"]}
        pairs = m["pairs"]
        out = lambda a: sum(n for (p, _), n in pairs.items() if p == a)
        share = lambda a, b: pairs.get((a, b), 0) / out(a) if out(a) else 0.0
        order = [k for k in m["order"] if m["pressed"].get(k)]
        chain, placed = [], set()
        for i, key in enumerate(order):
            if key not in by_key:
                continue
            if chain and share(chain[-1]["key"], key) < 0.5:
                break
            chain.append({"key": key, "title": by_key[key]["title"],
                          "look": by_key[key]["looks"][0],
                          "share": share(chain[-1]["key"], key) if chain else None})
            placed.add(key)
        loop = share(chain[-1]["key"], chain[0]["key"]) if len(chain) > 1 else 0.0
        on_chain = {(chain[i]["key"], chain[i + 1]["key"]) for i in range(len(chain) - 1)}
        if len(chain) > 1:
            on_chain.add((chain[-1]["key"], chain[0]["key"]))
        side = []
        for (a, b), n in sorted(pairs.items(), key=lambda kv: -kv[1]):
            if (a, b) in on_chain or a not in by_key or b not in by_key:
                continue
            s = share(a, b)
            if s >= SIDE_MIN and b not in placed:
                side.append({"title": by_key[b]["title"], "after": by_key[a]["title"],
                             "share": s, "look": by_key[b]["looks"][0]})
                placed.add(b)
        never = [s["title"] for s in v["steps"] if s["never"]]
        first = chain[0]["key"] if chain else None
        return {"runs": m["pressed"].get(first, 0) if first else 0, "chain": chain,
                "loop": loop, "side": side[:6], "never": never}

    # ---------- undo ----------
    def _keep(self, what):
        snap = {}
        for f in self.files():
            try:
                snap[f] = f.read_text(encoding="utf-8")
            except OSError:
                snap[f] = None
        self.undo_stack.append((what, snap))
        del self.undo_stack[:-UNDO_DEPTH]

    def _changed(self, what):
        self._view = None
        return what

    def undo(self):
        """Put back what the last change touched. Its description, or None."""
        if not self.undo_stack:
            return None
        what, snap = self.undo_stack.pop()
        for f, text in snap.items():
            if text is None:
                f.unlink(missing_ok=True)
            else:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(text, encoding="utf-8")
        self._view = None
        return what

    # ---------- changes (each saves at once; returns a line for the log / Undo toast) ----------
    def move_step(self, key, index):
        order = [s["key"] for s in self.view()["steps"]]
        if key not in order:
            return None
        index = max(0, min(index, len(order) - 1))
        if order.index(key) == index:
            return None
        self._keep("order")
        order.remove(key)
        order.insert(index, key)
        script_store.set_priority_order(self.script, order)
        return self._changed(f"{self.step_title(key)} moved to {index + 1}")

    def reset_order(self):
        self._keep("order")
        script_store.set_priority_order(self.script, [])
        return self._changed("Steps back in the default order")

    def step_title(self, key):
        s = self.step(key)
        return s["title"] if s else pretty(key)

    def set_when(self, key, when, target=None):
        """when: a WHEN key. target: for "other" a button id, for "spot" (x, y) fractions."""
        s = self.step(key)
        if not s or when not in WHEN:
            return None
        self._keep("when seen")
        names = [b["name"] for b in s["looks"]]
        for n in names:
            flow_data.set_press_target(self.script, n, None)
        self._drop_spot(key)
        script_store.set_step_option(self.script, key, "top", when == "top")
        if when == "other" and target:
            for n in names:
                flow_data.set_press_target(self.script, n, {"image": target})
        elif when == "spot" and target:
            for n in names:
                flow_data.set_press_target(self.script, n, {"spot": tuple(target)})
        label = WHEN_TEXT[when].rstrip("…")
        if when == "other" and target:
            label = f"Tap {pretty(target.rsplit('/', 1)[-1])}"
        elif when == "spot" and target:
            label = f"Tap {flow_data.describe_target({'spot': tuple(target)})}"
        return self._changed(f"{s['title']}: {label}")

    def _drop_spot(self, key):
        """A fixed spot kept in the script's own taps.json (older scripts) goes with the new
        choice. (One in buttons/taps.json is shared by every script and left alone.)"""
        import json
        f = script_store.script_dir(self.script) / SPOTS_FILE
        try:
            spots = json.loads(f.read_text())
        except (OSError, ValueError):
            return
        if isinstance(spots, dict) and key in spots:
            spots.pop(key)
            f.write_text(json.dumps(spots, indent=2))

    def set_option(self, key, option, on):
        if option not in EXTRA_OPTIONS or not self.step(key):
            return None
        self._keep(option)
        script_store.set_step_option(self.script, key, option, on)
        return self._changed(f"{self.step_title(key)}: {EXTRA_OPTIONS[option]} "
                             f"{'on' if on else 'off'}")

    def set_counter(self, key):
        """The step that counts a run (None: only results screens, with the mod). A step on
        the results screen counts its visit; a step that starts a run (Go) is the fallback."""
        self._keep("run counter")
        script_store.set_counter_step(self.script, key)
        return self._changed(f"Runs: one results screen, or {self.step_title(key)} pressed"
                             if key else "Runs: results screens only (needs the mod)")

    def add(self, button_id, step=None):
        """Pick a library picture into this script: a step of its own (at the bottom), or a
        look of `step`."""
        self._keep("add")
        script_store.freeze_use(self.script)
        name = button_id.split("/", 1)[1]
        if step:
            script_store.set_step(self.script, name, step)
        script_store.set_used(self.script, button_id, True)
        return self._changed(f"Added {pretty(name)}" + (f" to {self.step_title(step)}"
                                                         if step else ""))

    def picked(self, home, name, step=None):
        """A picture just captured / loaded into `home` as `name`: pick it in (see add)."""
        return self.add(f"{home}/{name}", step)

    def move_look(self, name, to_step):
        """Move a look into another step (as a variant), or None: a step of its own."""
        self._keep("move")
        script_store.set_step(self.script, name, to_step or name)
        return self._changed(f"{pretty(name)} moved to " + (self.step_title(to_step) if to_step
                                                             else "a step of its own"))

    def remove_look(self, button_id):
        self._keep("remove")
        script_store.set_used(self.script, button_id, False)
        return self._changed(f"Removed {pretty(button_id.split('/', 1)[1])}")

    def remove_step(self, key):
        s = self.step(key)
        if not s:
            return None
        self._keep("remove step")
        for b in s["looks"]:
            script_store.set_used(self.script, b["id"], False)
        return self._changed(f"Removed step {s['title']}")

    def set_builtin(self, action_id, on):
        self._keep("built-in")
        script_store.set_used(self.script, action_id, on)
        return self._changed(f"{ACTIONS[action_id][0]} {'on' if on else 'off'}")

    def set_every(self, button_id, on):
        """Press a picture in every script (it leaves this script's own steps), or stop."""
        self._keep("every script")
        script_store.set_every_script(button_id, on)
        if on and button_id in script_store.used_ids(self.script):
            script_store.set_used(self.script, button_id, False)
        name = pretty(button_id.split("/", 1)[1])
        return self._changed(f"{name} is {'now' if on else 'no longer'} pressed in every script")

    def delete_picture(self, b):
        """Take a picture out of every script and the library (moved to _old). Not undoable."""
        for s in self.users(b["id"]):
            if s == "every script":
                script_store.set_every_script(b["id"], False)
            else:
                script_store.set_used(s, b["id"], False)
        script_store.remove_image(b["home"], b["name"])
        self.undo_stack.clear()
        return self._changed(f"Deleted {b['name']} (moved to {b['home']}/_old)")

    def next_look_name(self, key):
        """A free name for another look of a step: <first look>_2, _3 ..."""
        names = {b["name"] for b in flow_data.describe_library(self.script)}
        base = self.step(key)["looks"][0]["name"]
        n = 2
        while f"{base}_{n}" in names:
            n += 1
        return f"{base}_{n}"


__all__ = ["CustomizeModel", "WHEN", "WHEN_TEXT", "EXTRA_OPTIONS", "pretty"]
