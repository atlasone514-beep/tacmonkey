/* TACMonkey 2.2: the script editor (Customize, opened from Scripts) and the Dev page.
   Loaded after app.js: it adds its pages to R / LOAD and its clicks to ACT / CHG. Every change
   is saved at once by api.py (web_editor.py, web_dev.py); the editor's changes can be undone. */
"use strict";

/* ---------- a small question in the window (instead of the browser's prompt / confirm) ---------- */
function ask(o) {
  return new Promise(done => {
    document.querySelector(".ask")?.remove();
    const w = document.createElement("div");
    w.className = "ask";
    w.innerHTML = `<form role="dialog" aria-modal="true" aria-label="${esc(o.title)}"><h2>${esc(o.title)}</h2>${o.text ? `<p>${esc(o.text)}</p>` : ""}` +
      (o.input != null ? `<input class="inp wide" id="askin" value="${esc(o.input)}" placeholder="${esc(o.hint || "")}" ${o.secret ? 'type="password"' : ""} autocomplete="off">` : "") +
      `<div class="r"><button type="button" class="btn" data-no>${esc(o.no || "Cancel")}</button><button type="submit" class="btn ${o.danger ? "red" : "go"}">${esc(o.ok || "OK")}</button></div></form>`;
    const end = v => { w.remove(); document.removeEventListener("keydown", key, true); done(v); };
    const key = e => { if (e.key === "Escape") { e.stopPropagation(); end(null); } };
    w.querySelector("form").onsubmit = e => { e.preventDefault(); end(o.input != null ? w.querySelector("#askin").value : true); };
    w.querySelector("[data-no]").onclick = () => end(null);
    let down = null;   // 2.8: a drag that starts in the box (selecting its text) and ends outside doesn't close it
    w.onpointerdown = e => { down = e.target; };
    w.onclick = e => { if (e.target === w && down === w) end(null); };
    document.addEventListener("keydown", key, true);
    $("#app").appendChild(w);
    (w.querySelector("#askin") || w.querySelector("[type=submit]")).focus();
  });
}
/* a toast that can undo the editor's last change */
function czToast(what, v) {
  if (!what) return;
  toast(what);
  const t = $("#toast");
  if (v && v.can_undo && !/^Undid/.test(what)) { t.insertAdjacentHTML("beforeend", ' <button class="lnk" data-act="czundo" style="margin-left:10px;color:#000;text-decoration:underline">Undo</button>'); t.style.pointerEvents = "auto"; clearTimeout(t._t); t._t = setTimeout(() => { t.classList.remove("show"); t.style.pointerEvents = ""; }, 5000); }
  else t.style.pointerEvents = "";
}
const ord = n => n + (n % 10 === 1 && n % 100 !== 11 ? "st" : n % 10 === 2 && n % 100 !== 12 ? "nd" : n % 10 === 3 && n % 100 !== 13 ? "rd" : "th");
const img = (src, cls = "") => src ? `<img class="${cls}" src="${src}" alt="">` : "";

/* ======================= Customize ======================= */
S.cz = {script: null, sel: null};
LOAD.customize = async () => { const v = await call("cz_view", S.cz.script);
  if (v && S.czp) S.czp.lib = S.czp.lib || await call("cz_library", v.script);
  return v; };
async function czSet(v, keepSel) {   // a change came back: redraw, say what changed
  if (!v) return;
  if (v.error) return toast(v.error);
  S.data.customize = v; S.cz.script = v.script;
  if (v.added) S.cz.sel = v.added;
  draw(); czToast(v.what, v);
}
const czStep = d => d.steps.find(s => s.key === S.cz.sel) || d.steps[0];

