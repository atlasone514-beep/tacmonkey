"""Story-farm button clicker for The Alchemist Code (native Windows client).

Loop it automates:
  map: newest quest -> team screen: Hire slot -> merc list: Wind tab, pick merc, Confirm -> Go!
  -> story: Skip -> Quest Missions screen: click -> results: End Quest -> repeat
When every quest on the map is cleared (finished counters, no new one), it taps
"To story selection" and then the newest act at the top of the act list. If the newest
act turns out to be finished too, it stops (next episode/chapter needs you).

Runs in the background: keep the game open and visible (e.g. on your 2nd screen) and use the
PC normally. It reads the game window directly, and taps buttons with an injected touch, so
your mouse stays where it is. Each tap gives the game focus for a split second, then hands it
back to the window you were using. The game must not be minimized, and the button being
tapped must not be covered by another window (it skips the tap and waits if it is).

Setup (once):
    pip install opencv-python numpy

Save the button images:
    python farm.py grab 01_quest_new  map screen, new quest: crop the "0/3" counter (with the dots)
    python farm.py grab 02_hire       team screen: the green "Hire" slot
    python farm.py grab 03_wind       merc list: the Wind (green swirl) tab while it is NOT selected
                                      (switch to another tab first, so it gets clicked only when needed)
    python farm.py grab 04_merc       merc list (Wind tab): the card of the merc you want
    python farm.py grab 05_confirm    "Hire ... for 1 Zeni?" popup: the blue "Confirm" button
    python farm.py grab 06_go         team screen: the red "Go!" button
    python farm.py grab 07_skip       story: the "Skip" button (top right)
    python farm.py grab 08_missions   "Quest Missions" screen: the title bar
    python farm.py grab 09_endquest   results screen: the "End Quest" button
    python farm.py grab 10_act        act list: the left end of an act panel (no "Act N" text)
    python farm.py grab x_quest_done  map screen, finished quest: its "3/3" counter with the star
    python farm.py grab x_back        map screen: the "To story selection" button
  Images starting with x_ are only used to detect the finished-act case, never tapped on their own.

Control window (start/pause/stop, run limit, live status and log):
    double-click farm_ui.pyw, or: python farm_ui.pyw

Check what it sees right now (no clicking):
    python farm.py test

Run:
    python farm.py run            (loops forever)
    python farm.py run 50         (stops after 50 End Quest clicks)
    python farm.py run nomerc     (skip the mercenary: straight from the team screen to Go!)
    F8 = pause/resume, F9 = quit (these work from any window)

Scripts (other setups, e.g. a Fire merc instead of the Wind one):
    Each folder in scripts/ is a script (Default is buttons/). Every captured image, in any of
    these folders, is in one shared pool, and each script picks the ones it uses: its
    script.json "use" list, e.g. "Default/02_hire", "Genesis/00_ok". Pick them in the
    window's Customize list. A script without a "use" list keeps the old rule: the Default
    images, with its own images replacing those with the same number.
    python farm.py scripts                           list them
    python farm.py grab 03_fire --script "Fire merc"  save an image into a script
    python farm.py test --script "Fire merc"
    python farm.py run --script "Fire merc"
  The window has a Script picker with Customize / New / Folder buttons for the same thing.

Buttons are checked in filename order and only ONE is clicked per scan, so the
number prefix is the priority. Files with the same number prefix (01_quest_new,
01_quest_done) are variants of one button and share its click cooldown. Keep the game
window the same size between `grab` and `run` (it rescales if it changed, but same size
matches best).
"""

import json
import sys
import threading
import time

import app_config
import gamewin
import notify
import popup_watch
import stats
import unattended
import way_back
from run_count import RunCounter
from app_config import (
    BACK_MARKER, CLICK_COOLDOWN, COLOR_TOL, DONE_MARKER, QUEST_BUTTON, RESULTS_REPEAT,
    SCAN_INTERVAL, STALL_WARNING, STUCK_DIR, STUCK_REPEAT, STUCK_REPEAT_FOR, TAP_ANYWHERE, cv2,
    is_hire, log_error)
from gamewin import (
    FROZEN_AFTER, GAME_PICTURE_FOR, NO_PICTURE, STALE_BACKOFF_MAX, STALE_CHECK, STALE_DIFF,
    STALE_STUCK, STILL, USE_MOD, ap_window_open, capture, find_window,
    frame_change, game_frame, key_down, mod_can_shot, mod_mismatch, mod_status,
    press_known_popup, stuck_popup, tap, window_state)
