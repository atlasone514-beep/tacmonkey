/* TACMonkey 2.0 window: every page draws from api.py (window.pywebview.api, or web_bridge.py's
   /api/<method> in a plain browser). poll() a few times a second brings log lines, status and the
   queue's progress; a page is redrawn when its data changes, never per log line. */
"use strict";
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const num = n => n == null ? "–" : Number(n).toLocaleString("en");
const clock = s => { s = Math.max(0, s | 0); const h = s / 3600 | 0, m = (s / 60 | 0) % 60, x = s % 60;
  return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(x).padStart(2, "0"); };
const bare = s => String(s ?? "").replace(/^\d\d:\d\d:\d\d /, "").trim();   // the farms put their own time first
const perHour = r => r.elapsed >= 60 && r.runs ? (r.runs * 3600 / r.elapsed).toFixed(1) : "–";
const hm = t => { const d = new Date(t * 1000), p = n => String(n).padStart(2, "0"); return p(d.getHours()) + ":" + p(d.getMinutes()) + ":" + p(d.getSeconds()); };
const hotkeys = () => (S.poll.keys || ["F8", "F9"]);
const ACT = {}, CHG = {};   // more pages' clicks and changes (editor.js: Customize and Dev)

async function call(name, ...args) {
  try {
    if (window.pywebview && window.pywebview.api && window.pywebview.api[name])
      return await window.pywebview.api[name](...args);
    const r = await fetch("/api/" + name, {method: "POST", body: JSON.stringify(args)});
    const j = await r.json();
    if (j && j.error) throw new Error(j.error);
    return j;
  } catch (e) { toast("Something went wrong: " + e.message); console.error(name, e); return null; }
}

// 2.5.3: Settings is the gear at the top left (Leaves and Buttons are its tabs), Ex Genesis is on
// the Box events page, and VCR is gone
const PAGES = [["today", "My Day"], ["scripts", "Scripts"], ["box", "Box events"], ["shops", "Shops"], ["dev", "Dev"]];
const SET_TABS = [["general", "General"], ["leaves", "Leaves"], ["buttons", "Buttons"], ["health", "Health"]];
const OLD_PAGES = {ex: "box", leaves: "settings", buttons: "settings", vcr: null};   // saved by 2.5.2 and before
const S = {page: "scripts", seq: 0, poll: {state: "idle"}, data: {}, pics: null, search: "", shopSearch: "", shopShow: "all",
  info: {}, setTab: "general", fresh: new Set(), stale: false, busyLoad: false, boxOpen: new Set(), go: null};

/* ---------- small pieces ---------- */
const dayName = () => { const n = (S.data.today && S.data.today.name) || S.info.day || "My day"; return n === "My day" ? "My Day" : n; };
const qBtn = html => S.info.queue ? html : "";   // the task queue is held out of 2.0 for now (api.QUEUE)
const tg = (act, on, label, extra = "") => `<button class="opt" data-act="${act}" ${extra}><span class="tg" role="switch" aria-checked="${!!on}"></span>${label}</button>`;
const runsStep = v => { const b = (d, t) => `<button data-act="runs" data-d="${d}" aria-label="${d > 0 ? d + " more" : -d + " fewer"}">${t}</button>`;
  return `<span class="step">${b(-5, "−5")}${b(-1, "−1")}<input data-in="runs" inputmode="numeric" value="${v || "∞"}" aria-label="Runs">${b(1, "+1")}${b(5, "+5")}</span>`; };
const stepper = (act, v, blank = "") => `<span class="step"><button data-act="${act}" data-d="-1" aria-label="Less">−</button><input data-in="${act}" inputmode="numeric" value="${v == null || v === "" ? blank : esc(v)}" aria-label="Value"><button data-act="${act}" data-d="1" aria-label="More">+</button></span>`;
function row(o) {
  const tag = "div";   // a div even when clickable: rows can hold their own buttons (Retry, ↑ ↓)
  return `<${tag} class="row ${o.act ? "click" : ""} ${o.cls || ""}" ${o.act ? `role="button" tabindex="0" data-act="${o.act}" data-k="${esc(o.k)}"` : ""}>` +
    `<span class="pos">${o.pos}</span><i class="bar" style="background:var(--${o.c || "off"})"></i>` +
    `<div style="min-width:0"><div class="t">${o.t}</div><div class="d"${o.tip ? ` title="${esc(o.tip)}"` : ""}>${o.d || ""}</div></div>` +
    `<div class="tm">${o.extra || ""}${o.tm != null || o.sm ? `<span class="stack">${o.tm ?? ""}${o.sm ? `<small>${o.sm}</small>` : ""}</span>` : ""}</div></${tag}>`;
}
function msgs(list, title) {
  const m = (list || []).map(e => `<div class="msg ${e.tag || ""}"><time>${hm(e.t)}</time><span>${esc(bare(e.text))}</span></div>`).join("");
  return `<section class="rc"><h2>${title || "Messages"}</h2><div class="scroll" id="msgs">${m || '<div class="empty">Nothing yet this session.</div>'}</div></section>`;
}
function badge() {
  const st = S.poll.state;
  return st === "live" ? '<span class="badge live">LIVE</span>' : st === "paused" ? '<span class="badge paused">PAUSED</span>'
    : st === "stopping" ? '<span class="badge stopped">STOPPING</span>' : '<span class="badge">READY</span>';
}
const busy = () => S.poll.state !== "idle";
/* this run's shards (box events, Genesis, Ex), from the farm's status line: every one shows,
   where the foot line cuts them off */
function haul() {
  const st = S.poll.status || "", m = /(Elemental s|S)hards this run: (.*)$/.exec(st);
  if (m) S.haul = {job: S.poll.job, head: st.slice(0, m.index).replace(/[\s·-]+$/, ""), list: m[2] === "none" ? [] : m[2].split(", ")};
  const h = S.haul, mine = busy() && (S.poll.kind === S.page || (S.page === "box" && ["box", "ex"].includes(S.poll.kind)));
  if (!h || !mine || h.job !== S.poll.job) return '<div id="haul" hidden></div>';
  const chips = h.list.map(x => { const k = /^(.*) x(\d+)$/.exec(x); return `<span class="sh">${esc(k ? k[1] : x)}${k ? `<b>×${k[2]}</b>` : ""}</span>`; }).join("");
  return `<section class="haul" id="haul"><div class="th">Shards this run<span>${esc(h.head)}</span></div><div class="shs">${chips || '<span class="empty">None yet</span>'}</div></section>`;
}
function toast(t) { const e = $("#toast"); e.textContent = t; e.classList.add("show"); clearTimeout(e._t); e._t = setTimeout(() => e.classList.remove("show"), 2800); }
const DROP = '<svg viewBox="0 0 24 24"><path d="M12 3c3.2 4.2 6 7.3 6 11a6 6 0 0 1-12 0c0-3.7 2.8-6.8 6-11z"/></svg>';
// a page's start button sits in the top bar, next to Pause and Stop (paintTop draws it)
const goBtn = (act, label, extra = "") => { const k = /data-k="([^"]*)"/.exec(extra);
  S.go = {act, label, k: k ? k[1] : "", off: /\bdisabled\b/.test(extra)}; return ""; };

/* ---------- loading ---------- */
const LOAD = {today: async () => { const v = await call("today"); if (v && S.dly) S.data.daily = await LOAD.daily(); return v; }, scripts: k => call("scripts", k || null), box: async () => { const v = await call("box_view"); if (v) v.ex = await call("ex_view"); return v; },
  daily: async () => { const v = await call("daily_view"); if (v && S.picker) v.picker = await call("daily_picker", S.picker.bid); return v; }, shops: k => call("shops_view", k || null, S.shopShow),
  settings: async () => { const v = await call("settings_view"); if (v && S.setTab === "buttons") v.btn = await call("buttons_view"); if (v && S.setTab === "health") v.health = await call("health"); return v; }};   // + customize, dev: editor.js

async function load(page = S.page, arg) {
  S.busyLoad = true;
  const d = await LOAD[page](arg);
  S.busyLoad = false;
  if (d) { S.data[page] = d; if (page === S.page) draw(); }
}
async function go(page) {
  S.page = page; call("set_page", page);
  draw();   // the old data at once, then the fresh
  await load(page);
}

/* ---------- drawing ---------- */
function draw() {
  $("#nav").innerHTML = PAGES.filter(([k]) => (k !== "dev" || S.info.dev) && (k !== "today" || S.info.queue))
    .map(([k, n]) => `<button data-page="${k}" ${k === S.page || (k === "scripts" && S.page === "customize") ? 'aria-current="page"' : ""}>${k === "today" ? esc(dayName()) : n}</button>`).join("");
  S.page === "settings" ? $("#gear").setAttribute("aria-current", "page") : $("#gear").removeAttribute("aria-current");
  const d = S.data[S.page];
  const keep = [...document.querySelectorAll("#page .scroll, #page .units")].map(e => e.scrollTop);
  const focus = document.activeElement && document.activeElement.id;
  S.go = null;
  $("#page").innerHTML = d ? R[S.page](d) : "";
  document.querySelectorAll("#page .scroll, #page .units").forEach((e, i) => { if (keep[i]) e.scrollTop = keep[i]; });
  if (focus === "search" || focus === "shopsearch") { const s = $("#" + focus); if (s) { s.focus(); s.setSelectionRange(s.value.length, s.value.length); } }
  paintTop();
}
function paintTop() {
  const p = S.poll, st = p.state;
  const pb = $("#pause"), sb = $("#stop");
  // 2.5.3: Start and Pause are one button - the page's start while nothing runs, Pause /
  // Continue while something does (whichever page it was started from); Stop stays apart
  pb.hidden = st === "idle";
  pb.disabled = st === "stopping";
  sb.disabled = st === "idle";
  const [kp, ks] = hotkeys();
  pb.innerHTML = st === "paused" ? `Continue <kbd>${kp}</kbd>` : `Pause <kbd>${kp}</kbd>`;
  sb.innerHTML = `Stop <kbd>${ks}</kbd>`;
  pb.classList.toggle("on", st === "paused");
  const gb = $("#go"), g = S.go;
  gb.hidden = !g || st !== "idle";
  if (g) { gb.textContent = g.label.replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"');
    gb.dataset.act = g.act; gb.dataset.k = g.k; gb.title = gb.textContent; gb.disabled = busy() || g.off; }
  const u = p.update, ub = $("#upd");
  if (ub) {
    ub.hidden = !u || S.updLater === (u && u.version);
    if (u) {
      ub.disabled = !!u.busy;
      ub.textContent = u.busy ? `Downloading ${u.pct || 0}%` : u.ready ? `Install ${u.version}` : `Update to ${u.version}`;
    }
  }
  const f = p.foot || {};
  const what = p.job ? `<b>${esc(p.job)}</b>${p.status ? " · " + esc(p.status) : ""}` : "Nothing running";
  const full = p.job ? p.job + (p.status ? " · " + p.status : "") : "";
  $("#foot").innerHTML = (S.info.queue ? `<span><b>${f.done || 0}</b> done</span><span><b>${f.out || 0}</b> stopped</span>` +
    `<span><b>${f.run || 0}</b> running</span><span><b>${Math.max(0, f.later || 0)}</b> to go</span>` : "") +
    `<span class="st" title="${esc(full)}">${what}</span><span class="sp"></span><span>TACMonkey ${esc(S.info.version || "")} · mod ${esc(S.info.mod || "")}</span>` +
    `<button id="openlog">Open log</button>`;
}

const R = {};

/* 2.5: a task's time limit (the routine leaves a task after it): a clock beside ↑ ↓, a menu */
const LIMITS = [15, 30, 60, 90, 120, 180, 240];
const mins = m => m < 60 ? m + " min" : (m / 60) + " h";
function limBtn(t) {
  return `<button data-act="qlim" data-k="${esc(t.id)}" aria-label="Time limit for ${esc(t.title)}" title="Time limit: ${mins(t.mins)}${t.own_mins ? "" : " (default)"}">⏱</button>`;
}
function limMenu(btn, id) {
  const t = S.data.today.tasks.find(t => t.id === id);
  const r = btn.getBoundingClientRect(), app = $("#app").getBoundingClientRect();
  const mark = on => on ? " ✓" : "";
  const items = [`<button data-lim="${esc(id)}|0">Default (${mins(t.own_mins ? (t.kind === "script" && !t.runs ? 60 : 180) : t.mins)})${mark(!t.own_mins)}</button>`]
    .concat(LIMITS.map(m => `<button data-lim="${esc(id)}|${m}">Stop after ${mins(m)}${mark(t.own_mins && t.mins === m)}</button>`));
  $(".menu")?.remove();
  const m = document.createElement("div");
  m.className = "menu"; m.innerHTML = items.join("");
  m.style.left = (r.left - app.left) + "px"; m.style.top = (r.bottom - app.top + 4) + "px";
  $("#app").appendChild(m);
}