R.customize = d => {
  const s = czStep(d), i = s ? d.steps.indexOf(s) : -1;
  if (s) S.cz.sel = s.key;
  const rows = d.steps.map((x, k) => {
    const sel = s && x.key === s.key, bits = [x.never ? "never pressed" : num(x.pressed) + "×"];
    if (x.looks.length > 1) bits.push(x.looks.length + " looks");
    if (x.when !== "tap") bits.push(d.when.find(w => w[0] === x.when)[1].replace("…", ""));
    if (x.options.includes("spot")) bits.push("spot first");
    return `<div class="row click ${sel ? "sel" : ""}" role="button" tabindex="0" draggable="true" data-act="czpick" data-k="${esc(x.key)}">` +
      `<span class="pos"><span class="n">${k + 1}</span><i class="grip" title="Drag to move">⠿</i></span><i class="bar" style="background:var(--${x.counter ? "pur" : x.never ? "off" : "grn"})"></i>` +
      `<div style="min-width:0"><div class="t">${esc(x.title)}${x.counter ? '<span class="chip p">run</span>' : ""}</div><div class="d" ${x.never ? 'style="color:var(--yel)"' : ""}>${esc(bits.join(" · "))}</div></div>` +
      `<div class="tm"><span class="mv"><button data-act="czup" data-k="${esc(x.key)}" aria-label="Move up" ${k ? "" : "disabled"}>▲</button><button data-act="czdown" data-k="${esc(x.key)}" aria-label="Move down" ${k < d.steps.length - 1 ? "" : "disabled"}>▼</button></span>${img(x.looks[0] && x.looks[0].pic, "thumb")}</div></div>`;
  }).join("");
  const built = d.builtins.map(b => `<div class="row"><span class="pos">–</span><i class="bar" style="background:var(--${b.on ? "grn" : "off"})"></i><div style="min-width:0"><div class="t">AP refill · Alchemy Drops</div><div class="d">built in · when the AP window shows</div></div>` +
    `<div class="tm">${tg("czbuiltin", b.on, "", `data-k="${esc(b.id)}" aria-label="AP refill on"`)}</div></div>`).join("");
  const every = d.every.map(b => `<div class="row"><span class="pos">–</span><i class="bar" style="background:var(--off)"></i><div style="min-width:0"><div class="t">${esc(b.name)}</div><div class="d">${esc(b.home)} · in every script</div></div><div class="tm"><button class="btn sm" data-act="czeveryoff" data-k="${esc(b.id)}">Stop</button>${img(b.pic, "thumb")}</div></div>`).join("");
  const marks = d.markers.map(b => `<div class="row"><span class="pos">–</span><i class="bar" style="background:var(--off)"></i><div style="min-width:0"><div class="t">${esc(b.name)}</div><div class="d">only looked at, never pressed</div></div><div class="tm"><button class="btn sm" data-act="czrmlook" data-k="${esc(b.id)}">Remove</button>${img(b.pic, "thumb")}</div></div>`).join("");
  const tower = `<section class="tower"><div class="th"><span class="crumb"><button data-act="czback">‹ Scripts</button><b>${esc(d.script)}</b></span><span>${d.steps.length} step${d.steps.length === 1 ? "" : "s"} · top wins</span></div>` +
    `<div class="scroll" id="czlist">${rows || '<div class="empty">No buttons yet. Press + Add button: pick a picture from your other scripts, or capture one from the game.</div>'}` +
    `<div class="grp"><span>Built in</span></div>${built}` +
    `<div class="grp"><span>Pressed in every script</span></div>${every || '<div class="empty">None. A picture\'s ⋯ menu › Press in every script.</div>'}` +
    (marks ? `<div class="grp"><span>Only looked at</span></div>${marks}` : "") + `</div>` +
    `<div class="runs"><b>RUNS</b>One results screen = one run, or only when<select class="inp" data-in="czcounter" aria-label="The step that counts a run"><option value="">nothing (needs the mod)</option>${d.steps.map(x => `<option value="${esc(x.key)}" ${x.counter ? "selected" : ""}>${esc(x.title)}</option>`).join("")}</select>is pressed</div>` +
    `<div class="tbtn"><button class="btn" data-act="czadd">+ Add button</button><button class="btn more" data-act="czmore" aria-label="More: export, import, library" title="Export, import, button library">⋯</button></div></section>`;
  let col;
  if (!s) col = `<section class="col"><div class="hero"><div class="lbl"><span class="badge">CUSTOMIZE</span>no steps yet</div><h1>${esc(d.script)}</h1>` +
    `<div class="clock"><b>0</b><span>steps in this script<br>+ Add button puts the first one in</span></div></div><div class="grow"></div></section>`;
  else {
    const where = s.looks[0] ? s.looks[0].home : d.script;
    const nxt = s.next.length ? "then " + s.next.map(([t, p]) => `${esc(t)} ${p}%`).join(", ") : "";
    const sub = s.pressed ? `pressed in runs${s.after ? "<br>usually after " + esc(s.after) + (nxt ? ", " + nxt : "") : nxt ? "<br>" + nxt : ""}`
      : d.learned ? "never pressed in a run<br>remove it if the script doesn't need it" : "not run yet<br>the counts fill in as the script runs";
    const ck = d.check && d.check.key === s.key ? d.check : null;
    const chk = !ck ? "" : ck.busy ? '<div class="chk">Checking the game\'s screen…</div>' : ck.error ? `<div class="chk"><span class="no">${esc(ck.error)}</span></div>` :
      `<div class="chk"><span>On screen now (${esc(ck.size)}, needs ${ck.need.toFixed(2)}):</span>${ck.lines.map(l => `<span><b>${esc(l.name)}</b> <span class="${l.note === "<- seen" ? "ok" : "no"}">${l.score.toFixed(2)}${l.note === "<- seen" ? " seen" : l.note ? " " + esc(l.note.replace("<- ", "")) : ""}</span></span>`).join("") || "<span>none of its pictures</span>"}</div>`;
    col = `<section class="col"><div class="hero"><div class="lbl"><span class="badge">STEP ${i + 1}</span>checked ${ord(i + 1)} from the top, every pass</div>` +
      `<h1>${esc(s.title)}</h1><div class="clock"><b>${num(s.pressed)}×</b><span>${sub}</span></div></div>` +
      `<section class="panel"><div class="th">Looks<span>it's pressed when any one of them is seen</span></div><div class="looks">` +
      s.looks.map(b => `<div class="look"><div class="pic">${img(b.pic)}</div><small title="${esc(b.others.join(", "))}">captured in ${esc(b.home)}${b.others.length ? " · used by " + esc(b.others.join(", ")) : ""}</small><button class="dots" data-act="czlook" data-k="${esc(b.id)}" aria-label="Picture menu">⋯</button></div>`).join("") +
      `<button class="look add" data-act="czaddlook">+ Add a look</button></div></section>` +
      `<div class="duo"><section class="panel"><div class="th">When it's seen</div>${d.when.map(([k, l, about]) => `<button class="choice ${k === s.when ? "on" : ""}" data-act="czwhen" data-k="${k}"><span class="rd"></span>${esc(l)}<small>${esc(k === s.when && s.target ? s.target : about)}</small></button>`).join("")}</section>` +
      `<section class="panel"><div class="th">Before the tap</div><div class="form">` +
      `<div class="fr"><div><b>Tap an empty spot first</b><small>closes a popup that hides it</small></div>${tg("czopt", s.options.includes("spot"), "", 'data-k="spot" aria-label="Tap an empty spot first"')}</div>` +
      `<div class="fr"><div><b>It's the new-quest button</b><small>Go to the next act uses it</small></div>${tg("czopt", s.options.includes("quest"), "", 'data-k="quest" aria-label="It\'s the new-quest button"')}</div></div></section></div>` +
      `${chk}<div class="grow"></div><div class="ctl"><button class="btn red" data-act="czrmstep" data-k="${esc(s.key)}">Remove step</button><span>its pictures stay in ${esc(where)}</span><span class="sp"></span>` +
      `<button class="btn" data-act="czcheck" data-k="${esc(s.key)}" title="Score this step's pictures on the game's screen now">Check on screen</button></div></section>`;
  }
  const rc = `<section class="rc"><h2 style="display:flex;justify-content:space-between;align-items:baseline">Usual order<span style="font-size:12px;color:var(--mut);font-weight:600">view only</span></h2><div class="scroll flow">` +
    (d.learned ? d.order.map((o, n) => `<div class="fl ${s && o.key === s.key ? "sel" : ""} ${o.pressed ? "" : "never"}" data-act="czpick" data-k="${esc(o.key)}"><span class="fn">${n + 1}</span><b>${esc(o.title)}</b>` +
      `<span class="to">${o.next.length ? "→ " + o.next.map(([t, p]) => `<i>${esc(t)}</i> ${p}%`).join(" · ") : o.pressed ? "last before a stop" : "never pressed"}</span></div>`).join("")
      : '<div class="empty">Shows up after the script has run: what usually follows what.</div>') +
    `</div><div class="rcfoot">${d.learned ? `Learned from ${num(d.presses)} presses in runs. ` : ""}The list on the left decides; this only shows what usually happens.${d.learned ? ' <button class="lnk" data-act="czresetflow">Reset</button>' : ""}</div></section>`;
  goBtn("czrun", "Run " + esc(d.script), d.steps.length ? "" : "disabled");
  return `<main class="ed">${tower}${col}${rc}</main>` + (S.czp ? czPicker(d) : "") + (S.czlib ? czLibrary(d) : "");
};

