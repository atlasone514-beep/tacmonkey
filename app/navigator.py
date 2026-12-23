"""Find the way around the game's menus: which screen is showing, and how to get to another.

The map is screen_map.json (data/screen_map.json in the repository): each screen has a marker (a
piece of an on-screen object's path that shows only there), "open" (the buttons to press from
home, in order) and "back" (the button that leaves it). The Event and Genesis screens the farms
use are added below (ROUTES), with the same fields.

go(target) works from any screen it knows: it presses Back (closing known popups on the way)
until it's on the target's route - home at the latest - then presses the route's buttons. A farm
can be stopped anywhere, or the game left on any menu, and the next job still finds its way.
Nothing is bought, claimed or started: only Back and menu buttons are pressed.
"""
import json
import time

import app_config
import engine
import flow as F

MAP_FILES = (app_config.RES_DIR / "screen_map.json",
             app_config.RES_DIR.parent / "data" / "screen_map.json")   # run from source

# the screens the farms need, on top of what the menu walk recorded; "parent" is the screen
# its Back goes to. Steps are path ends to press ("@x,y" = a spot, for screens without names).
QUEST = "HomeBG/HomeBGUI/CanvasBoundsPanel/quest/event"
ARCHIVE_BOSS_TAB = "EventQuestLibrary(Clone)/CanvasBoundsPanel/window/tab/tab_event4"
# home's Shop button: another object while the Bazaar is in business (a step's "|" = either)
SHOP = ("HomeBG/HomeBGUI/CanvasBoundsPanel/shop/normalshop|"
        "HomeBG/HomeBGUI/CanvasBoundsPanel/shop/guerrillashop2/button")
ROUTES = {
    "title": {"marker": "SRPG_TITLE", "open": None, "back": None,
              "forward": "SRPG_TITLE/2D/CanvasBoundsPanel/UI/Play", "parent": "home"},
    "event list": {"marker": "EventQuestSelector/CanvasBoundsPanel/ChapterList/Bottom/back",
                   "open": [QUEST, "QuestList/default/button2/image",
                            "QuestList/event/button2/image"],
                   "back": "EventQuestSelector/CanvasBoundsPanel/ChapterList/Bottom/back",
                   "parent": "quests: event"},
    "event quests": {"marker": "EventQuestSelector/CanvasBoundsPanel/QuestList/Bottom/back",
                     "open": None,   # an event is opened by the farm (by its id)
                     "back": "QuestList/Bottom/back/back", "parent": "event list"},
    # Boss Battle Quest (Quest > Event > first banner): the box events. Its list's Back goes
    # straight home; each event's page has QUEST (a Normal / Hard map), the boss battles and
    # Event Summon (the box). Events in the list are named by their banner (quest_ev_Advance_x).
    "boss battle list": {"marker": "AdvanceQuestSelector",
                         "open": [QUEST, "QuestList/default/button2/image",
                                  "QuestList/event/button1/image"],
                         "back": "AdvanceQuestSelector(Clone)/Button/back", "parent": "home"},
    "boss battle event": {"marker": "AdvanceQuestEventTop", "open": None,
                          "back": "AdvanceQuestEventTop(Clone)/Button/left/back",
                          "parent": "boss battle list"},
    "boss battle map": {"marker": "AdvanceQuestEventMap", "open": None,
                        "back": "AdvanceQuestEventMap(Clone)/Button/left/back",
                        "parent": "boss battle event"},
    # Event Archives (Quest > Event > 4th button): past events, unlocked for a while (a free
    # unlock or gems - the farm never unlocks). It always opens on Encounter Event, so the route
    # ends on the Boss Battle Quest tab; its events open the same page / map as the list above.
    "archive": {"marker": "EventQuestLibrary",
                "open": [QUEST, "QuestList/default/button2/image",
                         "QuestList/event/button4/image", ARCHIVE_BOSS_TAB],
                "back": "EventQuestLibrary(Clone)/CanvasBoundsPanel/window/button/back",
                "parent": "home"},
    "genesis list": {"marker": "GenesisQuestSelector",
                     "open": [QUEST, "QuestList/default/button1/image",
                              "QuestList/story/list/viewport/content/button3/image"],
                     "back": "GenesisQuestSelector(Clone)/Button/back", "parent": "quests: story"},
    "genesis chapter": {"marker": "GenesisQuestEventTop", "open": None,
                        "back": "GenesisQuestEventTop(Clone)/Button/left/back",
                        "parent": "genesis list"},
    "genesis map": {"marker": "GenesisQuestEventMap", "open": None,
                    "back": "GenesisQuestEventMap(Clone)/Button/left/back",
                    "parent": "genesis chapter"},
    "team": {"marker": "PartyEditor2", "open": None, "back": "@0.062,0.941", "parent": None},
    # Shop > Coin Exchange Shop (1.9.1): the list of coin shops. Home's Shop asks "Convert Zeni
    # items to Zeni?" every time - a known dialog, answered Cancel on the way.
    "shop": {"open": [SHOP]},
    # while the Bazaar is in business, Shop opens with the Bazaar's window on top (DIALOGS)
    "coin shops": {"marker": "EventShopWindow",
                   "open": [SHOP, "ShopMenu(Clone)/shop_coin"],
                   "back": "EventShopWindow/window/Bottom/back", "parent": "home"},
}

