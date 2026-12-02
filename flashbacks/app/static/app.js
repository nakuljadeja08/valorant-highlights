// Flashbacks homepage: one page, hash routes, no build step.
//   #/                      home: system check, projects, settings
//   #/p/<id>/<tab>          a project: clips | analyze | plays | create | renders

const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const view = $("#view");

// --- small helpers -------------------------------------------------------------

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// html`...${x}...` escapes every value unless it is wrapped in raw()
const RAW = Symbol("raw");
const raw = (s) => ({ [RAW]: Array.isArray(s) ? s.join("") : String(s ?? "") });
function html(strings, ...vals) {
  return strings.reduce((out, s, i) => {
    if (i === 0) return s;
    const v = vals[i - 1];
    const str = v && v[RAW] !== undefined ? v[RAW]
      : Array.isArray(v) ? v.map((x) => (x && x[RAW] !== undefined ? x[RAW] : esc(x))).join("")
      : esc(v);
    return out + str + s;
  }, "");
}

async function call(method, url, body) {
  const opt = { method, headers: {} };
  if (method !== "GET") {
    opt.headers["Content-Type"] = "application/json";
    opt.body = JSON.stringify(body ?? {});
  }
  const r = await fetch(url, opt);
  const data = r.headers.get("content-type")?.includes("json") ? await r.json() : null;
  if (!r.ok) throw new Error(data?.error || data?.detail || `${r.status} ${r.statusText}`);
  return data;
}
const get = (u) => call("GET", u);
const post = (u, b) => call("POST", u, b);

let toastTimer;
function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (bad ? " bad" : "");
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), bad ? 7000 : 3500);
}
const fail = (e) => toast(e.message || String(e), true);

