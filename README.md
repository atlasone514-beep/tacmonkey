# tacmonkey

Automation for The Alchemist Code (TagaReconstruction private server): story/event farming by
button images, Genesis unit-shard and Ex (Extra stage) farms, and an in-game mod that presses buttons without using
your mouse.

## Install (no Python needed)

1. Download `TACMonkey-Setup-<version>.exe` from the
   [Releases](https://github.com/atlasone514-beep/tacmonkey/releases) page.
2. Close the game and run the setup. It finds the game folder by itself (or pick it), and can
   download BepInEx for you from the official build server.
3. Start the game once: the first start with BepInEx takes a minute or two.
4. Open **TACMonkey** from the Start menu. On first start it offers to import buttons you
   already have.

Windows may warn that the setup is from an unknown publisher (it isn't code-signed): click
**More info > Run anyway**. To remove it, run the setup again and use its **Uninstall...** button.

### The 2.0 window

From 2.0, TACMonkey opens in a new window (Microsoft Edge WebView2, which Windows 10 and 11
normally have): Scripts, Box events, Daily, Shops (with a search box for shops and items), VCR,
Leaves, Buttons and Settings, with the messages on the right and **Pause F8** / **Stop F9** at the
top. Everything runs the same farms as before, on the same buttons, scripts and settings.

The 1.9 window is still there: **Settings > Open the old window**, or turn on **Start in the old
window**. **Customize** opens it for editing scripts. If a PC has no WebView2, TACMonkey opens
the old window by itself and says why in its log.

### Updates

On start, TACMonkey asks GitHub whether a newer release exists (turn this off with **Check for
updates when TACMonkey starts**, or press **Check now**). If there is one, a bar offers
**Update** (in the 2.0 window: the yellow **Update to ...** button at the top). The new setup is downloaded and checked against the release's `SHA256SUMS.txt`.
TACMonkey then closes, the setup updates the app and the mod (BepInEx is left as it is), and
the app opens again. Buttons, scripts and settings stay. Close the game first so the mod can be
updated too. Running the new setup by hand works the same way.

If the game has a different mod version than the app expects, the log says so.

### Health, Send report, Start the game (2.9)
Settings > **Health** looks at what TACMonkey needs: the game and its picture, the mod's version and
speed, the picked script, disk, memory, and errors of the last 24 hours.

- **Start the game** opens Tagatame Launcher, presses its Play, waits for the mod and goes to the home
  screen. If the launcher shows an update instead of Play, press that yourself; it carries on once
  the game opens. My Day does the same when the game is closed, also when it closes in the middle
  of a task (a task is taken up again twice at most). A frozen game isn't closed for you.
- **Send report** makes one zip in the reports folder: the last two days' log, errors.log, settings,
  end reports and the newest stuck and popup pictures. Nothing is uploaded. Tokens, chores and your
  Windows user name are left out; the pictures show the game as it was on screen.

### Farm stats (2.9)
TACMonkey writes down what its farms do, one line per event, in the `stats` folder: which stages and
scripts ran, how long they took, the drops and AP refills, popups, and where something got stuck.
After a farm it uploads the new lines to the TACMonkey database, to find problems and work out drop
rates. It's on by default; Settings > **Share farm stats** turns the upload off (the file on your PC
stays).

- In it: a random id made for your PC, the TACMonkey and mod versions, stage and item names, and the
  names you gave your scripts and their steps.
- Never in it: your Windows, PC or game name, folders, error texts, pictures, chores, party names.
- The key inside TACMonkey can only add lines: it can't read, change or delete any
  (`docs/stats-supabase.sql`).

## Layout

| Folder | What's in it |
|---|---|
| `app/` | The story farm (`farm.py`, with `app_config.py` for the version and folders, `gamewin.py` for the game window and the mod connection, `script_store.py` / `script_share.py` / `flow_data.py` for scripts, `vision.py` for finding buttons and `item_goal.py`), its window (`farm_ui.pyw`, with `farm_ui_box.py`), the Genesis / Ex Genesis farm (`genesis_farm.py`), the box event farm (`box_farm.py`), the Daily run (`daily_farm.py`, `daily_model.py`), the coin shop scanner (`shop_scan.py`, `shop_model.py`), the event scanner (`event_scan.py`), the shared mod client (`mod_client.py`), live data (`live_data.py`, `texts.py`) and unit portraits (`portraits/`) |
| `data/live/` | What the Dev page publishes: box events, pushed scripts and changed wording (every TACMonkey downloads it) |
| `mod/TACAutoTap/` | BepInEx 6 IL2CPP plugin: presses UI buttons from inside the game over 127.0.0.1:47613 |
| `tools/` | `modtest.py` (talk to the mod by hand), Genesis loot reader (`--extra` for Extra stages) and reports, and the BepInEx loader patcher |
| `data/genesis/` | Unit shard drops of all 95 Genesis Hard stages (table, list, full loot CSV, raw results), and what the Extra stages drop |
| `installer/`, `release/` | The setup program and the script that builds a release |
| `docs/NOTES.md` | How the mod setup works and what was checked |

## Run the farm

1. Install Python 3.11+ and run `pip install -r app/requirements.txt`.
2. Double-click `app/farm_ui.pyw`.
3. A fresh copy has no button images. On first start it offers to import them from another copy
   (any folder with a `buttons` and/or `scripts` folder). You can also do it later with
   **Customize > Import buttons**, or capture your own there.

Without the mod, the farm uses touch taps (the game window must stay uncovered). With it, a script only touches a button the mod could not press for 15 seconds.

**Item goals:** under *Stop when*, a list of items, each with a number (1.8.4; a script made
before has its one goal as the list's first entry). It shows 5 at a time; **Show all** (1.9.2)
opens it to 15. **Copy / move...** puts ticked goals on another script (pictures and
readings too; an item it already has gets the copied number). Open a results screen and press **Pick from
results** to add one of its drops (it reads the name, the "(Owned: N)" and cuts the icon). On each
results screen the farm finds every listed item by name, through the mod, and reads its Owned:
the listed items that drop there are that stage's goals, the rest are left alone, and the script
stops on the results screen once all of them have reached their number. So one list covers a
script that farms several stages (one coin per stage). Without the mod an item needs its picture
(**Picture...**: capture or a file; the farm matches the top of it, since the drop count is drawn
over the icon's bottom) and the runs it dropped in are counted instead. The list is saved with
the script and travels in a shared `.tacscript`. The list shows five rows and scrolls for more
(1.9); a goal just picked scrolls into view.

**Test buttons on screen** shows each image's score. "Shape matches, but colours are off" means the
picture is found but its colours differ, so it isn't tapped (another screen state, or a dimmed
screen). Images grabbed at another window size are fine: the farm resizes them and compares
colours after a light blur.

**Game in the background:** a script needs the game's picture. Covered by other windows is
fine (with the mod, taps work there too); **minimized is not**, since Windows doesn't draw a
minimized window. While there's no picture the log says why: minimized, not found, or a black
picture (some PCs stop drawing a covered window: keep part of it visible, or turn off
"Optimizations for windowed games" in Windows Settings > Display > Graphics). If the picture
stops changing for 20 s the log says so too, and **Test buttons on screen** reports whether the
picture is live. The Genesis farm doesn't use the picture, only the mod.

**The game's own picture (mod 1.3):** with TAC Auto Tap 1.3, when Windows' picture comes back
black, or stops changing while the game shows something else, the farm reads the frame from inside
the game instead (the mod's `shot` command) and says so in the log; after a minute it tries
Windows' picture again. On PCs where Windows' picture works, nothing changes.

**Notifications:** when a script, the box farm, Genesis or Ex ends by itself (finished, a goal
or limit reached, an error), Windows shows a notification with the reason (and the shards got).
Pressing Stop or F9 doesn't notify. Turn it off in Settings: *Windows notification when a script
or farm finishes*. Focus Assist / Do not disturb hides it like any other notification.

**Finish and go home:** with a run limit set, tick *Then finish the last quest and go to the
home screen* (needs the mod). With the mod, runs are counted on results screens, so the last
quest is already finished when the limit is reached; the farm stops there and walks back to the
home screen with the menu map. Without the mod and a counter step that starts a run (Go or Try
Again), the last quest is played to the end and Go isn't pressed again.

**Errors:** an unexpected error is logged in the window and its full details are added to
`errors.log` in the TACMonkey folder. If the AP refill misses a button, the farm tries the
refill again (it stops after 3 failures in a row).

## Scripts

**Customize** (1.9) shows a script as its priority list: one row per step, checked top to bottom
on every scan. When two are on screen at once, the higher one is tapped. Drag a row by its ⠿ to
move it. A step is one button; its pictures are its *looks* (variants).

Click a row to open it in place:
- **Looks:** each has a ⋯ menu: re-capture from the game, replace from a file, move to another
  step (or a step of its own), press in every script, remove. **+ Add a look** captures another
  look, loads one from a file or picks one from your other scripts.
- **When seen:** one choice per step: *Tap it*, *Tap the highest one* (the newest quest or act is
  at the top), *Tap another button…* (the farm finds that button and taps it instead; if it isn't
  up yet it waits, and says so after 5 s) or *Tap a fixed spot…* (drag a small box on a capture;
  its centre is tapped).
- Two ticks: *Tap an empty spot first* (screens that close on a tap anywhere) and *It's the
  new-quest button* (tells when an act is finished). **Remove step** takes it out of the script.

Every change is saved at once. The note at the bottom says what changed, with **Undo** (also
Ctrl+Z, back through the last 30 changes). During a run, the step just pressed is outlined in
yellow. **+ Add button** opens a picker: capture a new button, load one from a file, or click one
of the buttons your other scripts use. **Usual order** opens a panel beside the list with the
order your runs go through the steps (learned from runs, view only), the side paths and the steps
never seen. The ⋯ menu has Export / Import script, Import buttons, the buttons pressed in every
script, the button library (see which scripts use a picture, delete it) and, for a script with
its own order, *Steps back in the default order*. A built-in action (AP refill) is a row of its
own with an On tick.

**Runs** (rebuilt in 1.9.1.1): one visit to a results screen is one run. With the mod it's seen
when the farm's own tap presses End Quest / Try Again! (the mod says which button it pressed), or
in the mod's list as a backup. The Runs line at the top of Customize picks a counter step (*or
when [step] is pressed*):
- a step on the results screen ("back" in a multiplayer script, "end quest") counts its visit,
  with or without the mod;
- a step that starts a run (Go, Try Again) can't tell a run finished: with the mod it's only used
  when no results screen was seen after 3 presses, or the mod stopped answering for 15 s, and only
  from then on. Pressed again within 10 s it's the same run (AP ran out: Go, leaf, Go).

Taps on one results screen are one run: the x2 taps, a level-up or Peddler popup between them, a
screen that stays up. The log's fallback line lists the buttons the mod pressed, for a bug report.

**Button names are free.** `go.png`, `try again.png` and so on all work. The priority and the
looks are saved in the script, not in file names. A new button goes to the bottom of the
list; without an order of its own, a script's steps follow the usual run order (quest, skip,
hire, go, auto, end quest, act). Names starting with `x_` are markers, which are only looked at
and never tapped (`x_quest_done` and `x_back` drive act switching); they're listed under the steps.

**Old numbered names** (`06_go`, `09_endquest`) still work: `01` gets topmost + new quest, `08`
the empty spot, `10` topmost, and `09` is the default run counter. TACMonkey offers once to
**tidy** them into plain names (`go`, `end quest`); the Buttons page has the same button. Every
script keeps running as before, and a backup zip of `buttons/` and `scripts/` is saved first.

**Known popups:** when the mod is running, the farm and the Genesis farm answer these by
themselves: the Peddler Shop (**View Later**), the Vision Clear Reward (**OK**) and the
monthly Login Bonus (**Close**; its free **Receive** is left for you) and Level Up (**Close**).
The list is `KNOWN_POPUPS` in `gamewin.py`: each popup is found by its object's name in the mod's
list and answered with one safe button. Buttons that spend gems or open a shop are never added.

**Couldn't reach the server** (1.9): "サーバーとの通信に失敗しました。" with リトライ / タイトル画面 gets
**Retry** (リトライ), up to 5 times 10 s apart; if it's still there, the farm pauses and sends a
notification (Resume or F8 carries on). The title screen button is never pressed. It's found by
its two buttons' texts; the first time it shows, the log notes its object's name.

**Open slots in your party** (1.9): "There's one or more open slots in your party. Start anyway?"
(Road to the Top's fixed party) gets **Confirm** in the Daily run and the VCR farm, but only
within 15 s of their own Go.

**Unknown popups** (1.9.2): when a farm or script has been stuck a while, it looks for a window
no farm knows. It saves a screenshot and the window's texts in the `popups` folder (once a
session), then closes it only through **Close**, **Later**, **Cancel** or **Back** - never OK,
Buy, Exchange or Summon. With none of those, a built-in farm pauses and says so. A screen no route
knows is handled too: a results screen is left with End Quest, a battle is waited out, a loading
screen given 30 s.

**From the title screen** (1.9.2): Box events, Genesis, Daily and Shops can start on the game's
title screen too. The farm taps to start and waits for the home screen. VCR still starts on an
open quest.

**Every script:** for other popups that can show up in any script (or the Peddler Shop without
the mod), capture the button once and pick **Press in every script** in its look's ⋯ menu. Every
script then checks it before its own steps. It isn't part of any script's steps or priority.

**Sharing:** **Export script** writes one `.tacscript` file with the images the script uses,
plus its steps, priority, run counter, tap spots, "When seen, press" choices (and the buttons
they press), learned order and item goals. Files exported by older versions still import. Your friend opens it with
**Import** (main window) or **Import script** (Customize). It becomes a new script with its own
copy of the images, so nothing they already have is overwritten. Then they press **Test buttons
on screen** to see whether the images match on their window.

## Box events

The **Box events** page has two tabs along the top: **Box events** (box event and Genesis units)
and **Genesis Ex** (the Extra stages, by chapter).

**Box events tab:** every box event that's live, with a tile per unit whose Soul Shards its
quests drop (portrait, name, quests, how many are left today). Tick units (the number beside a
ticked unit is how many of its quests to farm) and press **Start box farm**: it opens Quest >
Event, goes into each event, and skips the quests that drop those units, with the same skip, AP
refill (Leaves), popups, grace period and pause as the Genesis farm. Needs the mod. The search box
filters units by name. Portraits are only pictures; nothing is found by them.

**Main units:** an event can have main units (marked on the Dev page, optional, any number). They
show first with a *Main unit* badge, and the event's other units are folded under "N other units"
(click to open; a search or a ticked unit shows them anyway). Events without main units show
every unit. A unit that drops in several events shows once: under the event it's a main unit of,
else the first one.

**Solo stages only** (under the search, for box events; Genesis has its own): a quest that also
drops another unit's Soul Shard is left out, unless every unit on it is ticked. A unit with only
shared quests keeps them all and gets a `*`. The tiles' counts, the Archive counter and the farm
follow it (Qilin's Eins: only Hard 5).

The Genesis Hard units have their own section below, **Genesis (Hard)** (with *Solo stages
only*). One **Start** runs a queue: each box event with ticked units as its own job, one after
another, then Genesis, chapter by chapter (each chapter opened once). A job that stays stuck
after its grace periods is given up and the next one starts (the end says which). Stop and pause
cover the whole queue, and the Leaves limits count across it.

**Finding the way:** between jobs (and after a stop, or with the game left on any menu) the farm
uses a map of the game's menus (`data/screen_map.json` plus the Event and Genesis screens in
`app/navigator.py`): it recognises the screen, presses Back until it's on the way, then the menu
buttons. Only Back and menu buttons are pressed.

**Daily counter:** quests done today are remembered until the game's reset at 00:00 GMT (the tab
shows how long until then). After a stop, Start goes straight to the quests that are left. Before
pressing a quest the farm reads its row's "used / max", so quests played by hand count too and
nothing is spent twice. Genesis Hard stages are counted the same way.