/* My Day (2.5): the day's routine as the tower */
R.today = d => {
  const tasks = d.tasks, on = tasks.filter(t => t.on);
  const run = tasks.find(t => t.st === "run");
  let n = 0;
  const tower = tasks.map(t => {
    const ticked = t.on || t.st !== "off";
    const pos = t.st === "out" ? "OUT" : ticked ? ++n : "–";
    const c = t.part ? "yel" : {done: "grn", out: "red", run: "yel", stopped: "red"}[t.st] || "off";
    const tm = t.st === "out" ? null : t.took != null ? clock(t.took) : t.st === "later" ? "" : "";
    const sm = t.st === "out" ? "" : t.start || (t.on ? "queued" : "off");
    const extra = t.st === "out" ? `<button class="btn sm red" data-act="retry" data-k="${t.id}" ${busy() ? "disabled" : ""}>Retry</button>`
      : d.running ? "" : `${t.kind === "chore" ? choreBtns(t) : ""}${oneBtn(t)}<span class="mv">${t.kind === "chore" ? `<button data-act="chsteps" data-k="${esc(t.chore)}" aria-label="Steps of ${esc(t.title)}" title="Its steps">≡</button>` : ""}${limBtn(t)}<button data-act="up" data-k="${t.id}" aria-label="Move up">↑</button><button data-act="down" data-k="${t.id}" aria-label="Move down">↓</button>${t.kind === "script" || t.kind === "chore" ? `<button data-act="rm" data-k="${t.id}" aria-label="Remove from My Day">×</button>` : ""}</span>`;
    return row({act: d.running ? null : t.kind === "daily" ? "qdaily" : "qtick", k: t.id, pos, t: esc(t.title), tip: t.st === "out" || t.st === "stopped" || t.part ? t.note : "",
      d: esc(t.st === "out" || t.st === "stopped" || t.part ? t.note || t.detail : t.detail + (t.own_mins && !(t.kind === "script" && !t.runs) ? ` · stops after ${t.mins} min` : "")),
      tm, sm, c, extra, cls: (t.st === "run" ? "run " : "") + (t.st === "out" ? "out " : "") + (!ticked ? "skip" : "")});
  }).join("");
  const i = run ? on.indexOf(run) : -1;
  const el = S.poll.task ? S.poll.task.elapsed : 0;
  let hero;
  if (run) hero = `<div class="hero"><div class="lbl">${badge()}${d.running ? `Task ${i + 1} of ${on.length}` : "On its own"} · ${esc(d.name)}</div><h1>${esc(run.title)}</h1>` +
    `<div class="clock"><b id="elapsed">${clock(el)}</b><span>${S.poll.state === "paused" ? "paused (F8)<br>press it again to go on" : S.poll.state === "stopping" ? "stopping at the next safe point<br>the rest of the queue waits" : esc(S.poll.status || "starting") + "<br>" + esc(run.detail)}</span></div></div>`;
  else if (S.poll.state !== "idle") hero = `<div class="hero"><div class="lbl">${badge()}${esc(S.poll.kind || "")}</div><h1>${esc(S.poll.job || "")}</h1>` +
    `<div class="clock"><b id="elapsed">${clock(S.poll.elapsed)}</b><span>${esc(S.poll.status || "running")}<br>started from its own page</span></div></div>`;
  else {
    const fin = d.started && tasks.some(t => t.st === "done" || t.st === "out");
    hero = `<div class="hero"><div class="lbl">${badge()}${fin ? "Finished today's run" : "Set the day up once, then one button"}</div>` +
      `<div class="acts">${goBtn("qstart", "Run my day", on.length ? "" : "disabled")}${d.report ? `<button class="btn sm" data-act="qreport" title="${esc(d.report.summary)}">Last report · ${esc(d.report.day)}</button>` : ""}</div><h1>${esc(d.name)}</h1>` +
      `<div class="clock"><b>${on.length}</b><span>task${on.length === 1 ? "" : "s"} ticked, run top to bottom<br>click a row to tick it · a stuck task is left and the rest go on</span></div></div>`;
  }
  const lv = d.leaves || {};
  const gauges = `<div class="gauges"><div class="g"><b>${esc(d.reset)}</b><span>Until daily reset (00:00 GMT)</span></div>` +
    `<div class="g"><b>×${lv.per || 7}</b><span>Alchemy Drops a refill</span></div>` +
    `<div class="g"><b>${lv.most ? lv.most : "No limit"}</b><span>Leaves a session</span></div>` +
    `<div class="g"><span>When it's all done</span><select class="inp" data-in="qend" ${d.running ? "disabled" : ""}>${Object.entries(d.ends).map(([k, v]) => `<option value="${k}" ${k === d.end ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></div></div>`;
  const later = (run ? on.slice(i + 1) : on).filter(t => t.st === "later").slice(0, 2);
  const nx = later.length ? `<div class="nx">${later.map((t, k) => `<div class="lbl" ${k ? 'style="margin-top:10px"' : ""}>${k ? "Then" : run ? "Next" : "First"} · task ${on.indexOf(t) + 1}</div><b>${esc(t.title)}</b><span>${esc(t.detail)}</span>`).join("")}</div>` : "";
  return `<main><section class="tower"><div class="th"><span class="dn">${esc(d.name)}${d.running ? "" : `<button class="lnk" data-act="qren" aria-label="Rename ${esc(d.name)}" title="Rename">✎</button>`}</span><span>${d.started ? "started " + d.started : "not started today"}</span></div><div class="scroll">${tower}</div>` +
    `<div class="flag"><span>Then: ${esc(d.ends[d.end])}</span>${d.running ? "" : '<button class="btn sm" data-act="addtask">Add a task</button>'}</div></section>` +
    `<section class="col">${hero}${gauges}${nx}</section>${msgs(d.messages)}</main>` + choreOv(d) + (S.rep && d.report ? reportOv(d.report) : "") +
    (S.dly && S.data.daily ? dailyOv(S.data.daily, tasks.find(t => t.id === S.dly)) + (S.picker && S.data.daily.picker ? picker(S.data.daily.picker) : "") : "");
};

/* 2.5.1: a task on its own (you're there: no time limit, not unattended) */
function oneBtn(t) {
  // 2.6: always there - an untried chore plays as a Try (it asks before each press)
  const untried = t.kind === "chore" && !(S.data.today.chores.find(c => c.id === t.chore) || {}).tried;
  const tip = untried ? "Try it: asks before each press" : "Run only this task";
  return `<span class="one"><button data-act="qone" data-k="${esc(t.id)}" aria-label="${untried ? "Try" : "Run only"} ${esc(t.title)}" title="${tip}" ${busy() ? "disabled" : ""}>▶</button></span>`;
}
ACT.qone = async (a, k, d, e) => { e.stopPropagation(); const t = d.tasks.find(t => t.id === k);
  if (await call("queue_run_one", k)) toast("Started: " + t.title); else toast("Something is running already"); poll(); };
ACT.qren = async (a, k, d) => { const v = await ask({title: "Rename", text: "Its name on the tab and on this page. Leave it empty for My day.", input: d.name, ok: "Rename"});
  if (v === null || v === undefined) return; S.data.today = await call("queue_rename", v); S.info.day = S.data.today.name; draw(); };
ACT.qdaily = (a, k) => { S.dly = k; load(); };
ACT.dlyclose = () => { S.dly = null; S.picker = null; draw(); };
ACT.dlybg = (a, k, d, e) => { if (e.target === a) ACT.dlyclose(); };
ACT.dlyon = async (a, k) => { const cur = a.querySelector(".tg").getAttribute("aria-checked") === "true"; S.data.today = await call("queue_set", k, "on", !cur); draw(); };

/* The end report (2.5): what My Day did, task by task */
function reportOv(rp) {
  const c = {done: "grn", out: "red", stopped: "red", later: "off"};
  const rows = rp.tasks.map(t => `<li><i style="background:var(--${c[t.st] || "off"})"></i><div class="rpt"><b>${esc(t.title)}</b>` +
    `<small>${esc(t.st === "later" ? "not reached" : cap(t.why_text) + (t.note && !/^(done|finished)\.?$/i.test(t.note) ? ": " + t.note : ""))}</small></div>` +
    `<span class="rptm">${esc(t.start)}${t.took ? ` · ${esc(t.took)}` : ""}${t.runs ? ` · ${t.runs} runs` : ""}</span></li>`).join("");
  return `<div class="ovl" data-act="rpbg"><div class="pk chd" role="dialog" aria-modal="true" aria-label="${esc(rp.name)} report">` +
    `<div class="pkh"><h2>${esc(rp.name)}</h2><span>${esc(rp.day)} · ${esc(rp.started)} to ${esc(rp.ended)} · ${esc(rp.took)}</span></div>` +
    `<div class="chbody scroll"><div class="rps">${esc(rp.summary)}</div><ul class="rpl">${rows}</ul></div>` +
    `<div class="pkf"><button class="btn" data-act="rpfolder">Reports folder</button><span class="sp"></span><button class="btn" data-act="rpclose">Close</button></div></div></div>`;
}
ACT.qreport = () => { S.rep = true; draw(); };
ACT.rpclose = () => { S.rep = false; draw(); };
ACT.rpbg = (a, k, d, e) => { if (e.target === a) { S.rep = false; draw(); } };
ACT.rpfolder = () => call("open_reports");

/* Chores (2.5): recorded from your own presses in the game, played by My Day */
const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;
function choreBtns(t) {
  const c = S.data.today.chores.find(c => c.id === t.chore);
  if (!c) return "";
  return c.tried ? "" : `<span class="chb"><button class="btn sm go" data-act="chtry" data-k="${esc(c.id)}" ${busy() ? "disabled" : ""}>Try</button></span>`;
}
function choreOv(d) {
  const wrap = (label, head, sub, body, foot, tool = "") => `<div class="ovl"><div class="pk chd" role="dialog" aria-modal="true" aria-label="${label}">` +
    `<div class="pkh"><h2>${head}</h2>${tool}<span>${sub}</span></div><div class="chbody scroll">${body}</div><div class="pkf">${foot}</div></div></div>`;
  if (d.ask && d.ask_choices) return wrap("A step didn't work", "A step didn't work", "you're here, so it asks what to do",
    `<div class="chq sm">${esc(cap(d.ask))}</div>`,
    `<button class="btn" data-act="chpick" data-k="stop">Stop</button><span class="sp"></span><button class="btn" data-act="chpick" data-k="skip">Skip it</button><button class="btn go" data-act="chpick" data-k="retry">Retry</button>`);
  if (d.ask) return wrap("Trying a chore", "Trying a chore", "it asks before every press, this one time",
    `<div class="lbl">Next press</div><div class="chq">${esc(cap(d.ask))}</div>`,
    `<button class="btn" data-act="chno">Stop</button><button class="btn go" data-act="chyes">Press it</button>`);
  const r = d.rec;
  if (r) {
    const left = r.skipped.length ? `<div class="chs">Left out: ${r.skipped.map(esc).join(" · ")}</div>` : "";
    const rows = r.steps.length ? `<ol class="chl ed">${r.steps.map((st, i) => stepRow(st, i, r.steps.length, "rec")).join("")}</ol>` : "";
    if (r.live) return wrap("Recording a chore", r.into ? "Recording more" : "Recording a chore", r.into ? `play the new steps in the game: they go on the end of ${esc(r.into)}` : "play it in the game now: each press shows up here",
      (rows || `<div class="che">${/^going/.test(S.poll.status || "") ? "Taking the game to the home screen first: wait for it." : r.here ? "No presses yet. Start the chore on the screen the game is on." : "No presses yet. The game is on the home screen: start the chore there."}</div>`) + left,
      `<button class="btn" data-act="chundo" ${r.steps.length ? "" : "disabled"} title="Take back the last step">Undo</button><span class="sp"></span><button class="btn stop" data-act="chstop">Stop recording</button>`);
    const n = r.steps.length, got = n ? `${n} step${n === 1 ? "" : "s"} recorded` : "nothing was recorded";
    if (r.into) return wrap("Add the new steps", "Add the new steps", got + ` · they go on the end of ${esc(r.into)}`,
      rows + left, `<button class="btn" data-act="chdiscard">Discard</button><button class="btn go" data-act="chsave" ${n ? "" : "disabled"}>Add to ${esc(r.into)}</button>`);
    return wrap("Save the chore", "Save the chore", got,
      rows + left + (n ? `<label class="chn">Name<input class="inp" id="chname" maxlength="40" placeholder="e.g. Claim gifts" value="${esc(S.chname || "")}"></label>` : ""),
      `<button class="btn" data-act="chdiscard">Discard</button><button class="btn go" data-act="chsave" ${n ? "" : "disabled"}>Save to My Day</button>`);
  }
  const s = S.chst;
  if (s) {
    const n = s.steps.length;
    return wrap(esc(s.name), esc(s.name), s.here ? (s.tried ? "" : "not tried yet · ") + `starts where you are${s.from ? `: open ${esc(s.from)} first` : ""}` : s.tried ? "My Day plays it · a change to a step means trying it again" : "not tried yet: My Day skips it until you press Try",
      `<div class="cho chst"><span>Starts from</span><span class="seg">${[["home", "Home screen"], ["here", "Where you are"]].map(([v, l]) => `<button data-act="chstart" data-k="${v}" aria-pressed="${(v === "here") === !!s.here}" ${busy() ? "disabled" : ""}>${l}</button>`).join("")}</span></div>` +
      `<ol class="chl ed">${s.steps.map((st, i) => stepRow(st, i, n, "saved")).join("")}</ol>`,
      `<button class="btn red" data-act="chdel" data-k="${esc(s.id)}">Delete</button><button class="btn" data-act="chexp" data-k="${esc(s.id)}">Export…</button><span class="sp"></span>` +
      `<button class="btn" data-act="chmore" ${busy() ? "disabled" : ""}>Record more</button>` + (s.tried ? "" : `<button class="btn go" data-act="chtry" data-k="${esc(s.id)}" ${busy() ? "disabled" : ""}>Try</button>`) +
      `<button class="btn" data-act="chclose">Close</button>`,
      `<button class="btn sm" data-act="chren" aria-label="Rename ${esc(s.name)}" title="Rename" ${busy() ? "disabled" : ""}>✎</button>`);
  }
  return "";
}

/* 2.6: one step of a chore - while recording (src "rec": by its note number) or saved (by its place) */
function stepRow(st, i, n, src) {
  const saved = src === "saved", lock = saved && busy() ? "disabled" : "";
  const key = saved ? i : st.n, open = S.chopen && S.chopen.src === src && S.chopen.key === key;
  const warn = st.spends && !st.allow;
  const btns = `<button data-act="chlab" data-i="${i}" data-src="${src}" aria-label="Rename step ${i + 1}" title="Rename" ${lock}>✎</button>` +
    `<button data-act="chopt" data-i="${i}" data-src="${src}" aria-label="Settings of step ${i + 1}" aria-expanded="${!!open}" title="How it's found, if it fails …" ${lock}>⚙</button>` +
    (saved ? `<button data-act="chmv" data-i="${i}" data-d="-1" aria-label="Move step ${i + 1} up" ${i && !busy() ? "" : "disabled"}>↑</button>` +
      `<button data-act="chmv" data-i="${i}" data-d="1" aria-label="Move step ${i + 1} down" ${i < n - 1 && !busy() ? "" : "disabled"}>↓</button>` : "") +
    `<button data-act="chrm" data-i="${i}" data-src="${src}" aria-label="Remove step ${i + 1}" ${(n > 1 || !saved) && !lock ? "" : "disabled"}>×</button>`;
  return `<li class="${open ? "open" : ""}"><div class="chr"><b class="n">${i + 1}.</b><span class="cht"><span class="${st.own ? "own" : ""}">${esc(cap(st.text))}</span>` +
    (st.opts ? `<small class="${warn ? "warn" : ""}">${esc(st.opts)}</small>` : "") + `</span><span class="mv">${btns}</span></div>` +
    (open ? stepOpts(st, i, src) : "") + `</li>`;
}
function stepOpts(st, i, src) {
  const seg = (k, cur, opts) => `<span class="seg">${opts.map(([v, l]) => `<button data-act="chset" data-i="${i}" data-src="${src}" data-key="${k}" data-v="${esc(String(v))}" aria-pressed="${String(cur) === String(v)}">${l}</button>`).join("")}</span>`;
  const row = (label, ctl) => `<div class="cho"><span>${label}</span>${ctl}</div>`;
  const press = st.do === "press" || st.do === "hold";
  let out = "";
  if (press && st.can.find) out += row("Found by", seg("find", st.find, [["auto", "Auto"], ["text", "Its text"]].concat(st.can.id ? [["id", "Row id"]] : [], st.can.spot ? [["spot", "Its place"]] : [])));
  if (st.can.pick) out += row("Which row", seg("pick", st.pick, [["", "This one"], ["first", "First free"], ["last", "Last free"]]));
  out += row("Wait first", `<span><input class="inp amt rn" data-in="chwait" data-i="${i}" data-src="${src}" inputmode="decimal" value="${st.delay || ""}" placeholder="0" aria-label="Seconds to wait before step ${i + 1}"> s</span>`);
  out += row("Only if it shows", `<button class="tg" role="switch" aria-checked="${st.optional}" aria-label="Only if it shows" data-act="chset" data-i="${i}" data-src="${src}" data-key="optional" data-v="${st.optional ? "" : "1"}"></button>`);
  if (st.can.repeat) out += row("Again while it's there", seg("repeat", st.repeat, [[0, "Once"], [5, "Up to 5"], [20, "Up to 20"], [50, "Up to 50"]]));
  out += row("If it fails", seg("fail", st.fail, [["stop", "Stop"], ["skip", "Skip it"], ["retry", "Retry"]]));
  if (st.spends) out += row("Spending", st.allow ? `<button class="btn sm" data-act="challow" data-i="${i}" data-src="${src}" data-v="">Don't allow</button>`
    : `<button class="btn sm go" data-act="challow" data-i="${i}" data-src="${src}" data-v="1">Allow it…</button>`);
  return `<div class="chopts">${out}</div>`;
}
ACT.chrec = async (a, k) => { S.chname = ""; S.chst = null; const r = await call("chore_record", null, k === "here"); if (r && r.error) return toast(r.error); if (r) { S.data.today = r; draw(); } poll(); };
ACT.chstop = async () => { S.data.today = await call("chore_record_stop"); draw(); poll(); };
ACT.chsave = async () => { const n = ($("#chname")?.value || "").trim();
  if (!n && !S.data.today.rec.into) { $("#chname")?.focus(); return toast("Give it a name first"); }
  const r = await call("chore_save", n); if (!r) return; if (r.error) return toast(r.error);
  S.data.today = r; S.chname = ""; if (r.chore) S.chst = r.chore; draw(); toast(r.chore ? `Added to ${r.chore.name}: press Try once to check it` : `Saved ${n}: press Try once to check it`); };