from script_store import (
    ACTIONS, ACTION_CHECK, AP_REFILL, EMPTY_SPOT, EVERY_PREFIX, FINISH_WAIT, REFILL_TRIES,
    counter_names, every_script_groups, every_script_templates, grab, group_templates,
    is_start_step, list_scripts, priority_order, split_markers, step_map, step_options,
    used_actions)
from item_goal import (
    GoalWatch, goal_template, load_goals)
from vision import find_button, load_templates, match, score_and_colour
from flow_data import (
    FlowRecorder, PRESS_AS_WAIT, describe_target, load_spots, press_point, press_targets,
    target_templates)


def act_finished(frame, groups, markers, quest_steps=(QUEST_BUTTON,)):
    """Return the back-button hit if this is a quest map with no new quest left, else None."""
    if DONE_MARKER not in markers or BACK_MARKER not in markers:
        return None
    if any(k in groups and find_button(frame, groups[k], True) for k in quest_steps):
        return None
    if match(frame, *markers[DONE_MARKER])[0] < app_config.THRESHOLD:
        return None
    score, x, y = match(frame, *markers[BACK_MARKER])
    return (BACK_MARKER, score, x, y) if score >= app_config.THRESHOLD else None


def check(script=None):
    """Score every button image of a script on the current screen.

    Returns ((width, height), [(name, score, colour difference), ...], what-it-would-click
    text).
    """
    templates = load_templates(script)
    hwnd, region = find_window()
    if not region:
        sys.exit(NO_PICTURE[window_state()].replace("Waiting: ", "Test buttons: "))
    frame = capture(hwnd, region)
    source = "Windows"
    if frame is None and mod_can_shot(mod_status()):
        frame, source = game_frame(region), "the game (through the mod)"
    if frame is None:
        sys.exit(NO_PICTURE["black"].replace("Waiting: ", "Test buttons: "))
    time.sleep(1.0)   # a second look: does Windows keep the picture up to date?
    again = capture(hwnd, region) if source == "Windows" else game_frame(region)
    moved = frame_change(frame, again) if again is not None else None
    picture = ("Picture: black on the second look - Windows stops drawing the game at times"
               if moved is None else
               "Picture: live (it changed within a second)" if moved > STILL else
               "Picture: didn't change within a second - fine on a still screen, but if the "
               "game is moving, Windows isn't updating its picture (e.g. while it's covered)")
    picture += f"; read from {source}"
    if source == "Windows" and moved is not None and moved <= STILL and mod_can_shot(mod_status()):
        own = game_frame(region)
        if own is not None and frame_change(again, own) > STALE_DIFF:
            picture += (" - but the game's own picture is different: Windows' picture is stale "
                        "here, so the farm uses the game's own")
    every = every_script_templates(script)
    scores = [(name, *score_and_colour(frame, tpl, ref)) for name, tpl, ref in templates + every]
    for goal in load_goals(script):
        if goal["img"] is not None:
            scores.append((f"goal {goal['name'] or goal['id']}"[:16],
                           *score_and_colour(frame, goal_template(goal), goal["ref"])))
    groups = {**every_script_groups(every),
              **group_templates(templates, priority_order(script), step_map(script))}
    opts = step_options(script)
    top = {k for k, o in opts.items() if "top" in o}
    back = act_finished(frame, groups, split_markers(templates),
                        [k for k, o in opts.items() if "quest" in o])
    if AP_REFILL in used_actions(script) and ap_window_open():
        action = "Replenish AP is open -> would refill AP with Alchemy Drops"
    elif back:
        action = f"Act finished -> would click: {back[0]} at ({back[2]},{back[3]}) in the window"
    else:
        spots = load_spots(script)
        targets = press_targets(script)
        target_tpls = target_templates(targets)
        for button, variants in groups.items():
            hit = find_button(frame, variants, button in top)
            if hit:
                x, y, note = press_point(button, hit, frame, (region[2], region[3]), spots,
                                         targets, target_tpls)
                action = (f"{hit[0]} is seen{note} -> would wait for it" if x is None else
                          f"Would click: {hit[0]}{note} at ({x},{y}) in the window")
                break
        else:
            action = "Would click: nothing"
    return (region[2], region[3]), scores, action + "\n" + picture


def check_note(score, diff):
    """'<- seen', or why a good shape match still isn't tapped."""
    if score < app_config.THRESHOLD:
        return ""
    if diff is not None and diff > COLOR_TOL:
        return f"<- shape matches, but colours are off ({diff:.0f} > {COLOR_TOL}) - not tapped"
    return "<- seen"


