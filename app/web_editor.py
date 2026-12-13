"""The script editor (Customize) of the 2.2 window (Api mixes this in). customize_model does the
work and saves at once, with Undo; this turns its views into plain JSON for the page and runs
the parts that need the game (capture, a fixed spot, Check on screen) on their own thread.
"""
import os
import threading

import app_config
import customize_model
import flow_data
import script_store
from customize_model import WHEN_TEXT, EXTRA_OPTIONS

WHEN_ABOUT = {"tap": "the usual", "top": "when it shows more than once",
              "other": "e.g. OK on a popup", "spot": "a place, not the picture"}
BAD_NAME = set('\\/:*?"<>|')
SIDE = 0.05   # a next step under this share isn't listed


class EditorMixin:
    # ----- shared -----
    def _cz(self, script):
        models = self.__dict__.setdefault("_czm", {})
        if script not in models:
            models[script] = customize_model.CustomizeModel(script)
        return models[script]

    def _cz_pic(self, b, size=160):
        from api import png_url
        cache = self.__dict__.setdefault("_czpics", {})
        key = (b["id"], size)
        if key not in cache:
            cache[key] = png_url(b.get("img"), size)
        return cache[key]

    def _cz_fresh_pics(self):
        self.__dict__["_czpics"] = {}
        self._lib = None   # the Scripts page's copy of the library too

    def _cz_script(self, script):
        names = script_store.list_scripts()
        return script if script in names else (self._s.get("script") if self._s.get("script") in
                                                names else app_config.DEFAULT_SCRIPT)

    def _cz_dialog(self, kind, **kw):
        """The window's own file dialog: a list of paths, [] if cancelled, None without a window."""
        if self._window is None:
            return None
        import webview
        fd = getattr(webview, "FileDialog", None)
        k = {"open": fd.OPEN if fd else webview.OPEN_DIALOG,
             "save": fd.SAVE if fd else webview.SAVE_DIALOG,
             "folder": fd.FOLDER if fd else webview.FOLDER_DIALOG}[kind]
        r = self._window.create_file_dialog(k, **kw)
        if not r:
            return []
        return list(r) if isinstance(r, (list, tuple)) else [r]

    # ----- the view -----
    def cz_view(self, script=None):
        script = self._cz_script(script)
        m = self._cz(script)
        v = m.view(fresh=True)
        flow = v["flow"]
        pairs, pressed = flow["pairs"], flow["pressed"]
        title = {s["key"]: s["title"] for s in v["steps"]}
        users = {}

        def look(b):
            if b["id"] not in users:
                users[b["id"]] = [u for u in m.users(b["id"]) if u != script]
            return {"id": b["id"], "name": b["name"], "home": b["home"], "pic": self._cz_pic(b),
                    "others": users[b["id"]]}

        def nexts(k):
            out = sum(n for (a, _), n in pairs.items() if a == k)
            nx = sorted(((b, n / out) for (a, b), n in pairs.items() if a == k and out), key=lambda x: -x[1])
            return [[title.get(b, b), round(s * 100)] for b, s in nx if s >= SIDE][:3]

        def after(k):
            ins = [(a, n) for (a, b), n in pairs.items() if b == k]
            return title.get(max(ins, key=lambda x: x[1])[0]) if ins else None

        steps = [{"key": s["key"], "title": s["title"], "pressed": s["pressed"], "never": s["never"],
                  "counter": s["counter"], "when": s["when"], "target": s["target"],
                  "options": sorted(s["options"]), "looks": [look(b) for b in s["looks"]],
                  "next": nexts(s["key"]), "after": after(s["key"])} for s in v["steps"]]
        order = [{"key": k, "title": title[k], "pressed": pressed.get(k, 0), "next": nexts(k)}
                 for k in flow["order"] if k in title]
        badge = flow_data.action_badge("AP refill\nAlch. Drops")
        from api import png_url
        return {"script": script, "steps": steps, "counter": v["counter"], "learned": v["learned"],
                "presses": sum(pressed.values()), "order": order,
                "builtins": [{**b, "pic": png_url(badge, 160)} for b in v["builtins"]],
                "every": [{"id": b["id"], "name": b["name"], "home": b["home"],
                           "pic": self._cz_pic(b)} for b in v["every"]],
                "markers": [{"id": b["id"], "name": b["name"], "home": b["home"],
                             "pic": self._cz_pic(b)} for b in v["markers"]],
                "can_undo": bool(m.undo_stack),
                "undo": m.undo_stack[-1][0] if m.undo_stack else "",
                "custom_order": bool(script_store.priority_order(script)),
                "when": [[k, WHEN_TEXT[k], WHEN_ABOUT[k]] for k in customize_model.WHEN],
                "options": [[k, t] for k, t in EXTRA_OPTIONS.items()],
                "check": self.__dict__.get("_czcheck", {}).get(script),
                "busy": bool(self.__dict__.get("_czbusy")),
                "running": self._runner.busy() and self._runner.name == f"Script: {script}"}

    def cz_library(self, script=None):
        """Every captured picture, by where it lives (Default, this script, the others), for the
        Add a button picker and the Button library."""
        script = self._cz_script(script)
        used = {s: set(script_store.used_ids(s)) for s in script_store.list_scripts()}
        every = set(script_store.every_script_ids())
        homes = {}
        for b in flow_data.describe_library(script):
            if b["action"] or b["marker"]:
                continue
            homes.setdefault(b["home"], []).append(
                {"id": b["id"], "name": b["name"], "here": b["used"], "pic": self._cz_pic(b),
                 "used_in": [s for s, ids in used.items() if b["id"] in ids]
                 + (["every script"] if b["id"] in every else [])})
        first = [app_config.DEFAULT_SCRIPT, script]
        keys = sorted(homes, key=lambda h: (h not in first, first.index(h) if h in first else 0,
                                            h.casefold()))
        return {"script": script, "homes": [{"home": h, "items": sorted(
            homes[h], key=lambda b: b["name"].casefold())} for h in keys]}

    # ----- changes (each saves at once; the answer is the new view + what changed) -----
    def _cz_do(self, script, method, *args):
        script = self._cz_script(script)
        try:
            what = getattr(self._cz(script), method)(*args)
        except Exception as e:
            app_config.log_error(f"Customize {method}")
            return {"error": f"Couldn't change it ({e})"}
        if what:
            self._runner.log(f"{script}: {what}", "info")
        v = self.cz_view(script)
        v["what"] = what or ""
        return v

    def cz_move(self, script, key, index):
        return self._cz_do(script, "move_step", key, int(index))

    def cz_reset_order(self, script):
        return self._cz_do(script, "reset_order")

    def cz_when(self, script, key, when, target=None):
        return self._cz_do(script, "set_when", key, when, target)

    def cz_option(self, script, key, option, on):
        return self._cz_do(script, "set_option", key, option, bool(on))

    def cz_counter(self, script, key=None):
        return self._cz_do(script, "set_counter", key or None)

    def cz_add(self, script, button_id, step=None):
        return self._cz_do(script, "add", button_id, step or None)

    def cz_move_look(self, script, name, to_step=None):
        return self._cz_do(script, "move_look", name, to_step or None)

    def cz_remove_look(self, script, button_id):
        return self._cz_do(script, "remove_look", button_id)

    def cz_remove_step(self, script, key):
        return self._cz_do(script, "remove_step", key)

    def cz_builtin(self, script, action_id, on):
        return self._cz_do(script, "set_builtin", action_id, bool(on))

    def cz_every(self, script, button_id, on):
        return self._cz_do(script, "set_every", button_id, bool(on))

    def cz_undo(self, script):
        script = self._cz_script(script)
        what = self._cz(script).undo()
        if what:
            self._runner.log(f"{script}: undid {what}", "info")
        v = self.cz_view(script)
        v["what"] = f"Undid: {what}" if what else ""
        return v

    def cz_reset_flow(self, script):
        script = self._cz_script(script)
        flow_data.reset_flow(script)
        self._runner.log(f"{script}: the usual order starts learning again", "muted")
        return self.cz_view(script)

    def cz_delete_picture(self, script, button_id):
        """Take a picture out of every script and the library (moved to its folder's _old)."""
        script = self._cz_script(script)
        b = next((b for b in flow_data.describe_library(script) if b["id"] == button_id), None)
        if not b or b["action"]:
            return {"error": "That picture isn't in the library"}
        what = self._cz(script).delete_picture(b)
        self._cz_fresh_pics()
        self._runner.log(what, "muted")
        v = self.cz_view(script)
        v["what"] = what
        return v

    # ----- new pictures -----
    def _cz_name(self, script, name, step):
        """A free name for a new picture (a step's next look, or the name typed): (name, error)."""
        m = self._cz(script)
        if step:
            return m.next_look_name(step), None
        name = str(name or "").strip()
        if not name:
            return None, "Give the new button a name (e.g. go, confirm, try again)"
        if BAD_NAME & set(name) or name.startswith("."):
            return None, 'A name can\'t contain \\ / : * ? " < > |'
        if (script_store.script_dir(script) / f"{name}.png").exists():
            return None, f"{name} is already in this script's folder: pick another name"
        return name, None

    def _cz_after_picture(self, script, home, name, step, replace):
        self._cz_fresh_pics()
        if replace:
            self._runner.log(f"Replaced the picture of {name} ({home})", "good")
            return ""
        what = self._cz(script).picked(home, name, step)
        self._runner.log(f"{script}: {what}", "good")
        return what

    def cz_capture(self, script, name=None, step=None, replace=None):
        """Drag a box on a capture of the game (a window opens): a new step, a look of step, or
        a new picture for replace ("home/name")."""
        script = self._cz_script(script)
        if self.__dict__.get("_czbusy"):
            return {"error": "Finish the capture that's open first"}
        if replace:
            home, name = replace.split("/", 1)
        else:
            home = script
            name, err = self._cz_name(script, name, step)
            if err:
                return {"error": err}
        self._czbusy = True

        def job():
            try:
                script_store.grab(name, home)
                if (script_store.script_dir(home) / f"{name}.png").exists():
                    self._cz_after_picture(script, home, name, step, replace)
            except SystemExit as e:
                self._runner.log(f"Capture: {e}", "warn")
            except Exception as e:
                self._runner.log(f"Capture failed: {e!r}", "bad")
            finally:
                self._czbusy = False
                self._runner.put("cz")
        threading.Thread(target=job, daemon=True).start()
        return {"ok": True}

    def cz_file(self, script, name=None, step=None, replace=None):
        """A picture file as a new step, a look of step, or the new picture of replace."""
        script = self._cz_script(script)
        if replace:
            home, name = replace.split("/", 1)
        else:
            home = script
            name, err = self._cz_name(script, name, step)
            if err:
                return {"error": err}
        try:
            paths = self._cz_dialog("open", file_types=("Images (*.png;*.jpg;*.jpeg;*.webp;*.bmp)",))
        except Exception as e:
            return {"error": f"couldn't open the file dialog ({e})"}
        if paths is None:
            return {"error": "Picking a file needs the TACMonkey window"}
        if not paths:
            return {"cancel": True}
        cv2, np = app_config.cv2, app_config.np
        try:
            img = cv2.imdecode(np.frombuffer(open(paths[0], "rb").read(), "uint8"),
                               cv2.IMREAD_UNCHANGED)
        except OSError:
            img = None
        if img is None:
            return {"error": "Couldn't read that image"}
        try:
            import gamewin
            _, region = gamewin.find_window()
        except Exception:
            region = None
        width = region[2] if region else 2405   # cut at the game's size now (else a usual size)
        script_store.save_image(home, name, img, width)
        what = self._cz_after_picture(script, home, name, step, replace)
        v = self.cz_view(script)
        v["what"] = what or f"New picture for {name}"
        v["added"] = None if replace else (step or script_store.group_key(
            name, script_store.step_map(script)))
        return v

    def cz_spot(self, script, key):
        """Tap a fixed spot: drag a small box on a capture of the game (a window opens)."""
        script = self._cz_script(script)
        if self.__dict__.get("_czbusy"):
            return {"error": "Finish the capture that's open first"}
        self._czbusy = True

        def job():
            try:
                spot = flow_data.pick_spot()
                if spot:
                    what = self._cz(script).set_when(key, "spot", spot)
                    self._runner.log(f"{script}: {what}", "info")
            except SystemExit as e:
                self._runner.log(f"Fixed spot: {e}", "warn")
            except Exception as e:
                self._runner.log(f"Fixed spot failed: {e!r}", "bad")
            finally:
                self._czbusy = False
                self._runner.put("cz")
        threading.Thread(target=job, daemon=True).start()
        return {"ok": True}

    def cz_check(self, script, key):
        """Score this step's pictures on the game's screen now."""
        script = self._cz_script(script)
        step = self._cz(script).step(key)
        if not step:
            return {"error": "No such step"}
        names = {b["name"] for b in step["looks"]}
        checks = self.__dict__.setdefault("_czcheck", {})

        def job():
            import farm
            try:
                (w, h), scores, _action = farm.check(script)
                lines = [{"name": n, "score": round(s, 2), "note": farm.check_note(s, diff)}
                         for n, s, diff in scores if n in names]
                checks[script] = {"key": key, "lines": lines, "size": f"{w}x{h}",
                                  "need": app_config.THRESHOLD}
            except SystemExit as e:
                checks[script] = {"key": key, "error": str(e)}
            except Exception as e:
                checks[script] = {"key": key, "error": f"Check failed: {e!r}"}
            self._runner.put("cz")
        try:
            app_config.THRESHOLD = min(0.99, max(0.5, float(self._s.get("threshold") or 0.85)))
        except (TypeError, ValueError):
            pass
        checks[script] = {"key": key, "busy": True}
        threading.Thread(target=job, daemon=True).start()
        return self.cz_view(script)

    # ----- sharing -----
    def cz_export(self, script):
        import script_share
        script = self._cz_script(script)
        try:
            paths = self._cz_dialog("save", save_filename=f"{script}{script_share.SHARE_EXT}",
                                    file_types=(f"TACMonkey script (*{script_share.SHARE_EXT})",))
        except Exception as e:
            return {"error": f"couldn't open the file dialog ({e})"}
        if paths is None:
            return {"error": "Saving a file needs the TACMonkey window"}
        if not paths:
            return {"cancel": True}
        path = paths[0]
        if not path.lower().endswith(script_share.SHARE_EXT):
            path += script_share.SHARE_EXT
        try:
            count, renamed, missing = script_share.export_script(script, path)
        except (script_share.ShareError, OSError) as e:
            return {"error": str(e)}
        notes = [f"{count} button pictures"]
        if renamed:
            notes.append("renamed (same name in two folders): " +
                         ", ".join(f"{a} -> {b}" for a, b in renamed.items()))
        if missing:
            notes.append("missing on disk, left out: " + ", ".join(missing))
        self._runner.log(f"Exported '{script}' to {os.path.basename(path)}: " + "; ".join(notes), "good")
        return {"ok": True, "file": os.path.basename(path), "notes": notes}

    def cz_import_buttons(self, script=None):
        """Copy buttons and scripts in from another copy of TACMonkey (a folder)."""
        try:
            paths = self._cz_dialog("folder")
        except Exception as e:
            return {"error": f"couldn't open the folder dialog ({e})"}
        if paths is None:
            return {"error": "Picking a folder needs the TACMonkey window"}
        if not paths:
            return {"cancel": True}
        images, scripts, skipped = script_store.import_buttons(paths[0])
        if not images and not scripts:
            return {"error": f"Everything there is already here ({skipped} files)" if skipped else
                    "No button pictures there: pick the folder that holds buttons and/or scripts"}
        self._cz_fresh_pics()
        self._runner.log(f"Imported {images} button pictures ({', '.join(scripts)})"
                         + (f", kept {skipped} files that were already here" if skipped else ""),
                         "good")
        v = self.cz_view(script)
        v["what"] = f"Imported {images} button pictures"
        return v


__all__ = ["EditorMixin"]