ACT.chdiscard = async () => { S.data.today = await call("chore_discard"); S.chname = ""; draw(); };
ACT.chtry = async (a, k) => { S.chst = null; const r = await call("chore_try", k); if (r && r.error) return toast(r.error); if (r) S.data.today = r; poll(); };
ACT.chyes = async () => { await call("chore_answer", true); };
ACT.chpick = async (a, k) => { await call("chore_answer", k); };
ACT.chundo = async () => { const r = await call("chore_rec_edit", "undo"); if (!r) return; if (r.error) return toast(r.error); S.data.today = r; draw(); };
const recStep = i => S.data.today.rec.steps[i];
async function recEdit(op, n, v, key) {
  const r = await call("chore_rec_edit", op, n, v, key); if (!r) return;
  if (r.error) return toast(r.error);
  S.data.today = r; draw();
}
ACT.chopt = a => { const i = +a.dataset.i, src = a.dataset.src, key = src === "rec" ? recStep(i).n : i;
  S.chopen = S.chopen && S.chopen.src === src && S.chopen.key === key ? null : {src, key}; draw(); };
const optVal = (key, v) => key === "optional" ? !!v : key === "repeat" ? +v : v;
ACT.chset = a => { const i = +a.dataset.i, key = a.dataset.key, v = optVal(key, a.dataset.v);
  if (a.dataset.src === "rec") recEdit("set", recStep(i).n, v, key); else chEdit("set", i, v, key); };
ACT.challow = async a => { const i = +a.dataset.i, src = a.dataset.src, st = src === "rec" ? recStep(i) : S.chst.steps[i];
  if (a.dataset.v && !await ask({title: "Allow it to spend", text: `${cap(st.text)} could spend something. Allowed, My Day presses it on its own. It reads the popup first and never spends gems, but it can't always tell what something costs: only allow what you'd buy every day.`, ok: "Allow it", danger: true})) return;
  if (src === "rec") recEdit("set", st.n, !!a.dataset.v, "allow"); else chEdit("set", i, !!a.dataset.v, "allow"); };
ACT.chno = async () => { await call("chore_answer", false); };
ACT.chsteps = async (a, k, d, e) => { e.stopPropagation(); const r = await call("chore_steps", k); if (!r) return; if (r.error) return toast(r.error); S.chst = r; draw(); };
ACT.chclose = () => { S.chst = null; S.chopen = null; draw(); };
async function chEdit(op, i, v, key) {
  const r = await call("chore_edit", S.chst.id, op, i, v, key); if (!r) return;
  if (r.error) return toast(r.error);
  S.chst = r.chore; S.data.today = r.today; draw();
}
ACT.chren = async () => { const v = await ask({title: "Rename the chore", input: S.chst.name, ok: "Rename"}); if (v && v.trim()) chEdit("rename", null, v); };
ACT.chlab = async a => { const i = +a.dataset.i, rec = a.dataset.src === "rec", st = rec ? recStep(i) : S.chst.steps[i];
  const v = await ask({title: `Name step ${i + 1}`, text: "In your own words, e.g. Quests. Leave it empty to go back to the button's name.", input: st.own ? st.text.replace(/^(press|answer|hold) /, "") : "", hint: st.text, ok: "Save"});
  if (v === null || v === undefined) return;
  if (rec) recEdit("label", st.n, v); else chEdit("label", i, v); };
ACT.chstart = (a, k) => { if ((k === "here") !== !!S.chst.here) chEdit("start", null, k); };
ACT.chmv = a => chEdit("move", +a.dataset.i, +a.dataset.d);
ACT.chrm = async a => { const i = +a.dataset.i;
  if (a.dataset.src === "rec") return recEdit("remove", recStep(i).n);
  if (await ask({title: "Remove a step", text: `Remove step ${i + 1}, ${cap(S.chst.steps[i].text)}? It will need a Try again.`, ok: "Remove", danger: true})) chEdit("remove", i); };
ACT.chmore = async () => { const id = S.chst.id; S.chst = null; const r = await call("chore_record", id); if (r && r.error) return toast(r.error); if (r) { S.data.today = r; draw(); } poll(); };
ACT.chdel = async (a, k) => { if (!await ask({title: "Delete a chore", text: `Delete ${S.chst.name}? Its recording is removed and it leaves My Day.`, ok: "Delete", danger: true})) return;
  S.data.today = await call("chore_delete", k); S.chst = null; draw(); toast("Deleted"); };
document.addEventListener("input", e => { if (e.target.id === "chname") S.chname = e.target.value; });
ACT.chexp = async (a, k) => { const r = await call("chore_export", k); if (!r || r.cancel) return; if (r.error) return toast(r.error); toast(`Saved ${r.file}: send it to a friend`); };
ACT.chimp = async () => { $(".menu")?.remove(); const r = await call("chore_import"); if (!r || r.cancel) return; if (r.error) return toast(r.error);
  S.data.today = r; draw(); toast(`Imported ${r.imported.name}: press Try once to check it`); };

/* Scripts */
R.scripts = d => {
  const cur = d.cur, sc = d.scripts.find(s => s.name === cur) || {};
  const tower = d.scripts.map((s, k) => row({act: "script", k: s.name, pos: k + 1, t: esc(s.name),
    d: s.steps + " step" + (s.steps === 1 ? "" : "s") + (s.goal ? " · goal " + esc(s.goal) : ""), c: s.name === cur ? "pur" : "off", cls: s.name === cur ? "sel" : ""})).join("");
  const bts = d.buttons.map((b, k) => `<div class="bt"><i style="background:var(--${b.counts ? "pur" : "off"})"></i><div class="pic">${b.pic ? `<img src="${b.pic}" alt="">` : DROP}</div>` +
    `<div class="c"><b>${k + 1}<em>${esc(b.name)}</em></b><small>${esc(b.from)}${b.counts ? " · counts runs" : ""}${b.opts.includes("spot") ? " · spot first" : ""}</small></div></div>`).join("");
  const lock = busy() ? "disabled" : "";
  const glock = busy() && S.poll.state !== "paused" ? "disabled" : "";   // 2.8: its number can change while the script is paused
  const goals = d.goals.map(g => `<div class="gl"><span class="gp">${g.pic ? `<img src="${g.pic}" alt="">` : ""}</span>` +
    `<div class="gn"><b>${esc(g.name || "(a picture)")}</b><small class="${g.reached ? "done" : ""}">${esc(g.owned_text == null ? "read on the first results screen" : g.owned_text + (g.reached ? " · reached" : "") + (g.more_text ? " · " + g.more_text : ""))}</small>` +
    `<div class="fuel"><i style="width:${(g.share || 0) * 100}%;background:var(--${g.reached ? "grn" : "pur"})"></i></div></div>` +
    `<span class="gs">Stop at<span class="step"><button data-act="gstep" data-k="${esc(g.id)}" data-d="-1" aria-label="Less" ${glock}>−</button><input data-in="goal" data-k="${esc(g.id)}" inputmode="numeric" value="${g.count || ""}" placeholder="–" aria-label="Stop at" ${glock}><button data-act="gstep" data-k="${esc(g.id)}" data-d="1" aria-label="More" ${glock}>+</button></span></span>` +
    `<button class="x" data-act="grm" data-k="${esc(g.id)}" aria-label="Remove ${esc(g.name || "this goal")}" ${lock}>×</button></div>`).join("");
  const mine = S.poll.kind === "script" && S.poll.job === "Script: " + cur;
  // Time and Runs / hour (as the 1.9 window): live while it runs, the last session's after
  const st = mine ? {runs: S.poll.runs, elapsed: S.poll.elapsed} : S.lastRun && S.lastRun.job === "Script: " + cur ? S.lastRun : null;
  const stats = `<div class="ms"><b id="stime">${st ? clock(st.elapsed) : "–"}</b><small>Time</small></div><div class="ms"><b id="sph">${st ? perHour(st) : "–"}</b><small>Runs / hour</small></div>`;
  return `<main><section class="tower"><div class="th">Your scripts<span>${d.scripts.length} scripts</span></div><div class="scroll">${tower}</div>` +
    `<div class="tbtn"><button class="btn" data-act="customize">Customize</button><button class="btn" data-act="folder" data-k="${esc(cur)}">Open folder</button><button class="btn more" data-act="smenu" aria-label="New, import or delete a script" title="New, import or delete a script">⋯</button></div></section>` +
    `<section class="col"><div class="hero"><div class="lbl">${mine ? badge() : '<span class="badge">SCRIPT ' + (d.scripts.findIndex(s => s.name === cur) + 1) + "</span>"}${sc.steps} steps · checked from the top, every pass</div>` +
    `<h1>${esc(cur)}</h1><div class="clock"><b ${mine ? 'id="runs"' : ""}>${mine ? S.poll.runs : d.runs || "∞"}</b><span>${mine ? "runs this session<br>" + esc(S.poll.status || "") : d.runs ? "runs asked for the next start<br>it stops by itself after them" : "no run limit<br>it runs until you stop it (F9)"}</span>${stats}</div></div>` +
    `<div class="bts">${bts || '<div class="empty">No buttons picked yet: open Customize.</div>'}</div>` +
    `<div class="key"><span>Pressed in this order, first found wins</span><span><i style="background:var(--pur)"></i>This button counts a run</span></div>` +
    `<section class="panel goals"><div class="th">Item goals<span class="gb">` +
    `<button class="btn sm" data-act="gpick" ${lock} title="Read the drops on the results screen showing now (needs the mod)">Pick from results</button>` +
    `<button class="btn sm" data-act="gpic" ${lock} title="A goal from the item's picture, for playing without the mod">Picture…</button>` +
    `<button class="btn sm" data-act="gmove" ${lock || (d.goals.length ? "" : "disabled")}>Copy / move…</button></span></div>` +
    `<div class="scroll">${goals || '<div class="empty">No item goals. Open a results screen in the game and press Pick from results: the script stops once you own the number you set.</div>'}</div></section><div class="grow"></div>` +
    `<div class="ctl">Runs ${runsStep(d.runs)}<span>0 or blank: until you stop it</span>${tg("set", d.act_switch, "Go to the next act", 'data-k="act_switch"')}` +
    `<span class="way" title="At the daily reset or after a lost connection the game goes back to its title screen. A chore that walks from the home screen to this script's quest lets it carry on.">If thrown out <select class="inp" data-in="sway" aria-label="If the game goes back to its title screen" ${lock}><option value="">go home and stop</option>${d.ways.map(w => `<option value="${esc(w.id)}" ${w.id === d.way ? "selected" : ""} ${w.tried ? "" : "disabled"}>play ${esc(w.name)}${w.tried ? "" : " (not tried yet)"}</option>`).join("")}</select></span><span class="sp"></span>` +
    `<button class="btn" data-act="checkbtn" ${lock} title="Score every button picture on the game's screen now (into the messages)">Check buttons</button>` +
    `${qBtn('<button class="btn" data-act="qscript">Add to queue</button>')}${goBtn("runscript", "Run " + esc(cur))}</div></section>${msgs(d.messages)}</main>`;
};

