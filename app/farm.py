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

import sys
import threading
import time

import app_config
import gamewin
from app_config import (
    BACK_MARKER, CLICK_COOLDOWN, COLOR_TOL, DONE_MARKER, QUEST_BUTTON, RESULTS_REPEAT,
    SCAN_INTERVAL, STALL_WARNING, STUCK_DIR, STUCK_REPEAT, STUCK_REPEAT_FOR, TAP_ANYWHERE, cv2,
    is_hire, log_error)
from gamewin import (
    FROZEN_AFTER, GAME_PICTURE_FOR, NO_PICTURE, STALE_BACKOFF_MAX, STALE_CHECK, STALE_DIFF,
    STALE_STUCK, STILL, USE_MOD, VK_F8, VK_F9, ap_window_open, capture, find_window,
    frame_change, game_frame, key_down, mod_can_shot, mod_mismatch, mod_status,
    press_known_popup, tap, window_state)
from script_store import (
    ACTIONS, ACTION_CHECK, AP_REFILL, EMPTY_SPOT, EVERY_PREFIX, FINISH_WAIT, REFILL_TRIES,
    counter_names, every_script_groups, every_script_templates, grab, group_templates,
    is_start_step, list_scripts, priority_order, split_markers, step_map, step_options,
    used_actions)
from item_goal import (
    GOAL_GAP, GOAL_POLL, goal_template, load_goal, read_drop, results_drops, set_goal)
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
        sys.exit(NO_PICTURE[window_state()].replace("Waiting: ", "Check screen: "))
    frame = capture(hwnd, region)
    source = "Windows"
    if frame is None and mod_can_shot(mod_status()):
        frame, source = game_frame(region), "the game (through the mod)"
    if frame is None:
        sys.exit(NO_PICTURE["black"].replace("Waiting: ", "Check screen: "))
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
    goal = load_goal(script)
    if goal and goal["img"] is not None:
        scores.append(("item goal", *score_and_colour(frame, goal_template(goal), goal["ref"])))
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