**Event Archives:** older box events live in Quest > Event > **Event Archives** (Boss Battle
Quest tab) and must be unlocked there for 24 hours. The farm finds an event there by its name when
it isn't in the live list. Those units carry an **Archive** tag, and the pill at the top counts
the archive events picked (3 a day): ticking a unit of a 4th event is refused with a warning. A
locked archive event is unlocked with the day's free unlocks, but only when one of its main units
is ticked: a ticked unit that also drops in other units' archive events farms those only if they
are already open, so the 3 a day aren't spent on them. OK is pressed
only if the dialog is for that event and says "Free once per day", read in full. Once it says
"Owned" (it would cost items) the farm presses Cancel and stops that job. Items and gems are never
spent. Needs TAC Auto Tap 1.3.1. Both are on by default; the Dev page has a switch for each
(the warning, the free unlock).

**Where the events come from:** a file on GitHub (`data/live/box_events.json`) that TACMonkey
downloads on start with the update check (or **Refresh** / **Check now**). Publishing a new box
event doesn't make a new release, so nobody gets an update prompt.

## Daily run

The **Daily** page runs each ticked once-a-day stage until today's attempts are used ("Available
x/y" in the game: x runs done of y), with a party picked per stage.

- **+ Add stages** lists every banner in Quest > Event > Daily Quests and Event Quest from a saved
  scan (`daily_scan.json`). Pick a banner, tick its stages, **Add**. **Rescan** reads every banner
  again; **Rescan this banner** reads one. The scan opens each banner and backs out: no runs, no AP.