def test(script=None):
    (w, h), scores, action = check(script)
    print(f"Window {w}x{h}. Threshold {app_config.THRESHOLD}. Scores on the current screen:")
    for name, score, diff in scores:
        print(f"  {name:<16} {score:.2f}  {check_note(score, diff)}")
    print(action)


UNPRESSABLE_SAY = 15   # s a picture can show without the game taking the press before it's touched
UNPRESSABLE_GAP = 8    # s without seeing it: the next time counts from the start again


class Unready:
    """2.9: buttons that show while the game takes no press there yet, and since when."""

    def __init__(self):
        self.seen = {}   # name -> [first, last]
        self.said = set()

    def wait(self, name):
        """The mod found nothing to press where name shows."""
        now = time.time()
        first, last = self.seen.get(name, (now, now))
        self.seen[name] = [first if now - last <= UNPRESSABLE_GAP else now, now]

    def long(self, name):
        """It has waited so long that the button may be one only a touch can press."""
        first, last = self.seen.get(name, (0, 0))
        return last - first >= UNPRESSABLE_SAY and time.time() - last <= UNPRESSABLE_GAP

    def waited(self, name):
        """How long it has shown without taking a press (s), or None: it hasn't."""
        first, last = self.seen.get(name, (0, 0))
        return time.time() - first if first and time.time() - last <= UNPRESSABLE_GAP else None

    def pressed(self, name):
        self.seen.pop(name, None)
POPUP_CHECK_EVERY = 10   # s between stuck-popup checks once nothing is recognised


MEMORY_WAIT, MEMORY_TRIES = 3.0, 100   # s between tries while the PC is out of memory; ~5 minutes


def steady(fn):
    """2.8: fn, but the PC being out of memory for a moment isn't the end of the script
    (2026-12-03: a picture that couldn't be made ended it twice): wait and go on without."""
    state = {"fails": 0}

    def call(*args, **kw):
        try:
            got = fn(*args, **kw)
        except (MemoryError, cv2.error) as e:
            if isinstance(e, cv2.error) and "memory" not in str(e).lower():
                raise
            state["fails"] += 1
            if state["fails"] == 1:
                log_error("the PC is short of memory")
            if state["fails"] >= MEMORY_TRIES:
                raise
            time.sleep(MEMORY_WAIT)
            return None
        state["fails"] = 0
        return got
    return call


capture, game_frame, find_button = steady(capture), steady(game_frame), steady(find_button)

class Stuck:
    """2.8.1: nothing of the script's on screen for a while: what the game is doing instead - said
    when it changes, with its picture in the stuck folder. After the daily reset the game itself
    has been seen to stop for hours (2026-12-08, -20, -26), and the log didn't say how."""
    EVERY, AGAIN, PICTURES = 60, 1800, 20      # s between looks, s until it's said again

    def __init__(self, say):
        self.say, self.pictures = say, 0
        self.clear()

    def clear(self):
        self.at = self.said = 0.0
        self.last, self.since, self.empty = None, None, 0

    def what(self):
        """(what the game is doing, whether it answers with nothing to press)"""
        reply = gamewin.mod_send("list", timeout=8.0)
        if reply is None:
            return ("the game doesn't answer (busy or frozen)" if gamewin.mod_error() == "slow" else
                    "TAC Auto Tap can't be reached (is the game still running?)"), False
        try:
            els = [e for e in json.loads(reply) if isinstance(e, dict) and e.get("top")]
        except (ValueError, TypeError):
            return "the game's answer can't be read", False
        if not any(e.get("on") for e in els):
            return "the game answers, with nothing to press (loading, or a film)", True
        roots = dict.fromkeys(str(e.get("path")).split("/")[0].replace("(Clone)", "") for e in els)
        return "the game shows " + ", ".join(list(roots)[:4]), False

    def look(self):
        now = time.time()
        if now - self.at < self.EVERY:
            return
        self.at = now
        what, empty = self.what()
        self.empty = self.empty + 1 if empty else 0
        if self.empty > 1:           # nothing there to press by mistake: a tap skips a film
            gamewin.mod_send("tap 0.5000 0.5000", timeout=5.0)
        if what != self.last:
            self.last, self.since, self.said = what, now, now
            stats.event("stuck", what=what)
            self.say(f"Still nothing recognised: {what}{self.picture()}")
        elif now - self.said >= self.AGAIN:
            self.said = now
            self.say(f"Still nothing recognised for {round((now - self.since) / 60)} min: {what}")

    def picture(self):
        if self.pictures >= self.PICTURES:
            return ""
        shot = popup_watch.mod_shot()
        if not shot:
            return ""
        self.pictures += 1
        f = STUCK_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}_nothing_recognised.jpg"
        try:
            STUCK_DIR.mkdir(exist_ok=True)
            f.write_bytes(shot)
        except OSError:
            return ""
        return f" (picture: {f.name} in the stuck folder)"