def run(max_runs=None, log=print, stop=None, pause=None, on_status=None, act_switch=True,
        skip_merc=None, script=None, leaves=None, finish_last=False, on_goal=None):
    """Farm until stopped and return why it stopped.
    leaves: the AP refill action's leaf settings (genesis_farm.leaf_settings).
    finish_last: when max_runs is reached on a step that starts a run (Go), let that last quest
    finish and stop at the next step that would start another (Go / Try again), unpressed.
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
    log(f"Run counter: {', '.join(sorted(counters)) or 'none - runs are not counted'}")
    opts = step_options(script)
    top_steps = {k for k, o in opts.items() if "top" in o}
    spot_steps = {k for k, o in opts.items() if "spot" in o}
    quest_steps = [k for k, o in opts.items() if "quest" in o and k in groups]
    results_steps = {k for k, v in groups.items() if any(n in counters for n, _, _ in v)}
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
            "game - your mouse is left alone (touch taps only where there's no UI button).")
        if mod_mismatch(status):
            log("WARNING: " + mod_mismatch(status))
    else:
        log("TAC Auto Tap mod not running - using touch taps.")
    goal = load_goal(script)
    goal_tpl, goal_name, goal_last, goal_drops = None, None, 0.0, 0
    goal_poll, goal_read, goal_absent = 0.0, False, False   # name mode: last look; this
    # results screen read / said "not in the drops"
    goal_on = bool(goal and goal["count"] and (goal["img"] is not None
                                               or (status and goal["name"])))
    if goal_on:
        goal_name = goal["name"]
        if goal["img"] is not None:
            goal_tpl = [("goal item", goal_template(goal), goal["ref"])]
        log(f"Item goal: stop at {goal['count']} {goal_name or '(the goal item)'}" +
            (" owned (found by name in each run's drops)." if status and goal_name else
             " owned." if status else
             " drops - the mod isn't running, so it counts drops instead of reading Owned."))
    elif goal and goal["count"] and goal["name"]:
        log(f"Item goal ({goal['name']}) is off: without the mod it needs the item's picture "
            "(Picture... on the Item row).")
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
    log("F8 = pause/resume, F9 = stop (from any window). Keep the game open and uncovered.")
    flow = FlowRecorder(script)  # learns the arrows the customizer draws
    last_click, runs, f8_prev = {}, 0, False
    went_back = False  # tapped "back" for a finished act, no new quest found since
    last_action = time.time()
    warned = covered_warned = False
    last, shown, reason = "", None, None
    repeat_button, repeats = None, 0  # same button tapped how many times in a row

    def show(state):
        nonlocal shown
        if on_status and (state, runs, last) != shown:
            shown = (state, runs, last)
            on_status(state, runs, last)

    while not stop.is_set():
        if key_down(VK_F9):
            reason = "Stopped (F9)."
            break
        f8 = key_down(VK_F8)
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
            time.sleep(SCAN_INTERVAL)
            continue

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
                    stale_wait = STALE_CHECK
                else:
                    stale_wait = min(stale_wait * 2, STALE_BACKOFF_MAX)
        if frame is None:
            why = "black" if region else window_state()
            if why != no_picture:   # each new reason goes into the log once
                say(NO_PICTURE[why])
                no_picture = why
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
                "the front, or press Check screen while it's covered (it says if the picture is "
                "live).")
            frozen_said = True

        if status and time.time() - last_peddler_check >= ACTION_CHECK:
            last_peddler_check = time.time()
            popup = press_known_popup()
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

        if goal_on:   # results screen: read the goal item before tapping on
            res, read = False, False   # res: (name, got, owned), None = not in the drops
            if status and goal_name:   # by name, in the drop list the mod reads
                if time.time() - goal_poll >= GOAL_POLL:
                    goal_poll = time.time()
                    drops = results_drops()
                    if drops:   # a drop list with named entries is showing
                        if time.time() - goal_last > GOAL_GAP:   # a new results screen
                            goal_read, goal_absent = False, False
                        goal_last = time.time()
                        if not goal_read:
                            hit = next((d for d in drops if d["name"] == goal_name), None)
                            if hit:
                                res, read, goal_read = (hit["name"], hit["got"], hit["owned"]), \
                                    True, True
                            elif not goal_absent:   # (looked at again while it's showing:
                                res, read, goal_absent = None, True, True   # still filling)
            elif goal_tpl:   # by picture
                ghit = find_button(frame, goal_tpl, False)
                if ghit:
                    fresh = time.time() - goal_last > GOAL_GAP
                    goal_last = time.time()
                    if fresh:   # (read: once it has the name it goes by name, not this screen again)
                        read, goal_read, goal_absent = True, True, True
                        res = (read_drop(ghit[2] / region[2], ghit[3] / region[3], goal_name)
                               if status else (None, None, None))
            if read:
                if res is None:   # not in this run's drops (or a look-alike icon)
                    name = got = owned = None
                else:
                    name, got, owned = res
                if name and name != goal_name:
                    goal_name = name
                    set_goal(script, name=name)
                label = goal_name or "goal item"
                xn = f" x{got}" if got else ""
                if res is None:
                    say(f"Item goal: no {label} in this run's drops")
                    done = False
                elif owned is not None:
                    say(f"Item goal: {label}{xn} (owned {owned} / {goal['count']})")
                    set_goal(script, owned=owned, got=got, seen=time.time())
                    if on_goal:
                        on_goal()
                    done = owned >= goal["count"]
                else:
                    goal_drops += 1
                    say(f"Item goal: {label} dropped{xn} ({goal_drops} / {goal['count']} "
                        "drops)")
                    done = goal_drops >= goal["count"]
                if done:
                    reason = (f"Reached {goal['count']} {label}" +
                              (f" (owned {owned})" if owned is not None else " drops") +
                              " - stopped on the results screen.")
                    break

        back = act_finished(frame, groups, markers, quest_steps)
        if back and time.time() - last_click.get(BACK_MARKER, 0) >= CLICK_COOLDOWN:
            if went_back:
                reason = ("The newest act is finished too - pick the next episode/chapter "
                          "yourself, then start again.")
                break
            if tap(hwnd, region[0] + back[2], region[1] + back[3]):
                say(f"act finished - click {BACK_MARKER} [{gamewin.last_tap}]")
                last = BACK_MARKER
                last_click[BACK_MARKER] = last_action = time.time()
                went_back, warned = True, False
                show("Running")
            else:
                show(f"Waiting: {BACK_MARKER} is covered by another window")
            time.sleep(SCAN_INTERVAL)
            continue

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
                if button in spot_steps and streak % 2 == 1:  # 1st, 3rd... tap: empty area
                    fx, fy = TAP_ANYWHERE.get(button, EMPTY_SPOT)
                    cx, cy = int(region[2] * fx), int(region[3] * fy)
                    where = " - tapping the empty area instead"
                if not tap(hwnd, region[0] + cx, region[1] + cy):
                    if not covered_warned:
                        say(f"{name} is covered by another window - waiting until it's visible")
                        covered_warned = True
                    show(f"Waiting: {name} is covered by another window")
                    break
                covered_warned = False
                repeat_button, repeats = button, streak
                say(f"click {name} ({score:.2f}){f' x{streak}' if streak > 1 else ''}{where}"
                    f" [{gamewin.last_tap}]")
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
                last_click[button] = last_action = time.time()
                warned = False
                if button in quest_steps:
                    went_back = False
                if name in counters and streak == 1 and not button.startswith(EVERY_PREFIX):
                    # (repeat taps are still the same screen)
                    runs += 1
                    log(f"  runs completed: {runs}")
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
            elif time.time() - last_action > STALL_WARNING:
                if not warned:
                    say(f"nothing recognised for {STALL_WARNING}s - unknown screen/popup? "
                        "(Check screen / `python farm.py test` shows the scores)")
                    warned = True
                show(f"Stuck: nothing recognised for {STALL_WARNING}s+")
            else:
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
