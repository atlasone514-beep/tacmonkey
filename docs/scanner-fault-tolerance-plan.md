# Fault-tolerant scanning: what MAA does, and what it means for us

Written 2026-12-10. A plan, not built. The Daily banner scan is on hold until this is decided.

## How MAA stays on its feet

MAA (MaaAssistantArknights) and the framework it grew into (MaaFramework) don't write a task as
"press A, wait, press B". A task is a set of **nodes** in a JSON file. Each node says:

- **what to recognise** (a template picture, OCR text, a colour, or nothing at all)
- **what to do** when it's recognised (click it, click somewhere, swipe, stop)
- **`next`**: the screens that may come after, tried in order every round. The first one
  recognised wins and becomes the current node.
- **`onErrorNext` / `on_error`**: where to go when none of `next` shows up before a timeout
  (20 s by default) or the action failed.
- **`maxTimes` + `exceededNext`**: how often a node may run before the flow moves somewhere
  else instead of looping forever.
- **`[JumpBack]`** nodes (popups, loading screens, "network error - retry"): handled, then the
  flow returns to what it was waiting for. Lists are built from shared pieces (`#next`,
  `A+B`, inheritance), so the same "close popups, wait out loading" set rides along on every
  step without being copied.
- **`pre_wait_freezes` / `post_wait_freezes`**: wait until the screen stops moving before and
  after acting.

So the program never assumes it's where it expects to be. Every round it asks "which of the
screens I can handle is this?", and an unexpected screen is just another node.

**Integrated Strategies** (the roguelike mode, random every run) uses the same loop with
data-driven choices on top: operator priorities, shop rules and encounter rules per theme.
Unknown things get a **default** instead of a crash: an event it can't read gets the bottom
option, a stage without a battle plan gets a generic deployment, and `allow_fallback` marks
rules that may fall back. A stop or a loading failure never counts as a finished node, so the
flow just picks up from the screen it sees.