const fmtDur = (s) => {
  if (s == null) return "";
  s = Math.round(s);
  return s >= 60 ? `${Math.floor(s / 60)}m${String(s % 60).padStart(2, "0")}s` : `${s}s`;
};
// "· about 4 min left", rounded so it doesn't flicker
const fmtEta = (s) => s == null ? "" : s < 50 ? " · under a minute left"
  : ` · about ${s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`} left`;
const fmtSize = (b) => (b > 1e9 ? (b / 1e9).toFixed(1) + " GB" : (b / 1e6).toFixed(0) + " MB");
const fmtDate = (d) => (d ? d.slice(0, 10).replaceAll(".", "-") + " " + d.slice(11, 16).replace(".", ":") : "");
const BADGES = { 3: "III", 4: "IV", 5: "V" };
const pid = () => location.hash.split("/")[2];
const enc = encodeURIComponent;

// --- jobs: follow a background job over Server-Sent Events ------------------------

const following = new Map();   // job id -> EventSource
const onJobDone = new Map();   // job id -> callback

function followJob(job, done) {
  if (done) onJobDone.set(job.id, done);
  showJob(job);
  if (following.has(job.id) || !["queued", "running"].includes(job.state)) return;
  const es = new EventSource(`/api/jobs/${job.id}/events`);
  following.set(job.id, es);
  es.onmessage = (ev) => {
    const j = JSON.parse(ev.data);
    showJob(j);
    if (!["queued", "running"].includes(j.state)) {
      es.close();
      following.delete(j.id);
      if (j.state === "failed") toast(`${j.title} failed: ${j.error}`, true);
      if (j.state === "cancelled") toast(`${j.title}: cancelled. Finished work is kept.`);
      const cb = onJobDone.get(j.id);
      onJobDone.delete(j.id);
      if (cb) cb(j);
      setTimeout(() => { if (!following.size) $("#jobbar").hidden = true; }, j.state === "done" ? 2500 : 0);
    }
  };
  es.onerror = () => { /* the browser retries on its own */ };
}

function showJob(j) {
  const bar = $("#jobbar");
  const pct = j.total ? Math.round((100 * j.done) / j.total) : 0;
  const running = ["queued", "running"].includes(j.state);
  bar.hidden = false;
  bar.innerHTML = html`
    <div class="row spread">
      <b>${j.title}</b>
      <span class="row">
        <span class="muted small">${j.state === "queued" ? "waiting for another job" : running ? (j.total ? `${j.kind === "render" ? `${j.done}%` : `${j.done} / ${j.total}`}${fmtEta(j.eta)}` : "") : j.state}</span>
        ${raw(running ? `<button data-cancel="${esc(j.id)}">Cancel</button>` : "")}
      </span>
    </div>
    <div class="progress ${running && !j.total ? "indet" : ""}" style="margin:8px 0 6px"><i style="width:${j.state === "done" ? 100 : pct}%"></i></div>
    <div class="msg">${j.state === "failed" ? j.error : j.state === "done" ? "Finished" : j.message}</div>`;
  const c = $("[data-cancel]", bar);
  if (c) c.onclick = () => post(`/api/jobs/${j.id}/cancel`).then(showJob).catch(fail);
}

// --- system pill -----------------------------------------------------------------

let system = null;
async function loadSystem(refresh = false) {
  system = await get(`/api/system${refresh ? "?refresh=true" : ""}`);
  const s = $("#sys");
  s.className = "sys " + (system.ok ? "ok" : "bad");
  s.textContent = system.ok
    ? `${system.capabilities.encoder} · HDR ${system.capabilities.tonemap || "off"}`
    : "setup needed";
  return system;
}

// --- router ------------------------------------------------------------------------

async function route() {
  const [, kind, id, tab = "clips"] = location.hash.split("/");
  $$("video").forEach((v) => v.pause());
  if ($("#modal").open) $("#modal").close();   // a preview must not follow you to another page
  try {
    if (kind === "p" && id) await projectView(id, tab);
    else await homeView();
  } catch (e) {
    view.innerHTML = html`<div class="notice bad">${e.message}</div><p style="margin-top:12px"><a href="#/">Back to projects</a></p>`;
  }
}
window.addEventListener("hashchange", route);

// --- home --------------------------------------------------------------------------

const INSTALL = {
  win32: "winget install Gyan.FFmpeg", darwin: "brew install ffmpeg", linux: "sudo apt install ffmpeg",
};

async function homeView() {
  $("#crumbs").innerHTML = "";
  if (!system) view.innerHTML = `<div class="empty">Checking what this computer can do (first run only)…</div>`;
  const [sys, projects, settings] = await Promise.all([loadSystem(), get("/api/projects"), get("/api/settings")]);
  const caps = sys.capabilities;
  view.innerHTML = html`
    <h1>Your montages</h1>
    <p class="muted">Choose a folder of VALORANT clips. Flashbacks finds your kills and cuts them into videos. Everything stays on this computer.</p>
    ${raw(sys.ok ? "" : html`<div class="notice bad" style="margin:16px 0"><h3>Before you start</h3>
      ${raw(sys.problems.map((p) => html`<p>${p}</p>`).join(""))}
      <p class="small muted">Install ffmpeg: <code>${INSTALL.win32}</code> (Windows), <code>${INSTALL.darwin}</code> (macOS), <code>${INSTALL.linux}</code> (Linux), then restart Flashbacks.</p></div>`)}
    <div class="grid cols-2" style="margin-top:20px">
      <form class="card stack" id="new">
        <h2>New project</h2>
        <label class="field">Name<input name="name" placeholder="e.g. Ranked 2025" required></label>
        <label class="field">Clip folder
          <span class="row"><input name="folder" class="grow" placeholder="C:\\Users\\you\\Videos\\Valorant" required>
          <button type="button" id="pick">Choose folder…</button></span></label>
        <p class="small muted">Clips are read where they are, never copied. Works with NVIDIA, AMD, OBS, Medal and Outplayed recordings (.mp4, .mkv, .mov).</p>
        <button class="primary" type="submit">Create project</button>
        <div class="drop" id="drop-new">Or drop a few clips here: they're copied into a new project of their own.</div>
      </form>
      <div class="card stack">
        <h2>This computer</h2>
        ${raw(caps ? html`
          <p><span class="muted">Encoder</span> <b>${caps.encoder}</b> <span class="small muted">(works: ${caps.encoders.join(", ")})</span></p>
          <p><span class="muted">HDR to SDR</span> <b>${caps.tonemap || "not available"}</b></p>
          <p><span class="muted">Title font</span> <span class="small">${caps.font || "none found"}</span></p>` : "<p>ffmpeg not found.</p>")}
        <details>
          <summary>Settings</summary>
          <form id="settings" class="fields" style="margin-top:12px">
            <label class="field">Output size<select name="height">${raw([720, 1080, 1440, 2160].map((h) =>
              `<option value="${h}" ${settings.height === h ? "selected" : ""}>${h}p</option>`).join(""))}</select></label>
            <label class="field">Encoder<select name="encoder"><option value="auto">Auto (${esc(caps?.encoder || "?")})</option>${raw((caps?.encoders || []).map((e) =>
              `<option ${settings.encoder === e ? "selected" : ""}>${esc(e)}</option>`).join(""))}</select></label>
            <label class="field">Clips analyzed at once<input name="workers" type="number" min="1" max="32" value="${settings.workers}"></label>
            <label class="field">Plays encoded at once<input name="render_workers" type="number" min="1" max="8" value="${settings.render_workers}"></label>
          </form>
          <p class="small muted" style="margin-top:8px">Data is kept in <code>${sys.home || ""}</code>.</p>
        </details>
      </div>
    </div>
    <h2 style="margin-top:32px">Projects</h2>
    ${raw(projects.length ? `<div class="grid cols-2">${projects.map((p) => html`
      <a class="card click" href="#/p/${p.id}/${p.plays ? "plays" : "clips"}">
        <h3>${p.name}</h3>
        <p class="small muted" style="word-break:anywhere">${p.folder}</p>
        ${raw(p.plays ? html`<div class="score"><span><b>${p.plays}</b><i>Plays</i></span><span><b>${p.kills}</b><i>Kills</i></span><span><b>${p.renders || 0}</b><i>Videos</i></span></div>`
          : html`<div class="score"><span><b>—</b><i>Not analyzed</i></span></div>`)}
      </a>`).join("")}</div>` : `<div class="card empty">No projects yet.</div>`)}`;

  $("#pick").onclick = async () => {
    const b = $("#pick");
    b.disabled = true;
    b.textContent = "Choose in the window that opened…";
    try {
      const { folder } = await post("/api/pick-folder");
      if (folder) {
        $("#new").folder.value = folder;
        if (!$("#new").name.value) $("#new").name.value = folder.split(/[\\/]/).filter(Boolean).pop();
      }
    } catch (e) { fail(e); }
    b.disabled = false;
    b.textContent = "Choose folder…";
  };
  onDrop($("#drop-new"), async (files) => {
    const name = $("#new").name.value.trim() || `Dropped clips ${new Date().toISOString().slice(0, 10)}`;
    try {
      const p = await post("/api/projects", { name, own: true });
      await uploadClips(p.id, files);
      location.hash = `#/p/${p.id}/clips`;
    } catch (e) { fail(e); }
  });
  $("#new").onsubmit = async (ev) => {
    ev.preventDefault();
    const f = ev.target;
    try {
      const p = await post("/api/projects", { name: f.name.value, folder: f.folder.value });
      location.hash = `#/p/${p.id}/clips`;
    } catch (e) { fail(e); }
  };
  $("#settings").onchange = async (ev) => {
    const f = ev.currentTarget;
    try {
      await call("PUT", "/api/settings", {
        height: +f.height.value, encoder: f.encoder.value,
        workers: +f.workers.value, render_workers: +f.render_workers.value,
      });
      toast("Settings saved");
    } catch (e) { fail(e); }
  };
}

// --- project -----------------------------------------------------------------------