- A banner with several stages shows as one group; its stages run back to back.

## Coin shops

The **Shops** page shows every shop in Shop > Coin Exchange Shop: how many of each item you've
bought, what's left and what's sold out, from a saved scan (`shops.json`). Tick what you want to
buy, and **Set … goal** adds the coins needed as an item goal on the script picked on the
Scripts page.

**Scan shops** opens each shop, reads it and closes it. It never presses an item (that opens
Confirm Exchange) or a shop's Update. Needs TAC Auto Tap 1.3.2 (its `shopitems` command).
**Sort by** orders the shop list: coins for all left, coins still to farm, coins owned, the share
you can buy, items not bought or sold out, name, or last read; the button next to it flips it.

## VCR farm

Every finished run adds 0.1% to each equipped memento's progress (錬金境界値 on the result
screen); at 100% the memento's VCR is earned. The **VCR** page replays the quest you're on until
every equipped memento is at 100%:

- Open any quest's team screen and press **Start VCR farm**.
- Each run: **Go** → the battle plays on auto → Quest Missions (closed by tapping empty space) →
  EXP count-up (skipped) → result screen → **Try Again!** → **Go** again. A "Peddler Shop:
  Bazaar Found!" popup gets **View Later**.
- After each run the log shows every memento's %. Once they're all at 100% or more, the farm
  stops on the result screen.