/* Box events */
R.box = d => {
  if (d.ex) S.exv = d.ex; else d.ex = S.exv;   // a tick answers without it: Ex Genesis went away until the next load
  const q = S.search.toLowerCase();
  let n = 0, tower = "", tiles = "";
  const only = S.boxEv && (S.boxEv === "ex" || d.groups.some(g => evKey(g) === S.boxEv)) ? S.boxEv : null;   // the event opened
  for (const g of d.groups) {
    const link = {act: "bopen", k: evKey(g), extra: evTick(g)}, sel = only === evKey(g) ? " sel" : "";
    if (g.kind === "genesis") {
      const on = g.rows.filter(r => r.on), left = on.reduce((a, r) => a + r.left, 0);
      tower += `<div class="grp"><span>Genesis (Hard)</span><span>${on.length} ticked</span></div>`;
      tower += row({...link, pos: g.on ? ++n : "–", t: "Genesis Hard", d: on.length ? on.slice(0, 4).map(r => esc(r.unit)).join(", ") + (on.length > 4 ? " …" : "") : "nothing ticked",
        tm: on.length ? (left ? left + " left" : "Done") : "–", sm: "stages", c: g.on && !left ? "grn" : "off", cls: (g.on ? "" : "skip") + sel});
    } else {
      const on = g.rows.filter(r => r.on && !r.skip);
      const what = g.own ? `${g.picked} stage${g.picked === 1 ? "" : "s"} you picked` : on.length ? on.map(r => esc(r.unit)).join(", ") : "no unit ticked";
      tower += row({...link, pos: g.on ? ++n : "–", t: esc(g.name), d: what + " · " + g.group,
        tm: !g.picked ? "–" : g.todo ? g.todo + " left" : "Done", sm: `${g.left} of ${g.total} today`, c: g.on && !g.todo ? "grn" : "off", cls: (g.on ? "" : "skip") + sel});
    }
    if (only && only !== evKey(g)) continue;
    let rows = g.rows.filter(r => !q || r.unit.toLowerCase().includes(q) || (r.title || "").toLowerCase().includes(q));
    if (!rows.length) continue;
    // an event with main units shows those (and ticked ones) until its other units are opened;
    // a search shows every match
    // the EX stages tile (2.2.1) always shows, next to the units
    const others = g.rows.some(r => r.main) && !q ? g.rows.filter(r => !r.main && r.mode !== "boxex") : [];
    const open = S.boxOpen.has(g.eid);
    if (others.length && !open) rows = rows.filter(r => r.main || r.on || r.mode === "boxex");
    const hidden = others.filter(r => !rows.includes(r));
    const fold = !others.length ? "" : `<button class="fold" data-act="fold" data-k="${esc(g.eid)}">` +
      (open ? "▾ Hide the other units" : `▸ ${hidden.length} other unit${hidden.length === 1 ? "" : "s"} <span>${esc(hidden.slice(0, 5).map(r => r.unit).join(", "))}${hidden.length > 5 ? " …" : ""}</span>`) + "</button>";
    tiles += `<div class="grp"><span>${esc(g.name)}</span><span class="gr">${g.kind === "genesis" ? `<button class="lnk" data-act="hardall" data-k="${g.rows.every(r => r.on) ? "" : "1"}" ${busy() ? "disabled" : ""}>${g.rows.every(r => r.on) ? "Untick all" : "Tick all"}</button>` + tg("set", g.solo, "Solo stages only", `data-k="genesis_solo" ${busy() ? "disabled" : ""}`) : (g.own ? `<button class="lnk" data-act="bopen" data-k="${esc(g.eid)}" title="This event farms the stages you picked, not the ticked units">your own stages</button>` : "") + tg("solo", g.solo, "Solo stages only", `data-k="${esc(g.eid)}" ${busy() ? "disabled" : ""}`)}${g.off ? "<span>left out of the run</span>" : ""}<span>${g.kind === "genesis" ? "Genesis" : esc(g.group)}</span></span></div>`;
    tiles += rows.map(r => `<div class="u ${r.on ? "" : "off"} ${r.skip ? "skip" : ""}" role="checkbox" tabindex="0" aria-checked="${r.on}" aria-label="${esc(r.unit)}" data-act="unit" data-mode="${r.mode}" data-k="${esc(r.key || r.unit)}" data-on="${r.on}">` +
      (r.pic && S.pics && S.pics[r.pic] ? `<img src="${S.pics[r.pic]}" alt="">` : `<span class="noimg">${r.mode === "boxex" ? "EX" : ""}</span>`) +
      `<b>${esc(r.unit)}</b><small class="${r.left === 0 ? "done" : ""}">${r.left === 0 ? "done for today" : r.left + " of " + r.of + " left"}${r.sub ? " · " + esc(r.sub) : ""}</small>` +
      `<span class="ck"></span>` + (r.on && r.mode !== "boxex" ? unitMore(d, r) : "") + `</div>`).join("") + (hidden.length || open ? fold : "");
  }
  const ex = exPart(d.ex, q);
  tower += ex.tower; if (!only || only === "ex") tiles += ex.tiles;
  const mine = S.poll.kind === "box" || S.poll.kind === "ex";
  return `<main><section class="tower"><div class="th">Clear order<span>${esc(d.order_text)}</span></div><div class="scroll">${tower}</div>` +
    `<div class="flag"><span>${d.events} events live</span><button class="btn sm" data-act="boxrefresh">Check for new events</button></div></section>` +
    (only ? eventCol(d, only, tiles) :
    `<section class="col"><div class="hero"><div class="lbl">${mine ? badge() : '<span class="badge live">LIVE</span>'}${d.events} box events now</div><h1>Box events</h1>` +
    `<div class="clock"><b>${d.left}</b><span>quests and stages left today for the ticked units<br>resets in ${esc(d.reset)} (00:00 GMT)</span></div></div>` +
    haul() + `<div style="display:flex;gap:8px;align-items:center;flex:none"><input class="inp" id="search" placeholder="Search units or events" value="${esc(S.search)}" style="flex:1">` +
    `<button class="btn" data-act="bshards" title="The shards today's box farm got, by event and Genesis chapter">Shards today${d.shards_today ? " · " + d.shards_today : ""}</button>` +
    `<select class="inp" data-in="order" aria-label="Clear order" ${busy() ? "disabled" : ""}>${d.orders.map(o => `<option value="${o.key}" ${(o.key === "" && !d.mine) || (d.mine && o.key === d.order.join(",")) ? "selected" : ""}>${esc(o.text)}</option>`).join("")}</select>` +
    `</div><div style="display:flex;gap:22px;align-items:center;flex:none;padding:0 2px">${d.multi ? tg("set", d.main_only, "Main event only", 'data-k="box_main_only" title="A unit that is a main unit of an event is farmed only there, not in the other events it drops in"') : ""}` +
    `${tg("solo", d.solo, "Solo stages only: all events", `data-k="*" ${busy() ? "disabled" : ""}`)}${d.play ? `<span class="sp"></span><span class="pty">Party on auto ${partySel(d, d.party)}</span>` : '<span class="sp"></span>'}<span class="pty">Pictures <span class="seg">${[["big", "Big"], ["small", "Small"], ["off", "Off"]].map(([v, l]) => `<button data-act="upics" data-k="${v}" aria-pressed="${(d.pics || "big") === v}">${l}</button>`).join("")}</span></span></div>` +
    `<div class="units p-${d.pics || "big"}">${tiles || '<div class="empty">No unit matches.</div>'}</div>` +
    `<div class="ctl">${tg("set", d.play, "Play stages on auto (no skip tickets)", 'data-k="box_play" title="Each box event and Genesis stage is played on auto, as many times as attempts are left today. A lost battle stops the farm. EX stages are always skip-ticketed."')}${tg("set", d.archive_unlock, "Free archive unlocks for main units", 'data-k="archive_unlock"')}<span>Leaves: as set in Settings</span><span class="sp"></span>` +
    `${qBtn('<button class="btn" data-act="qadd" data-k="box">Add to queue</button>')}${goBtn("run", "Start box farm", 'data-k="box"')}</div></section>`) + `${msgs(d.messages)}</main>` + (S.bsh ? shardsPop() : "");
};

/* 2.7: an event opened from the clear order list - its stages, ticked one by one, and who plays them.
   Genesis and Ex Genesis open to their own tiles. */
const evKey = g => g.eid || "genesis";
const evTick = g => `<button class="ck" role="checkbox" aria-checked="${g.on}" data-act="bev" data-k="${esc(evKey(g))}" aria-label="Farm ${esc(g.name)}" title="${g.on ? "Leave it out of the run" : "Farm it"}" ${busy() ? "disabled" : ""}></button>`;
const teamSel = (d, key, cur, same) => `<select class="inp" data-in="bteam" data-k="${esc(key)}" aria-label="Team" ${busy() ? "disabled" : ""}><option value="">${esc(same)}</option>${d.parties.concat(cur && !d.parties.includes(cur) ? [cur] : []).map(p => `<option value="${esc(p)}" ${p === cur ? "selected" : ""}>${esc(p)}</option>`).join("")}</select>`;
function eventCol(d, only, tiles) {
  const g = d.groups.find(g => evKey(g) === only), lock = busy() ? "disabled" : "";
  const start = goBtn("run", "Start box farm", 'data-k="box"');
  const back = `<div class="acts"><button class="btn sm" data-act="bback">← All units</button></div>`;
  const bar = `${tg("set", d.play, "Play stages on auto (no skip tickets)", 'data-k="box_play"')}<span class="sp"></span>`;
  if (!g || g.kind === "genesis") {
    const name = g ? "Genesis Hard" : "Ex Genesis";
    return `<section class="col"><div class="hero"><div class="lbl"><span class="badge">GENESIS</span></div>${back}<h1>${name}</h1></div>` +
      `<div class="units p-${d.pics || "big"}">${tiles || '<div class="empty">Nothing here.</div>'}</div>` +
      (g ? `<div class="ctl">${bar}<span class="pty">Team ${teamSel(d, "genesis", g.party, "Same as all: " + d.party)}</span>${start}</div>` : "") + `</section>`;
  }
  // "A Roar and a Thunderclap - Hard (Hard Stage 1)" -> "Hard Stage 1": the event's name is above
  const short = t => { const m = /\(([^()]+)\)\s*$/.exec(t); if (t.startsWith(g.name) && m) return m[1];
    const cut = t.startsWith(g.name) ? t.slice(g.name.length).replace(/^[\s:~\-–]+/, "") : t; return cut || t; };
  const names = g.stages.map(s => short(s.title) + "|" + s.tab), same = new Set(names).size < names.length;
  const ap = g.stages.some(s => s.ap != null);
  const rows = g.stages.map(s => `<tr class="${s.left ? "" : "sold"}"><td><button class="ck" role="checkbox" aria-checked="${s.on}" data-act="bstage" data-k="${esc(s.key)}" aria-label="Farm ${esc(s.title)}" ${lock}></button></td>` +
    `<td class="n l" title="${esc(s.title)}">${esc(same ? s.title : short(s.title))}${s.tab && !(same ? s.title : short(s.title)).includes(s.tab) ? ` <small>${esc(s.tab)}</small>` : ""}</td><td class="l n">${esc(s.units.join(", "))}</td>${ap ? `<td>${s.ap ?? "–"}</td>` : ""}<td>${s.left ? s.left + "/" + s.max : "Done"}</td>` +
    `<td class="l">${s.ex ? "skip tickets" : teamSel(d, s.key, s.party, g.party ? "Same: " + g.party : "Same as event")}</td></tr>`).join("");
  const all = g.stages.length && g.stages.every(s => s.on);
  return `<section class="col"><div class="hero"><div class="lbl"><span class="badge">${esc(g.group)}</span>${g.off ? "left out of the run" : g.own ? "farms the stages you picked" : "farms what the ticked units need"}</div>${back}<h1 title="${esc(g.name)}">${esc(g.name)}</h1>` +
    `<div class="clock"><b>${g.todo}</b><span>of ${g.picked} ticked stage${g.picked === 1 ? "" : "s"} left today<br>resets in ${esc(d.reset)} (00:00 GMT)</span></div></div>` +
    `<section class="panel grow"><div class="scroll"><table class="tbl"><thead><tr><th><button class="ck" role="checkbox" aria-checked="${!!all}" data-act="bstage" data-k="*" aria-label="All stages" ${lock}></button></th><th class="l">Stage</th><th class="l">Shards</th>${ap ? "<th>AP</th>" : ""}<th>Left</th><th class="l">Team</th></tr></thead><tbody>${rows}</tbody></table></div></section>` +
    `<div class="ctl">${bar}${g.own ? `<button class="btn" data-act="bfollow" ${lock} title="Forget the stages picked here">Use the ticked units</button>` : ""}<span class="pty">Team ${teamSel(d, g.eid, g.party, "Same as all: " + d.party)}</span>${start}</div></section>`;
}
ACT.bopen = (a, k) => { S.boxEv = S.boxEv === k ? null : k; S.search = ""; draw(); document.querySelectorAll(".col .scroll, .col .units").forEach(e => { e.scrollTop = 0; }); };
ACT.bback = () => { S.boxEv = null; draw(); };
const boxDo = async (...a) => { const r = await call(...a); if (r) { S.data.box = r; draw(); } return r; };
ACT.bev = async (a, k, d) => { const g = d.groups.find(g => evKey(g) === k);
  const r = await boxDo("box_event", k, !g.on);
  if (r && !g.on && !r.groups.find(g => evKey(g) === k).on) { S.boxEv = k; draw(); toast("Tick the units to farm first"); } };