const TABS = [["clips", "Clips"], ["analyze", "Analyze"], ["plays", "Plays"], ["names", "Names"], ["create", "Create"], ["renders", "Videos"]];

async function projectView(id, tab) {
  const p = await get(`/api/projects/${id}`);
  $("#crumbs").innerHTML = html`<a href="#/">Projects</a> / ${p.name}`;
  const counts = { plays: p.plays || "", analyze: p.analyzed ? `${p.analyzed}` : "", names: p.unnamed || "" };
  view.innerHTML = html`
    <div class="row spread"><div><h1>${p.name}</h1><p class="small muted" style="word-break:break-all">${p.folder}</p></div></div>
    <nav class="tabs">${raw(TABS.map(([t, label]) =>
      `<a href="#/p/${esc(id)}/${t}" class="${t === tab ? "on" : ""}">${label}${counts[t] ? `<span class="n">${esc(counts[t])}</span>` : ""}</a>`).join(""))}</nav>
    <section id="tab"></section>`;
  for (const j of p.jobs || []) if (["queued", "running"].includes(j.state)) followJob(j, () => route());
  const el = $("#tab");
  await ({ clips: clipsTab, analyze: analyzeTab, plays: playsTab, names: namesTab, create: createTab, renders: rendersTab }[tab] || clipsTab)(p, el);
}

// --- dropping clips onto the page ---------------------------------------------------

const CLIP_EXT = /\.(mp4|mkv|mov)$/i;

// Call fn(files) when video files are dropped on el (others are ignored, with a note).
function onDrop(el, fn) {
  const over = (on) => (ev) => { ev.preventDefault(); el.classList.toggle("over", on); };
  el.addEventListener("dragover", over(true));
  el.addEventListener("dragleave", over(false));
  el.addEventListener("drop", (ev) => {
    over(false)(ev);
    const all = [...ev.dataTransfer.files];
    const clips = all.filter((f) => CLIP_EXT.test(f.name));
    if (all.length > clips.length) toast(`Skipped ${all.length - clips.length} file(s) that aren't .mp4, .mkv or .mov`, true);
    if (clips.length) fn(clips);
  });
}

// Copy files into a project's clip folder, one at a time, showing progress.
async function uploadClips(pid, files) {
  const bar = $("#jobbar");
  let sent = 0;
  const total = files.reduce((s, f) => s + f.size, 0);
  try {
    for (const [i, f] of files.entries()) {
      bar.hidden = false;
      bar.innerHTML = html`<div class="row spread"><b>Copying clips</b><span class="muted small">${i + 1} / ${files.length}</span></div>
        <div class="progress" style="margin:8px 0 6px"><i style="width:${Math.round((100 * sent) / total)}%"></i></div><div class="msg">${f.name} (${fmtSize(f.size)})</div>`;
      const r = await fetch(`/api/projects/${enc(pid)}/upload?name=${enc(f.name)}`,
        { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: f });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `${f.name}: ${r.status}`);
      sent += f.size;
    }
    toast(`Copied ${files.length} ${files.length === 1 ? "clip" : "clips"}`);
  } finally {
    bar.hidden = true;
  }
}

// Clips: what's in the folder; untick clips to leave them out.
async function clipsTab(p, el) {
  el.innerHTML = `<div class="empty">Reading clip details…</div>`;
  const clips = await get(`/api/projects/${p.id}/clips`);
  const on = clips.filter((c) => !c.excluded && !c.error);
  const todo = on.filter((c) => !c.analyzed).length;
  el.innerHTML = html`
    <div class="row spread" style="margin-bottom:12px">
      <p class="muted" style="margin:0">${clips.length} clips · ${on.length} included · ${fmtDur(on.reduce((s, c) => s + (c.duration || 0), 0))} of footage</p>
      <span class="row"><button id="all">Include all</button><button id="none">Include none</button>
      <a class="btn" href="#/p/${p.id}/analyze">${todo ? `Next: analyze ${todo} clips →` : "Analyze →"}</a></span>
    </div>
    <div class="card" style="padding:0;overflow-x:auto"><table>
      <thead><tr><th></th><th>Clip</th><th>Recorded</th><th>Video</th><th>Length</th><th>Status</th></tr></thead>
      <tbody>${raw(clips.map((c) => html`
        <tr class="${c.excluded ? "off" : ""}">
          <td><input type="checkbox" data-clip="${c.name}" ${raw(c.excluded ? "" : "checked")} ${raw(c.error ? "disabled" : "")} aria-label="Include ${c.name}"></td>
          <td class="name">${c.name}</td>
          <td>${fmtDate(c.date)}</td>
          <td>${c.width ? `${c.width}×${c.height} · ${Math.round(c.fps)} fps` : ""} ${raw(c.hdr ? '<span class="tag hdr">HDR</span>' : "")}</td>
          <td>${fmtDur(c.duration)}</td>
          <td>${raw(c.error ? `<span class="tag bad" title="${esc(c.error)}">can't read</span>`
            : c.note ? `<span class="tag warn" title="Check its sheet on the Analyze tab">${esc(c.note)}</span>`
            : c.analyzed ? `<span class="tag good">${c.kills} kills</span>` : `<span class="tag">not analyzed</span>`)}</td>
        </tr>`))}</tbody></table></div>`;
  const save = async (excluded) => {
    try { await call("PATCH", `/api/projects/${p.id}`, { excluded }); route(); } catch (e) { fail(e); }
  };
  const current = () => clips.filter((c) => c.excluded).map((c) => c.name);
  $$("[data-clip]", el).forEach((cb) => (cb.onchange = () => {
    const ex = new Set(current());
    cb.checked ? ex.delete(cb.dataset.clip) : ex.add(cb.dataset.clip);
    save([...ex]);
  }));
  $("#all", el).onclick = () => save([]);
  $("#none", el).onclick = () => save(clips.map((c) => c.name));
  // drop clips anywhere on the tab: they're copied into this project's folder
  el.insertAdjacentHTML("beforeend", html`<div class="drop" id="drop-add" style="margin-top:14px">Drop clips here to add them: they're copied into ${p.own_folder ? "this project" : p.folder}.</div>`);
  onDrop(el, async (files) => {
    if (!p.own_folder && !confirm(`Copy ${files.length} ${files.length === 1 ? "clip" : "clips"} into ${p.folder}?`)) return;
    try {
      await uploadClips(p.id, files);
      route();
    } catch (e) { fail(e); }
  });
}