- **Use leaves when AP runs out**: refills with Alchemy Drops using the Leaves page's settings
  and limits. Off: the farm stops when AP runs out.

The farm reads the screen through the mod, so it doesn't need button images.

## Dev page (developer only)

**Ctrl+Shift+D** turns on a **Dev** page (saved in `dev.json`, only on that PC). It needs a
fine-grained GitHub token with *Contents: read and write* on this repository only (also kept in
`dev.json`, never shared).

- **Box event: Scan the open map.** Box events are laid out like Genesis (a page with QUEST, a
  map with a Normal / Hard switch, one node per stage). Open the event's map in the game, pick
  Hard / Extra / Normal beside the button and press **Scan the open map**: it switches the map,
  reads every stage from the map's own data (title, attempts, loot through the magnifier; never
  OK), then goes Back to learn which list the event is opened from (Boss Battle Quest or the Event
  Archives). The farm later finds its way there with the menu map, opens the event, and taps each
  stage's node (found on the map by its quest id). Hard only shows once the event's Normal stages
  are cleared.
- **Scanned events:** every draft and live event, one row each, with where it's opened from and
  its state (*Draft, not live* / *Live* / *Live, draft changed*). Each row has its own **Publish**,
  **Take off live** and **Remove draft**. Click a row for the name players see, the unit pictures
  and the main units (☆ main on a unit; optional, any number).