ACT.bstage = (a, k) => boxDo("box_stage", S.boxEv, k, a.getAttribute("aria-checked") !== "true");
ACT.bfollow = () => boxDo("box_follow", S.boxEv);

/* Ex Genesis (2.5.3: on the Box events page, it was a page of its own): one pick per chapter,
   its Extra stages skip-ticketed, run by a farm of its own (Start Ex farm, or its task in My Day) */
function exPart(x, q) {
  if (!x || !x.rows.length) return {tower: "", tiles: ""};
  const on = x.rows.filter(r => r.on), off = busy() ? "disabled" : "";
  const tower = `<div class="grp"><span>Ex Genesis</span><span>a farm of its own</span></div>` +
    row({act: "bopen", k: "ex", pos: on.length ? "EX" : "–", t: "Ex Genesis", d: on.length ? on.slice(0, 3).map(r => esc(r.title)).join(", ") + (on.length > 3 ? " …" : "") : "no chapter ticked",
      tm: on.length ? x.stages : "–", sm: "skip tickets a day", c: on.length ? "yel" : "off", cls: (on.length ? "" : "skip") + (S.boxEv === "ex" ? " sel" : "")});
  const rows = x.rows.filter(r => !q || r.title.toLowerCase().includes(q) || r.units.some(u => u.toLowerCase().includes(q)));
  if (!rows.length) return {tower, tiles: ""};
  const tiles = `<div class="grp"><span>Ex Genesis · Extra stages, 1 skip ticket each a day</span><span class="gr">` +
    `<button class="lnk" data-act="extick" data-k="*" ${off}>Tick all</button>` +
    `<button class="btn sm" data-act="run" data-k="ex" ${on.length && !busy() ? "" : "disabled"} title="Skip-tickets the Extra stages of the ticked chapters">Start Ex farm</button></span></div>` +
    rows.map(r => `<div class="u ${r.on ? "" : "off"}" role="checkbox" tabindex="0" aria-checked="${r.on}" aria-label="${esc(r.title)}" data-act="extick" data-k="${esc(r.key)}" title="${esc(r.title)}${r.units.length ? "\n" + esc(r.units.join(", ")) : ""}">` +
      `<span class="noimg">EX</span><b>${esc(r.title)}</b><small>${r.stages} stage${r.stages === 1 ? "" : "s"}${r.units.length ? " · " + esc(r.units.join(", ")) : ""}</small><span class="ck"></span></div>`).join("");
  return {tower, tiles};
}

/* Daily (2.5.1): a window from its task in My Day (it was a page of its own) */
function dailyOv(d, t) {
  let n = 0, g = "", list = "";
  for (const r of d.rows) {
    if (r.group !== g) { g = r.group; list += `<div class="grp"><span>${esc(g)}</span></div>`; }
    list += row({act: "dtick", k: r.key, pos: r.on ? ++n : "–", t: esc(r.title), d: `${r.ap} AP · ${r.a} a day${r.total == null ? "" : ` · ${r.total}/${r.limit} in all`}`,
      tm: r.used == null ? "–/" + r.a : r.used + " / " + r.a, sm: r.out ? "none left" : r.full ? "done today" : r.on ? "to run" : "not ticked",
      c: r.full ? "grn" : r.on ? "yel" : "off", cls: r.on ? "" : "skip",
      extra: r.custom ? `<button class="x" data-act="drm" data-k="${esc(r.key)}" aria-label="Remove ${esc(r.title)}" title="Remove from the list" ${busy() ? "disabled" : ""}>×</button>` : ""});
  }
  const table = d.rows.filter(r => r.on).map(r => `<tr><td class="n l">${esc(r.title)}</td><td>${r.ap}</td><td>${r.used == null ? "–" : r.used}/${r.a}</td>` +
    `<td><input class="inp amt rn" data-in="druns" data-k="${esc(r.key)}" inputmode="numeric" value="${r.runs ?? ""}" placeholder="${r.limit ?? "1"}" aria-label="Runs a day for ${esc(r.title)}" title="Runs a day (blank: the game's ${r.limit ? r.limit : "count"}). Never more than the game allows." ${busy() ? "disabled" : ""}></td>` +
    `<td class="l"><select class="inp" data-in="dparty" data-k="${esc(r.key)}" aria-label="Party">${d.parties.map(p => `<option ${p === r.party ? "selected" : ""}>${esc(p)}</option>`).join("")}</select></td></tr>`).join("");
  const head = `${d.left ? d.left + " left today" : d.read ? "done for today" : "today's counts not read yet"} · ${d.ticked} ticked · ${d.runs} runs, ${d.ap} AP a day · resets in ${esc(d.reset)}`;
  return `<div class="ovl" data-act="dlybg"><div class="pk dly" role="dialog" aria-modal="true" aria-label="Daily stages">` +
    `<div class="pkh"><h2>Daily stages</h2><span>${head}</span>${t ? tg("dlyon", t.on, "In " + esc(dayName()), `data-k="${esc(t.id)}"`) : ""}</div>` +
    `<div class="pkbody"><div class="pkl scroll">${list || '<div class="pkhint">No stages yet: press + Add stages.</div>'}</div>` +
    `<div class="pkr dlr"><div class="scroll grow">${table ? `<table class="tbl"><thead><tr><th class="l">Party for each ticked stage</th><th>AP</th><th>Today</th><th>Runs</th><th class="l">Party</th></tr></thead><tbody>${table}</tbody></table>` : '<div class="pkhint">Tick stages on the left: each gets its party here (Keep current: the game\'s own pick).</div>'}</div>` +
    `<div class="dlo">${tg("dopt", d.leaves, "Use leaves", 'data-k="leaves"')}${tg("dopt", d.restore, "Put my party back", 'data-k="restore"')}${tg("dopt", d.home, "Home after", 'data-k="home"')}</div></div></div>` +
    `<div class="pkf"><button class="btn" data-act="pkopen">+ Add stages</button><button class="btn" data-act="run" data-k="daily_read" ${busy() ? "disabled" : ""}>Read from game</button>` +
    `<span class="sp"></span><button class="btn" data-act="dlyclose">Close</button></div></div></div>`;
}
/* "+ Add stages": the saved banner scan on the left, the picked banner's stages on the right */
function picker(p) {
  const P = S.picker;
  let left = "";
  for (const sec of p.sections) {
    const shown = P.show.has(sec.list), rows = sec.banners.filter(b => shown || b.state !== "added");
    left += `<div class="pks">${esc(sec.label)}</div>` + rows.map(b => `<button class="pkb ${b.id === P.bid ? "on" : ""} ${b.state === "open" ? "" : "dim"}" data-act="pkpick" data-k="${esc(b.id)}"><span>${esc(b.name)}</span><i>›</i></button>`).join("");
    if (!rows.length && !sec.added && !sec.other) left += `<div class="pkn">${p.scanning ? "…" : "nothing read yet"}</div>`;
    if (sec.added && !shown) left += `<div class="pkn">${sec.added} already on your list <button class="lnk" data-act="pkshow" data-k="${esc(sec.list)}">show</button></div>`;
    if (sec.other) left += `<div class="pkn">${sec.other} open their own screen</div>`;
  }
  const b = p.banner;
  const right = !b ? `<div class="pkhint">${p.empty && !p.scanning ? "No banners read yet. <b>Read the banners</b> goes through Daily Quests and Event Quest in the game (no runs, no AP)." : "Pick a banner to see its stages."}</div>` :
    `<h3>${esc(b.name)}</h3><div class="pki"><span>${esc(b.info)}</span><button class="lnk" data-act="pkscan" data-k="${esc(b.id)}" ${busy() ? "disabled" : ""}>Rescan this banner</button></div>` +
    b.stages.map(s => `<label class="pkst ${s.on_list ? "have" : ""}"><input type="checkbox" data-in="pktick" data-k="${esc(s.key)}" ${s.on_list || P.ticks.has(s.key) ? "checked" : ""} ${s.on_list ? "disabled" : ""}><span>${esc(s.short)}</span><small>${s.on_list ? "on your list" : esc(s.bits)}</small></label>`).join("");
  const n = P.ticks.size;
  return `<div class="ovl" data-act="pkbg"><div class="pk" role="dialog" aria-modal="true" aria-label="Add daily stages">` +
    `<div class="pkh"><h2>Add daily stages</h2><span>${p.scanning ? "Reading the game (no runs)…" : esc(p.scanned)}</span>` +
    `<button class="btn sm" data-act="${p.scanning ? "pkstop" : "pkscan"}" ${!p.scanning && busy() ? "disabled" : ""}>${p.scanning ? "Stop scan" : p.empty ? "Read the banners" : "↻ Rescan"}</button></div>` +
    `<div class="pkbody"><div class="pkl scroll">${left}</div><div class="pkr scroll">${right}</div></div>` +
    `<div class="pkf"><button class="btn" data-act="pkclose">Cancel</button><button class="btn go" data-act="pkadd" ${n ? "" : "disabled"}>${n === 1 ? "Add 1 stage" : `Add ${n} stages`}</button></div></div></div>`;
}