// Analyze: a quick check of the first 3 clips, then everything.
async function analyzeTab(p, el) {
  const clips = await get(`/api/projects/${p.id}/clips`);
  const on = clips.filter((c) => !c.excluded && !c.error);
  const done = on.filter((c) => c.analyzed);
  const first = on.slice(0, 3);
  const checked = first.length && first.every((c) => c.analyzed);
  el.innerHTML = html`
    <div class="grid cols-2">
      <div class="card stack">
        <h2>1. Quick check</h2>
        <p>Flashbacks first looks at your first ${first.length} clips, so you can check it finds <b>your</b> kills with your game settings before the long run.</p>
        <button class="${checked ? "" : "primary"}" id="cal">${checked ? "Check again" : "Run the quick check"}</button>
      </div>
      <div class="card stack">
        <h2>2. Analyze everything</h2>
        <p>${done.length} of ${on.length} included clips analyzed. About a minute per clip, a few at a time; you can stop and carry on later.</p>
        <button class="${checked ? "primary" : ""}" id="all" ${raw(on.length ? "" : "disabled")}>${done.length === on.length && on.length ? "Update plays" : `Analyze ${on.length - done.length} clips`}</button>
      </div>
    </div>
    <div id="sheets" class="stack" style="margin-top:24px"></div>`;

  const showSheets = (recs) => {
    $("#sheets", el).innerHTML = html`
      <h2>What was counted as yours</h2>
      <p class="muted">Each tile is a kill-feed row counted as yours: <b>KILL</b> for a kill, <b>DEATH</b> for your death. If kills are missing or other players' rows show up, your setup may not be supported yet: please open an issue (blur other players' names).</p>
      ${raw(recs.map((r) => html`<div class="card sheets">
        <div class="row spread"><b class="small">${r.clip}</b><span class="tag ${r.note ? "warn" : "good"}">${r.note || `${r.kills.length} kills, ${r.deaths.length} deaths`}</span></div>
        ${raw(r.kills.length || r.deaths.length ? `<img loading="lazy" src="/api/projects/${enc(p.id)}/file/${r.sheet.split("/").map(enc).join("/")}?v=${Date.now()}" alt="Kill-feed rows found in ${esc(r.clip)}" style="margin-top:10px">` : "")}
      </div>`))}`;
  };
  if (checked) {
    showSheets(first.map((c) => ({ clip: c.name, kills: Array(c.kills).fill(0), deaths: [], note: c.note,
      sheet: `sheets/${c.name.replace(/\.[^.]+$/, "")}.jpg` })));
  }
  $("#cal", el).onclick = async () => {
    try {
      const job = await post(`/api/projects/${p.id}/calibrate`);
      followJob(job, (j) => { if (j.state === "done") { showSheets(j.result); toast("Quick check done: look at the rows below"); } });
    } catch (e) { fail(e); }
  };
  $("#all", el).onclick = async () => {
    try {
      const job = await post(`/api/projects/${p.id}/analyze`);
      followJob(job, (j) => {
        if (j.state === "done") {
          toast(`Found ${j.result.kills} kills in ${j.result.plays} plays`);
          location.hash = `#/p/${p.id}/plays`;
        }
      });
    } catch (e) { fail(e); }
  };
}

// Plays: every play, best first; preview one, or leave it out of every video.
function playCard(pid, x, actions = true) {
  const kills = x.kills.length;
  const on = [...new Set(x.victims || [])];
  const bits = [x.agent, x.weapons.join(", "), x.headshots ? `${x.headshots} HS` : "",
    on.length ? `on ${on.slice(0, 3).join(", ")}${on.length > 3 ? "…" : ""}` : ""].filter(Boolean).join(" · ");
  return html`
    <div class="play ${x.vetoed ? "vetoed" : ""}">
      <button class="thumb" data-preview="${x.id}" aria-label="Play this clip"><img loading="lazy" alt="" src="/api/projects/${enc(pid)}/thumb?play=${enc(x.id)}"></button>
      <div class="meta">
        <div class="row spread"><span class="big">${kills}K${raw(BADGES[x.badge] ? `<span class="badge">${BADGES[x.badge]}</span>` : "")}</span><span class="small muted">score ${x.score.toFixed(1)}</span></div>
        <div class="small">${bits || "\u00a0"}</div>
        <div class="row spread small muted"><span>${fmtDate(x.date)} · ${fmtDur(x.end - x.start)}</span>
        ${raw(actions ? `<button class="small" data-veto="${esc(x.id)}">${x.vetoed ? "Put back" : "Leave out"}</button>` : "")}</div>
      </div>
    </div>`;
}