- **Box event: list-style events** (folded under *Older list-style scans*). With the game on Quest > Event: **Read event list**, pick the event, give
  it a name for players, then **Scan whole event** (goes in, reads every quest and its Loot, comes
  back), **Scan the open list** (the quest list you have open; put e.g. `Hard` in *Place* if the
  event has more than one list) or **Add the open Quest Details** (a quest's magnifier you opened
  yourself). Scans of a few places add up in a draft (`box_draft.json`). Nothing is pressed that
  spends AP or attempts. Each unit's portrait is guessed from its shard's id; click one to pick
  another. The event then has its row under *Scanned events*, published from there.
- **Scripts: push to everyone.** Pick a script, write what's new, **Push script**. Every TACMonkey
  then asks once: **Add it** (added as a new script, nothing of theirs is changed), **Not now**
  (asks on the next start) or **Never for this one**. A new push of the same script asks again.
  The file is checked against its SHA-256 before it's added.
- **Texts.** **Edit texts...** lists every piece of wording on the pages (search, built-in text,
  what players see). Changes go out with **Publish texts**. Text with `{fields}` keeps them; an
  edit that doesn't fit falls back to the built-in wording.

`app/event_scan.py` also runs on its own: `python event_scan.py` scans every event's quests and
loot into `event_scan.json` (`--survey` for quest rows only).

