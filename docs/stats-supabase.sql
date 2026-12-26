-- The farm stats database (app/stats.py). Run once in Supabase's SQL editor.
-- The app's publishable key can add rows and nothing else: no read, change or delete.
create table events (
  id          bigint generated always as identity primary key,
  received_at timestamptz not null default now(),
  v           smallint not null,          -- format of the line
  player      text not null,              -- random id per PC
  app         text not null,              -- TACMonkey version
  mod         text,                       -- mod version
  session     text not null,              -- one job: a farm, a script, a My Day task
  seq         integer not null,           -- line number within the session
  ts          timestamptz not null,       -- when it happened (UTC)
  type        text not null,              -- stage, script_run, refill, popup, ...
  data        jsonb not null,
  unique (player, session, seq),          -- a line sent twice is stored once
  check (octet_length(data::text) < 4000),
  check (length(player) < 40 and length(session) < 40 and length(type) < 30)
);
create table events_test (like events including all);   -- for tests of the upload

alter table events enable row level security;
alter table events_test enable row level security;

revoke all on events, events_test from anon, authenticated;
grant insert on events, events_test to anon;

create policy "app can add rows" on events for insert to anon with check (true);
create policy "app can add rows" on events_test for insert to anon with check (true);