function previewPlay(p, x) {
  const m = $("#modal");
  $("#modal-body").innerHTML = html`
    <div class="row spread" style="margin-bottom:10px"><b>${x.kills.length}K · ${x.clip}</b><button id="close">Close</button></div>
    <video controls autoplay src="/api/projects/${enc(p.id)}/clip/${enc(x.clip)}#t=${x.start},${x.end}"></video>
    <p class="small muted" style="margin-top:8px">${fmtDur(x.start)} to ${fmtDur(x.end)} of the clip. HDR clips may look washed out here; the montage tone-maps them.</p>
    ${raw((x.details || []).length ? html`<div class="kills">${raw(x.details.map((d, i) => html`
      <div class="row spread small"><span><b>Kill ${i + 1}</b> at ${fmtDur(d.t)}: ${[d.weapon, d.victim ? `on ${d.victim}` : "", d.headshot ? "headshot" : ""].filter(Boolean).join(" · ") || "unnamed"}</span>
        <span class="row"><button class="small" data-seek="${d.t}">Watch</button><button class="small danger" data-notmine="${d.key}" title="This kill-feed row isn't yours: leave the kill out of every play">Not my kill</button></span></div>`))}</div>` : "")}`;
  $$("[data-seek]", m).forEach((b) => (b.onclick = () => { const v = $("video", m); v.currentTime = Math.max(0, +b.dataset.seek - 2); v.play(); }));
  $$("[data-notmine]", m).forEach((b) => (b.onclick = async () => {
    try {
      const job = await post(`/api/projects/${p.id}/not-mine`, { keys: [b.dataset.notmine], mine: false });
      m.close();
      followJob(job, (j) => { if (j.state === "done") { toast("Left that kill out. Put it back from the Plays tab."); route(); } });
    } catch (e) { fail(e); }
  }));
  $("#close").onclick = () => m.close();
  m.onclose = () => { const v = $("video", m); if (v) { v.pause(); v.removeAttribute("src"); v.load(); } };
  m.showModal();
}

function wirePlays(p, el, plays, after) {
  $$("[data-preview]", el).forEach((b) => (b.onclick = () => previewPlay(p, plays.find((x) => x.id === b.dataset.preview))));
  $$("[data-veto]", el).forEach((b) => (b.onclick = async () => {
    const id = b.dataset.veto;
    const v = new Set(p.vetoes || []);
    v.has(id) ? v.delete(id) : v.add(id);
    try {
      const np = await call("PATCH", `/api/projects/${p.id}`, { vetoes: [...v] });
      p.vetoes = np.vetoes;
      after();
    } catch (e) { fail(e); }
  }));
}

async function playsTab(p, el) {
  const { plays } = await get(`/api/projects/${p.id}/plays`);
  if (!plays.length) {
    el.innerHTML = html`<div class="card empty">No plays yet. <a href="#/p/${p.id}/analyze">Analyze your clips</a> first.</div>`;
    return;
  }
  let sort = "score", min = 1;
  const draw = () => {
    const ps = plays.filter((x) => x.kills.length >= min)
      .sort(sort === "date" ? (a, b) => (a.date || "").localeCompare(b.date || "") || a.start - b.start : (a, b) => b.score - a.score);
    $("#grid", el).innerHTML = ps.map((x) => playCard(p.id, x)).join("") || `<div class="empty">No plays with ${min}+ kills.</div>`;
    wirePlays(p, $("#grid", el), plays, async () => {
      const r = await get(`/api/projects/${p.id}/plays`);
      plays.splice(0, plays.length, ...r.plays);
      draw();
    });
  };
  const sizes = [1, 2, 3, 4, 5].map((k) => [k, plays.filter((x) => x.kills.length === k).length]);
  el.innerHTML = html`
    <div class="row spread" style="margin-bottom:14px">
      <p class="muted" style="margin:0">${plays.length} plays · ${sizes.filter(([, n]) => n).map(([k, n]) => `${n}× ${k}K`).join(" · ")}
        ${raw((p.not_mine || []).length ? html` · ${p.not_mine.length} ${p.not_mine.length === 1 ? "kill" : "kills"} marked not yours <button class="small" id="putback">Put back</button>` : "")}</p>
      <span class="row">
        <label class="field" style="flex-direction:row;align-items:center">Kills<select id="min">${raw([1, 2, 3, 4, 5].map((k) => `<option value="${k}">${k}+</option>`).join(""))}</select></label>
        <label class="field" style="flex-direction:row;align-items:center">Sort<select id="sort"><option value="score">best first</option><option value="date">as played</option></select></label>
        <a class="btn" href="#/p/${p.id}/create">Make a montage →</a>
      </span>
    </div>
    <div class="plays" id="grid"></div>`;
  const pb = $("#putback", el);
  if (pb) pb.onclick = async () => {
    try {
      const job = await post(`/api/projects/${p.id}/not-mine`, { keys: p.not_mine, mine: true });
      followJob(job, (j) => { if (j.state === "done") { toast("Put those kills back"); route(); } });
    } catch (e) { fail(e); }
  };
  $("#sort", el).onchange = (e) => { sort = e.target.value; draw(); };
  $("#min", el).onchange = (e) => { min = +e.target.value; draw(); };
  draw();
}

// Names: what Flashbacks couldn't name, grouped; name a group once and every
// kill like it gets the name. Names are saved on this computer only.
const KIND_LABEL = { weapon: "Weapon", agent: "Your agent", icon: "Icon", ability: "Ability", victim: "Victim's agent" };
const fileUrl = (pid, rel) => `/api/projects/${enc(pid)}/file/${rel.split("/").map(enc).join("/")}`;