## Genesis farm

Needs the mod. Start from the home screen or anywhere in Genesis. Hard units are picked on the
**Box events** tab (under Genesis (Hard)); Extra chapters on the **Genesis Ex** tab.

- **Units (Hard):** tick the units whose shards you want. The number that appears beside a
  ticked unit is how many of its stages to farm, newest chapter first. Each stage is skipped
  with 3 skip tickets.
- **Ex chapters (Extra):** the third setting of the map's Normal/Hard switch, from Eulalia's
  chapter (ch7) on. Tick chapters; the number is how many of their 5 Extra stages to farm. Each
  has 1 attempt a day (1 skip ticket). Extra stages you haven't cleared by hand are locked and
  skipped.
- **Solo stages only:** leaves out a unit's stages that it shares with another unit, unless
  every unit on that stage is ticked. Units with only shared stages (marked `*`) keep them.
- **Pause** waits for the stage it's on to finish. You can play meanwhile: on **Resume** (or
  F8) the farm finds its way back to the chapter. F9 stops it.
- **Grace period (built in):** when the game answers slowly, every wait stretches (up to 3x)
  before anything counts as stuck. If a stage still gets stuck ("stuck after skipping", "team
  screen didn't open" ...), the farm gives the game 10 s, closes popups, goes back into the
  chapter and tries that stage again. It reads the stage's attempts first, so a skip that went
  through isn't spent twice. After 3 grace periods in one run it stops as before; each one is
  written to `errors.log`. Running out of Alchemy Drops stops at once.
- On Stop, the log shows the shards got so far; while it runs, the status line keeps a total.
  The Ex farm's summary lists only the six elemental Soul Shards, and the Ex page counts them
  up during the run (each stage's own line still lists its Diagram Pieces).

**Leaves (AP refill):** when AP runs out, the Genesis and Ex farms and the AP refill action
refill it with Alchemy Drops (the box event farm too). The **Leaves** row in the main window sets how many per refill
(7 by default), the most to use per session, and a number of owned drops to stop below. Leave
the last two blank for no limit. When a limit is reached, the farm stops instead of refilling.

## Build the mod

Needs the .NET 8 SDK and the game folder with BepInEx 6 (IL2CPP) installed and started once.

```
set TAC_GAME=<game folder with TagaReconstruction.exe>
dotnet build mod/TACAutoTap -c Release
```

Copy `mod/TACAutoTap/bin/TACAutoTap.dll` to `<game>\BepInEx\plugins\` with the game closed.
This game needs a patched `Il2CppInterop.Generator.dll` for BepInEx to load. See
`docs/NOTES.md` and `tools/patcher`.

## Build a release

```
set TAC_GAME=<game folder with BepInEx be.793 and the patched loader>
pip install pyinstaller
python release/build.py
```

Output: `build/dist/TACMonkey-Setup-<version>.exe`, `SHA256SUMS.txt`, `NOTICE.txt` and
`TACMonkey-manifest.json`.
Bump `VERSION` in `app/app_config.py` first. If the mod changed, bump its `Version` in `Plugin.cs` and
set `MOD_VERSION` in `app/app_config.py` to match (the build stops if they differ).

Publish with a `v<version>` tag and attach all four files. The app's update check needs the
setup exe and `SHA256SUMS.txt` on the release; with `TACMonkey-manifest.json` it also knows
whether the mod changes (if not, it doesn't ask to close the game):

```
gh release create v<version> build/dist/TACMonkey-Setup-<version>.exe build/dist/SHA256SUMS.txt build/dist/NOTICE.txt build/dist/TACMonkey-manifest.json
```