# screens no route knows, met on the way (1.9.2): a results screen is left by its End Quest
# (or the steps before it), a battle is waited out, a loading screen given a while
RESULT_WINDOW = "/BattleResult(Clone)/"


def battle_on(els):
    """A battle is being played. 2.7.3: not one that's only still loaded behind the team screen,
    where Try Again! leaves it (it was waited out for 15 minutes, 2026-12-23)."""
    return any("BattleUI" in e["path"] and RESULT_WINDOW not in e["path"] for e in els) and \
        not any(e.get("top") and "PartyEditor2" in e["path"] for e in els)


RESULT_LEAVE = ("/CloseMissionDetail", "/expskip", "/btn_owaru")
BATTLE_WAIT = 15 * 60
LOADING_WAIT = 30
UNKNOWN_TRIES = 6
# the header's round button: Home on most screens - for a screen whose Back stopped working
# (the coin shops ignored 48 Backs in a row on 2026-12-15; Home took the game home at once)
HOME_ICON = "PlayerStatus/option_back/back"
DEAD_BACKS = 3

# dialogs on top of the map's: (marker, the button that closes it without doing anything)
DIALOGS = {
    "Bazaar": {"marker": "GuerrillaShopBuyWindow",
               "safe": "GuerrillaShopBuyWindow(Clone)/CanvasBoundsPanel/window/btn_close"},
}


def load_map():
    for f in MAP_FILES:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            break
        except (OSError, ValueError):
            continue
    else:
        d = {"screens": {}, "dialogs": {}}
    screens = {k: dict(v) for k, v in d.get("screens", {}).items()}
    for k, v in ROUTES.items():
        screens[k] = {**screens.get(k, {}), **v}
    return screens, {**d.get("dialogs", {}), **DIALOGS}