async function namesTab(p, el) {
  if (!p.has_labels) {
    el.innerHTML = html`<div class="card empty">Nothing to name yet. <a href="#/p/${p.id}/analyze">Analyze your clips</a> first.</div>`;
    return;
  }
  const { clusters, indexed, names, yours } = await get(`/api/projects/${p.id}/unnamed`);
  let saved = 0;
  const apply = async () => {
    try {
      const job = await post(`/api/projects/${p.id}/relabel`);
      followJob(job, (j) => {
        if (j.state === "done") {
          toast(j.result.groups ? `Done: ${j.result.groups} groups still unnamed` : "Done: everything has a name");
          route();
        }
      });
    } catch (e) { fail(e); }
  };
  if (!indexed) {
    el.innerHTML = html`<div class="card stack" style="max-width:60ch">
      <h2>Find what needs a name</h2>
      <p>This project was analyzed with an older Flashbacks. Look through its kills again (about half a minute, no video is re-read) to group what it couldn't name.</p>
      <button class="primary" id="look">Look again</button></div>`;
    $("#look", el).onclick = apply;
    return;
  }
  const kills = clusters.reduce((s, c) => s + c.count, 0);
  el.innerHTML = html`
    <div class="row spread" style="margin-bottom:14px">
      <p class="muted" style="margin:0;max-width:70ch">${clusters.length
        ? `${clusters.length} groups Flashbacks couldn't name, covering ${kills} kills. Name a group once and every kill like it gets that name. Leave a group alone if it isn't a weapon, agent or icon (a crop of a name, say).`
        : "Every weapon, agent and icon in this project has a name."}</p>
      <span class="row" id="apply"></span>
    </div>
    <div class="names" id="groups">${raw(clusters.map((c) => html`
      <div class="card stack name-card" data-id="${c.id}">
        <div class="row spread"><b>${KIND_LABEL[c.kind] || c.kind}</b><span class="tag">${c.count} ${c.count === 1 ? "kill" : "kills"}</span></div>
        <div class="crop ${c.kind}"><img alt="The unnamed ${c.kind}" src="${fileUrl(p.id, c.file)}"></div>
        <div class="rows">${raw(c.rows.slice(0, 3).map((r) => `<img loading="lazy" alt="A kill-feed row it was cut from" src="${fileUrl(p.id, `rows/${r}.png`)}">`).join(""))}</div>
        <p class="small muted" style="margin:0">${c.guess ? `Closest known: ${c.guess} (${Math.round(c.score * 100)}% alike; ${["agent", "victim"].includes(c.kind) ? 75 : 80}% names it)` : " "}</p>
        <form class="row" data-name="${c.id}">
          <input name="name" list="names-${c.kind}" placeholder="${c.kind === "icon" ? "headshot or wallbang" : c.kind === "weapon" ? "Name this weapon or ability" : `Name this ${c.kind}`}" required maxlength="40" class="grow" aria-label="Name for this ${c.kind}">
          <button class="primary">Save</button>
        </form>
      </div>`))}</div>
    ${raw(Object.entries({ ...names, weapon: [...names.weapon, ...(names.ability || [])] }).map(([k, ns]) =>
      `<datalist id="names-${k}">${ns.map((n) => `<option value="${esc(n)}">`).join("")}</datalist>`).join(""))}
    <div id="yours" style="margin-top:28px"></div>`;

  const drawApply = () => {
    $("#apply", el).innerHTML = saved
      ? html`<span class="small">${saved} ${saved === 1 ? "change" : "changes"} to apply</span><button class="primary" id="go">Apply: name my kills again</button>`
      : "";
    if (saved) $("#go", el).onclick = apply;
  };
  const drawYours = (list) => {
    $("#yours", el).innerHTML = list.length ? html`
      <h2>Your names</h2>
      <p class="small muted">Examples you named, kept in your Flashbacks folder on this computer and used for every project. Remove one you got wrong, then apply.</p>
      <div class="yours">${raw(list.map((y) => html`
        <div class="your"><img alt="" src="/api/labels/${y.file.split("/").map(enc).join("/")}">
          <span class="small"><b>${y.name}</b> <span class="muted">${KIND_LABEL[y.kind] || y.kind}</span></span>
          <button class="small" data-del="${y.file}" aria-label="Remove ${y.name}">Remove</button></div>`))}</div>` : "";
    $$("[data-del]", el).forEach((b) => (b.onclick = async () => {
      try {
        const r = await call("DELETE", `/api/labels/${b.dataset.del.split("/").map(enc).join("/")}`);
        saved += 1;
        drawApply();
        drawYours(r.yours);
      } catch (e) { fail(e); }
    }));
  };

  $$("[data-name]", el).forEach((f) => (f.onsubmit = async (ev) => {
    ev.preventDefault();
    const name = f.elements.namedItem("name").value;
    try {
      const r = await post(`/api/projects/${p.id}/unnamed/name`, { cluster: f.dataset.name, name });
      const card = f.closest(".name-card");
      card.classList.add("done");
      f.outerHTML = html`<p class="small" style="margin:0"><span class="tag good">saved as ${r.name}</span></p>`;
      yours.push(r);
      saved += 1;
      drawApply();
      drawYours(yours);
    } catch (e) { fail(e); }
  }));
  drawYours(yours);
}