/* Shops */
R.shops = d => {
  const q = S.shopSearch.trim().toLowerCase();
  const hits = s => !q ? 0 : (s.items || []).filter(n => n.toLowerCase().includes(q)).length;
  const shown = !q ? d.shops : d.shops.filter(s => s.name.toLowerCase().includes(q) || s.title.toLowerCase().includes(q) || hits(s));
  // the number on the right follows the order the list is in (2.3.1)
  const shopNum = s => ({to_farm: [num(s.to_farm), "to farm"], coins: [num(s.coins), "coins owned"],
    share: [Math.round(s.share * 100) + "%", "you can buy"], not_bought: [num(s.not_bought), "not bought"],
    sold_out: [num(s.sold_out), "sold out"],
    goal: s.goal_left == null ? ["–", "no goal"] : s.goal_left === 0 ? ["✓", "goal reached"] : [num(s.goal_left), "goal to farm"]}[d.sort]
    || [num(s.left_total), "left to buy"]);
  const shopRow = (s, k) => { const [tm, sm] = shopNum(s); return row({act: "shop", k: s.key, pos: k + 1, t: esc(s.name),
    d: (s.daily ? '<i class="chip y first">Daily</i>' : "") + (q && hits(s) ? hits(s) + (hits(s) === 1 ? " item matches" : " items match") : num(s.coins) + " coins · " + (d.sort === "goal" && s.goal ? "goal " + num(s.goal) : s.not_bought + " not bought")), tm, sm, c: s.key === d.key ? "yel" : "off", cls: s.key === d.key ? "sel" : "",
    extra: `<button class="fav${s.fav ? " on" : ""}" data-act="shopfav" data-k="${esc(s.key)}" aria-pressed="${!!s.fav}" aria-label="Favourite ${esc(s.name)}" title="${s.fav ? "Take out of Favourites" : "Add to Favourites"}">${s.fav ? "★" : "☆"}</button>`}); };
  const vis = shown.filter(s => !s.hidden || q), hid = q ? [] : shown.filter(s => s.hidden);
  // 2.7.2: favourites first, in the list's own order
  const favs = vis.filter(s => s.fav), rest = vis.filter(s => !s.fav);
  const grp = t => `<div class="grp"><span>${t}</span></div>`;
  const tower = (favs.length ? grp("Favourites") + favs.map(shopRow).join("") + (rest.length ? grp("Shops") : "") : "") +
    rest.map((s, k) => shopRow(s, favs.length + k)).join("") + (hid.length ? `<button class="fold" data-act="shophid">${S.shopHid ? "▾" : "▸"} Hidden shops (${hid.length})</button>` + (S.shopHid ? hid.map((s, k) => shopRow(s, vis.length + k)).join("") : "") : "");
  const sorts = `<select class="inp" data-in="shopsort" aria-label="Sort shops">${d.sorts.map(([k, v]) => `<option value="${k}" ${k === d.sort ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>` +
    `<button class="btn sm" data-act="shopdir" title="${d.desc ? "Biggest first" : "Smallest first"}" aria-label="Flip the order">${d.desc ? "↓" : "↑"}</button>`;
  const sh = d.shop;
  let mid;
  if (!sh) mid = `<div class="hero"><div class="lbl"><span class="badge">COIN SHOPS</span>${d.buy_on ? "buying is on" : "reads only · never buys"}</div><div class="acts"><button class="btn" data-act="run" data-k="shops" ${busy() ? "disabled" : ""}>Scan shops</button></div><h1>Shops</h1><div class="clock"><b>0</b><span>shops read so far<br>scan once with the game open</span></div></div>`;
  else {
    const t = sh.totals;
    const qi = q && sh.rows.some(i => i.name.toLowerCase().includes(q)) ? q : "";   // the shop's own name matched: all its items
    const items = sh.rows.filter(i => !qi || i.name.toLowerCase().includes(qi)).map(i => `<tr class="${i.sold_out ? "sold" : ""}"><td><button class="ck" role="checkbox" aria-checked="${i.ticked}" data-act="item" data-k="${esc(i.iname)}" ${i.sold_out ? "disabled" : ""} aria-label="Tick ${esc(i.name)}"></button></td>` +
      `<td class="n l">${esc(i.name)}${i.reset === "daily" ? '<i class="chip y">Daily</i>' : ""}${i.elsewhere ? `<button class="chip all${i.everywhere ? " on" : ""}" data-act="itemall" data-k="${esc(i.iname)}" title="${i.everywhere ? "Untick it in every shop" : "Tick it in every shop that sells it"}">${i.everywhere ? "✓ " : ""}${i.elsewhere + 1} shops</button>` : ""}</td>` +
      `<td>${num(i.price)}${i.num > 1 ? ` <small style="color:var(--mut)">×${i.num}</small>` : ""}</td><td>${i.unlimited ? "∞" : num(i.left) + "/" + num(i.max)}</td><td>${i.sold_out ? "Sold out" : num(i.rest)}</td>` +
      `<td>${i.ticked && !i.sold_out ? `<input class="inp amt" data-in="shopwant" data-k="${esc(i.iname)}" inputmode="numeric" value="${i.capped ? esc(i.want) : ""}" placeholder="${i.unlimited ? "0" : "all " + num(i.left)}" aria-label="How many of ${esc(i.name)}" title="Stop after this many (blank: all that's left)">` : ""}</td></tr>`).join("");
    const segs = [["all", "All"], ["not_bought", "Not bought"], ["sold_out", "Sold out"]].concat(t.daily ? [["daily", "Daily"]] : []);
    mid = `<div class="hero"><div class="lbl two"><span class="badge">${d.shops.length} COIN SHOPS</span><span class="cut" title="${esc(d.scanned)}">${esc(d.scanned)} · ${d.buy_on ? "buying is on" : "reads only, never buys"}</span></div>` +
      `<div class="acts"><button class="btn" data-act="shopmore" aria-label="More for this shop">⋯</button><button class="btn" data-act="run" data-k="shops" ${busy() ? "disabled" : ""}>Scan shops</button></div><div class="nm"><h1 title="${esc(sh.title)}">${esc(sh.name)}</h1><button class="lnk" data-act="shopren" aria-label="Rename this shop" title="Rename: your own name for this shop">✎</button></div>` +
      `<div class="clock"><b>${num(sh.coins)}</b><span>${esc(sh.coin_name)} owned · ${num(t.left_total)} worth left to buy<br>${t.items} items · ${t.not_bought} not bought · ${t.sold_out} sold out${t.daily ? ` · ${t.daily} daily` : ""}</span></div></div>` +
      `<div style="flex:none;display:flex;gap:8px;align-items:center"><span class="seg">${segs.map(([k, v]) => `<button data-act="show" data-k="${k}" aria-pressed="${S.shopShow === k}">${v}</button>`).join("")}</span></div>` +
      `<section class="panel grow"><div class="scroll"><table class="tbl"><thead><tr><th></th><th class="l">Item</th><th>Cost</th><th>Stock</th><th>Remaining</th><th>Amount</th></tr></thead><tbody>${items || `<tr><td></td><td class="l" colspan="5">${S.shopSearch ? `No item here matches "${esc(S.shopSearch)}"` : "Nothing here"}</td></tr>`}</tbody></table></div></section>` +
      `<div class="ctl">Ticked: <b>${num(sh.ticked_cost)}</b> coins · you have ${num(sh.coins)} · <b>${num(sh.to_farm)}</b> to farm<span class="sp"></span>` +
      tg("shopbuyon", d.buy_on, "Buying", 'title="Let TACMonkey buy the ticked items in the game"') +
      (d.buy_on ? `<button class="btn" data-act="shopbuy" ${sh.ticked_cost && sh.kind === "coin" && !busy() ? "" : "disabled"}>Buy ticked</button>` : "") +
      (d.goals > 1 ? `<button class="btn" data-act="shopgoals">Goals for ${d.goals} shops</button>` : "") +
      `<button class="btn go" data-act="shopgoal" ${sh.ticked_cost ? "" : "disabled"}>Set goal on ${esc(d.script)}</button></div>`;
  }
  const none = q ? `<div class="empty">No shop or item matches "${esc(S.shopSearch)}".</div>` : '<div class="empty">No shops read yet.</div>';
  return `<main><section class="tower"><div class="th">Shops<span class="srt">${q ? shown.length + " of " + d.shops.length + " shops" : sorts}</span></div>${d.shops.length ? `<div class="find"><input class="inp" id="shopsearch" type="search" placeholder="Search shops or items" aria-label="Search shops or items" value="${esc(S.shopSearch)}"></div>` : ""}<div class="scroll">${tower || none}</div></section>` +
    `<section class="col">${mid}</section>${msgs(d.messages, "Messages")}</main>`;
};
/* the Buy warning: every item, how many, what it costs, and what won't be bought */
async function shopBuy(d) {
  const p = await call("shop_buy_plan", d.key);
  if (!p || !p.rows.length) return toast("Nothing ticked to buy");
  const lines = p.rows.map(r => `${r.name} ×${num(r.count)}${r.num > 1 ? ` (${num(r.count * r.num)} pcs)` : ""}: ${num(r.cost)}` + (r.afford < r.count ? ` (coins cover ${num(r.afford)})` : ""));
  const text = `TACMonkey will buy these in ${p.name} in the game:\n\n${lines.join("\n")}\n\nCost: ${num(p.cost)} of your ${num(p.coins)} ${p.coin_name}.` +
    (p.short ? `\nYour coins run out first: ${num(p.short)} of them won't be bought.` : "") +
    "\n\nThe game can't undo a purchase. Keep the game open and don't touch it until it's done.";
  if (!await ask({title: "Buy in the game?", text, ok: `Buy for ${num(p.spend)} coins`, danger: true})) return;
  if (await call("run", "shop_buy", d.key)) toast("Buying…"); else toast("Something is running already");
  return poll();
}
/* VCR */
/* Leaves */
const R_leaves = d => `<main><section class="tower"><div class="th">Who uses leaves<span>refills</span></div>` +
  [["Box events", "always, with the limits here"], ["Genesis / Ex", "always, with the limits here"], ["Daily stages", "its own switch"], ["AP refill button", "in scripts"]]
    .map((s, k) => row({pos: k + 1, t: s[0], d: s[1], c: k === 3 ? "pur" : "grn"})).join("") +
  `<div class="flag"><span>Blank: no limit</span></div></section>` +
  `<section class="col">${setTabs()}<div class="hero"><div class="lbl"><span class="badge">ALCHEMY DROPS</span>for AP refills</div><h1>Leaves</h1>` +
  `<div class="clock"><b>×${d.leaf_per}</b><span>Alchemy Drops a refill<br>${d.leaf_most ? "at most " + d.leaf_most + " a session" : "no session limit"}</span></div></div>` +
  `<div class="form"><div class="fr"><div><b>A refill</b><small>Alchemy Drops used for one AP refill</small></div>${stepper("leaf_per", d.leaf_per)}</div>` +
  `<div class="fr"><div><b>At most a session</b><small>blank: no limit</small></div>${stepper("leaf_most", d.leaf_most)}</div>` +
  `<div class="fr"><div><b>Stop below</b><small>stop the farm instead of refilling when fewer than this are owned</small></div>${stepper("leaf_floor", d.leaf_floor)}</div>` +
  `<div class="fr"><div><b>Which leaves</b><small>${d.leaf_item === "drops" ? "Alchemy Drops only" : "mini leaves, as many as make up a refill's AP; the limits above count Alchemy Drops only"}</small></div>` +
  `<span class="seg">${[["drops", "Alchemy Drops"], ["mini_first", "Mini leaves first"], ["mini", "Mini leaves only"]].map(([k, v]) => `<button data-act="leafitem" data-k="${k}" aria-pressed="${d.leaf_item === k}">${v}</button>`).join("")}</span></div></div>` +
  `<div class="grow"></div></section>${msgs(d.messages)}</main>`;

/* Buttons */
const R_buttons = d => `<main><section class="tower"><div class="th">Popups<span>automatic with the mod</span></div>` +
  d.popups.map((p, k) => row({pos: k + 1, t: esc(p[0]), d: "pressed: " + esc(p[1]), c: "grn"})).join("") +
  `<div class="grp"><span>Pressed in every script</span></div><div class="sample">${d.every.length ? d.every.map(esc).join(", ") : 'None. In Customize, open a button and tick "Press in every script".'}</div></section>` +
  `<section class="col">${setTabs()}<div class="hero"><div class="lbl"><span class="badge">BUTTON PICTURES</span>what the scripts look for</div><div class="acts"><button class="btn" data-act="folder">Open folder</button></div><h1>Buttons</h1>` +
  `<div class="clock"><b>${d.count}</b><span>button pictures<br>in ${d.scripts} scripts</span></div></div>` +
  `<div class="pics">${d.pics.map(p => `<div class="bt"><i></i><div class="pic"><img src="${p.pic}" alt=""></div><div class="c"><b><em>${esc(p.name)}</em></b><small>${esc(p.from)}</small></div></div>`).join("")}</div>` +
  `<div class="key"><span>The first ${d.pics.length} of ${d.count}</span><span>A picture counts as found at ${d.threshold.toFixed(2)} or above (Settings)</span></div>` +
  `<div class="grow"></div><div class="ctl"><button class="btn" data-act="customize">Customize script</button><span class="sp"></span></div></section>` +
  `<section class="rc"><h2>Where they live</h2><div class="scroll">${Object.entries(d.homes).map(([h, n]) => `<div class="msg"><time>${esc(h)}</time><span>${n} picture${n === 1 ? "" : "s"}</span></div>`).join("")}</div></section></main>`;

/* Settings */
const R_general = d => `<main><section class="tower"><div class="th">About<span>versions</span></div>` +
  [["TACMonkey", d.version], ["Mod TAC Auto Tap", d.mod], ["Window", "WebView2 · new in 2.0"]].map((s, k) => row({pos: k + 1, t: s[0], d: esc(s[1]), c: k < 2 ? "grn" : "off"})).join("") +
  `</section><section class="col">${setTabs()}<div class="hero"><div class="lbl"><span class="badge">SETTINGS</span>for this PC</div><h1>Settings</h1>` +
  `<div class="clock"><b>${d.threshold.toFixed(2)}</b><span>match threshold<br>lower it if a button is missed</span></div></div>` +
  `<div class="form"><div class="fr"><div><b>Match threshold</b><small>how sure a picture match must be (0.50 to 0.99)</small></div>${stepper("threshold", d.threshold.toFixed(2))}</div>` +
  `<div class="fr"><div><b>Keep this window on top</b></div>${tg("set", d.on_top, "", 'data-k="on_top"')}</div>` +
  `<div class="fr"><div><b>Windows notification</b><small>when a script or farm finishes</small></div>${tg("set", d.notify_done, "", 'data-k="notify_done"')}</div>` +
  `<div class="fr"><div><b>Skip the mercenary</b><small>scripts go straight to Go! without hiring</small></div>${tg("set", d.skip_merc, "", 'data-k="skip_merc"')}</div>` +
  `<div class="fr"><div><b>Finish the last run</b><small>with a run limit, let the last quest end, then go home</small></div>${tg("set", d.finish_home, "", 'data-k="finish_home"')}</div>` +
  `<div class="fr"><div><b>Check for updates</b><small>when TACMonkey starts</small></div><span style="display:flex;gap:10px;align-items:center;flex:none"><button class="btn sm" data-act="updcheck">Check now</button>${tg("set", d.check_updates, "", 'data-k="check_updates"')}</span></div>` +
  `<div class="fr"><div><b>Share farm stats</b><small>stages, drops, timings and problems, under a random id, to help fix and improve TACMonkey</small></div>${tg("set", d.share_stats, "", 'data-k="share_stats"')}</div>` +
  `<div class="fr"><div><b>Step engine</b><small>finds its way around the game by looking at the screen first; off: the old way</small></div>${tg("set", d.engine, "", 'data-k="engine"')}</div>` +
  `<div class="fr"><div><b>The old window (1.9)</b><small>everything the old way; this window closes</small></div><button class="btn sm" data-act="classic">Open the old window</button></div>` +
  `<div class="fr"><div><b>Start in the old window</b><small>TACMonkey opens the 1.9 window until you turn this off</small></div>${tg("set", d.classic_window, "", 'data-k="classic_window"')}</div></div>` +
  `<div class="fr"><div><b>Pause key</b><small>pause or continue a farm, from any window</small></div>${keySel("key_pause", d.keys[0], d.key_names)}</div>` +
  `<div class="fr"><div><b>Stop key</b><small>stop a farm, from any window</small></div>${keySel("key_stop", d.keys[1], d.key_names)}</div>` +
  `<div class="grow"></div></section><section class="rc"><h2>Keys</h2><div class="msg"><time>${esc(d.keys[0])}</time><span>Pause or continue, from any window</span></div><div class="msg"><time>${esc(d.keys[1])}</time><span>Stop, from any window</span></div></section></main>`;
/* Settings (2.5.3: the gear at the top left): General, Leaves and Buttons as tabs */
const setTabs = () => `<span class="seg tabs" role="tablist" aria-label="Settings">${SET_TABS.map(([k, n]) => `<button role="tab" data-act="settab" data-k="${k}" aria-pressed="${S.setTab === k}" aria-selected="${S.setTab === k}">${n}</button>`).join("")}</span>`;
R.settings = d => S.setTab === "leaves" ? R_leaves(d) : S.setTab === "buttons" ? (d.btn ? R_buttons(d.btn) : "") : S.setTab === "health" ? (d.health ? R_health(d.health) : "") : R_general(d);
/* 2.9: what TACMonkey needs, checked when the tab opens; Start the game; Send report */
const R_health = h => { const bad = h.rows.filter(r => r.st === "bad").length, warn = h.rows.filter(r => r.st === "warn").length;
  const closed = h.rows.some(r => r.fix === "start");
  return `<main class="hl"><section class="col">${setTabs()}<div class="hero"><div class="lbl"><span class="badge">HEALTH</span>checked at ${esc(h.at)}</div><h1>${bad ? `${bad} thing${bad === 1 ? "" : "s"} to fix` : warn ? "Ready, with notes" : "All good"}</h1></div>` +
    `<div class="hdo"><button class="btn ${closed ? "go" : ""}" data-act="hstart" ${h.idle ? "" : "disabled"} title="${closed ? "Opens the launcher, presses Play and goes to the home screen" : "From where the game is now, the title too"}">${closed ? "Start the game" : "Go to the home screen"}</button>` +
    `<button class="btn" data-act="hreport" title="One zip with the last two days' log, errors, settings and pictures. Nothing is sent by itself.">Send report</button>` +
    `<button class="btn" data-act="hcheck">Check again</button></div>` +
    (S.report ? `<div class="msg good"><span>Saved ${esc(S.report.name)} (${esc(S.report.what)}). Its folder is open: send that file.</span></div>` : "") +
    `<div class="form">${h.rows.map(r => `<div class="fr"><div><b>${esc(r.title)}</b><small>${esc(r.text)}</small></div><span class="hs ${r.st}">${r.st === "ok" ? "OK" : r.st === "warn" ? "Look" : "Fix"}</span></div>`).join("")}</div><div class="grow"></div></section></main>`; };
const keySel = (k, v, names) => `<select class="inp" data-in="${k}" aria-label="${k === "key_pause" ? "Pause key" : "Stop key"}">${names.map(n => `<option ${n === v ? "selected" : ""}>${esc(n)}</option>`).join("")}</select>`;

/* ---------- updates and the old window ---------- */
async function updateClick() {
  const u = S.poll.update;
  if (!u || u.busy) return;
  if (!u.ready) {
    const r = await call("update_start");
    if (r === "busy") toast("Stop the farm first, then update");
    return poll();
  }
  const mod = await call("update_mod_changes");
  const game = mod ? "If the game is open, close it too, so the mod can be updated." : "The in-game mod stays the same, so the game can stay open.";
  if (!await ask({title: `Update to ${u.version}`, text: `TACMonkey will close and the setup will update it to ${u.version}, then open it again.\n\n${game}\n\nWindows may say it protected your PC: choose More info > Run anyway.`, ok: "Update now"})) return;
  if (!await call("update_install")) toast("Stop the farm first, then update");
}

/* ---------- events ---------- */
document.addEventListener("pointerdown", e => { S.down = e.target; }, true);
document.addEventListener("click", async e => {
  if (e.target.classList?.contains("ovl") && S.down && S.down !== e.target) return;   // a drag out of a window doesn't close it (2.8)
  const nb = e.target.closest("[data-page]");
  if (nb) return go(nb.dataset.page);
  if (e.target.closest("#openlog")) return openLog();
  const m = e.target.closest(".menu button[data-add]");
  if (m) { $(".menu")?.remove(); const [kind, script] = m.dataset.add.split("|");
    S.data.today = await call("queue_add", kind, script || null, 0); return draw(); }
  const lm = e.target.closest(".menu button[data-lim]");
  if (lm) { $(".menu")?.remove(); const [id, v] = lm.dataset.lim.split("|");
    S.data.today = await call("queue_set", id, "mins", parseInt(v) || 0); return draw(); }
  if (!e.target.closest(".menu.keep") || e.target.closest(".menu [data-close]")) $(".menu")?.remove();
  if (e.target.closest("#upd")) return updateClick();
  const a = e.target.closest("[data-act]");
  if (!a || a.disabled) return;
  const act = a.dataset.act, k = a.dataset.k, d = S.data[S.page];
  if (ACT[act]) return ACT[act](a, k, d, e);
  switch (act) {
    case "qtick": { const t = d.tasks.find(t => t.id === k); S.data.today = await call("queue_set", k, "on", !t.on); draw();
      if (!t.on && !S.data.today.tasks.find(t => t.id === k).on) toast("It starts where you are: open its screen in the game, then press its ▶"); return; }
    case "up": case "down": e.stopPropagation(); S.data.today = await call("queue_move", k, act === "up" ? -1 : 1); return draw();
    case "rm": e.stopPropagation(); S.data.today = await call("queue_remove", k); return draw();
    case "retry": e.stopPropagation(); if (await call("queue_retry", k)) toast("Running it again"); return;
    case "qstart": if (await call("queue_start")) toast("Started: " + d.name); return poll();
    case "addtask": return addMenu(a);
    case "qlim": e.stopPropagation(); return limMenu(a, k);
    case "script": return load("scripts", k);
    case "runscript": if (await call("run", "script", d.cur, d.runs || 0)) toast("Started " + d.cur); return poll();
    case "qscript": await call("queue_add", "script", d.cur, d.runs || 0); return toast("Added to My Day");
    case "runs": case "leaf_per": case "leaf_most": case "leaf_floor": case "threshold": return stepBy(act, +a.dataset.d);
    case "customize": S.cz = {script: (S.data.scripts && S.data.scripts.cur) || null, sel: null}; S.czp = S.czlib = null; return go("customize");
    case "folder": await call("open_folder", k || null); return;
    case "smenu": { const def = d.scripts.length && d.scripts[0].name === d.cur;   // Default (first) stays
      return popMenu(a, `<button data-act="snew" data-close>New script…</button><button data-act="simport" data-close>Import a script file…</button>` +
        (def ? "" : `<button data-act="sdel" data-k="${esc(d.cur)}" data-close class="red">Delete ${esc(d.cur)}…</button>`)); }
    case "snew": { const n = await ask({title: "New script", text: "A name for it (e.g. Fire merc). It starts empty: add its buttons next.", input: "", ok: "Make it"}); if (!n || !n.trim()) return;
      const r = await call("script_new", n); if (!r) return; if (r.error) return toast(r.error);
      S.data.scripts = r; S.cz = {script: r.cur, sel: null}; toast(`Made ${r.cur}: press + Add button`); return go("customize"); }
    case "simport": { const r = await call("script_import"); if (!r || r.cancel) return; if (r.error) return toast(r.error);
      S.data.scripts = r; draw(); return toast(`Imported ${r.imported.name}: ${r.imported.images} button pictures`); }
    case "sdel": { if (!await ask({title: "Delete a script", text: `Delete the script ${k}?\n\nIts folder (button pictures, item goals, settings) goes to the Recycle Bin, so you can still get it back from there.`, ok: "Delete", danger: true})) return;
      const r = await call("script_delete", k); if (!r) return; if (r.error) return toast(r.error);
      S.data.scripts = r; draw(); return toast(`Deleted ${k}`); }
    case "unit": { const r = await call("box_tick", a.dataset.mode, k, a.dataset.on !== "true"); if (r) { S.data.box = r; draw(); } return; }
    case "solo": { const cur = a.querySelector(".tg").getAttribute("aria-checked") === "true"; const r = await call("box_solo", k, !cur); if (r) { S.data.box = r; draw(); } return; }
    case "leafitem": await call("set", "leaf_item", k); return load();
    case "set": { const cur = a.querySelector(".tg").getAttribute("aria-checked") === "true"; await call("set", k, !cur); return load(); }
    case "boxrefresh": { toast("Checking for new box events…"); const r = await call("box_refresh"); if (r) toast(r.ok ? `${r.events} events live` : "Couldn't check: " + r.error); return load(); }
    case "updcheck": { toast("Checking for updates..."); const r = await call("update_check", true);
      if (r && r.version) { S.updLater = null; toast(`TACMonkey ${r.version} is available: use Update at the top`); }
      else if (r && r.none) toast("This is the latest version"); else toast("The check failed: see the log");
      return poll(); }
    case "classic": if (!await ask({title: "The old window", text: "This window closes and the old window (1.9) opens, with everything the old way.", ok: "Open the old window"})) return;
      if (!await call("open_classic")) toast("Stop the farm first"); return;
    case "qadd": await call("queue_add", k); return toast("Added to My Day");
    case "run": if (await call("run", k)) toast("Started"); else toast("Something is running already"); return poll();
    case "hardall": { const r = await call("box_tick_all", k === "1"); if (r) { S.data.box = r; draw(); } return; }
    case "upics": { const r = await call("box_pic_size", k); if (r) { S.data.box = r; draw(); } return; }
    case "extick": { if (busy() || !d.ex) return; const r = k === "*" ? null : d.ex.rows.find(r => r.key === k); const v = await call("ex_tick", k, r ? !r.on : true); if (v) { d.ex = v; draw(); } return; }
    case "settab": S.setTab = k; return load("settings");
    case "hcheck": return load("settings");
    case "hstart": if (await call("start_game")) toast("Started"); else toast("Something is running already"); return poll();
    case "hreport": { a.disabled = true; const r = await call("send_report"); a.disabled = false;
      if (!r) return; if (r.error) return toast(r.error); S.report = r; return draw(); }
    case "fold": S.boxOpen.has(k) ? S.boxOpen.delete(k) : S.boxOpen.add(k); return draw();
    case "checkbtn": if (await call("check_buttons")) toast("Checking the buttons on the game's screen…"); else toast("Stop the farm first"); return;
    case "gstep": { const g = d.goals.find(g => String(g.id) === k); if (!g) return;
      const v = Math.max(0, (g.count || 0) + +a.dataset.d * 10); S.data.scripts = await call("goal_count", g.id, v); return draw(); }
    case "grm": { const g = d.goals.find(g => String(g.id) === k);
      if (g && await ask({title: "Remove item goal", text: `Remove the item goal ${g.name || "(a picture)"} from ${d.cur}?`, ok: "Remove", danger: true})) { S.data.scripts = await call("goal_remove", g.id); draw(); } return; }
    case "gpick": { a.disabled = true; const r = await call("goal_drops"); a.disabled = false;
      if (!r) return; if (r.error) return toast(r.error);
      return popMenu(a, r.map(x => `<button data-act="gadd" data-k="${esc(x.name)}" data-close>${x.listed ? "✓ " : ""}${esc(x.name)}${x.owned != null ? `<small>owned ${num(x.owned)}</small>` : ""}</button>`).join("")); }
    case "gadd": S.data.scripts = await call("goal_pick", k); return draw();
    case "gpic": return popMenu(a, `<button data-act="gcap" data-close>Capture<small>drag a box round the icon on the game</small></button><button data-act="gfile" data-close>From file<small>a picture of the item</small></button>`);
    case "gcap": if (await call("goal_capture")) toast("A window opens: drag a box round the item's icon, then Enter"); else toast("Stop the farm first"); return;
    case "gfile": { const r = await call("goal_file"); if (r && r.error) return toast(r.error); if (r) { S.data.scripts = r; draw(); } return; }
    case "gmove": { const others = d.scripts.map(s => s.name).filter(n => n !== d.cur);
      if (!others.length) return toast("There's no other script to copy them to");
      return popMenu(a, `<div class="mh">Item goals of ${esc(d.cur)}</div>` +
        d.goals.map(g => `<label class="mk"><input type="checkbox" value="${esc(g.id)}" checked>${esc(g.name || "(a picture)")}${g.count ? `<small>${num(g.count)}</small>` : ""}</label>`).join("") +
        `<div class="mr">To <select class="inp" id="gto">${others.map(n => `<option>${esc(n)}</option>`).join("")}</select></div>` +
        `<div class="mr"><button class="btn go sm" data-act="gxfer" data-k="copy" data-close>Copy</button><button class="btn sm" data-act="gxfer" data-k="move" data-close>Move</button><button class="btn sm" data-close>Cancel</button></div>`, true); }
    case "gxfer": { const box = a.closest(".menu"), ids = [...box.querySelectorAll("input:checked")].map(i => i.value);
      const to = box.querySelector("#gto").value; if (!ids.length) return;
      const gids = d.goals.filter(g => ids.includes(String(g.id))).map(g => g.id);
      S.data.scripts = await call("goal_transfer", gids, to, k === "move"); draw();
      return toast(`${k === "move" ? "Moved" : "Copied"} ${gids.length} goal${gids.length === 1 ? "" : "s"} to ${to}`); }
    case "drm": e.stopPropagation(); S.data.daily = await call("daily_remove", [k]); return draw();
    case "pkopen": S.picker = {bid: null, ticks: new Set(), show: new Set()}; return load();
    case "pkbg": if (e.target !== a) return; S.picker = null; return draw();   // a click outside the box
    case "pkclose": S.picker = null; return draw();
    case "pkpick": S.picker.bid = k; return load();
    case "pkshow": S.picker.show.add(k); return draw();
    case "pkscan": if (await call("run", "daily_scan", k || null, 0)) toast(k ? "Reading this banner in the game…" : "Reading the banners in the game…"); return poll();
    case "pkstop": await call("stop"); return poll();
    case "pkadd": { const n = S.picker.ticks.size; S.data.daily = await call("daily_add", [...S.picker.ticks]); S.picker = null; draw();
      return toast(n === 1 ? "Added 1 stage (ticked)" : `Added ${n} stages (ticked)`); }
    case "dtick": { const r = S.data.daily.rows.find(r => r.key === k); S.data.daily = await call("daily_tick", k, !r.on); return draw(); }
    case "dopt": { const cur = a.querySelector(".tg").getAttribute("aria-checked") === "true"; S.data.daily = await call("daily_opt", k, !cur); return draw(); }
    case "shop": return load("shops", k);
    case "show": S.shopShow = k; return load("shops", d.key);
    case "item": S.data.shops = await call("shop_tick", d.key, k); return draw();
    case "shopgoal": { const r = await call("shop_goal", d.key); if (r && r.ok) toast(`Item goal on ${r.script}: ${r.name} ×${num(r.count)}`); return; }
    case "shopgoals": { const r = await call("shop_goal_all"); if (r && r.ok) toast(`${r.n} item goals set on ${r.script}`); return; }
    case "itemall": e.stopPropagation(); S.data.shops = await call("shop_tick_all", d.key, k); return draw();
    case "shophid": S.shopHid = !S.shopHid; return draw();
    case "shopdir": S.data.shops = await call("shop_sort", d.sort, !d.desc); return draw();
    case "shopmore": return popMenu(a, `<button data-act="shopren" data-close>Rename<small>its name on this page</small></button>` +
      `<button data-act="shophide" data-close>${d.shop.hidden ? "Show it again" : "Hide it"}<small>${d.shop.hidden ? "back in the list" : "to the bottom of the list"}</small></button>` +
      `<button data-act="shopdel" data-close class="red" ${busy() ? "disabled" : ""}>Delete…<small>take it off this page</small></button>`);
    case "shopren": { const n = await ask({title: "Rename shop", text: `Its name on this page (the game calls it ${d.shop.title}). Leave it blank for the game's name.`, input: d.shop.name, ok: "Rename"});
      if (n == null) return; S.data.shops = await call("shop_rename", d.key, n); return draw(); }
    case "shopfav": e.stopPropagation(); S.data.shops = await call("shop_fav", k, !d.shops.find(s => s.key === k).fav); return draw();
    case "shophide": S.data.shops = await call("shop_hide", d.key, !d.shop.hidden); return draw();
    case "shopdel": { if (!await ask({title: "Delete a shop", text: `Delete ${d.shop.name} from this page? Its ticks and amounts go too. Nothing changes in the game.\n\nScan shops adds it again if the game still has it. To keep it out of the way for good, use Hide it.`, ok: "Delete", danger: true})) return;
      const r = await call("shop_remove", d.key); if (!r) return; if (r.error) return toast(r.error); S.data.shops = r; draw(); return toast("Deleted"); }
    case "shopbuyon": { if (!d.buy_on && !await ask({title: "Let TACMonkey buy?", text: "With buying on, Buy ticked spends your coins in the game on the ticked items: as many of each as its Amount says (blank: all that's left), top of the shop first, until your coins run out.\n\nYou see the full list and the cost before each buy. The game can't undo a purchase.", ok: "Turn buying on", danger: true})) return;
      await call("set", "shop_buy", !d.buy_on); return load(); }
    case "shopbuy": return shopBuy(d);
  }
});
document.addEventListener("change", async e => {
  const el = e.target, k = el.dataset.in;
  if (!k) return;
  if (CHG[k]) return CHG[k](el);
  if (k === "qend") { S.data.today = await call("queue_end", el.value); return draw(); }
  if (k === "bteam") return boxDo("box_team", el.dataset.k, el.value);
  if (k === "chwait") { const i = +el.dataset.i, v = el.value.trim().replace(",", "."); return el.dataset.src === "rec" ? recEdit("set", recStep(i).n, v || 0, "delay") : chEdit("set", i, v || 0, "delay"); }
  if (k === "sway") { S.data.scripts = await call("script_way", el.value); return draw(); }
  if (k === "order") { S.data.box = await call("box_order", el.value); return draw(); }
  if (k === "shopsort") { S.data.shops = await call("shop_sort", el.value); return draw(); }
  if (k === "shopwant") { const d = S.data.shops, v = el.value.trim(); S.data.shops = await call("shop_want", d.key, el.dataset.k, v === "" ? null : Math.max(0, parseInt(v) || 0)); return draw(); }
  if (k === "pktick") { const t = S.picker.ticks; el.checked ? t.add(el.dataset.k) : t.delete(el.dataset.k); return draw(); }
  if (k === "dparty") { S.data.daily = await call("daily_party", el.dataset.k, el.value); return draw(); }
  if (k === "druns") { const v = el.value.trim(); S.data.daily = await call("daily_runs", el.dataset.k, v === "" ? null : Math.max(0, parseInt(v) || 0)); return draw(); }
  if (k === "runs") { const v = parseInt(el.value) || 0; S.data.scripts.runs = await call("set_runs", v); return draw(); }
  if (k === "goal") { const g = S.data.scripts.goals.find(g => String(g.id) === el.dataset.k); if (g) { S.data.scripts = await call("goal_count", g.id, parseInt(el.value) || 0); draw(); } return; }
  if (k === "key_pause" || k === "key_stop") { S.data.settings = await call("set", k, el.value); S.poll.keys = S.data.settings.keys; return draw(); }
  if (["leaf_per", "leaf_most", "leaf_floor", "threshold"].includes(k)) { S.data[S.page] = await call("set", k, el.value.trim()); return draw(); }
});
document.addEventListener("input", e => {
  if (e.target.id === "search") { S.search = e.target.value; draw(); }
  if (e.target.id === "shopsearch") { S.shopSearch = e.target.value; draw(); }
});
document.addEventListener("keydown", e => {
  if (e.key === "Escape") { $("#drawer").classList.remove("open"); if (!$(".menu") && $(".ovl")) { if (S.picker) S.picker = null; else if (S.dly) S.dly = null; draw(); } $(".menu")?.remove(); }
  if (e.key === "Enter" && e.target.dataset && e.target.dataset.in) e.target.blur();
  if ((e.key === "Enter" || e.key === " ") && e.target.getAttribute && ["button", "checkbox"].includes(e.target.getAttribute("role")) && e.target.dataset.act) { e.preventDefault(); e.target.click(); }
});
async function stepBy(k, dir) {
  const d = S.data[S.page];
  if (k === "runs") { const v = Math.max(0, (d.runs || 0) + dir); d.runs = await call("set_runs", v); return draw(); }
  if (k === "threshold") { S.data[S.page] = await call("set", k, (d.threshold + dir * 0.01).toFixed(2)); return draw(); }
  const cur = d[k] || 0, nv = cur + dir * (k === "leaf_floor" ? 10 : 1);
  S.data[S.page] = await call("set", k, nv > 0 ? nv : ""); draw();
}
/* a small menu under a button (keep: clicks inside don't close it, only [data-close] ones) */
function popMenu(btn, html, keep = false) {
  $(".menu")?.remove();
  const r = btn.getBoundingClientRect(), app = $("#app").getBoundingClientRect();
  const m = document.createElement("div");
  m.className = "menu" + (keep ? " keep" : ""); m.innerHTML = html;
  m.style.top = (r.bottom - app.top + 6) + "px";
  m.style.maxHeight = (app.bottom - r.bottom - 50) + "px"; m.style.overflow = "auto";
  $("#app").appendChild(m);
  if (m.scrollHeight > app.bottom - r.bottom - 50 && r.top - app.top > app.bottom - r.bottom) {   // no room below: open upward
    m.style.maxHeight = (r.top - app.top - 60) + "px"; m.style.top = (r.top - app.top - 6 - m.offsetHeight) + "px"; }
  m.style.left = Math.max(8, Math.min(r.left - app.left, app.width - m.offsetWidth - 8)) + "px";
  m.querySelector("button, input")?.focus();
}
function addMenu(btn) {
  const d = S.data.today, have = new Set(d.tasks.filter(t => t.on).map(t => t.kind));
  const r = btn.getBoundingClientRect(), app = $("#app").getBoundingClientRect();
  const inq = new Set(d.tasks.filter(t => t.kind === "chore").map(t => t.chore));
  const items = Object.entries(d.kinds).filter(([k]) => k !== "script" && k !== "chore" && !have.has(k)).map(([k, v]) => `<button data-add="${k}">${esc(v)}</button>`)
    .concat(d.scripts.map(s => `<button data-add="script|${esc(s)}">Script: ${esc(s)}</button>`))
    .concat(d.chores.filter(c => !inq.has(c.id)).map(c => `<button data-add="chore|${esc(c.id)}">Chore: ${esc(c.name)}</button>`))
    .concat([`<button data-act="chrec" ${busy() ? "disabled" : ""}>Record a chore…<small>do it once in the game; My Day repeats it</small></button>`,
      `<button data-act="chrec" data-k="here" ${busy() ? "disabled" : ""}>Record from where you are…<small>starts on the game's open screen, played with its ▶</small></button>`,
      `<button data-act="chimp">Import a chore file…<small>one a friend exported</small></button>`]);
  const m = document.createElement("div");
  m.className = "menu"; m.innerHTML = items.join("");
  m.style.left = (r.left - app.left) + "px"; m.style.bottom = (app.bottom - r.top + 6) + "px";
  m.style.maxHeight = "60%"; m.style.overflow = "auto";
  $("#app").appendChild(m);
}
$("#pause").onclick = async () => { await call("pause"); poll(); };
$("#stop").onclick = async () => { await call("stop"); poll(); };
$("#closelog").onclick = () => $("#drawer").classList.remove("open");
$("#logfolder").onclick = () => call("open_logs");
async function openLog() {
  const lines = await call("log_lines", 500) || [];
  $("#logtext").innerHTML = lines.map(l => `<span class="${l.tag || ""}">${esc(l.t)} ${esc(l.text)}</span>`).join("\n") || "Nothing yet this session.";
  $("#drawer").classList.add("open");
  const p = $("#logtext"); p.scrollTop = p.scrollHeight;
}
const atEnd = el => el.scrollHeight - el.scrollTop - el.clientHeight < 24;

/* ---------- poll ---------- */
const REDRAW = new Set(["start", "done", "task", "state", "goal", "shop", "box", "daily", "checked", "cz", "dev", "rec", "ask"]);
async function poll() {
  const p = await call("poll", S.seq);
  if (!p) return;
  const prev = S.poll.state;
  S.poll = p;
  S.seq = p.seq;
  if (p.kind === "script" && p.job) S.lastRun = {job: p.job, runs: p.runs, elapsed: p.elapsed};
  let redraw = prev !== p.state;
  const box = $("#msgs");
  for (const ev of p.events) {
    if (REDRAW.has(ev.kind)) redraw = true;
    if (ev.kind === "log") {
      if (box) {   // newest on top; someone reading further down keeps their place
        box.querySelector(".empty")?.remove();
        const top = box.scrollTop;
        box.insertAdjacentHTML("afterbegin", `<div class="msg new ${ev.tag || ""}"><time>${hm(ev.t)}</time><span>${esc(bare(ev.text))}</span></div>`);
        if (top > 4) box.scrollTop = top + box.firstElementChild.offsetHeight;
      }
      if ($("#drawer").classList.contains("open")) {   // follows the end only when you're at the end
        const pre = $("#logtext"), end = atEnd(pre);
        pre.insertAdjacentHTML("beforeend", `\n<span class="${ev.tag || ""}">${hm(ev.t)} ${esc(ev.text)}</span>`);
        if (end) pre.scrollTop = pre.scrollHeight;
      }
    }
    if (ev.kind === "done") toast(ev.name + ": " + ev.reason);
  }
  if (redraw && !S.busyLoad) load();
  else {
    const el = $("#elapsed"); if (el) el.textContent = clock(S.page === "today" && p.task ? p.task.elapsed : p.elapsed);
    const tk = p.task && document.querySelector(`.row.run .tm .stack`);
    if (tk && tk.firstChild && tk.firstChild.nodeType === 3) tk.firstChild.textContent = clock(p.task.elapsed);
    const rn = $("#runs"); if (rn) rn.textContent = p.runs;
    const stime = $("#stime"), sph = $("#sph");
    if (p.kind === "script" && stime) { stime.textContent = clock(p.elapsed); sph.textContent = perHour(p); }
    const hl = $("#haul"); if (hl) hl.outerHTML = haul();
    paintTop();
  }
}

/* ---------- start ---------- */
(async function start() {
  if (!window.BRIDGE && !(window.pywebview && window.pywebview.api && window.pywebview.api.info))   // the app: wait for its API
    await new Promise(r => window.addEventListener("pywebviewready", r, {once: true}));
  S.info = await call("info") || {};
  const ok = k => (k === "customize" || k === "settings" || PAGES.some(([p]) => p === k)) && (k !== "dev" || S.info.dev) && (k !== "today" || S.info.queue);   // Customize reopens on the current script
  const first = S.info.queue ? "today" : "scripts";
  const was = k => { if (k === "leaves" || k === "buttons") S.setTab = k; return k in OLD_PAGES ? OLD_PAGES[k] : k; };
  S.page = ok(was(S.info.page)) ? was(S.info.page) : first;
  const h = was(location.hash.slice(1));
  if (h && ok(h)) S.page = h;
  draw();
  await load();
  call("box_pics").then(p => { S.pics = p || {}; if (S.page === "box") draw(); });
  setInterval(poll, 400);
})();