class Navigator:
    """Uses a farm object for the mod (GenesisFarm / BoxFarm: elements, press, tap, sleep,
    wait_for, dismiss_popup)."""

    def __init__(self, f, log=None):
        self.f = f
        self.log = log or (lambda m: None)
        self.screens, self.dialogs = load_map()
        self.spots = {}   # route step -> where its button ended up the last time it was pressed
        self.off_since = {}   # route step -> since when it's been held still somewhere else

    # ---------- where am I ----------
    def where(self, els=None):
        """The screen showing (the most specific one whose marker is on screen), or None."""
        els = els if els is not None else self.f.elements()
        paths = " ".join(e["path"] for e in els if e.get("top"))
        if not paths:
            paths = " ".join(e["path"] for e in els)
        hits = [k for k, s in self.screens.items() if s.get("marker") and s["marker"] in paths]
        if not hits:
            return None
        # deeper screens first: the longest route, then the longest marker
        depth = lambda k: (len(self.route(k) or []) if self.route(k) is not None else 9,
                           len(self.screens[k]["marker"]))
        return max(hits, key=depth)

    def route(self, screen):
        s = self.screens.get(screen) or {}
        if s.get("open") is not None:
            return list(s["open"])
        parent = s.get("parent")
        if parent and parent != screen:
            up = self.route(parent)
            return None if up is None else up + [f"<{screen}>"]
        return [] if screen == "home" else None

    def dialog(self, els):
        """(name, safe button) of a known dialog on top, or None."""
        for name, d in self.dialogs.items():
            if any(d["marker"] in e["path"] for e in els if e.get("top")):
                btn = next((e for e in els if e.get("top") and e.get("on")
                            and e["path"].endswith(d["safe"])), None)
                return name, btn
        return None

    # ---------- moving ----------
    def press_step(self, step, els=None):
        """Press a route step: a path end, or "@x,y" (a spot). True if pressed."""
        if step.startswith("@"):
            x, y = (float(v) for v in step[1:].split(","))
            self.f.tap((x, y))
            return True
        if els is None:
            # a screen sliding in moves (and grows) its buttons, and some wait a moment before
            # they move: press once it has held still - where it was the last time, if it was
            # pressed before (for a while somewhere else: the layout changed, take that)
            if not self.find_step(step):
                return False
            btn = self.find_step(step, self.f.settled(3.0))
            if not btn:
                return False
            known = self.spots.get(step)
            if known and (abs(btn["x"] - known[0]) > 0.01 or abs(btn["y"] - known[1]) > 0.01):
                since = self.off_since.setdefault(step, time.time())
                if time.time() - since < 2.0:
                    return False
            self.off_since.pop(step, None)
        else:
            btn = self.find_step(step, els)
        if not btn:
            return False
        self.f.press(btn, step)
        self.pressed = (step, btn["x"], btn["y"])
        return True

    def took(self):
        """The last route press worked: remember where its button was."""
        step, x, y = getattr(self, "pressed", (None, 0, 0))
        if step:
            self.spots[step] = (x, y)

    def find_step(self, step, els=None):
        els = els if els is not None else self.f.elements()
        ends = tuple(step.split("|"))
        return next((e for e in els if e.get("top") and e.get("on") and e["path"].endswith(ends)),
                    None)

    def moved_on(self, here, timeout=4.0):
        """After a press on screen `here`: wait until another screen (or a dialog) shows, then
        a moment for its animation."""
        # (mid-way no screen is known: wait for the next one, not just "another")
        self.f.wait_for(lambda: self.where() not in (here, None), timeout)
        self.f.sleep(0.25)

    def back(self, screen, els):
        """Leave a screen (its Back, or a generic one). True if something was pressed."""
        s = self.screens.get(screen) or {}
        if screen == "title":
            return self.press_step(s["forward"], els)
        if s.get("back") and self.press_step(s["back"], els):
            return True
        for end in ("/back", "/Back", "Btn_Close", "/close", "/btn_close"):
            btn = next((e for e in els if e.get("top") and e.get("on")
                        and e["path"].endswith(end)), None)
            if btn:
                self.f.press(btn, "Back")
                return True
        return False

    def go(self, target, tries=16):
        """Get to the target screen from wherever the game is. RuntimeError if it can't."""
        if engine.on():
            return self.go_steps(target)
        want = self.route(target)
        if want is None:
            raise RuntimeError(f"no route to {target}")
        unknown = 0
        for turn in range(tries):
            els = self.f.elements()
            d = self.dialog(els)
            if d:
                name, btn = d
                if btn:
                    self.f.press(btn, name)
                    self.f.wait_for(lambda: not self.dialog(self.f.elements()), 3)
                    self.f.sleep(0.25)
                    continue
            if self.f.dismiss_popup(els):
                continue
            here = self.where(els)
            if here == target:
                return here
            if here is None and self.f.wait_for(lambda: self.where() is not None, 1.5):
                continue   # it was between two screens
            if here is None:
                if self.off_route(els):
                    continue
                unknown += 1
                if unknown > UNKNOWN_TRIES:
                    raise RuntimeError("the game is on a screen the farm doesn't know - "
                                       "go to the home screen and press Start again")
                self.back(None, els)
                self.moved_on(None, 2.5)
                continue
            unknown = 0
            have = self.route(here) or []
            if here == "home" or (have == want[:len(have)] and "<" not in "".join(have)):
                if self.forward(want[len(have):], target):
                    continue
            # a Back pressed while the screen is still coming in is ignored: let it settle
            # (not the screen the game was already on)
            if turn:
                els = self.f.settled(3.0)
                if self.where(els) != here:
                    continue
            if not self.back(here, els):
                if self.unknown_popup(els):
                    continue
                raise RuntimeError(f"can't leave {here}")
            self.moved_on(here)
        raise RuntimeError(f"couldn't get to {target}")

    def unknown_popup(self, els):
        """The farm's unknown-popup check (popup_watch), if it has one. True if it did something."""
        check = getattr(self.f, "unknown_popup", None)
        return bool(check and check(els))

    def off_route(self, els):
        """A screen no route knows: leave a results screen, wait out a battle or a loading
        screen, close a popup (known or not). True if it did something (look again)."""
        paths = [e["path"] for e in els]
        on = [e for e in els if e.get("top") and e.get("on")]
        if any(RESULT_WINDOW in p for p in paths):
            btn = next((e for end in RESULT_LEAVE for e in on if e["path"].endswith(end)), None)
            if btn:
                self.log("  A results screen - leaving it")
                self.f.press(btn, "leave the results")
                self.f.sleep(1.5)
                return True
        if battle_on(els):
            self.log("  A battle is on - waiting for it to end")
            if self.f.wait_for(lambda: not battle_on(self.f.elements()), BATTLE_WAIT):
                return True
            raise RuntimeError("a battle has been on for 15 minutes - is auto on?")
        if not on:   # nothing to press: still loading
            return bool(self.f.wait_for(lambda: any(e.get("top") and e.get("on")
                                                    for e in self.f.elements()), LOADING_WAIT))
        return self.unknown_popup(els)

    def forward(self, steps, target=None):
        """Press the route's next buttons, each once it shows (and has stopped moving). True if
        any was pressed."""
        pressed = False
        for i, step in enumerate(steps):
            if step.startswith("<"):
                return pressed   # a screen the farm opens itself (an event, a chapter)
            ok = self.f.wait_for(lambda: self.press_step(step), 8)
            if not ok:
                return pressed
            pressed = True
            nxt = steps[i + 1] if i + 1 < len(steps) and not steps[i + 1].startswith("<") else None
            if nxt:   # until the press took: its button gone or the next one up
                for _ in range(3):
                    if self.f.wait_for(lambda: self.find_step(nxt) or not self.find_step(step), 1.0):
                        self.took()
                        break
                    # ignored (its screen was still animating in): press it again
                    if not self.press_step(step):
                        break
            else:     # the last one: until the target shows (its screen can take a while)
                if target:
                    if self.f.wait_for(lambda: self.where() == target, 5):
                        self.took()
                else:
                    self.f.wait_for(lambda: not self.find_step(step), 3)
                self.f.sleep(0.5 if self.find_step(step) else 0.25)   # a tab: its list redraws
        return pressed


    # ---------- 2.1: the same walk as steps on the engine (flow.py) ----------
    def go_steps(self, target):
        """go() on the step engine: every round it looks at the screen and does the one thing
        that fits - the route's next button, the screen's Back, leave a results screen, wait out
        a battle - with the engine's popups, loading, server errors, Stop and Pause. A press the
        game ignored (its screen still sliding in) is simply made again on a later round."""
        want = self.route(target)
        if want is None:
            raise RuntimeError(f"no route to {target}")
        now = getattr(self.f, "now", time.time)
        lag = lambda: max(1.0, float(getattr(self.f, "lag", 1.0) or 1.0))
        seen = {}   # what the checks noticed: when a screen came, the last press

        def where(s):
            return self.where(s.els)

        def at_target(s):
            if where(s) != target:
                return None
            mark = self.screens[target].get("marker") or ""
            return next((e for e in s.top if mark and mark in e["path"]), True)

        def next_button(s):
            """(position in the route, its button) for the route's next press, or None."""
            here = where(s)
            spots = []
            have = self.route(here) if here else None
            if here == "home" or (have is not None and have == want[:len(have)]
                                  and "<" not in "".join(have)):
                spots.append(len(have or []))
            if seen.get("pos") is not None:
                spots.append(seen["pos"])
            for pos in spots:
                if pos >= len(want) or want[pos].startswith("<"):
                    continue
                step = want[pos]
                if step.startswith("@"):
                    return pos, step, None
                btn = self.find_step(step, s.els)
                if btn:
                    return pos, step, btn
            return None

        def forward_check(s):
            got = next_button(s)
            if not got:
                return None
            pos, step, btn = got
            last = seen.get("pressed")
            if last and last[0] == pos and now() - last[1] < 1.2 * lag():
                return None   # just pressed: give the game a moment before pressing it again
            return {**(btn or {}), "_pos": pos, "_step": step}

        def forward_act(run, m):
            pos, step = m["_pos"], m["_step"]
            if step.startswith("@"):
                x, y = (float(v) for v in step[1:].split(","))
                run.tap_at((x, y), FORWARD, step)
            else:
                run.press(m, FORWARD, step.rsplit("/", 1)[-1].split("|")[0])
            seen["pos"], seen["pressed"] = pos + 1, (pos, now())
            for k in [k for k in seen if isinstance(k, tuple) and k[0] == "since"]:
                del seen[k]

        def on_route(here):
            have = self.route(here)
            return here == "home" or (have is not None and have == want[:len(have)]
                                      and "<" not in "".join(have))

        def back_button(s):
            here = where(s)
            if here is None or here == target:
                return None
            missing = None
            if on_route(here):
                # on the way, the next button not up yet: wait a while before giving up on it
                first = seen.setdefault(("since", here), now())
                if now() - first < 8 * lag():
                    return None
                pos = 0 if here == "home" else len(self.route(here) or [])
                if pos < len(want) and not want[pos].startswith("<"):
                    missing = want[pos]   # leaving because the route's next button never came
            last = seen.get("back")
            if last and last[0] == here and now() - last[1] < 1.5 * lag():
                return None   # Back was just pressed here: the screen is on its way out
            backs = seen.get("backs")
            if backs and backs[0] == here and backs[1] >= DEAD_BACKS and here != "title":
                # its Back did nothing, again and again: the header's Home button (every route
                # starts from home)
                icon = next((e for e in s.usable() if e["path"].endswith(HOME_ICON)), None)
                if icon:
                    return {**icon, "here": here, "home": True, "missing": missing}
            scr = self.screens.get(here) or {}
            if here == "title":
                end = scr.get("forward")
            else:
                end = scr.get("back")
            if end and end.startswith("@"):
                return {"spot": end, "here": here, "missing": missing}
            if end:
                btn = self.find_step(end, s.els)
                if btn:
                    return {**btn, "here": here, "missing": missing}
            for end in ("/back", "/Back", "Btn_Close", "/close", "/btn_close"):
                btn = next((e for e in s.usable() if e["path"].endswith(end)), None)
                if btn:
                    return {**btn, "here": here, "missing": missing}
            return None

        def back_act(run, m):
            if m.get("missing"):
                # the route's next button didn't come: back out and look once more (a menu that
                # hadn't refreshed), then say so - not back and forth until the tries run out
                k = ("missing", m["here"])
                seen[k] = seen.get(k, 0) + 1
                if seen[k] >= 2:
                    seen["missing_at"] = m["here"]
                    run.fail(f"{m['missing'].split('|')[0]} didn't show on {m['here']} (twice)",
                             BACK, "missing")
            backs = seen.get("backs")
            n = backs[1] if backs and backs[0] == m["here"] else 0
            if m.get("home"):
                self.log(f"  The {m['here']} screen's Back did nothing - going by Home")
                run.press(m, BACK, "Home")
                n = -1
            elif "spot" in m:
                x, y = (float(v) for v in m["spot"][1:].split(","))
                run.tap_at((x, y), BACK, "Back")
            else:
                run.press(m, BACK, "Play" if m["here"] == "title" else "Back")
            seen["backs"] = (m["here"], n + 1)   # Backs in a row on this screen
            seen["back"] = (m["here"], now())
            seen.pop("pos", None)

        def results(s):
            if not any(RESULT_WINDOW in e["path"] for e in s.els):
                return None
            return next((e for end in RESULT_LEAVE for e in s.usable() if e["path"].endswith(end)),
                        None)

        def results_act(run, m):
            if not seen.get("results"):
                self.log("  A results screen - leaving it")
                seen["results"] = True
            run.press(m, RESULTS, "leave the results")

        def battle(s):
            return True if battle_on(s.els) else None

        def battle_act(run, m):
            if not seen.get("battle"):
                self.log("  A battle is on - waiting for it to end")
                seen["battle"] = True
            t = now()
            if "battle_since" not in seen or t - seen["battle_seen"] > 10 * lag():   # a new one
                seen["battle_since"] = t
            seen["battle_seen"] = t
            if t - seen["battle_since"] > BATTLE_WAIT * lag():
                run.fail(f"a battle has been on for {BATTLE_WAIT // 60} minutes", BATTLE)

        def unknown(s):
            if where(s) is not None or not s.top:
                seen.pop("unknown", None)
                return None
            first = seen.setdefault("unknown", now())
            return s.top[0] if now() - first >= 1.5 * lag() else None   # maybe between screens

        def unknown_act(run, m):
            seen.pop("unknown", None)
            if self.unknown_popup(run.screen.els):
                return
            btn = next((e for end in ("/back", "/Back", "Btn_Close", "/close", "/btn_close")
                        for e in run.screen.usable() if e["path"].endswith(end)), None)
            if btn:
                run.press(btn, UNKNOWN, "Back")

        names = ("arrived", "forward", "results", "battle", "back", "unknown")
        ARRIVED = F.Step("arrived", at_target, None, settle=0.3, end=True)
        FORWARD = F.Step("forward", forward_check, forward_act, next=names, max_tries=40,
                         settle=0.3, timeout=12)
        RESULTS = F.Step("results", results, results_act, next=names, max_tries=12,
                         post_delay=1.5)
        BATTLE = F.Step("battle", battle, battle_act, next=names, post_delay=1.0,
                        timeout=BATTLE_WAIT)
        BACK = F.Step("back", back_button, back_act, next=names, max_tries=16, settle=0.3,
                      timeout=12)
        UNKNOWN = F.Step("unknown", unknown, unknown_act, next=names, max_tries=UNKNOWN_TRIES,
                         fallback=True, post_delay=1.0, timeout=12)
        steps = [ARRIVED, FORWARD, RESULTS, BATTLE, BACK, UNKNOWN]
        flow = F.Flow(f"to {target}", steps, entry=names, interrupts=F.standard_interrupts(),
                      timeout=BATTLE_WAIT + 300, entry_timeout=15)
        try:
            engine.run(self.f, flow)
        except F.FlowError as e:   # by the step it was about, not the message's words
            if e.kind == "missing":
                raise RuntimeError(f"couldn't get to {target}: the {seen.get('missing_at')} "
                                   "screen has no button for it (is it on in the game right "
                                   "now?)") from e
            if e.step == "unknown" and e.kind != "refused":
                raise RuntimeError("the game is on a screen the farm doesn't know - "
                                   "go to the home screen and press Start again") from e
            if e.step == "battle" and e.kind == "failed":
                raise RuntimeError(f"a battle has been on for {BATTLE_WAIT // 60} minutes - "
                                   "is auto on?") from e
            raise RuntimeError(f"couldn't get to {target} ({e})") from e
        return target
