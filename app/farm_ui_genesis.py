"""The Genesis and Ex Genesis pages: unit / chapter pickers, stage counts, and starting,
pausing and stopping the Genesis farms.
"""

import json
import re
import threading
import time
import tkinter as tk

import app_config
from texts import t
from ui_theme import BLUE, ELEMENT_COLORS, FG, FIELD, FONT, MUTED, PANEL, RED, TILE


class GenesisPage:
    def build_genesis(self):
        """Hard: pick units, skip-ticket the Genesis Hard stages that drop their shards; the
        number box next to a unit is how many of its stages to farm. Extra: pick chapters and
        skip-ticket all their Extra stages."""
        self.genesis_worker = None
        self.genesis_stop = threading.Event()
        self.genesis_pause = threading.Event()
        self.genesis_keys_prev = (False, False)   # F8, F9 last poll
        self.genesis_solo = tk.BooleanVar(value=False)
        self.box_solo = tk.BooleanVar(value=False)   # Box events: Solo stages only, every event
        self.box_solo_events = set()   # ... or just these events (each event's own tick)
        self.box_solo_vars = {}
        self.box_order = []   # Box events: the player's clearing order ([] = the developer's)
        self.genesis_mode = "hard"
        self.genesis_name = "Genesis farm"
        self.genesis_data, self.genesis_vars, self.genesis_counts = {}, {}, {}
        self.genesis_spins, self.genesis_info = {}, {}
        for mode, (_, file, _) in self.GENESIS_MODES.items():
            try:
                data = json.loads(app_config.RES_DIR.joinpath(file).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            if mode == "extra":   # one pick per chapter, newest first ("ALL" is for the command line)
                data = dict(sorted(((k, v) for k, v in data.items() if k.startswith("ch")),
                                   key=lambda kv: -int(kv[0][2:])))
            self.genesis_data[mode] = data
            self.genesis_vars[mode], self.genesis_counts[mode] = {}, {}
            self.genesis_spins[mode] = {}
        import genesis_farm   # the Genesis units are tiles on the Box events tab (farm_ui_box)
        self.genesis_owners = genesis_farm.shared_owners(self.genesis_data["hard"])
        self.genesis_star = {}
        self.ex_list(self.page_card(self.pages["ex"], "Ex Genesis farm - chapters (Extra)",
                                    key="ex.title"))

    @staticmethod
    def chapter_title(name):
        """'Chapter 8, Part 2: Pride Illuminates the World' from the game's chapter name."""
        head = re.match(r"\s*(Final Chapter|Chapter\s*\d+)", name)
        title = re.search(r'"([^"]+)"', name)
        part = re.search(r"\((?:Part\s*)?(One|Two|Three|\d)\)", name)
        num = {"One": "1", "Two": "2", "Three": "3"}.get(part.group(1), part.group(1)) if part else None
        h = head.group(1) if head else ""
        t = title.group(1) if title else re.sub(r"\(.*?\)", "", name[len(h):]).strip(' :"')
        return (f"{h}, Part {num}: {t}" if num else f"{h}: {t}") if h else name

    def chapter_units(self, chapter):
        """The units whose shards drop in a chapter's Hard stages."""
        return sorted({u for u, d in self.genesis_data["hard"].items()
                       for st in d["stages"] if st["chapter"] == chapter}, key=str.lower)

    def ex_list(self, frame):
        mode, data = "extra", self.genesis_data["extra"]
        self.label(frame, "Tick chapters to skip all their Extra stages. Each has 1 attempt a day "
                          "(1 skip ticket); clear a stage by hand once before it can be skipped. "
                          "On the right: the units farmed in that chapter's Hard stages.",
                   size=9, color=MUTED, wraplength=520, justify="left",
                   key="ex.help").pack(anchor="w")
        grid = tk.Frame(frame, bg=PANEL)
        grid.pack(fill="x", pady=(8, 4))
        for i, key in enumerate(data):
            var = tk.BooleanVar(value=False)
            tk.Checkbutton(grid, text=self.chapter_title(data[key].get("name", key)),
                           variable=var, command=self.genesis_changed, bg=PANEL, fg=FG,
                           activebackground=PANEL, activeforeground=FG, selectcolor=FIELD,
                           highlightthickness=0, bd=0, font=(FONT, 10), anchor="w").grid(
                row=i, column=0, sticky="w", pady=1)
            units = self.chapter_units(int(key[2:]))
            self.label(grid, ", ".join(units), size=9, color=MUTED, anchor="w", key=False).grid(
                row=i, column=1, sticky="w", padx=(16, 0))
            self.genesis_vars[mode][key] = var
        grid.columnconfigure(1, weight=1)
        if not data:
            self.label(grid, "genesis_extra.json not found", color=RED).grid(row=0, column=0)
        row = tk.Frame(frame, bg=PANEL)
        row.pack(fill="x", pady=(8, 0))
        self.small_button(row, "Tick all", lambda: self.genesis_tick_all("extra")).pack(side="left")
        self.genesis_info["extra"] = self.label(row, "", size=9, color=MUTED)
        self.genesis_info["extra"].pack(side="left", padx=10)
        # this run's elemental Soul Shards, counted up as each stage finishes
        tally = tk.Frame(frame, bg=PANEL)
        tally.pack(fill="x", pady=(10, 0))
        self.label(tally, "Elemental shards this run", size=9, color=MUTED).pack(side="left")
        self.element_labels = {}
        for el in ("Fire", "Water", "Thunder", "Wind", "Light", "Dark"):
            lab = self.label(tally, f"{el} 0", size=9, bold=True, color=ELEMENT_COLORS[el])
            lab.pack(side="left", padx=(12, 0))
            self.element_labels[el] = lab

    def show_elemental(self, shards):
        """Ex page tally: shards = {"Fire Soul Shard": 12, ...} (missing = 0)."""
        for el, lab in getattr(self, "element_labels", {}).items():
            lab.config(text=f"{el} {shards.get(f'{el} Soul Shard', 0)}")

    def genesis_tick_all(self, mode):
        """Tick every pick, or untick them all if they're all ticked already."""
        vars_ = self.genesis_vars[mode].values()
        on = not all(v.get() for v in vars_)
        for var in vars_:
            var.set(on)
        self.genesis_changed()

    def genesis_selected(self, mode=None):
        return [k for k, v in self.genesis_vars[mode or self.genesis_mode].items() if v.get()]

    def genesis_shared_only(self, unit):
        """A unit whose every Hard stage is shared (it keeps them with Solo stages only)."""
        return all(len(self.genesis_owners[st["stage"]]) > 1
                   for st in self.genesis_data["hard"][unit]["stages"])

    def genesis_solo_on(self, mode=None):
        return (mode or self.genesis_mode) == "hard" and self.genesis_solo.get()

    def genesis_stage_total(self, mode, key):
        """How many stages a pick has (with Solo stages only: without the shared ones)."""
        if not self.genesis_solo_on(mode):
            return len(self.genesis_data[mode][key]["stages"])
        import genesis_farm
        return len(genesis_farm.unit_stages(self.genesis_data[mode], key,
                                            self.genesis_selected(mode), True,
                                            self.genesis_owners))

    def genesis_count_map(self, mode=None):
        """{pick: stages to farm} for every pick (a blank or bad box counts as all of them).
        A box at its most counts as all of the pick's stages, so a count saved while Solo
        stages only is ticked still means "all" when it isn't. Ex chapters: always all."""
        mode = mode or self.genesis_mode
        out = {}
        for k, var in self.genesis_counts[mode].items():
            n = len(self.genesis_data[mode][k]["stages"])
            try:
                v = max(int(var.get()), 1)
                out[k] = n if v >= int(self.genesis_spins[mode][k].cget("to")) else min(v, n)
            except (tk.TclError, ValueError):
                out[k] = n
        return out

    def genesis_stages(self, picks, mode=None):
        import genesis_farm
        mode = mode or self.genesis_mode
        if mode == "box":
            import box_farm
            return [q["title"] for _, q in box_farm.plan(self.live, picks,
                                                         self.genesis_count_map("box"),
                                                         self.box_solo_now())]
        return [s["stage"] for s in genesis_farm.plan(self.genesis_data[mode], picks,
                                                       self.genesis_count_map(mode),
                                                       self.genesis_solo_on(mode))]

    def genesis_changed(self):
        if not all(k in getattr(self, "genesis_info", {}) for k in ("box", "extra")):
            return
        for key, spin in self.genesis_spins["box"].items():   # number boxes only while ticked
            on = self.genesis_vars["box"][key].get()
            total = len(self.box_quests(key)) if on else None
            if on and total and int(spin.cget("to")) != total:   # Solo stages only changes the most
                var = self.genesis_counts["box"][key]
                try:
                    was = int(var.get())
                except (tk.TclError, ValueError):
                    was = total
                full = was >= int(spin.cget("to"))
                spin.config(to=total)
                var.set(total if full else min(was, total))
            tile = self.box_tiles.get(key, {}).get("tile")
            if tile is not None:
                tile.config(highlightbackground=BLUE if on else TILE)
            if on and not spin.winfo_manager():
                spin.pack(side="right")
            elif not on and spin.winfo_manager():
                spin.pack_forget()
        mode = "hard"
        for key, spin in self.genesis_spins[mode].items():   # number boxes only while ticked
            on = self.genesis_vars[mode][key].get()
            total = self.genesis_stage_total(mode, key) if on else None
            if on and int(spin.cget("to")) != total:   # Solo stages only changes the most
                var = self.genesis_counts[mode][key]
                try:
                    was = int(var.get())
                except (tk.TclError, ValueError):
                    was = total
                full = was >= int(spin.cget("to"))
                spin.config(to=total)
                var.set(total if full else min(was, total))
            tile = self.box_tiles.get(("hard", key), {}).get("tile")
            if tile is not None:
                tile.config(highlightbackground=BLUE if on else TILE)
            if on and not spin.winfo_manager():
                spin.pack(side="right")
            elif not on and spin.winfo_manager():
                spin.pack_forget()
        solo = self.genesis_solo.get()
        for key, cb in self.genesis_star.items():
            cb.config(text=key + (" *" if solo else ""))
        bsolo = self.box_solo_set() if hasattr(self, "box_solo_set") else set()
        for key, name in getattr(self, "box_star", {}).items():   # in an event with Solo on
            star = any(q["event"] in bsolo for q in self.box_units.get(key, []))
            name.config(text=key + (" *" if star else ""))
        bnote = getattr(self, "box_star_note", None)
        if bnote is not None:
            if bsolo and not bnote.winfo_manager():
                bnote.pack(anchor="e", before=self.box_body)
            elif not bsolo and bnote.winfo_manager():
                bnote.pack_forget()
        note = getattr(self, "genesis_star_note", None)
        if note is not None:
            try:
                if solo and not note.winfo_manager():
                    note.pack(side="right", padx=(0, 8))
                elif not solo and note.winfo_manager():
                    note.pack_forget()
            except tk.TclError:
                pass
        picks, gpicks = self.genesis_selected("box"), self.genesis_selected("hard")
        quests = self.genesis_stages(picks, "box")
        stages = self.genesis_stages(gpicks, "hard")
        events = sum(1 for eid in self.live.get("events", {})
                     if any(q["event"] == eid for u in picks for q in self.box_quests(u)))
        self.genesis_info["box"].config(
            text=t("box.ticked", "{n} quest{s} ticked in {e} event{es} - each event runs on "
                   "its own, one after another", n=len(quests), s="" if len(quests) == 1 else "s",
                   e=events, es="" if events == 1 else "s")
            if picks else t("box.none_ticked", "Nothing ticked yet"))
        if "hard" in self.genesis_info:
            self.genesis_info["hard"].config(
                text=t("box.genesis_ticked", "{n} stages · {skips} skips - farmed after the box "
                       "events, chapter by chapter", n=len(stages), skips=len(stages) * 3)
                if gpicks else t("box.none_ticked", "Nothing ticked yet"))
        self.set_badge("box", len(picks) + len(gpicks))
        picks = self.genesis_selected("extra")
        stages = self.genesis_stages(picks, "extra")
        self.genesis_info["extra"].config(text=f"{len(stages)} stages · {len(stages)} skips"
                                          if picks else "Nothing ticked yet")
        self.set_badge("ex", len(picks))
        if getattr(self, "box_tiles", None):
            self.box_counts_refresh()   # Solo stages only changes the Genesis tiles' counts
        self.update_buttons()

    def genesis_running(self):
        worker = getattr(self, "genesis_worker", None)
        return worker is not None and worker.is_alive()

    def genesis_go(self, mode=None):
        mode = mode or self.genesis_mode
        picks = self.genesis_selected(mode)
        if mode == "box":
            return self.box_go()
        if not picks or self.running() or self.genesis_running():
            return
        self.genesis_mode = mode
        self.save_settings()
        stages = self.genesis_stages(picks, mode)
        counts = self.genesis_count_map(mode)
        name = {"hard": "Genesis farm", "extra": "Ex Genesis farm", "box": "Box farm"}[mode]
        self.genesis_stop, self.genesis_pause = threading.Event(), threading.Event()
        leaves, solo = self.leaf_settings(), self.genesis_solo_on(mode)
        self.genesis_name = name
        self.last_shards = {}   # this run's shards, for the notification at the end
        self.set_state(name, f"{', '.join(picks)} -> {len(stages)} stages")
        self.log(f"--- {name}: {', '.join(picks)} ---", "muted")
        if mode == "extra":
            self.show_elemental({})

        def job():
            try:
                import genesis_farm
                if mode == "box":
                    reason = self.box_farm_job(picks, counts).run(picks, counts)
                    self.q.put(("gdone", reason))
                    return
                reason = genesis_farm.GenesisFarm(
                    log=lambda m, tag=None: self.q.put(("log", m, tag)), stop=self.genesis_stop, mode=mode,
                    pause=self.genesis_pause, leaves=leaves,
                    status=lambda t: self.q.put(("gstatus", t)),
                    on_shards=lambda s: self.q.put(("gshards", s))).run(picks, counts, solo)
            except Exception as e:
                saved = app_config.log_error(name)
                reason = f"{name} error: {e!r}"
                self.q.put(("log", reason + (f" (details saved in {saved})" if saved else ""),
                            "bad"))
            self.q.put(("gdone", reason))

        self.genesis_worker = threading.Thread(target=job, daemon=True)
        self.genesis_worker.start()
        self.update_buttons()

    def genesis_halt(self):
        if self.genesis_running():
            self.genesis_pause.clear()
            self.genesis_stop.set()
            self.set_state("Stopping...")

    def genesis_toggle_pause(self):
        if not self.genesis_running():
            return
        if self.genesis_pause.is_set():
            self.genesis_pause.clear()
            self.log(f"{time.strftime('%H:%M:%S')} RESUME")
        else:
            self.genesis_pause.set()
            self.log(f"{time.strftime('%H:%M:%S')} PAUSE - the farm stops after the stage it's on",
                     "warn")
            self.set_state("Pausing...", "Finishing the stage it's on, then it waits")
        self.update_buttons()

    def leaf_settings(self):
        """The AP refill row as genesis_farm.leaf_settings (blank / 0 = no limit)."""
        import genesis_farm
        out = genesis_farm.leaf_settings(self.leaf_per.get(), self.leaf_most.get(),
                                         self.leaf_floor.get())
        self.leaf_per.set(str(out["per"]))
        self.leaf_most.set(str(out["most"] or ""))
        self.leaf_floor.set(str(out["floor"] or ""))
        return out