// Create: pick a style, adjust it, see which plays it picks, render.
const FIELD = {
  length: (s, f) => html`<label class="field">Length (at most)<select name="length">${raw(["1m", "1m30s", "2m", "3m", "4m", "5m", "8m", "10m"].map((v) =>
    `<option ${s.pick.length === v ? "selected" : ""}>${v}</option>`).join(""))}</select></label>`,
  top: (s) => html`<label class="field">How many plays<input name="top" type="number" min="1" max="50" value="${s.pick.top ?? 10}"></label>`,
  min_kills: (s) => html`<label class="field">Kills per play (at least)<select name="min_kills">${raw([1, 2, 3, 4, 5].map((k) =>
    `<option ${s.pick.min_kills === k ? "selected" : ""}>${k}</option>`).join(""))}</select></label>`,
  min_badge: (s) => html`<label class="field">Rounds with<select name="min_badge"><option value="4" ${raw(s.pick.min_badge === 4 ? "selected" : "")}>4K or ace</option><option value="5" ${raw(s.pick.min_badge === 5 ? "selected" : "")}>aces only</option><option value="3" ${raw(s.pick.min_badge === 3 ? "selected" : "")}>3K or more</option></select></label>`,
  weapon: (s, f) => html`<label class="field">Weapon or ability<select name="weapon">${raw(Object.entries(f.weapons).map(([w, n]) =>
    `<option value="${esc(w)}" ${s.pick.weapon === w ? "selected" : ""}>${esc(w)} (${n} kills)</option>`).join("") || "<option value=''>no weapons named yet</option>")}</select></label>`,
  victim: (s, f) => html`<label class="field">Kills on<select name="victim">${raw(Object.entries(f.victims || {}).map(([a, n]) =>
    `<option value="${esc(a)}" ${s.pick.victim === a ? "selected" : ""}>${esc(a)} (${n} plays)</option>`).join("") || "<option value=''>no victims named yet</option>")}</select></label>`,
  agent: (s, f) => html`<label class="field">Agent<select name="agent">${raw(Object.entries(f.agents).map(([a, n]) =>
    `<option value="${esc(a)}" ${s.pick.agent === a ? "selected" : ""}>${esc(a)} (${n} plays)</option>`).join("") || "<option value=''>no agents named yet</option>")}</select></label>`,
  from: (s, f) => html`<label class="field">From<input name="from" type="date" value="${(s.pick.from || f.first_date || "").replaceAll(".", "-")}"></label>`,
  to: (s, f) => html`<label class="field">To<input name="to" type="date" value="${(s.pick.to || f.last_date || "").replaceAll(".", "-")}"></label>`,
  order: (s) => html`<label class="field">Order<select name="order"><option value="build" ${raw((s.order || "build") === "build" ? "selected" : "")}>build up to the best</option><option value="score" ${raw(s.order === "score" ? "selected" : "")}>best first</option><option value="date" ${raw(s.order === "date" ? "selected" : "")}>as played</option></select></label>`,
  slowmo: (s) => {
    const on = s.slowmo === false || s.slowmo === "off" ? "off" : s.slowmo === "every" ? "every" : "last";
    const speed = s.slowmo_speed || 2;
    const opt = (v, cur, text) => `<option value="${v}" ${v === cur ? "selected" : ""}>${text}</option>`;
    return html`<label class="field">Slow-mo<select name="slowmo">${raw(
      opt("last", on, "last kill of each play") + opt("every", on, "every kill") + opt("off", on, "none, real speed"))}</select></label>
      <label class="field">Slow-mo speed<select name="slowmo_speed" ${raw(on === "off" ? "disabled" : "")}>${raw(
      opt("2", String(speed), "half speed") + opt("3", String(speed), "a third") + opt("4", String(speed), "a quarter"))}</select></label>`;
  },
  transition: (s) => {
    const cur = s.transition || "fade";
    const names = { fade: "crossfade", cut: "hard cut", black: "dip to black", flash: "white flash", slide: "slide", zoom: "zoom in" };
    return html`<label class="field">Between plays<select name="transition">${raw(Object.entries(names).map(([v, text]) =>
      `<option value="${v}" ${v === cur ? "selected" : ""}>${text}</option>`).join(""))}</select></label>`;
  },
};