HELD_UP = 300   # s one pass of the loop may take (an AP refill, a way back) before it's said
WAYS_BACK = 5   # times a session a script is brought back to its quest


def stat_run(since, n, step=None):
    """2.9: a script's run for the stats file: how long since the one before. Returns now."""
    now = time.time()
    stats.event("script_run", n=n, step=step, secs=round(now - since, 1))
    return now


def thrown_out(way, say, show, stop, pause):
    """The game is at its title screen: wait out the daily reset, then the script's own way back
    (way(), a chore). Returns why the script stops, or None: it can carry on."""
    say("The game is back at its title screen")
    reset = bool(unattended.reset_window())
    stats.event("title", way_back=bool(way), reset=reset)
    if reset:
        show("Waiting for the daily reset")
        unattended.wait_reset(stop)
    if stop.is_set():
        return "Stopped."
    if way:
        show("Going back to the quest")
        if way():
            say("Back at the quest - carrying on")
            return None
        if stop.is_set():
            return "Stopped."
    gamewin.go_home(log=say, stop=stop)
    notify.notify("TACMonkey stopped", "The game went back to its title screen")
    return ("The game went back to its title screen, and this script can't find its quest again "
            "by itself: pick a chore as its way back on Scripts.")


def run(max_runs=None, log=print, stop=None, pause=None, on_status=None, act_switch=True,
        skip_merc=None, script=None, leaves=None, finish_last=False, on_goal=None,
        way=None):
    """Farm until stopped and return why it stopped.
    leaves: the AP refill action's leaf settings (genesis_farm.leaf_settings).
    finish_last: when max_runs is reached on a step that starts a run (Go), let that last quest
    finish and stop at the next step that would start another (Go / Try again), unpressed.
    way: 2.8: called when the game is back at its title screen (the daily reset, a lost
    connection): brings it to the script's quest again and returns True, or False if it can't.
    on_goal: called (no arguments) after the item goal's owned count is read and saved.

    The window (farm_ui.pyw) passes threading.Events for stop/pause/skip_merc, its own log
    function and on_status(state, runs, last_click). F8 (pause/resume) and F9 (stop) work either
    way. While skip_merc is set, the Hire slot is never tapped (straight to Go!).
    """
    stop = stop or threading.Event()
    pause = pause or threading.Event()
    skip_merc = skip_merc or threading.Event()

    def say(msg):
        log(f"{time.strftime('%H:%M:%S')} {msg}")

    templates = load_templates(script)
    groups = group_templates(templates, priority_order(script), step_map(script))
    log(f"Loaded {len(templates)} buttons: {', '.join(n for n, _, _ in templates)}")
    log("Priority: " + " > ".join(groups) + (" (own list)" if priority_order(script) else ""))
    every = every_script_templates(script)
    if every:
        log("Pressed in every script (checked first): " + ", ".join(n for n, _, _ in every))
        groups = {**every_script_groups(every), **groups}
    markers = split_markers(templates)
    spots = load_spots(script)
    counters = counter_names(script, templates)
    opts = step_options(script)
    top_steps = {k for k, o in opts.items() if "top" in o}
    spot_steps = {k for k, o in opts.items() if "spot" in o}
    quest_steps = [k for k, o in opts.items() if "quest" in o and k in groups]
    results_steps = {k for k, v in groups.items() if any(n in counters for n, _, _ in v)
                     and not is_start_step(k)}   # (Go as the counter isn't a results screen)
    finishing = None   # time the run limit was reached on a Go (finish_last: the last quest)
    if spots:
        log("Fixed tap spots: " + ", ".join(f"{b} at {x:.0%} across, {y:.0%} down"
                                            for b, (x, y) in sorted(spots.items())))
    targets = press_targets(script)
    target_tpls = target_templates(targets)
    waiting_for, waiting_since, waiting_said = None, 0.0, False   # X seen, its Y not yet
    if targets:
        log("When seen, press: " + ", ".join(f"{n} -> {describe_target(t)}"
                                            for n, t in sorted(targets.items())))
        gone = sorted(t["image"] for t in targets.values()
                      if "image" in t and t["image"] not in target_tpls)
        if gone:
            log(f"Note: pictures picked to press are gone: {', '.join(gone)}")
    if not act_switch:
        markers = {}  # act_finished() never fires without the markers
        log("Act switching is off.")
    elif DONE_MARKER not in markers or BACK_MARKER not in markers or not quest_steps:
        log("Note: act switching is off (needs the x_quest_done and x_back markers and a step "
            "ticked as the new-quest button).")
    if skip_merc.is_set():
        log("Skipping the mercenary (the Hire slot is never tapped).")
    status = mod_status() if USE_MOD else None
    if status:
        log(f"TAC Auto Tap mod is running ({status.split()[1]}): buttons are pressed inside the "
            "game - your mouse and keyboard are left alone.")
        if mod_mismatch(status):
            log("WARNING: " + mod_mismatch(status))
    else:
        log("TAC Auto Tap mod not running - using touch taps.")
    popup_checked = 0.0   # when the stuck-popup check last ran (popup_watch)
    stuck, passed = Stuck(say), time.time()
    title_checked, backs = 0.0, 0   # 2.8: the title screen, and how often the way back was taken
    counting = RunCounter(script, bool(status), templates, gamewin.mod_send, say)
    log(counting.describe())
    goals, held = GoalWatch(script, status, say, find_button, on_goal), False
    for line in goals.describe():
        log(line)
    refill = None  # the AP refill action, if this script uses it
    if AP_REFILL in used_actions(script):
        import genesis_farm  # its refill routine (imported here: it imports this file)
        leaves = leaves or genesis_farm.leaf_settings()
        refill = genesis_farm.GenesisFarm(log=log, stop=stop, leaves=leaves)
        limits = "".join([f", at most {leaves['most']} this session" if leaves["most"] else "",
                          f", stops below {leaves['floor']} owned" if leaves["floor"] else ""])
        log(f"AP refill is on: when Replenish AP opens, it uses {leaves['per']} "
            f"{genesis_farm.AP_ITEM}{limits}." +
            ("" if status else " (Needs the mod - it isn't running.)"))
    last_ap_check = last_peddler_check = 0.0
    refill_fails = 0   # AP refills in a row that didn't finish
    no_picture = None  # why there's no picture of the game right now (a NO_PICTURE key)
    can_shot = USE_MOD and mod_can_shot(status)   # mod 1.3+: the game can send its own picture
    game_picture_until = stale_checked = 0.0      # using the game's own picture until then
    stale_wait = STALE_CHECK                      # gap between stale checks (grows while fine)
    still_frame, still_since, frozen_said = None, time.time(), False   # frozen-picture watch
    kp, ks = gamewin.hotkey_names()
    log(f"{kp} = pause/resume, {ks} = stop (from any window). Keep the game open and uncovered.")
    flow = FlowRecorder(script)  # learns the arrows the customizer draws
    last_click, runs, f8_prev = {}, 0, False
    run_at = time.time()
    went_back = False  # tapped "back" for a finished act, no new quest found since
    last_action = time.time()
    warned = covered_warned = False
    unready = Unready()   # picture up, the game takes no press there yet
    last, shown, reason = "", None, None
    repeat_button, repeats = None, 0  # same button tapped how many times in a row

    def show(state):
        nonlocal shown
        if on_status and (state, runs, last) != shown:
            shown = (state, runs, last)
            on_status(state, runs, last)

    while not stop.is_set():
        vk_pause, vk_stop = gamewin.hotkeys()
        if key_down(vk_stop):
            reason = f"Stopped ({gamewin.hotkey_names()[1]})."
            break
        f8 = key_down(vk_pause)
        if f8 and not f8_prev:
            if pause.is_set():
                pause.clear()
                say("RESUMED")
            else:
                pause.set()
                say("PAUSED")
        f8_prev = f8
        if pause.is_set():
            show("Paused")
            held = True
            time.sleep(SCAN_INTERVAL)
            passed = time.time()
            continue
        if held:                 # 2.8: a goal's number may have been changed while paused
            held = False
            if goals.reload():
                for line in goals.describe():
                    log(line)

        if time.time() - passed > HELD_UP:   # 2.8.1: the loop itself stood still
            say(f"This script was held up for {round((time.time() - passed) / 60)} min (the game "
                "or the PC wasn't answering)")
        passed = time.time()
        hwnd, region = find_window()
        if region and time.time() < game_picture_until:
            frame = game_frame(region)   # Windows' picture failed a moment ago: the game's own
            if frame is None:
                game_picture_until = 0.0
        else:
            if game_picture_until:
                say("Trying Windows' picture of the game again")
                game_picture_until = 0.0
            frame = capture(hwnd, region) if region else None
            if frame is None and region and can_shot:
                frame = game_frame(region)
                if frame is not None:
                    say("Windows isn't drawing the game (black picture) - using the game's own "
                        "picture from the mod instead")
                    game_picture_until = time.time() + GAME_PICTURE_FOR
            elif frame is not None and can_shot and still_frame is not None and \
                    time.time() - still_since > STALE_CHECK and \
                    frame_change(frame, still_frame) <= STILL and \
                    (gamewin.last_mod_miss > stale_checked or            # a tap found no button there
                     (time.time() - last_action > STALE_STUCK and  # or nothing pressed for a while
                      time.time() - stale_checked > stale_wait)):
                # Windows' picture hasn't moved and something's off: is it stale? (On PCs where
                # Windows' picture works this rarely runs, and backs off each time it's fine.)
                stale_checked = time.time()
                own = game_frame(region)
                if own is not None and frame_change(frame, own) > STALE_DIFF:
                    say("Windows' picture of the game is stale (the game shows something else) - "
                        "using the game's own picture from the mod instead")
                    frame, game_picture_until = own, time.time() + GAME_PICTURE_FOR
                    stats.event("picture", why="stale")
                    stale_wait = STALE_CHECK
                else:
                    stale_wait = min(stale_wait * 2, STALE_BACKOFF_MAX)
        if frame is None:
            why = ("hung" if gamewin.hung(hwnd) else "black") if region else window_state()
            if why != no_picture:   # each new reason goes into the log once
                say(NO_PICTURE[why])
                stats.event("picture", why=why)
                no_picture = why
            if region and status:
                stuck.look()
            show(NO_PICTURE[why].split(" - ")[0])
            time.sleep(SCAN_INTERVAL)
            continue
        if no_picture:
            say("The game's picture is back - carrying on")
            no_picture = None
        if still_frame is None or frame_change(frame, still_frame) > STILL:
            still_frame, still_since, frozen_said = frame, time.time(), False
        elif not frozen_said and time.time() - still_since > FROZEN_AFTER:
            say(f"The game's picture hasn't changed for {FROZEN_AFTER} s. If the game is behind "
                "other windows, Windows may not be updating its picture on this PC: bring it to "
                "the front, or press Test buttons on screen while it's covered (it says if the picture is "
                "live).")
            frozen_said = True

        if status and time.time() - last_peddler_check >= ACTION_CHECK:
            last_peddler_check = time.time()
            popup = press_known_popup()
            if popup and popup[1] is None:   # the server error popup, out of Retry tries
                gamewin.server_retry_reset()
                unattended.stuck(f"{gamewin.SERVER_ERROR}: Retry didn't help "
                                 f"{gamewin.SERVER_RETRIES} times", "server")
                pause.set()
                say(f"{gamewin.SERVER_ERROR}: Retry didn't help {gamewin.SERVER_RETRIES} times - "
                    "PAUSED. Check the game's connection, then press Resume")
                notify.notify("TACMonkey paused", "The game couldn't reach the server")
                continue
            if popup and popup[0] == gamewin.SERVER_ERROR:
                say(f"{gamewin.SERVER_ERROR} - Retry (try {gamewin.server_retry_count()} of "
                    f"{gamewin.SERVER_RETRIES}) [mod]")
                last_action = time.time()
                time.sleep(gamewin.SERVER_GAP)
                continue
            if popup:
                say(f"{popup[0]} popped up - {popup[1]} [mod]")
                last = f"{popup[1]} ({popup[0]})"
                last_action = time.time()
                repeat_button, warned = None, False
                time.sleep(1.0)
                continue

        if refill and time.time() - last_ap_check >= ACTION_CHECK:
            last_ap_check = time.time()
            if ap_window_open():
                say("Replenish AP is open - refilling [mod]")
                show("Refilling AP")
                try:
                    refill.replenish_ap()
                except genesis_farm.Stop:
                    break
                except genesis_farm.LeafLimit as e:
                    reason = str(e)
                    say(reason)
                    break
                except Exception as e:
                    # a missed button mid-refill: leave the refill window be and try again on the
                    # next check, rather than ending the whole run
                    refill_fails += 1
                    if not isinstance(e, RuntimeError):
                        log_error("AP refill")
                    if refill_fails >= REFILL_TRIES:
                        reason = f"AP refill failed {refill_fails} times in a row: {e}"
                        break
                    say(f"AP refill didn't finish ({e}) - trying again")
                    last_ap_check = time.time() - ACTION_CHECK + 2.0
                    time.sleep(1.0)
                    continue
                refill_fails = 0
                last = ACTIONS[AP_REFILL][0]
                last_action = last_ap_check = time.time()
                repeat_button, warned = None, False
                show("Running")
                continue

        if goals.on():   # results screen: read the goal items before tapping on
            reason = goals.look(frame, region)
            if reason:
                break

        if counting.poll():   # a new results screen (the mod's list): one run
            runs += 1
            log(f"  runs completed: {runs}")
            run_at = stat_run(run_at, runs)
            show("Running")
            if max_runs and runs >= max_runs:
                reason = f"Reached {max_runs} runs - stopped on the results screen."
                break

        back = act_finished(frame, groups, markers, quest_steps)
        if back and time.time() - last_click.get(BACK_MARKER, 0) >= CLICK_COOLDOWN:
            if went_back:
                reason = ("The newest act is finished too - pick the next episode/chapter "
                          "yourself, then start again.")
                break
            if tap(hwnd, region[0] + back[2], region[1] + back[3],
                   touch=unready.long(BACK_MARKER)):
                unready.pressed(BACK_MARKER)
                say(f"act finished - click {BACK_MARKER} [{gamewin.last_tap}]")
                last = BACK_MARKER
                last_click[BACK_MARKER] = last_action = time.time()
                went_back, warned = True, False
                show("Running")
            elif gamewin.last_tap_why == "not pressable":
                unready.wait(BACK_MARKER)
                show(f"Waiting: {BACK_MARKER} is showing, not pressable yet")
            else:
                show(f"Waiting: {BACK_MARKER} is covered by another window")
            time.sleep(SCAN_INTERVAL)
            continue

        not_yet = None   # a button that shows but takes no press yet: the ones below it still can
        for button, variants in groups.items():
            if time.time() - last_click.get(button, 0) < CLICK_COOLDOWN:
                continue
            if skip_merc.is_set():
                variants = [v for v in variants if not is_hire(v[0])]
                if not variants:
                    continue
            hit = find_button(frame, variants, button in top_steps)
            if hit:
                name, score, cx, cy = hit
                cx, cy, where = press_point(button, hit, frame, (region[2], region[3]), spots,
                                            targets, target_tpls)
                if cx is None:   # 'When seen, press' button not up yet: wait, don't tap X
                    if waiting_for != name:
                        waiting_for, waiting_since, waiting_said = name, time.time(), False
                    elif not waiting_said and time.time() - waiting_since > PRESS_AS_WAIT:
                        say(f"{name} is seen{where} - waiting for it")
                        waiting_said = True
                    show(f"Waiting: {name} seen{where}")
                    break
                waiting_for = None
                if finishing and button != repeat_button and is_start_step(button):
                    reason = f"Reached {max_runs} runs - the last quest is finished."
                    say(f"{name} would start another run - not pressed")
                    break
                streak = repeats + 1 if button == repeat_button else 1
                touch, tries = unready.long(name), [(cx, cy, where)]
                if button in spot_steps:   # 1st, 3rd... tap: the empty area first
                    fx, fy = TAP_ANYWHERE.get(button, EMPTY_SPOT)
                    tries.insert(0 if streak % 2 == 1 else 1,
                                 (int(region[2] * fx), int(region[3] * fy),
                                  " - tapping the empty area instead"))
                pressed = False
                for i, (cx, cy, where) in enumerate(tries):   # one takes no press: the other
                    pressed = tap(hwnd, region[0] + cx, region[1] + cy,
                                  touch=touch and i == len(tries) - 1)
                    if pressed or gamewin.last_tap_why != "not pressable":
                        break
                if not pressed:
                    if gamewin.last_tap_why == "not pressable":
                        # the picture is up but the game doesn't take presses there yet (a
                        # results screen still animating, a popup on top of it): try again next
                        # look, quietly. The steps below it go on: that popup's OK may be one
                        unready.wait(name)
                        if unready.long(name) and name not in unready.said and touch:
                            unready.said.add(name)
                            say(f"{name} has shown for {UNPRESSABLE_SAY} s but the game takes no "
                                "press there - is it the right picture? (Test buttons on screen)")
                        not_yet = not_yet or name
                        continue
                    unready.pressed(name)
                    if not covered_warned:
                        say(f"{name} is covered by another window - waiting until it's visible")
                        covered_warned = True
                    show(f"Waiting: {name} is covered by another window")
                    break
                covered_warned = False
                touch = touch and gamewin.last_tap == "touch"
                if not touch:
                    unready.said.discard(name)
                waited = unready.waited(name)
                if waited is not None or touch:   # it showed before the game took the press
                    stats.event("late_press", step=name, secs=round(waited or 0, 1), touch=touch)
                unready.pressed(name)
                repeat_button, repeats = button, streak
                say(f"click {name} ({score:.2f}){f' x{streak}' if streak > 1 else ''}{where}"
                    f" [{gamewin.last_tap}"
                    + (f" - the mod couldn't press it for {UNPRESSABLE_SAY} s]" if touch else "]"))
                # the results screen (a run counter's step) takes extra taps: it plays its
                # EXP / item motions first
                if streak == STUCK_REPEAT_FOR.get(button, RESULTS_REPEAT if button in
                                                  results_steps else STUCK_REPEAT):
                    STUCK_DIR.mkdir(exist_ok=True)
                    shot = STUCK_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}_{name}.png"
                    cv2.imwrite(str(shot), frame)
                    say(f"{name} tapped {streak} times in a row and the screen hasn't moved on "
                        f"- saved {shot.name} in the stuck folder")
                last = f"{name} ({score:.2f})"
                if streak == 1 and not button.startswith(EVERY_PREFIX):
                    flow.press(name)
                last_click[button] = time.time()
                if not touch:   # a last-resort touch isn't progress: the popup check may still run
                    last_action, warned = time.time(), False
                if button in quest_steps:
                    went_back = False
                # every tap, repeats too: the counter knows one screen from the next
                counted = counting.press(name, gamewin.last_tap_path,
                                         every=button.startswith(EVERY_PREFIX))
                if counted:
                    runs += counted
                    log(f"  runs completed: {runs}")
                    run_at = stat_run(run_at, runs, name)
                    if max_runs and runs >= max_runs:
                        if finish_last and is_start_step(button):
                            finishing = time.time()
                            say(f"Reached {max_runs} runs - letting the last quest finish")
                        else:
                            reason = f"Reached {max_runs} runs."
                show("Running")
                break
        else:
            if refill and status and time.time() - last_action > 5 and refill.close_success(0):
                say("Closed the \"AP successfully replenished\" popup [mod]")
                last_action = time.time()
            elif time.time() - last_action > STALL_WARNING and status and \
                    time.time() - popup_checked > POPUP_CHECK_EVERY and \
                    (popup_checked := time.time()) and \
                    stuck_popup(lambda m, tag=None: log(m)) in ("dialog", "closed"):
                last_action = time.time()
                warned = False
            elif time.time() - last_action > STALL_WARNING and status and \
                    time.time() - title_checked > POPUP_CHECK_EVERY and \
                    (title_checked := time.time()) and way_back.at_title():
                # 2.8: thrown out - no picture of the script's will ever come up here
                backs += 1
                reason = thrown_out(way if backs <= WAYS_BACK else None, say, show, stop, pause)
                last_action = time.time()
                repeat_button, warned = None, False
            elif not_yet:
                show(f"Waiting: {not_yet} is showing, not pressable yet")
            elif time.time() - last_action > STALL_WARNING:
                if not warned:
                    say(f"nothing recognised for {STALL_WARNING}s - unknown screen/popup? "
                        "(Test buttons on screen / `python farm.py test` shows the scores)")
                    warned = True
                if status:
                    stuck.look()
                show(f"Stuck: nothing recognised for {STALL_WARNING}s+")
            else:
                stuck.clear()
                show("Running")
        if finishing and not reason and time.time() - finishing > FINISH_WAIT:
            reason = (f"Reached {max_runs} runs - the last quest didn't finish within "
                      f"{FINISH_WAIT // 60} minutes.")
        if reason:
            break
        time.sleep(SCAN_INTERVAL)
    flow.save()
    reason = reason or "Stopped."
    say(reason)
    show("Stopped")
    return reason


if __name__ == "__main__":
    cmd, args = (sys.argv[1], sys.argv[2:]) if len(sys.argv) > 1 else ("", [])
    chosen = None
    if "--script" in args:  # --script "Fire merc"
        i = args.index("--script")
        chosen = args[i + 1] if i + 1 < len(args) else None
        del args[i:i + 2]
    if cmd == "grab" and args:
        grab(args[0], chosen)
    elif cmd == "test":
        test(chosen)
    elif cmd == "scripts":
        print("\n".join(list_scripts()))
    elif cmd == "run":
        no_merc = threading.Event()
        if "nomerc" in args:
            args.remove("nomerc")
            no_merc.set()
        run(int(args[0]) if args else None, skip_merc=no_merc, script=chosen)
    else:
        print(__doc__)