/* + Add button / + Add a look: pick a picture (nothing is added until Add), or a new one */
function czPicker(d) {
  const P = S.czp, lib = P.lib;
  if (!lib) return "";
  const s = czStep(d), homes = lib.homes;
  if (!P.src) P.src = homes.length ? homes[0].home : "cap";
  const left = `<div class="pks">Pictures from</div>` + homes.map(h => `<button class="src ${h.home === P.src ? "on" : ""}" data-act="czsrc" data-k="${esc(h.home)}">${esc(h.home)}<small>${h.items.length}</small></button>`).join("") +
    `<div class="pks">A new picture</div><button class="src ${P.src === "cap" ? "on" : ""}" data-act="czsrc" data-k="cap">Capture from the game</button><button class="src ${P.src === "file" ? "on" : ""}" data-act="czsrc" data-k="file">From a file…</button>`;
  const fresh = P.src === "cap" || P.src === "file";
  let right;
  if (fresh) right = `<div class="pknew"><b style="color:var(--fg)">${P.src === "cap" ? "Capture from the game" : "From a picture file"}</b>` +
    (P.mode === "look" ? `<span>The new picture becomes another look of <b>${esc(s.title)}</b>.</span>` :
      `<label>Name for a new step<input class="inp wide" id="czname" value="${esc(P.name || "")}" placeholder="e.g. go, confirm, try again" autocomplete="off"></label><span>Or add it as another look of the step that's open${s ? ` (<b>${esc(s.title)}</b>)` : ""}: no name needed.</span>`) +
    (P.src === "cap" ? "<span>Open the screen with the button in the game first. A window opens with a picture of the game: drag a box around the button, then press Enter (C cancels).</span>" : "<span>A picture cut from a screenshot of the game, at the size the game runs now.</span>") + "</div>";
  else {
    const h = homes.find(x => x.home === P.src) || {items: []};
    right = `<div class="pkgrid">${h.items.map(b => `<button class="pt ${P.pick === b.id ? "on" : ""} ${b.here ? "used" : ""}" data-act="czptile" data-k="${esc(b.id)}" ${b.here ? "disabled" : ""} title="${esc(b.used_in.length ? "used in " + b.used_in.join(", ") : "in no script")}"><span class="pic">${img(b.pic)}</span><span>${esc(b.name)}${b.here ? " <em>· in this script</em>" : b.used_in.length ? ` <em>· ${esc(b.used_in[0])}${b.used_in.length > 1 ? " +" + (b.used_in.length - 1) : ""}</em>` : ""}</span></button>`).join("") || '<div class="empty">No pictures here.</div>'}</div>`;
  }
  const name = P.pick ? P.pick.split("/").slice(1).join("/") : "";
  const ready = fresh || !!P.pick;
  const asLook = s ? `<button class="btn ${P.mode === "look" ? "go" : ""}" data-act="czpkadd" data-k="look" ${ready ? "" : "disabled"}>${fresh ? (P.src === "cap" ? "Capture" : "Pick a file") + " as a look of " : "Add as a look of "}${esc(s.title)}</button>` : "";
  const asStep = P.mode === "look" ? "" : `<button class="btn go" data-act="czpkadd" data-k="step" ${ready ? "" : "disabled"}>${fresh ? (P.src === "cap" ? "Capture a new step" : "Pick a file: new step") : name ? "Add " + esc(name) + " as a new step" : "Add as a new step"}</button>`;
  return `<div class="ovl" data-act="czpkbg"><div class="pk" role="dialog" aria-modal="true" aria-label="Add a button"><div class="pkh"><h2>${P.mode === "look" ? "Add a look to " + esc(s.title) : "Add a button to " + esc(d.script)}</h2><span>pick a picture: nothing is added until you press Add</span></div>` +
    `<div class="pkbody"><div class="pkl scroll" style="width:auto;min-width:210px">${left}</div><div class="pkr scroll">${right}</div></div>` +
    `<div class="pkf"><button class="btn" data-act="czpkclose">Cancel</button><span class="sp"></span>${asLook}${asStep}</div></div></div>`;
}
/* ⋯ › Button library: every picture, which scripts use it, Delete */
function czLibrary(d) {
  const lib = S.czlib.lib;
  if (!lib) return "";
  const rows = lib.homes.map(h => `<div class="pks">${esc(h.home)}</div>` + h.items.map(b => `<div class="libr">${img(b.pic)}<div><b>${esc(b.name)}</b><small>${b.used_in.length ? "used in " + esc(b.used_in.join(", ")) : "in no script"}</small></div>` +
    `<button class="btn sm red" data-act="czdelpic" data-k="${esc(b.id)}">Delete…</button></div>`).join("")).join("");
  return `<div class="ovl" data-act="czlibbg"><div class="pk" role="dialog" aria-modal="true" aria-label="Button library"><div class="pkh"><h2>Button library</h2><span>every captured picture · Delete moves it to its folder's _old</span></div>` +
    `<div class="pkbody" style="grid-template-columns:minmax(0,1fr)"><div class="pkr scroll" style="padding:4px 16px 12px">${rows}</div></div><div class="pkf"><span class="sp"></span><button class="btn" data-act="czlibclose">Close</button></div></div></div>`;
}