async function createTab(p, el) {
  const [presets, { plays, facets }] = await Promise.all([get("/api/presets"), get(`/api/projects/${p.id}/plays`)]);
  if (!plays.length) {
    el.innerHTML = html`<div class="card empty">No plays yet. <a href="#/p/${p.id}/analyze">Analyze your clips</a> first.</div>`;
    return;
  }
  let preset = presets[0];
  let spec;
  // the file name and title a weapon or agent montage gets, from what it picks
  const suggested = (s) =>
    "weapon" in s.pick ? { name: `${s.pick.weapon || "weapon"}-only`.toLowerCase(), title: `${s.pick.weapon} Only` }
    : "agent" in s.pick ? { name: (s.pick.agent || "agent").toLowerCase(), title: s.pick.agent || "" }
    : "victim" in s.pick ? { name: `on-${s.pick.victim || "agent"}`.toLowerCase(), title: s.pick.victim ? `${s.pick.victim} Down` : "" }
    : {};
  const fresh = (ps) => {
    const s = structuredClone(ps.spec);
    s.name = ps.id;
    if ("weapon" in s.pick) s.pick.weapon = Object.keys(facets.weapons)[0] || "";
    if ("agent" in s.pick) s.pick.agent = Object.keys(facets.agents)[0] || "";
    if ("victim" in s.pick) s.pick.victim = Object.keys(facets.victims || {})[0] || "";
    Object.assign(s, suggested(s));
    return s;
  };
  el.innerHTML = html`
    <h2>Style</h2>
    <div class="presets" id="presets">${raw(presets.map((ps) => html`
      <button class="preset" data-preset="${ps.id}"><b>${ps.name}</b><span class="small muted">${ps.blurb}</span></button>`).join(""))}</div>
    <form id="opts" class="card stack" style="margin-top:20px"></form>
    <div id="picked" style="margin-top:20px"></div>`;

  const drawForm = () => {
    $$("[data-preset]", el).forEach((b) => b.classList.toggle("on", b.dataset.preset === preset.id));
    const shorts = spec.aspect === "9:16";
    $("#opts", el).innerHTML = html`
      <div class="fields">${raw(preset.fields.map((f) => FIELD[f](spec, facets)).join(""))}</div>
      <div class="fields">
        <label class="field">File name<input name="name" value="${spec.name}" pattern="[^\\\\/:*?&quot;<>|]+" required></label>
        ${raw(shorts ? "" : html`
        <label class="field">Title card<input name="title" value="${spec.title || ""}" placeholder="none"></label>
        <label class="field">Subtitle<input name="subtitle" value="${spec.subtitle ?? ""}" placeholder="N plays · K kills"></label>
        <label class="field">Closing card<input name="outro" value="${spec.outro || ""}" placeholder="none"></label>`)}
      </div>
      <div class="row spread"><span class="small muted">Game audio only, loudness-matched for YouTube.${shorts ? " One vertical video per play." : ""}</span>
      <button class="primary" type="submit" id="go">Render</button></div>`;
    $("#opts", el).oninput = $("#opts", el).onchange = () => { readForm(); schedule(); };
  };

  const readForm = () => {
    const f = $("#opts", el);
    // namedItem, not elements[n]: elements["length"] is the number of fields
    const v = (n) => f.elements.namedItem(n)?.value;
    const has = (n) => f.elements.namedItem(n) !== null;
    // a name and title still as suggested follow the weapon / agent you pick
    const auto = suggested(spec);
    if (has("length")) spec.pick.length = v("length");
    if (has("top")) spec.pick.top = +v("top") || 1;
    if (has("min_kills")) spec.pick.min_kills = +v("min_kills");
    if (has("min_badge")) spec.pick.min_badge = +v("min_badge");
    if (has("weapon")) spec.pick.weapon = v("weapon");
    if (has("agent")) spec.pick.agent = v("agent");
    if (has("victim")) spec.pick.victim = v("victim");
    if (has("from")) { if (v("from")) spec.pick.from = v("from").replaceAll("-", "."); else delete spec.pick.from; }
    if (has("to")) { if (v("to")) spec.pick.to = v("to").replaceAll("-", "."); else delete spec.pick.to; }
    if (has("order")) spec.order = v("order");
    if (has("slowmo")) {
      const on = v("slowmo");
      spec.slowmo = on === "off" ? false : on;
      const sp = f.elements.namedItem("slowmo_speed");
      sp.disabled = on === "off";
      if (on === "off" || sp.value === "2") delete spec.slowmo_speed; else spec.slowmo_speed = +sp.value;
    }
    if (has("transition")) { if (v("transition") === "fade") delete spec.transition; else spec.transition = v("transition"); }
    spec.name = v("name").trim();
    for (const k of ["title", "outro"]) if (has(k)) { if (v(k).trim()) spec[k] = v(k).trim(); else delete spec[k]; }
    if (has("subtitle")) { if (v("subtitle").trim()) spec.subtitle = v("subtitle").trim(); else delete spec.subtitle; }
    const now = suggested(spec);
    if (auto.name && spec.name === auto.name && now.name !== auto.name) f.elements.namedItem("name").value = spec.name = now.name;
    if (auto.title && (spec.title || "") === auto.title && now.title !== auto.title && has("title")) f.elements.namedItem("title").value = spec.title = now.title;
  };

  let timer, seq = 0;
  const schedule = () => { clearTimeout(timer); timer = setTimeout(showPicked, 250); };
  const showPicked = async () => {
    const mine = ++seq;
    const box = $("#picked", el);
    try {
      const r = await post(`/api/projects/${p.id}/preview`, spec);
      if (mine !== seq) return;
      $("#go", el).disabled = !r.plays.length;
      box.innerHTML = r.plays.length ? html`
        <h2>${r.plays.length} plays · ${r.kills} kills · ${fmtDur(r.total_s)} of footage</h2>
        <p class="small muted">${r.matched} plays match; ${r.vetoed ? `${r.vetoed} left out by you; ` : ""}the best are kept${spec.pick.length ? ` up to ${spec.pick.length}` : ""}, in this order:</p>
        <div class="plays">${raw(r.plays.map((x) => playCard(p.id, x, false)).join(""))}</div>`
        : html`<div class="card empty">No plays match. Try fewer kills, another weapon or a wider date range.</div>`;
      wirePlays(p, box, r.plays, () => {});
    } catch (e) {
      if (mine === seq) { box.innerHTML = html`<div class="notice bad">${e.message}</div>`; $("#go", el).disabled = true; }
    }
  };

  const choose = (ps) => { preset = ps; spec = fresh(ps); drawForm(); readForm(); showPicked(); };
  $$("[data-preset]", el).forEach((b) => (b.onclick = () => choose(presets.find((x) => x.id === b.dataset.preset))));
  $("#opts", el).onsubmit = async (ev) => {
    ev.preventDefault();
    readForm();
    try {
      const job = await post(`/api/projects/${p.id}/render`, spec);
      toast("Rendering: you can keep browsing");
      followJob(job, (j) => {
        if (j.state === "done") { toast(`${j.result.name} is ready`); location.hash = `#/p/${p.id}/renders`; }
      });
    } catch (e) { fail(e); }
  };
  choose(preset);
}

// Videos: everything rendered for this project.
async function rendersTab(p, el) {
  const items = await get(`/api/projects/${p.id}/renders`);
  if (!items.length) {
    el.innerHTML = html`<div class="card empty">No videos yet. <a href="#/p/${p.id}/create">Make a montage</a>.</div>`;
    return;
  }
  const src = (f) => `/api/projects/${enc(p.id)}/file/${f.split("/").map(enc).join("/")}?v=${Math.round(Date.now() / 60000)}`;
  el.innerHTML = html`
    <div class="row spread" style="margin-bottom:14px"><p class="muted" style="margin:0">Saved in the project's renders folder.</p>
    <button id="open">Show folder</button></div>
    <div class="grid cols-2">${raw(items.map((it) => html`
      <div class="card stack">
        <div class="row spread"><h3>${it.name}</h3><span class="small muted">${fmtSize(it.size)}</span></div>
        ${raw(it.kind === "video"
          ? html`<video controls preload="metadata" src="${raw(src(it.file))}"></video>`
          : `<div class="shorts">${it.files.map((f) => html`<video controls preload="metadata" src="${raw(src(f))}"></video>`).join("")}</div>`)}
        <div class="row"><button data-reveal="${it.kind === "video" ? it.file : it.files[0]}">Show in folder</button></div>
      </div>`).join(""))}</div>`;
  $("#open", el).onclick = () => post(`/api/projects/${p.id}/reveal`, {}).catch(fail);
  $$("[data-reveal]", el).forEach((b) => (b.onclick = () => post(`/api/projects/${p.id}/reveal`, { path: b.dataset.reveal }).catch(fail)));
}

// a job started in another tab, or before a reload
if (location.hash.startsWith("#/p/")) loadSystem().catch(() => {});   // the home page loads it itself
get("/api/jobs").then((js) => js.filter((j) => ["queued", "running"].includes(j.state)).forEach((j) => followJob(j))).catch(() => {});
route();
