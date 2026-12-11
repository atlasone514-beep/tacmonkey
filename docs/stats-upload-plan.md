# Stats upload plan

**Goal.** Every TACMonkey records what its farms do (stages, shards, refills, popups, stuck spots, timings) and uploads it to a database you own.
- **For debugging:** what happened on someone's PC without asking them for screenshots.
- **For the drop-rate analysis:** the data in [the analysis doc](https://claude.ai/artifact/9aoSjjePRHjniiQQhGDUiB).

**Decisions already made:**
- Recording and upload are both **on by default**, with no popup. Your friends agreed to this.
- Settings has a tick to turn upload off.
- One line about it goes in the release notes and the README, since the release is public.

## How it fits together

```
each PC                                   online                     your PC
TACMonkey ── stats\2026-12-09.jsonl ──►  Supabase table "events" ──► tac-analysis\load.py
(writes a line per event; uploads         (insert-only key in the     (pulls new rows, keeps a
 new lines after each farm session)        app; can't read or delete)  local copy, builds tac.duckdb)
```

## 1. Your setup (once, about 15 minutes)

You do this part: it's an account in your name.
1. Create a free Supabase account and a project (any name and region).
2. In its SQL editor, run the script below (it's also shipped as `docs/stats-supabase.sql`).
3. Send me the **project URL** and the **anon key**. The anon key is meant to sit in an app, and the rule below limits it to adding rows.
4. **Keep the service key to yourself.** It goes only in `tac-analysis\.env`, never in the app or the repo.

```sql
create table events (
  id          bigint generated always as identity primary key,
  received_at timestamptz not null default now(),
  v           smallint not null,          -- record format version
  player      text not null,              -- random id per PC, e.g. p_7f3a91c2
  app         text not null,              -- TACMonkey version
  mod         text,                       -- mod version
  session     text not null,
  seq         integer not null,           -- line number within the session
  ts          timestamptz not null,       -- when it happened (UTC)
  type        text not null,              -- stage, refill, popup, ...
  data        jsonb not null,
  unique (player, session, seq),          -- a line sent twice is stored once
  check (octet_length(data::text) < 4000),
  check (length(player) < 40 and length(session) < 40 and length(type) < 30)
);
alter table events enable row level security;
create policy "app can add rows" on events for insert to anon with check (true);
-- no select / update / delete policy: the app's key can only add
```

**Size.** About 6 accounts come to roughly 1,500 lines a day, around 0.6 MB. The free tier's 500 MB lasts well over a year.

**Inactivity.** Supabase pauses free projects after a week without activity. Daily uploads should count as activity, but check this the first week.

## 2. The app: `app/stats.py` (new, ~150 lines)

**Recording**

`stats.event(type, **fields)` adds one JSON line to `stats\YYYY-MM-DD.jsonl` in the app folder. Updates only replace `_internal`, so the folder survives. Each line carries:
- the common fields: `v`, `player`, `app`, `mod`, `session`, `seq`, `ts`, `type`;
- the event's own fields.

Other details:
- **It never stops a farm.** Every write is wrapped: a disk error just skips the line.
- **Player id.** `p_` plus 8 random hex characters, made once and saved in `stats\id.json`. It's not derived from the PC or the user name.
- **Sessions.** A new session id at each farm Start (`s_` plus date, time and 4 random characters). `seq` counts up from 1.
- **Runs from source (`python farm_ui.pyw`)** write to `stats\dev\` and never upload, so your test runs don't mix into the data.

**Uploading**

- **When.** After every farm session ends, and once a minute after the app opens (to catch leftovers from a crash or an offline day).
- **How.** On a background thread, `urllib`. That's already used by the updater, so there's nothing new to install.
- **What it sends.** The lines not yet sent, in batches of up to 500, as `POST {URL}/rest/v1/events`. The request carries the anon key and `Prefer: resolution=ignore-duplicates,return=minimal`.
- **Keeping track.** `stats\sent.json` holds how far each day file has been sent. It moves forward only after a batch succeeds.
- **Failures.** On a failure (no internet, Supabase down) it tries again next time. It never retries in a tight loop and never shows an error, just one muted log line: `(stats upload failed - will try again later)`.
- **Old files.** Files older than 60 days are deleted once they're fully sent.
- **The Settings tick.** **Share anonymous farm stats**, on by default. Turned off, the app still records locally (for a future Report a problem button) but sends nothing.
- **Where the URL and key live.** In `app_config.py` (`STATS_URL`, `STATS_KEY`). Changing the key means a new release. That's fine, since releases are frequent.

**Never in the file:**
- file paths, the Windows user name or the PC name;
- error text or tracebacks;
- screenshots;
- Discord names.

Error causes are recorded as short codes (`team_screen`, `rewards_wait`, `server_error`), never the message itself.

## 3. What gets recorded, and where it hooks in

Most farms share `GenesisFarm` (genesis_farm.py), which Box and VCR also build on, so most hooks sit there once.

| Event | Fields | Hook |
|---|---|---|
| `session_start` | farm (genesis, ex, box, vcr, daily, script), mode, picks, leaf settings, window size | each farm's Start, in farm_ui_* |
| `session_end` | outcome (finished, stopped, leaf_limit, error, stuck), stages, shards, leaves used, mod reply count / median / max | the same, at the end |
| `stage` | stage key or quest id, chapter or event, skips, shards per unit, owned after, attempts before, secs, rewards_wait, represses, outcome | `GenesisFarm.got_shards` / `miss`, timed from `farm_stage` |
| `refill` | leaves, leaves_left | `GenesisFarm.replenish_ap` |
| `popup` | which known popup | `dismiss_popup` / `close_popups` |
| `grace` | stage, cause code, retry n, lag stretch | `GenesisFarm.grace` |
| `stuck` | the window class on screen, last step | where a job is given up |
| `daily_row` | stage, the raw row text, used / limit read | `DailyFarm.read_count` (the Road to the Top kind of bug) |
| `item_run` | item, gained, owned, goal | farm.py `on_goal` |
| `script_run` | script, run n, step that counted it | farm.py run counter |
| `vcr_run` | each memento's % | vcr_farm |
| `picture` | windows or game, why it switched | the picture check |

**AP before and after each stage** needs the mod's status command. That waits for a later mod release, and the field stays empty until then.

## 4. Your side: `D:\programs\tac-analysis\`

```
tac-analysis\
    .env          SUPABASE_URL, SUPABASE_SERVICE_KEY   (git-ignored)
    raw\          events-2026-12.jsonl ... a local copy of every row
    ref\          stage data (tacdatabase.com), box_events.json, releases
    load.py       pull -> raw\ -> tac.duckdb
    tac.duckdb    the database (git-ignored)
    sql\          the views that answer the questions
    notebooks\
```

`load.py`:
1. **Pull.** Asks Supabase for rows with `id` above the last one it has, using the service key, 1,000 at a time.
2. **Back up.** Appends them to `raw\`. Supabase is not the only copy: if the project is ever lost, `raw\` still has everything.
3. **Check.** Drops rows that don't make sense: unknown app versions, timestamps in the future, more shards than skips allow, negative leaves. The anon key can only add rows, but anyone could add junk.
4. **Build.** Rebuilds `tac.duckdb` from `raw\` into the doc's tables (`fact_stage`, `fact_drop`, `fact_refill`, `fact_issue`, `fact_session`, and the rest).

One command a week, or whenever you like: `python load.py`.

## 5. Order of work

1. **You:** the Supabase project and the SQL above.
2. **App:**
   - `stats.py`;
   - the hooks in the table;
   - the Settings tick;
   - the release notes and README lines.

   Ships in the next TACMonkey release. 1.9.1 is the natural one: it already holds the Road to the Top fix.
3. **Analysis:** `load.py` and the first SQL views, once a few days of rows exist.
4. **Later:**
   - a **Report a problem** button: zips the day log, the stats file and `errors.log` with paths stripped;
   - mod AP status for `ap_before` / `ap_after`;
   - the dashboard.

## 6. Testing before release

- **Writer.** Unit tests: every event type writes valid JSON with the common fields. Lines with a path in them are refused (a guard that rejects anything containing `:\` or `\Users\`).
- **Upload against a test table.** Use `events_test` in the same project, with the same SQL.
  - A normal session uploads and `sent.json` moves forward.
  - Offline: nothing is lost, and it all goes up later.
  - TACMonkey killed mid-upload: re-sent lines are ignored (no duplicates).
  - A 10,000-line backlog goes up in batches.
  - The tick turned off sends nothing.
- **A live farm run on your PC** (Genesis, box and Daily): the rows look right in Supabase, and the farm is no slower. Uploads only happen between sessions.
- **The 1.9 logic checks still pass.**

Nothing gets built until you give the go.