**Copilot** (MAA replaying a player's manual battle from a JSON file) waits on **conditions**
(kills, DP, skills on cooldown) instead of fixed times. Each action has a `timeout`, after which
it's skipped and the next one runs.

## What our scanners do now

The Daily banner scan (daily_farm.scan_banners) is a straight line:

1. go_list: from home, Quest > Event > the list, every time, even when the list is already open
   (the two lists look the same).
2. Tap a banner, then **wait 8 s** for its stage list.
3. If something else opened (a point quest, a story), that's an exception. recover() goes
   **home**, then go_list again. That's about 30 s per banner, and there are about 20 such banners,
   so a full scan takes over 15 minutes.
4. A screen nobody expected becomes an exception, which becomes "couldn't" (fixed in part in
   1.9.2 by the navigator's off-route handling and popup_watch).

Box events, Genesis and the shop scan are built the same way. They work because their screens
are few and known. They break when the game shows something new: a Bazaar button, a banner type, a
popup.

## What to take from MAA

1. **A screen loop instead of a straight line.** One small engine (`flow.py`): every round, read
   the mod's list once and match it against the current step's `next` candidates, plus a shared
   **interrupt** set (known popups, popup_watch, loading, server error, results screen). The
   first match runs its action. An interrupt runs and returns. With no match before the step's
   timeout, `on_error` runs. The navigator already does half of this (where() + routes); the
   engine generalises it to the scanners.

2. **Classify the outcome, don't wait for the hoped-for one.** After tapping a banner, `next` =
   [stage list, any other screen]. A point quest or story is recognised as soon as the screen
   changes (about 1 s), not after an 8 s timeout. It's left with **one Back** (MAA's `#back`)
   and the event list is checked, instead of going home and re-navigating. Expected gain: about
   30 s down to about 4 s per can't-add banner.

3. **Remember what doesn't change.** A banner that opens another screen will keep doing so:
   the saved scan marks it, and the next scan skips it unless asked ("Scan all again"). Banners
   read in the last N hours are skipped too, and the scan resumes where it stopped if it was cut
   off. Full scan: 15+ minutes down to 2-3 minutes, and a stopped scan doesn't lose its work.

4. **Retry counts with a way out.** Each step gets `max_tries` and an `exceeded` step (skip
   this banner, log it with its screen, carry on) instead of raising and losing the whole scan.
   The scan only stops for real when the engine can't find any known screen at all, after
   popup_watch and the navigator have both had a go.

5. **Defaults for the unknown.** Like the roguelike's "bottom option": an unknown screen after a
   banner tap is "can't be added", not an error. An unknown popup gets its Close / Cancel / Back
   (1.9.2). An unknown row layout falls back to the title-only read.

6. **Steps as data.** The screen map is already JSON (data/screen_map.json). The flows can be
   too: `{"name": "open banner", "action": "tap banner", "next": ["stage list", "other screen"],
   "on_error": "back to list", "max_tries": 3}`. A new popup or a moved button then means
   editing the data, and it can ship with the live data like the scripts, without a release.

7. **Wait on conditions, settle before acting.** We already poll and settle instead of fixed
   sleeps (1.7.6). The engine makes it the default for every step (wait for the screen to stop
   moving, then act), and a step's wait ends on the condition, never on a timer alone.

## Order to build

1. `flow.py`: the engine (steps, next, interrupts, on_error, max_tries), with tests on fake
   screens like popup_test / offroute_test.
2. The Daily banner scan on it (the one on hold): outcome classification, one-Back leave,
   skip remembered banners, resume. Measure the full scan before and after.
3. Then the shop scan, the Box event finder and Genesis, one at a time, each checked live.
4. Later: flows as data in the live data (needs a schema and a version, like scripts).

## More from a deeper read (2026-12-10)

A second, fuller read of MaaFramework's pipeline, project-interface, callback, agent and
troubleshooting pages, and of MAA's integration, callback, connection, start-up and combat pages.
What the first pass missed, most useful first:

1. **A structured event stream instead of log text.** MaaFramework reports every step as an
   event: recognition started, succeeded or failed; action done; a transition and its reason
   (entry, next, on_error, jump_back); a task finished or cancelled. MAA's app builds its status
   line, logs and drop counts from these events. For us, one stream feeds the status line, the
   log, the traces saved with errors and the **stats file** (docs/stats-upload-plan.md), instead
   of each farm writing its own text.
2. **Record and replay built in.** MaaFramework can wrap the controller to record every screenshot
   and action (JSONL + images) and replay it later, or run recognition over a folder of saved
   screenshots. For us: record each round's mod list (and a picture on errors). A friend's
   problem then becomes a file to replay, and every flow gets regression tests from real runs.
3. **Save on error, automatically.** With SaveOnError on, every on_error keeps the screenshot,
   and "save draw" keeps what each recognition matched. For us: every step that times out
   keeps its list and picture, like popup_watch does for popups, not only the script farm's
   stuck folder.
4. **Anchors: "go back to where I was", set at run time.** A step can set an anchor, such as
   "the banner list", and a later step's on_error can jump to "whatever the anchor is" rather
   than to a fixed screen. For us that's a resume point: after a popup, a crash or an unknown
   screen, return to the last checkpoint step, not to home.
5. **Conditions on numbers inside recognition.** MaaFramework's OCR can require a reading to pass
   a test ("$2 > 50"), and MAA's Fight task stops on limits: runs, potions, Originium, or any
   item reaching a count, plus "wait for AP" (its DrGrandet option). We have the same pieces
   scattered: run limits, leaf limits, item goals, attempts left. The engine can hold them as one
   kind of stop condition that any task uses.
6. **"Not on screen" as a recognition** (inverse) and **"inside that match"** (a region taken from
   an earlier match; And/Or of several checks). For us: "the loading list is gone", "the count
   inside this row", "this button AND this text". The mod's paths make "inside" easy: an element
   under the matched row's path.
7. **Per-step hit caps (max_hit) across the whole task**, besides per-step retries. For example
   "Retry on the server error at most 5 times this task" or "Back on an unknown screen at most
   6 times". Today each farm counts these itself.
8. **Tasks, options and presets as data** (MaaFramework's interface.json). Each task declares its
   options (pick one, tick several, a number, a text), options change the task's steps, and a
   **preset** is a saved set of tasks with their options. That's the shape of the daily queue:
   "Morning routine" = Daily (these stages) + Box events + Shops scan, each with its settings.
   They also have a `pretask` (something run before starting, like launching the game) and a
   fixed order for which setting wins (global < resource < controller < task).
9. **Custom code out of process.** MaaFramework recommends running custom code in a child
   process (its "Agent"), so a crash there doesn't take the app down. Our farms run as a thread
   inside the window, so a hang in a farm freezes nothing, but a hard crash closes everything.
   Worth it only if crashes show up in errors.log.
10. **Connection events and a slowness warning.** MAA reports Reconnecting / Reconnected /
    Disconnect / screenshot failed, and warns once per task when screenshots average over
    400/800 ms. For us: watch the mod's reply time (17 ms measured on Dec 10). Warn when it's
    slow, treat "mod gone" (run_count's MOD_GONE) as a connection event, and after a while
    hand over to crash recovery.
11. **Crash restart needs the launcher, for us.** MAA restarts the game itself (its client_type
    option). Starting TagaReconstruction.exe directly fails ("A problem occurred", seen Dec 9),
    so our restart has to go through TagatameLauncher. That's an open question: can the
    launcher be started and its Play pressed without a person?
12. **Failure stays inside one task.** MAA's queue reports a sub-task error, logs it, and moves on
    to the next task. Only memory or GPU errors stop the whole queue. A stage closed today (its
    weekly schedule) is "skipped", not "failed". The daily skip report (1.8.2) is the start of
    this.
13. **Keep-at-least reserves.** MAA keeps a reserve of recruit permits and credit, and has a buy
    blacklist. For us: "keep N leaves", "never below N gems". That makes the gem guard a rule
    with a number, not just a refusal.
14. **Crowd drop data.** MAA uploads drops to Penguin Statistics (stage, items, counts, running
    totals) from the results screen it already reads. We read drops for item goals already, so
    this is the stats-upload plan's natural content, if friends keep agreeing.
15. **Data layering with a hash.** MaaFramework loads resource bundles in order, later ones
    override earlier ones, and checks a hash (it warns, doesn't block). For steps as data that
    means built-in < live data < the user's own changes, each checked. Their security note
    applies too: data from the server may only name built-in actions, never run commands, and the
    never-press list is enforced by the engine whatever the data says.

Also from the earlier talk: **gem guard** at the engine's single press point; **several
markers per screen** with a text fallback (the Bazaar lesson); **waits that stretch on slow
PCs** (Genesis's lag factor, for every step); **a ceiling on the whole task**; **stop and pause
checked every round**; and **the old Daily scan kept behind a switch** until the new one has
proved itself.

Not worth taking: neural-network and OCR recognition (the mod already gives us the screen's
objects and texts, which beats reading pixels), feature matching, emulator controllers and touch
modes, and image-cache tuning.

## What it doesn't solve

- A truly new screen with no Back and no safe button still pauses the farm. That's by design:
  no guessing on buttons that might spend something.
- It needs the mod (it reads the list). Picture-only scripts stay as they are.