const czCall = async (name, ...args) => czSet(await call(name, S.cz.script, ...args));
async function openPicker(mode) {
  S.czp = {mode, src: null, pick: null, name: "", lib: await call("cz_library", S.cz.script)};
  draw(); $("#czname")?.focus();
}
Object.assign(ACT, {
  czpick: a => { S.cz.sel = a.dataset.k; draw(); },
  czrun: async () => { const runs = S.data.scripts && S.data.scripts.cur === S.cz.script ? S.data.scripts.runs || 0 : 0;
    if (await call("run", "script", S.cz.script, runs)) toast("Started " + S.cz.script); else toast("Something is running already"); return poll(); },
  czback: () => { S.czp = S.czlib = null; go("scripts"); },
  czup: (a, k, d, e) => { e.stopPropagation(); const i = d.steps.findIndex(s => s.key === k); S.cz.sel = k; return czCall("cz_move", k, i - 1); },
  czdown: (a, k, d, e) => { e.stopPropagation(); const i = d.steps.findIndex(s => s.key === k); S.cz.sel = k; return czCall("cz_move", k, i + 1); },
  czbuiltin: a => czCall("cz_builtin", a.dataset.k, a.querySelector(".tg").getAttribute("aria-checked") !== "true"),
  czeveryoff: a => czCall("cz_every", a.dataset.k, false),
  czrmlook: a => czCall("cz_remove_look", a.dataset.k),
  czrmstep: a => czCall("cz_remove_step", a.dataset.k),
  czundo: async () => { $("#toast").classList.remove("show"); return czCall("cz_undo"); },
  czresetflow: async () => { if (await ask({title: "Usual order", text: "Forget the order learned from runs? It starts learning again from the next run.", ok: "Forget it", danger: true})) czSet(await call("cz_reset_flow", S.cz.script)); },
  czopt: (a, k, d) => { const s = czStep(d); return czCall("cz_option", s.key, k, !s.options.includes(k)); },
  czwhen: async (a, k, d) => {
    const s = czStep(d);
    if (k === "other") {
      const others = d.steps.filter(x => x.key !== s.key && x.looks.length);
      if (!others.length) return toast("Add the other button as a step first");
      return popMenu(a, `<div class="mh">When ${esc(s.title)} is seen, tap…</div>` + others.map(x => `<button data-act="czother" data-k="${esc(x.looks[0].id)}" data-close>${esc(x.title)}</button>`).join(""));
    }
    if (k === "spot") {
      if (!await ask({title: "Tap a fixed spot", text: "Open the screen in the game where it should tap first.\n\nAfter OK a window opens with a picture of the game: drag a small box on the spot, then press Enter (C cancels).", ok: "Open the capture"})) return;
      const r = await call("cz_spot", S.cz.script, s.key);
      return r && r.error ? toast(r.error) : toast("A window opens: drag a small box on the spot, then Enter");
    }
    return czCall("cz_when", s.key, k, null);
  },
  czother: (a, k) => { const s = czStep(S.data.customize); return czCall("cz_when", s.key, "other", k); },
  czcheck: async a => { const v = await call("cz_check", S.cz.script, a.dataset.k); if (v && !v.error) { S.data.customize = v; draw(); } else if (v) toast(v.error); },
  czlook: (a, k, d) => {
    const s = czStep(d), b = s.looks.find(x => x.id === k), moves = d.steps.filter(x => x.key !== s.key);
    return popMenu(a, `<button data-act="czrecap" data-k="${esc(k)}" data-close>Capture again from the game</button><button data-act="czrefile" data-k="${esc(k)}" data-close>Replace from a file…</button>` +
      (moves.length || s.looks.length > 1 ? `<div class="mh">Move to another step</div>` + moves.map(x => `<button data-act="czmovelook" data-k="${esc(b.name)}" data-to="${esc(x.key)}" data-close>${esc(x.title)}</button>`).join("") +
        (s.looks.length > 1 ? `<button data-act="czmovelook" data-k="${esc(b.name)}" data-to="" data-close>A step of its own</button>` : "") : "") +
      `<div class="mh"></div><button data-act="czeveryon" data-k="${esc(k)}" data-close>Press in every script</button><button data-act="folder" data-k="${esc(b.home)}" data-close>Open its folder</button>` +
      `<button class="red" data-act="czrmlook" data-k="${esc(k)}" data-close>Remove this look</button>`);
  },
  czrecap: async a => { const k = a.dataset.k;
    if (!await ask({title: "Capture again", text: `A new picture for ${k.split("/").slice(1).join("/")}, in every script that uses it.\n\nOpen the screen with this button in the game first. A window opens: drag a box around the button, then press Enter (C cancels).`, ok: "Open the capture"})) return;
    const r = await call("cz_capture", S.cz.script, null, null, k); if (r && r.error) toast(r.error); },
  czrefile: async a => { const r = await call("cz_file", S.cz.script, null, null, a.dataset.k); if (r && !r.cancel) czSet(r); },
  czmovelook: a => czCall("cz_move_look", a.dataset.k, a.dataset.to || null),
  czeveryon: a => czCall("cz_every", a.dataset.k, true),
  czadd: () => openPicker("add"),
  czaddlook: () => openPicker("look"),
  czpkbg: (a, k, d, e) => { if (e.target === a) { S.czp = null; draw(); } },
  czpkclose: () => { S.czp = null; draw(); },
  czsrc: a => { S.czp.name = $("#czname") ? $("#czname").value : S.czp.name; S.czp.src = a.dataset.k; S.czp.pick = null; draw(); $("#czname")?.focus(); },
  czptile: a => { S.czp.pick = a.dataset.k; draw(); },
  czpkadd: async (a, k, d) => {
    const P = S.czp, s = czStep(d), look = a.dataset.k === "look", step = look ? s.key : null;
    if (P.src === "cap" || P.src === "file") {
      const name = look ? null : ($("#czname") ? $("#czname").value.trim() : "");
      if (!look && !name) { toast("Give the new step a name first"); return $("#czname")?.focus(); }
      if (P.src === "cap") { const r = await call("cz_capture", S.cz.script, name, step); if (!r) return; if (r.error) return toast(r.error);
        S.czp = null; if (!look) S.cz.sel = name; draw(); return toast("A window opens: drag a box around the button, then Enter"); }
      const r = await call("cz_file", S.cz.script, name, step); if (!r || r.cancel) return; if (r.error) return toast(r.error);
      S.czp = null; return czSet(r);
    }
    S.czp = null;
    if (!look) S.cz.sel = null;
    const v = await call("cz_add", S.cz.script, P.pick, step);
    if (v && !v.error && !look) { const id = P.pick, st = v.steps.find(x => x.looks.some(l => l.id === id)); if (st) S.cz.sel = st.key; }
    return czSet(v);
  },
  czmore: (a, k, d) => popMenu(a, `<button data-act="czexport" data-close>Export script…<small>one file to send a friend</small></button><button data-act="simport" data-close>Import a script file…</button><button data-act="czimpbtn" data-close>Import buttons…<small>from another TACMonkey folder</small></button>` +
    `<button data-act="czlib" data-close>Button library…</button>` + (d.custom_order ? `<button data-act="czresetorder" data-close>Steps back in the default order</button>` : "") +
    (d.can_undo ? `<button data-act="czundo" data-close>Undo: ${esc(d.undo)}</button>` : "")),
  czexport: async () => { const r = await call("cz_export", S.cz.script); if (!r || r.cancel) return; if (r.error) return toast(r.error); toast(`Saved ${r.file}: send that one file, your friend opens it with Import`); },
  czimpbtn: async () => { const r = await call("cz_import_buttons", S.cz.script); if (!r || r.cancel) return; czSet(r); },
  czresetorder: () => czCall("cz_reset_order"),
  czlib: async () => { S.czlib = {lib: await call("cz_library", S.cz.script)}; draw(); },
  czlibbg: (a, k, d, e) => { if (e.target === a) { S.czlib = null; draw(); } },
  czlibclose: () => { S.czlib = null; draw(); },
  czdelpic: async a => {
    const k = a.dataset.k, b = S.czlib.lib.homes.flatMap(h => h.items).find(x => x.id === k);
    if (!await ask({title: "Delete a picture", text: `Delete ${b.name} (captured in ${k.split("/")[0]})?\n\nUsed by: ${b.used_in.join(", ") || "no script"}\n\nIt comes out of those scripts, and the file moves to the folder's _old folder. This can't be undone here.`, ok: "Delete", danger: true})) return;
    const v = await call("cz_delete_picture", S.cz.script, k); if (!v || v.error) return v && toast(v.error);
    S.czlib = {lib: await call("cz_library", S.cz.script)}; czSet(v);
  },
});
Object.assign(CHG, {
  czcounter: el => czCall("cz_counter", el.value || null),
});
/* drag a step to move it */
let czDrag = null;
document.addEventListener("dragstart", e => { const r = e.target.closest && e.target.closest("#czlist .row[draggable]"); if (!r) return;
  czDrag = r.dataset.k; e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", czDrag); });
document.addEventListener("dragover", e => { if (!czDrag) return; const r = e.target.closest && e.target.closest("#czlist .row[draggable]");
  document.querySelectorAll("#czlist .row.drop").forEach(x => x.classList.remove("drop", "after"));
  if (!r) return; e.preventDefault(); const after = e.clientY > r.getBoundingClientRect().top + r.offsetHeight / 2; r.classList.add("drop"); r.classList.toggle("after", after); });
document.addEventListener("drop", e => { if (!czDrag) return; e.preventDefault();
  const r = e.target.closest && e.target.closest("#czlist .row[draggable]"), key = czDrag; czDrag = null;
  document.querySelectorAll("#czlist .row.drop").forEach(x => x.classList.remove("drop", "after"));
  if (!r || r.dataset.k === key) return;
  const keys = S.data.customize.steps.map(s => s.key), from = keys.indexOf(key);
  let to = keys.indexOf(r.dataset.k) + (e.clientY > r.getBoundingClientRect().top + r.offsetHeight / 2 ? 1 : 0);
  if (to > from) to--;
  S.cz.sel = key; czCall("cz_move", key, to); });
document.addEventListener("dragend", () => { czDrag = null; document.querySelectorAll("#czlist .row.drop").forEach(x => x.classList.remove("drop", "after")); });
document.addEventListener("keydown", e => {
  if (e.key !== "Escape" || $(".menu") || $(".ask")) return;
  if (S.czp || S.czlib || S.dp) { S.czp = S.czlib = S.dp = null; draw(); }
});

/* ======================= Dev ======================= */
S.dev = {sel: null, tab: "Hard", ord: null, push: null, old: {open: false, eid: "", place: "", title: ""}};
LOAD.dev = async () => { const v = await call("dev_view", S.dev.sel); if (v) S.dev.sel = v.sel;
  if (v && S.dp) S.dp.list = S.dp.list || await call("dev_portraits", S.dp.q); return v; };
const STATE = {live: ["g", "Live"], changed: ["y", "Changed"], draft: ["y", "Draft"]};
async function devSet(v) { if (!v) return; if (v.error) return toast(v.error); S.data.dev = v; S.dev.sel = v.sel; draw(); }
async function devJob(r, what) { if (!r) return; if (r.error) return toast(r.error); toast(what); poll(); }
const needToken = d => { if (d.token) return false; toast("Save your GitHub token first (For everyone › GitHub token)"); return true; };

R.dev = d => {
  const ev = d.event, B = busy(), mine = S.poll.kind === "dev";
  const tower = `<section class="tower"><div class="th">Box events<span>${d.live} live${d.events.filter(e => e.state !== "live").length ? " · " + d.events.filter(e => e.state !== "live").length + " to publish" : ""}</span></div><div class="scroll">` +
    (d.events.map((e, k) => { const [c, t] = STATE[e.state];
      return row({act: "devev", k: e.eid, pos: k + 1, t: esc(e.name), cls: ev && e.eid === ev.eid ? "sel" : "",
        d: [e.kind, e.stages + (e.tabs ? " " + e.tabs : "") + " stage" + (e.stages === 1 ? "" : "s"), e.units + " unit" + (e.units === 1 ? "" : "s"), e.errors ? e.errors + " without loot" : ""].filter(Boolean).map(esc).join(" · "),
        c: e.state === "live" ? "grn" : "yel", extra: `<span class="chip ${c}">${t}</span>`}); }).join("") ||
      '<div class="empty">No box events yet. Open an event\'s map in the game and press Scan the open map.</div>') +
    `</div><div class="tscan"><div class="r"><span class="seg tabs">${d.tabs.map(t => `<button data-act="devtab" data-k="${t}" aria-pressed="${t === S.dev.tab}">${t}</button>`).join("")}</span>` +
    (mine ? `<button class="btn" data-act="devstop">Stop scan</button>` : `<button class="btn go" data-act="devscan" ${B ? "disabled" : ""}>Scan the open map</button>`) + `</div>` +
    `<div class="hint">Open the event's map in the game first. Hard shows once its Normal stages are cleared.</div></div></section>`;
  let col;
  if (!ev) col = `<section class="col"><div class="hero"><div class="lbl"><span class="badge">DEV</span>box events for everyone</div><h1>Dev</h1><div class="clock"><b>0</b><span>events scanned or live<br>scan one from its map in the game</span></div></div><div class="grow"></div></section>`;
  else {
    const [c, t] = STATE[ev.state], tabs = [...new Set(ev.quests.map(q => q.tab).filter(Boolean))].join("/") || "";
    const per = Math.max(0, ...ev.quests.map(q => q.max || 0));
    const O = S.dev.old;
    const seen = d.seen.map(s => `<option value="${esc(s.eid)}" ${s.eid === (O.eid || ev.eid) ? "selected" : ""}>${esc(s.eid)}${s.first ? " - " + esc(s.first) : ""}</option>`).join("");
    col = `<section class="col"><div class="hero"><div class="lbl"><span class="badge ${ev.state === "live" ? "live" : "paused"}">${t.toUpperCase()}</span>${esc(ev.kind)} · ${esc(ev.eid)}${ev.added ? " · added " + esc(ev.added) : ""}</div>` +
      `<h1>${esc(ev.name || ev.eid)}</h1><div class="clock"><b>${ev.quests.length}</b><span>${esc(tabs)} stage${ev.quests.length === 1 ? "" : "s"}${per ? ", " + per + " a day each" : ""}<br>${ev.units.length} unit${ev.units.length === 1 ? "" : "s"} drop shards here${ev.where ? "" : " · <b style='color:var(--yel)'>not where it's opened from: scan again from its list</b>"}</span></div></div>` +
      `<section class="panel"><div class="th">Name for players<span>what the Box events page shows</span></div><div style="padding:10px 12px"><input class="inp wide" id="devname" data-in="devname" value="${esc(ev.name)}" placeholder="${esc(ev.eid)}" aria-label="Name for players"></div>` +
      `<div class="th" style="border-top:1px solid var(--line)">Category<span>the list it's opened from: Event Archives clear with Archive, the rest with Events</span></div><div style="padding:10px 12px"><select class="inp wide" data-in="devlist" aria-label="Category">` +
      `${ev.list ? "" : '<option value="" selected>Not known yet</option>'}${ev.lists.map(([k, v]) => `<option value="${k}" ${k === ev.list ? "selected" : ""}>${esc(v)} · ${k === "archive" ? "Archive" : "Events"}</option>`).join("")}</select></div></section>` +
      `<section class="panel"><div class="th">Units<span>main units show first; free archive unlocks go only to them</span></div><div class="units2">` +
      (ev.units.map(u => `<div class="ut">${u.pic ? `<img src="${u.pic}" alt="">` : '<span class="noimg"></span>'}<b>${esc(u.name)}</b><span class="acts"><button class="star ${u.main ? "on" : ""}" data-act="devmain" data-k="${esc(u.name)}">${u.main ? "★ main" : "☆ main"}</button>` +
        `<button class="lnk ${u.pic ? "mut" : "warn"}" data-act="devpic" data-k="${esc(u.name)}">${u.pic ? "picture" : "pick a picture"}</button></span></div>`).join("") || '<div class="empty">No unit shards in this event\'s loot.</div>') + `</div></section>` +
      `<section class="panel"><div class="th">Stages<span>${ev.draft ? "from the last scan, not published yet" : "as published"}</span></div><div class="scroll" style="max-height:240px"><table class="tbl"><thead><tr><th class="l">Stage</th><th>Tab</th><th>AP</th><th>A day</th><th class="l">Shards</th></tr></thead><tbody>` +
      ev.quests.map(q => `<tr title="${esc(q.loot)}"><td class="n l">${esc(q.title)}</td><td>${esc(q.tab || "–")}</td><td>${q.ap ?? "–"}</td><td>${q.max ?? "–"}</td><td class="l ${q.error ? "err" : "drops"}">${esc(q.error || q.shards || "–")}</td></tr>`).join("") + `</tbody></table></div></section>` +
      `<div class="oldscans"><button data-act="devold">${O.open ? "▾" : "▸"} Older list-style scans (Read event list, Scan whole event, Scan the open list, Quest Details)</button>` +
      (O.open ? `<div class="in"><span>Event</span><select class="inp" data-in="devoldev" aria-label="Event">${seen}</select>` +
        `<span>Place</span><input class="inp" id="devplace" value="${esc(O.place)}" placeholder="optional, e.g. Hard if it has several lists">` +
        `<span>Quest name</span><input class="inp" id="devtitle" value="${esc(O.title)}" placeholder="for Add the open Quest Details">` +
        `<div class="r"><button class="btn sm" data-act="devoldscan" data-k="read" ${B ? "disabled" : ""}>Read event list</button><button class="btn sm" data-act="devoldscan" data-k="event" ${B ? "disabled" : ""}>Scan whole event</button>` +
        `<button class="btn sm" data-act="devoldscan" data-k="list" ${B ? "disabled" : ""}>Scan the open list</button><button class="btn sm" data-act="devoldscan" data-k="detail" ${B ? "disabled" : ""}>Add the open Quest Details</button></div></div>` : "") + `</div>` +
      `<div class="grow"></div><div class="ctl">` +
      (ev.state !== "draft" ? `<button class="btn red" data-act="devtakeoff" ${B ? "disabled" : ""}>Take off live</button>` : "") +
      (ev.draft && ev.state !== "live" ? `<button class="btn" data-act="devclear">Remove draft</button>` : "") + `<span class="sp"></span>` +
      `<button class="btn" data-act="devscan" data-k="${esc(ev.eid)}" ${B ? "disabled" : ""} title="With this event's map open in the game: scan the ${S.dev.tab} tab again">Rescan this event</button>` +
      (ev.state !== "live" ? `<button class="btn go" data-act="devpublish" ${B ? "disabled" : ""}>${ev.state === "changed" ? "Publish changes" : "Publish"}</button>` : "") + `</div></section>`;
  }
  const sel = S.dev.ord, pushSel = S.dev.push && d.scripts.includes(S.dev.push) ? S.dev.push : d.scripts[0];
  const rc = `<section class="rc"><h2>For everyone</h2><div class="scroll" style="display:flex;flex-direction:column">` +
    `<div class="sec"><h3>Clearing order</h3><div class="ord">${d.order.map((o, k) => `${k ? "<i>›</i>" : ""}<button class="o ${o.k === sel ? "on" : ""}" data-act="devord" data-k="${o.k}">${esc(o.name)}</button>`).join("")}</div>` +
    `<div class="r"><button class="btn sm" data-act="devordmv" data-k="-1" ${sel ? "" : "disabled"} aria-label="Move left">◂</button><button class="btn sm" data-act="devordmv" data-k="1" ${sel ? "" : "disabled"} aria-label="Move right">▸</button><span class="sp"></span><button class="btn sm" data-act="devordpub" ${d.order_live || B ? "disabled" : ""}>Publish order</button></div>` +
    `<p>${d.order_live ? "Live: " + esc(d.live_order.join(" › ")) + (d.order_set ? "" : " (the built-in order)") : "<b style='color:var(--yel)'>Not published yet.</b> Live: " + esc(d.live_order.join(" › "))}. Players can still pick their own on Box events.</p></div>` +
    `<div class="sec"><h3>Free archive unlocks</h3>${tg("set", d.archive_unlock, "Use the day's free unlocks on locked Event Archives, main units only (stops at Owned)", 'data-k="archive_unlock"')}` +
    `<div class="r"${d.archive_unlock ? "" : ' style="opacity:.5"'}>${tg("set", d.archive_spend, "Then spend my Archive Accesses (this PC only)", `data-k="archive_spend"${d.archive_unlock ? "" : " disabled"} title="Once the free unlocks are used, the box farm opens a locked event with 1 Archive Access, for ticked main units and EX stages only. Never gems. Counts again from 0 at 00:00 GMT."`)}</div>` +
    (d.archive_unlock && d.archive_spend ? `<div class="r"><span>At most</span><input class="inp" data-in="archspend" style="width:48px;text-align:right" inputmode="numeric" value="${d.archive_spend_max}" aria-label="Archive Accesses a day"><span>a day, ${d.archive_spent} spent today</span></div>` : "") + `</div>` +
    `<div class="sec"><h3>Push a script</h3><select class="inp wide" data-in="devpush" aria-label="Script">${d.scripts.map(n => `<option ${n === pushSel ? "selected" : ""}>${esc(n)}</option>`).join("")}</select>` +
    `<input class="inp wide" id="devnote" placeholder="What's new (players see it)"><div class="r"><span style="font-size:12.5px;color:var(--mut)">${d.pushed.length ? d.pushed.length + " pushed" : "none pushed"}</span><span class="sp"></span>` +
    `<button class="btn sm" data-act="devunpush" ${d.pushed.length && !B ? "" : "disabled"}>Remove…</button><button class="btn sm" data-act="devpush" ${B ? "disabled" : ""}>Push</button></div></div>` +
    `<div class="sec"><h3>Texts</h3><div class="r"><span style="font-size:12.5px;color:var(--mut)">${d.texts} changed</span><span class="sp"></span><button class="btn sm" data-act="classic">Edit in the old window</button></div><p>The wording of the old window, for everyone.</p></div>` +
    `<div class="sec"><h3>Live data</h3><div class="r"><span style="font-size:12.5px;color:var(--mut)">${d.live} box event${d.live === 1 ? "" : "s"}${d.updated ? " · updated " + esc(d.updated) : ""}</span><span class="sp"></span><button class="btn sm" data-act="boxrefresh">Refresh</button></div></div>` +
    `<div class="sec"><h3>GitHub token</h3><div class="r">${d.token ? '<span style="font-size:13px;font-weight:700;color:var(--grn)">Saved on this PC</span>' : '<span style="font-size:13px;font-weight:700;color:var(--yel)">Not saved yet</span>'}<span class="sp"></span><button class="btn sm" data-act="devtoken">${d.token ? "Change…" : "Paste…"}</button></div>` +
    `<p>Fine-grained token with Contents: read and write on the tacmonkey repository only. Kept in dev.json on this PC.</p></div>` +
    `</div></section>`;
  return `<main class="ed">${tower}${col}${rc}</main>` + (S.dp ? devPortraits() : "");
};
function devPortraits() {
  const P = S.dp, list = P.list || [];
  return `<div class="ovl" data-act="dpbg"><div class="pk" role="dialog" aria-modal="true" aria-label="Pick a picture"><div class="pkh"><h2>Picture for ${esc(P.unit)}</h2><input class="inp" id="dpq" value="${esc(P.q)}" placeholder="Search" style="margin-left:auto;width:200px" autocomplete="off"></div>` +
    `<div class="pkbody" style="grid-template-columns:minmax(0,1fr)"><div class="pkr scroll" style="padding:12px 16px"><div class="pkgrid" style="grid-template-columns:repeat(auto-fill,minmax(96px,1fr))">${list.map(p => `<button class="pt" data-act="dppick" data-k="${esc(p.code)}"><span class="pic" style="height:76px">${img(p.pic)}</span><span>${esc(p.code)}</span></button>`).join("") || '<div class="empty">No picture matches.</div>'}</div></div></div>` +
    `<div class="pkf"><span class="sp"></span><button class="btn" data-act="dpclose">Cancel</button></div></div></div>`;
}
let dpTimer = null;
document.addEventListener("input", e => {
  if (e.target.id === "dpq") { S.dp.q = e.target.value; clearTimeout(dpTimer);
    dpTimer = setTimeout(async () => { S.dp.list = await call("dev_portraits", S.dp.q); draw(); const q = $("#dpq"); if (q) { q.focus(); q.setSelectionRange(q.value.length, q.value.length); } }, 200); }
  if (e.target.id === "devplace") S.dev.old.place = e.target.value;
  if (e.target.id === "devtitle") S.dev.old.title = e.target.value;
});
Object.assign(ACT, {
  devev: a => { S.dev.sel = a.dataset.k; S.dev.old.eid = ""; return load(); },
  devtab: a => { S.dev.tab = a.dataset.k; draw(); },
  devscan: async a => devJob(await call("dev_scan", S.dev.tab, a.dataset.k || null), `Scanning the open map (${S.dev.tab})… no runs, no AP`),
  devstop: async () => { await call("stop"); poll(); },
  devmain: async a => devSet(await call("dev_main", S.data.dev.sel, a.dataset.k)),
  devpic: async a => { const u = a.dataset.k; S.dp = {unit: u, q: u.split(/\s/)[0].toLowerCase().slice(0, 3), list: null};
    S.dp.list = await call("dev_portraits", S.dp.q); draw(); $("#dpq")?.focus(); },
  dpbg: (a, k, d, e) => { if (e.target === a) { S.dp = null; draw(); } },
  dpclose: () => { S.dp = null; draw(); },
  dppick: async a => { const u = S.dp.unit; S.dp = null; devSet(await call("dev_portrait", S.data.dev.sel, u, a.dataset.k)); },
  devold: () => { S.dev.old.open = !S.dev.old.open; draw(); },
  devoldscan: async (a, k, d) => {
    const O = S.dev.old, eid = O.eid || d.sel;
    if (k === "event" && !await ask({title: "Scan whole event", text: `Scan every list of ${eid} from Quest > Event? (no runs, no AP)`, ok: "Scan"})) return;
    devJob(await call("dev_old_scan", k, eid, O.place, O.title), "Scanning… (no runs, no AP)");
  },
  devclear: async (a, k, d) => { const ev = d.event;
    if (await ask({title: "Remove draft", text: `Forget what was scanned for ${ev.name || ev.eid}?` + (ev.state !== "draft" ? "\n\nWhat's live stays." : ""), ok: "Remove draft", danger: true})) devSet(await call("dev_clear", ev.eid)); },
  devpublish: async (a, k, d) => {
    const ev = d.event; if (needToken(d)) return;
    const noloot = ev.quests.filter(q => q.error || !q.loot).map(q => q.title);
    if (!await ask({title: "Publish", text: `Publish ${ev.name || ev.eid} to everyone?\n\n${ev.quests.length} stages, ${ev.units.length} units: ${ev.units.map(u => u.name).join(", ") || "none"}\nOpened from: ${ev.kind}` + (noloot.length ? `\n\nNo loot was read for: ${noloot.join(", ")}` : "") + "\n\nIt replaces what's live for this event.", ok: "Publish"})) return;
    devJob(await call("dev_publish", ev.eid), "Publishing…");
  },
  devtakeoff: async (a, k, d) => { const ev = d.event; if (needToken(d)) return;
    if (await ask({title: "Take off live", text: `Take ${ev.name || ev.eid} (${ev.eid}) off for everyone?` + (ev.draft ? "\n\nYour draft of it stays." : ""), ok: "Take it off", danger: true})) devJob(await call("dev_take_off", ev.eid), "Taking it off…"); },
  devord: a => { S.dev.ord = S.dev.ord === a.dataset.k ? null : a.dataset.k; draw(); },
  devordmv: async a => devSet(await call("dev_order_move", S.dev.ord, +a.dataset.k)),
  devordpub: async (a, k, d) => { if (needToken(d)) return;
    if (await ask({title: "Publish order", text: `Make ${d.order.map(o => o.name).join(" › ")} everyone's clearing order?\n\nPlayers who picked their own keep theirs.`, ok: "Publish"})) devJob(await call("dev_order_publish"), "Publishing the order…"); },
  devpush: async (a, k, d) => { if (needToken(d)) return; const sc = S.dev.push && d.scripts.includes(S.dev.push) ? S.dev.push : d.scripts[0], note = $("#devnote").value;
    if (await ask({title: "Push script", text: `Push the script ${sc} to everyone?\n\nEach player is asked whether to add it.`, ok: "Push"})) devJob(await call("dev_push", sc, note), "Pushing " + sc + "…"); },
  devunpush: (a, k, d) => popMenu(a, `<div class="mh">Stop offering (players who added it keep their copy)</div>` + d.pushed.map(p => `<button data-act="devunpush1" data-k="${esc(p.sid)}" data-close>${esc(p.name)} <small>v${esc(p.version)}</small></button>`).join("")),
  devunpush1: async (a, k, d) => { if (needToken(d)) return; const p = d.pushed.find(x => x.sid === k);
    if (await ask({title: "Remove a pushed script", text: `Stop offering ${p.name} to everyone?`, ok: "Remove", danger: true})) devJob(await call("dev_unpush", k), "Removing it…"); },
  devtoken: async () => { const t = await ask({title: "GitHub token", text: "Paste a fine-grained token with Contents: read and write on the tacmonkey repository. It's kept in dev.json on this PC only. Leave it blank to remove it.", input: "", secret: true, ok: "Save"});
    if (t === null) return; devSet(await call("dev_token", t)); },
});
Object.assign(CHG, {
  archspend: async el => { await call("set", "archive_spend_max", el.value.trim()); return load(); },
  devlist: async el => { const d = S.data.dev; if (!d.event || !el.value) return; devSet(await call("dev_list", d.event.eid, el.value)); toast("Category changed: Publish to send it to everyone"); },
  devname: async el => { const d = S.data.dev; if (!d.event || el.value.trim() === d.event.name) return; devSet(await call("dev_name", d.event.eid, el.value)); toast("Name saved"); },
  devoldev: el => { S.dev.old.eid = el.value; },
  devpush: el => { S.dev.push = el.value; },
});

/* ======================= Box events, 2.2: trims, parties, today's shards ======================= */
// the one party played with on auto, for every box event and Genesis stage (Keep current, then
// the game's party names, as the Daily page)
function partySel(d, cur) {
  const names = d.parties.includes(cur) ? d.parties : [...d.parties, cur];
  return `<select class="inp sm" data-in="bparty" aria-label="Party on auto" title="The party every box event and Genesis stage is played with on auto">` +
    names.map(p => `<option ${p === cur ? "selected" : ""}>${esc(p)}</option>`).join("") + "</select>";
}
// a ticked tile's line: how many of the unit's quests / stages to do (trimming)
function unitMore(d, r) {
  const n = r.count || r.most, lock = busy() ? "disabled" : "";
  if (r.most <= 1) return "";
  return `<span class="uo" data-act="noop"><span class="trim">Do<span class="step"><button data-act="bcount" data-mode="${r.mode}" data-k="${esc(r.unit)}" data-d="-1" aria-label="Fewer" ${lock || (n <= 1 ? "disabled" : "")}>−</button><b>${n}</b><button data-act="bcount" data-mode="${r.mode}" data-k="${esc(r.unit)}" data-d="1" aria-label="More" ${lock || (n >= r.most ? "disabled" : "")}>+</button></span>of ${r.most}</span></span>`;
}

function shardsPop() {
  const P = S.bsh, D = P.data;
  if (!D) return "";
  const q = P.q.trim().toLowerCase();
  const srcs = D.sources.filter(x => !P.src || x.name === P.src);
  const by = {};   // unit -> {n, pic, from: [source names]}
  for (const x of srcs) for (const u of x.units) {
    const o = by[u.unit] = by[u.unit] || {unit: u.unit, n: 0, pic: u.pic, from: []};
    o.n += u.n; o.from.push(x.name);
  }
  const all = Object.values(by).sort((a, b) => b.n - a.n || a.unit.localeCompare(b.unit));
  const list = all.filter(u => !q || u.unit.toLowerCase().includes(q));
  const tot = all.reduce((a, u) => a + u.n, 0);
  const rows = list.map(u => `<div class="shr">${u.pic && D.pics[u.pic] ? `<img src="${D.pics[u.pic]}" alt="">` : `<span class="noimg">${esc(u.unit.slice(0, 2).toUpperCase())}</span>`}` +
    `<div><b>${esc(u.unit)}</b><small>${esc(P.src ? "" : u.from.join(" · "))}</small></div><span class="n">×${u.n}</span></div>`).join("");
  const empty = !D.sources.length ? "No box farm yet today. The shards show here as stages finish; a new day (00:00 GMT) starts it empty."
    : "No unit matches.";
  return `<div class="ovl" data-act="bshbg"><div class="pk shp" role="dialog" aria-modal="true" aria-label="Shards today"><div class="pkh"><h2>Shards today</h2><span>${tot} shard${tot === 1 ? "" : "s"} · ${all.length} unit${all.length === 1 ? "" : "s"}</span></div>` +
    `<div class="shf"><input class="inp" id="bshq" value="${esc(P.q)}" placeholder="Search units" autocomplete="off" style="flex:1">` +
    `<select class="inp" data-in="bshsrc" aria-label="Chapter"><option value="">Every event and chapter</option>${D.sources.map(x => `<option value="${esc(x.name)}" ${x.name === P.src ? "selected" : ""}>${esc(x.name)} · ${x.total}</option>`).join("")}</select></div>` +
    `<div class="pkbody" style="grid-template-columns:minmax(0,1fr)"><div class="pkr scroll shl">${rows || `<div class="empty">${empty}</div>`}</div></div>` +
    `<div class="pkf"><span class="mut">Box events and Genesis Hard, ${esc(D.day)} (game day)</span><span class="sp"></span><button class="btn" data-act="bshclose">Close</button></div></div></div>`;
}
const boxSet = v => { if (v) { S.data.box = v; draw(); } };
Object.assign(ACT, {
  noop: () => {},
  bcount: async (a, k) => { const r = S.data.box.groups.flatMap(g => g.rows).find(x => x.unit === k && x.mode === a.dataset.mode);
    if (r) boxSet(await call("box_count", a.dataset.mode, k, (r.count || r.most) + +a.dataset.d)); },
  bshards: async () => { S.bsh = {q: "", src: "", data: await call("box_shards")}; draw(); $("#bshq")?.focus(); },
  bshclose: () => { S.bsh = null; draw(); },
  bshbg: (a, k, d, e) => { if (e.target === a) { S.bsh = null; draw(); } },
});
Object.assign(CHG, {
  bparty: async el => boxSet(await call("box_party", el.value)),
  bshsrc: el => { S.bsh.src = el.value; draw(); },
});
document.addEventListener("input", e => {
  if (e.target.id === "bshq") { S.bsh.q = e.target.value; draw(); const q = $("#bshq"); if (q) { q.focus(); q.setSelectionRange(q.value.length, q.value.length); } }
});
document.addEventListener("keydown", e => { if (e.key === "Escape" && S.bsh && !$(".menu") && !$(".ask")) { S.bsh = null; draw(); } });
