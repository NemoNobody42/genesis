// Home screen: give an agent work, see what every agent did and will do, answer requests.
const HOUR = 3600,
  PAST = 12 * HOUR,
  AHEAD = 6 * HOUR;
let sent = null,
  waiting = {};
const clock = (t) =>
  new Date(t * 1000).toLocaleTimeString([], {
    hour: "numeric",
    minute: "2-digit",
  }).replace(/\s/g, "\u00a0");
const ago = (t) => {
  const s = Date.now() / 1000 - t;
  return s < 60
    ? "just now"
    : s < HOUR
      ? Math.floor(s / 60) + " min ago"
      : s < 24 * HOUR
        ? Math.floor(s / HOUR) + " h ago"
        : new Date(t * 1000).toLocaleDateString();
};
const soon = (t) =>
  t - Date.now() / 1000 < 18 * HOUR
    ? "at " + clock(t)
    : new Date(t * 1000).toLocaleString([], {
        weekday: "short",
        hour: "numeric",
        minute: "2-digit",
      });
// "Completed c0_read_camera" is how the worker logs a connector tool.
const plain = (text) =>
  text
    .replace(/^Bot /, "Agent ")
    .replace(/\bc\d+_([\w.]+)/g, (_, tool) => tool.replaceAll("_", " "));
// The dot is the agent's own color, the same everywhere. The glow around it is its status.
const TINTS = 12;
const tint = (slot) => `a${Number(slot) % TINTS}`;
const tinted = (slot) => `style="--tint:var(--${tint(slot)})"`;
const glow = (b) => (b.pending ? "ask" : b.busy ? "busy" : b.active ? "on" : "off");
const glowText = (b) =>
  b.pausing ? "Pausing" : { ask: "Needs you", busy: "Working", on: "Running", off: "Paused" }[glow(b)];
// Agents may share a name. Then their slot tells them apart, as agents also call it.
const twin = (id) => bots.some((b) => b.name && b.id !== id && b.name === bots.find((x) => x.id === id)?.name);
// What it is called next to its name: the overseer, its own title, or both.
const titles = (b) => [b.id === teamState.overseer && "Overseer", b.title].filter(Boolean).join(", ");
const quietText = (b) => // running needs no words
  [titles(b), twin(b.id) && "Slot " + b.id, (glow(b) !== "on" || b.pausing) && glowText(b)].filter(Boolean).join(", ");
function paintLink(b) {
  const link = $(`aside [data-act="bot:${b.id}"]`);
  if (!link) return;
  link.querySelector(".lamp").outerHTML = lamp(b);
  link.querySelector("[data-status]").textContent = quietText(b);
}
const lamp = (b) => `<span class="lamp own ${glow(b)}" ${tinted(b.id)} title="${glowText(b)}" aria-hidden="true"></span>`;
function headline(active) {
  if (!active.length) return "No agents yet";
  const running = active.filter((b) => b.active).length,
    asks = active.filter((b) => b.pending).length;
  const first =
    running === active.length
      ? running === 1
        ? esc(active[0].name) + " is running"
        : running === 2
          ? "Both agents are running"
          : `All ${running} agents are running`
      : `${running} of ${active.length} agents running`;
  return (
    first + (asks ? `, ${asks} ${asks === 1 ? "needs" : "need"} you` : "")
  );
}
function agentConfig(b) {
  const label = "Configure " + esc(b.name);
  return `<button type="button" class="agent-config" data-act="agentsettings:${b.id}" title="${label}" aria-label="${label}">${icon("tune")}</button>`;
}

// A paused agent waits beside the center, on the side it came from, clear of others already there.
function berth(angle, taken) {
  const gap = 0.5;
  const free = (a) => taken.every((t) => Math.abs(Math.atan2(Math.sin(a - t), Math.cos(a - t))) >= gap - 1e-6);
  for (let step = 0; step < 2 * Math.PI; step += 0.05)
    for (const a of [angle + step, angle - step]) if (free(a)) return a;
  return angle;
}
// Two directions that span a ring after it has been turned about all three axes. Each is [x, y, depth].
function plane(yaw, pitch, roll) {
  const [cy, sy, cp, sp, cr, sr] = [yaw, pitch, roll].flatMap((a) => [Math.cos(a), Math.sin(a)]);
  return [
    [cy * cr - sy * sp * sr, cy * sr + sy * sp * cr, -sy * cp],
    [-cp * sr, cp * cr, sp],
  ];
}
// Each agent has its own ring. Per cycle every ring makes exactly one more turn than the one before
// it, so all of them meet as a single ring once a cycle and open up again. More rings take longer.
const RADIUS = 118, PACE = .85; // how fast everything turns; busy agents add to it
function ringPlane(i, count, phase) {
  const turn = (phase / (40 * Math.max(3, count))) * 2 * Math.PI, own = (i - (count - 1) / 2) * turn;
  return plane(0.5 + 3 * turn, 1.1 + 2 * turn + own, 0.3 + turn + own);
}
// Keep orbital phase across status refreshes. The center is at SVG (250,150).
function paintOrbit(active) {
  const root = $("#orbit");
  if (!root) return;
  root.fleet = active;
  const count = active.filter(b => b.busy).length;
  root.setAttribute("role", "img");
  root.setAttribute("aria-label", `${active.length} agents, ${count} working, ${active.filter(b => !b.active).length} paused`);
  if (root.firstChild) return;
  root.innerHTML = `<svg viewBox="0 0 500 300" fill="none" aria-hidden="true">
    <defs><radialGradient id="halo"><stop stop-color="currentColor" stop-opacity=".32"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/></radialGradient></defs>
    <circle cx="250" cy="150" r="140" fill="url(#halo)"/>
    <g class="rings"></g>
    <circle class="core" cx="250" cy="150" r="20"/><g class="satellites"></g></svg>`;
  const rings = root.querySelector(".rings");
  const layer = root.querySelector(".satellites"), core = root.querySelector(".core");
  const places = new Map(); // by slot: how far round it is, and how close to the center
  let phase = 20, speed = PACE, last = 0, previous;
  function frame(now) {
    if (!root.isConnected) return;
    requestAnimationFrame(frame);
    const fleet = root.fleet;
    if (now - last < 33 || (motion.limited && previous === fleet)) return;
    const dt = Math.min(.08, (now-last)/1000);
    last = now;
    const busy = fleet.filter(b=>b.busy).length;
    speed += (PACE * (1 + Math.min(4, busy * .85)) - speed) * dt * 2;
    if (!motion.limited) phase += dt * speed;
    if (previous !== fleet) {
      layer.innerHTML = fleet.map(b=>`<g class="point ${glow(b)}" ${tinted(b.id)}><circle class="halo" r="15"/><circle r="6.5"/></g>`).join("");
      // Two halves of a circle: the one nearer to you, and the one behind.
      rings.innerHTML = fleet.map(b=>`<g ${tinted(b.id)}><path d="M0 -1A1 1 0 0 1 0 1"/><path d="M0 1A1 1 0 0 1 0 -1"/></g>`).join("");
      previous = fleet;
      for (const id of places.keys()) if (!fleet.some(b=>b.id===id)) places.delete(id);
    }
    core.setAttribute("r", 20 + Math.min(6,busy*2) + Math.sin(phase*1.3)*1.3);
    const paths = fleet.map((b,i)=>{
      const [u,v] = ringPlane(i, fleet.length, phase);
      // Turn the circle in its own plane until its first direction is the point nearest to you.
      const nearest = Math.atan2(v[2],u[2]), c = Math.cos(nearest), s = Math.sin(nearest);
      const tilt = Math.hypot(u[2],v[2]), ring = rings.children[i];
      ring.setAttribute("transform",`matrix(${[c*u[0]+s*v[0], c*u[1]+s*v[1], c*v[0]-s*u[0], c*v[1]-s*u[1]].map(n=>(RADIUS*n).toFixed(2)).join(" ")} 250 150)`);
      // The far half is fainter, so a tilted ring reads as a circle seen from the side.
      ring.children[0].style.opacity = (b.active ? .5 : .25) * (1 + .6*tilt);
      ring.children[1].style.opacity = (b.active ? .5 : .25) * (1 - .6*tilt);
      return [u,v];
    });
    fleet.forEach((b,i)=>{
      const [ringU,ringV] = paths[i];
      const parked = b.active ? 0 : 1;
      if (!places.has(b.id)) places.set(b.id, {turn: phase, near: parked});
      const place = places.get(b.id);
      place.near = motion.limited ? parked : place.near + (parked - place.near) * Math.min(1, dt*3);
      if (!parked && !motion.limited) place.turn += dt*speed*(1-place.near);
      const a = i*2*Math.PI/fleet.length - .9 + place.turn*(.21+.017*(i%7));
      const [px,py,depth] = ringU.map((value,axis)=>value*Math.cos(a)+ringV[axis]*Math.sin(a));
      let x = 250+RADIUS*px, y = 150+RADIUS*py;
      if (parked) place.berth ??= berth(Math.atan2(y-150, x-250), [...places.values()].flatMap(p => p.berth ?? []));
      else if (place.near < .01) delete place.berth;
      if (place.berth !== undefined) {
        x += (250 + 50*Math.cos(place.berth) - x) * place.near;
        y += (150 + 50*Math.sin(place.berth) - y) * place.near;
      }
      const [glow,dot] = layer.children[i].children;
      for (const circle of [glow,dot]) {
        circle.setAttribute("cx",x); circle.setAttribute("cy",y);
        // Nearer looks larger.
        circle.setAttribute("r",(circle===dot?6.5:15)*(1+.22*depth*(1-place.near)));
      }
    });
  }
  frame(performance.now()+34);
}
function trace(b) {
  const now = Date.now() / 1000,
    bins = Array(72).fill(0);
  for (const t of b.trace || []) {
    const i = Math.floor(((t - now + PAST) / PAST) * 72);
    if (i >= 0) bins[Math.min(i, 71)]++;
  }
  const bars = bins
    .map((n, i) => {
      const h = n ? Math.min(34, 8 + n * 6) : 0;
      return h
        ? `<rect x="${i * 2}" y="${36 - h}" width="1.4" height="${h}"/>`
        : "";
    })
    .join("");
  const next = (b.upcoming || []).filter((u) => u.t < now + AHEAD);
  const dots = next
    .map(
      (u) =>
        `<i style="left:${(((Math.max(u.t, now) - now + PAST) / (PAST + AHEAD)) * 100).toFixed(1)}%" title="${esc(u.name)}, ${soon(u.t)}"></i>`,
    )
    .join("");
  const total = (b.trace || []).length;
  return `<div class="trace" role="img" aria-label="${total} ${total === 1 ? "event" : "events"} in the last 12 hours, ${next.length} scheduled in the next 6"><svg viewBox="0 0 216 36" preserveAspectRatio="none" aria-hidden="true">${bars}</svg>${dots}</div>`;
}
function channel(b) {
  const next = b.upcoming?.[0];
  const line = b.pausing
    ? "Pausing after its current step"
    : b.pending
    ? "Waiting for your decision"
    : b.busy
      ? "Working now"
      : !b.active
        ? "Paused"
        : b.activity
          ? esc(plain(b.activity)) +
            (b.activity_t ? ", " + ago(b.activity_t) : "")
          : "Ready";
  const grip = b.id === teamState.overseer ? "" : `<button type="button" class="grip" data-grip="${b.id}" title="Drag to move" aria-label="Move ${esc(b.name)}. Use the up and down arrow keys">${icon("grip")}</button>`;
  return `<li class="channel" data-place="${b.id}">${grip}<button class="who" data-act="bot:${b.id}">${lamp(b)}<span><strong>${esc(b.name)}${titles(b) ? ` <small class="title">${esc(titles(b))}</small>` : ""} ${originMark(b)}</strong><small>${twin(b.id) ? `Slot ${b.id}, ${engineTitle(b.engine)}. ` : ""}${line}</small></span></button>
 ${trace(b)}
 <div class="controls">${agentConfig(b)}<small>${next && b.active ? `Next: ${esc(next.name)} ${soon(next.t)}` : ""}</small><div class="row">${b.busy ? stopButton(`data-stop="${b.id}"`, `Stop ${esc(b.name)}`) : ""}<button type="button" data-power="${b.id}">${powerLabel(b)}<span class="sr-only"> ${esc(b.name)}</span></button></div></div></li>`;
}
function rack(active, free, lost) {
  return `<div class="axis" aria-hidden="true"><span></span><div><span style="left:0">12 h ago</span><span style="left:33.3%">6 h ago</span><span class="now" style="left:66.7%">Now</span><span class="end">In 6 h</span></div><span></span></div>
 <ul>${active.map(channel).join("")}</ul>
 ${lost ? `<p class="warn">${lost === 1 ? "One agent slot is" : lost + " agent slots are"} not responding. Restart Resonance if this continues.</p>` : ""}
 <div class="rack-foot">${btn("new", "Deploy agent", "add", "plain")}<small>${free ? `${free} of ${bots.length} slots free` : bots.length < engineState.max_slots ? "Room is added when you need it" : "All slots in use"}</small></div>`;
}
function modelList() {
  const list = endpoints.endpoints.filter((e) => e.enabled);
  return (
    list
      .map((e) => {
        const ok = e.status === "Connected";
        return `<li><span class="lamp ${ok ? "on" : e.status ? "bad" : ""}" aria-hidden="true"></span><span><strong>${esc(e.name)}</strong><small>${esc(e.model)}, ${esc((e.status || "not checked").toLowerCase())}</small></span></li>`;
      })
      .join("") || "<li><small>No model server is enabled, so agents cannot reply.</small></li>"
  );
}
function reply() {
  if (!sent) return "";
  const b = bots.find((x) => x.id === sent.slot);
  if (!b?.name) return "";
  const name = esc(b.name);
  if ((b.said?.id || 0) > sent.after)
    return `<div><strong>${name}</strong><p>${esc(b.said.text)}</p></div>${btn("bot:" + b.id, "Open chat")}`;
  if (b.pending && !b.busy)
    return `<div><p>${name} needs your decision before it can continue.</p></div>`;
  if (b.busy || Date.now() - sent.at < 6000)
    return `<div><p>${name} is working on it.</p></div>${btn("bot:" + b.id, "Open chat")}`;
  return `<div><p>${name} stopped before replying.</p></div>${btn("bot:" + b.id, "Open chat")}`;
}
function commandBar(active) {
  const ready = active.filter((b) => b.active && !b.pausing);
  const first = ready.find((b) => b.id === teamState.overseer) || ready[0];
  if (!active.length)
    return `<div class="command start"><p>Deploy an agent from a template, or start with a blank one and tell it what to do in chat.</p><div class="row">${btn("new", "Deploy agent", "add", "primary")}${templates
      .slice(0, 4)
      .map((t) => btn("tpl-use:" + t.id, esc(t.name)))
      .join("")}</div></div>`;
  return `<form id="command" class="command"><label class="to"><span>To</span><select name="slot" ${first ? "" : "disabled"}>${ready.map((b) => `<option value="${b.id}" ${b === first ? "selected" : ""}>${esc(b.name)}${twin(b.id) ? ", slot " + b.id : ""}</option>`).join("") || "<option>All agents are paused</option>"}</select></label>
 <textarea name="text" rows="1" maxlength="16000" aria-label="Task or question" placeholder="${first ? "Give a task or ask a question" : "Resume an agent to give it work"}" ${first ? "" : "disabled"}></textarea>
 <button class="primary" ${first ? "" : "disabled"}>Send</button></form><div id="reply" role="status"></div>`;
}
// Replace only what changed, and keep keyboard focus where it was.
function put(selector, html) {
  const node = $(selector);
  if (!node || node.dataset.html === html) return;
  const held = node.contains(document.activeElement)
    ? document.activeElement
    : null;
  const key = held?.dataset.act
    ? `[data-act="${CSS.escape(held.dataset.act)}"]`
    : held?.dataset.power
      ? `[data-power="${held.dataset.power}"]`
      : held?.dataset.thread
        ? `[data-thread="${CSS.escape(held.dataset.thread)}"]`
        : "";
  node.innerHTML = html;
  node.dataset.html = html;
  if (key) node.querySelector(key)?.focus({ preventScroll: true });
}
// Agents in the owner's order. The overseer always comes first, new ones last.
function inOrder(list) {
  const place = (b) => {
    const at = (teamState.order || []).indexOf(b.id);
    return b.id === teamState.overseer ? -1 : at < 0 ? 1000 + Number(b.id) : at;
  };
  return [...list].sort((a, b) => place(a) - place(b));
}
function paintHome() {
  if (moving) return;
  const active = inOrder(bots.filter((b) => b.name));
  put("#headline", headline(active));
  paintOrbit(active);
  put(
    "#rack",
    rack(
      active,
      bots.filter((b) => b.name === null).length,
      bots.filter((b) => b.detail).length,
    ),
  );
  put("#reply", reply());
  put(
    "#needs",
    active
      .filter((b) => b.pending && waiting[b.id])
      .map((b) => `<h3>${esc(b.name)}</h3>` + cards(b.id, waiting[b.id]))
      .join("") + mailCards() + updateCard() + warningCards() || "<p>Nothing is waiting on you.</p>",
  );
  put("#models", modelList());
  put("#usage", usageView(active));
  const badge = $("aside [data-act=approvals] b");
  if (badge) {
    const n = active.reduce((sum, b) => sum + (b.pending || 0), 0);
    badge.textContent = n || "";
  }
  const post = $("aside [data-act=comms] b");
  if (post) post.textContent = mail.waiting.length || "";
  active.forEach(paintLink);
}
// The host helper measures only while this screen is open.
let usage = null;
async function readUsage() {
  [usage, mail, release, warnings] = await Promise.all([api("usage"), api("comms?brief=1"), api("updates"), api("warnings")]);
}
// A full disk, too little memory or a failed backup. Hiding one lasts until it happens again.
let warnings = [];
const warningCards = () =>
  warnings.map((w) => `<article class="box review"><h3>${esc(w.title)}</h3><p>${esc(w.text)}</p><div class="row">${w.id === "backup" ? btn("settings", "Open settings") : ""}<button type="button" data-warning="${esc(w.id)}">Hide</button></div></article>`).join("");
document.addEventListener("click", async (e) => {
  const button = e.target.closest("[data-warning]");
  if (!button) return;
  warnings = await api("warnings", { hide: button.dataset.warning }).catch(() => warnings);
  if (current === null) paintHome();
});
const amount = (n) =>
  n < 1000
    ? String(n)
    : n < 1e6
      ? (n / 1e3).toFixed(n < 1e4 ? 1 : 0) + "k"
      : (n / 1e6).toFixed(1) + "M";
const bytes = (n) =>
  n < 2 ** 30
    ? Math.round(n / 2 ** 20) + " MB"
    : (n / 2 ** 30).toFixed(n < 100 * 2 ** 30 ? 1 : 0) + " GB";
function meter(name, percent, detail) {
  const p = Math.max(0, Math.min(100, Math.round(percent)));
  return `<div class="meter"><span>${name}</span><small>${detail}</small><i class="${p >= 90 ? "high" : ""}" aria-hidden="true"><b style="width:${p}%"></b></i></div>`;
}
const share = (name, x) =>
  meter(name, (x.used / x.total) * 100, `${bytes(x.used)} of ${bytes(x.total)}`);
function usageView(active) {
  if (!usage) return "<p>Reading usage.</p>";
  const s = usage.system;
  const meters = s
    ? meter("CPU", s.cpu, Math.round(s.cpu) + "%") +
      share("Memory", s.memory) +
      (s.disks || []).map((d) => share("Disk " + esc(d.name), d)).join("") +
      (s.gpu
        ? meter("GPU", s.gpu.percent, s.gpu.percent + "%") +
          share("GPU memory", s.gpu)
        : "")
    : `<p>${usage.online ? "Measuring this computer." : "The Resonance helper is not running, so only tokens are shown. Run Start Resonance, or <b>python3 engine_host.py start</b> on Linux."}</p>`;
  let silent = 0;
  const row = (name, u, tokens, hint) =>
    `<tr><th scope="row">${name}</th><td>${u?.cpu === undefined ? "–" : u.cpu.toFixed(1) + "%"}</td><td>${u?.memory === undefined ? "–" : bytes(u.memory)}</td><td${hint ? ` title="${hint}"` : ""}>${tokens}</td></tr>`;
  const rows = active
    .map((b) => {
      const u = usage.agents[b.id],
        d = u.day;
      silent += d.unreported;
      return row(
        esc(b.name),
        u,
        amount(d.input + d.output),
        `${d.input.toLocaleString()} in, ${d.output.toLocaleString()} out in 24 hours. ${(u.total.input + u.total.output).toLocaleString()} since ${u.since ? new Date(u.since * 1000).toLocaleDateString() : "now"}.`,
      );
    })
    .join("");
  return `${meters}<table class="usage"><thead><tr><th scope="col">Agent</th><th scope="col">CPU</th><th scope="col">Memory</th><th scope="col">Tokens, 24 h</th></tr></thead><tbody>${rows}${usage.other ? row("Resonance itself", usage.other, "") : ""}</tbody></table>${silent ? `<p><small>${silent} ${silent === 1 ? "reply" : "replies"} came without a token count from the model server.</small></p>` : ""}`;
}
async function readWaiting() {
  waiting = Object.fromEntries(
    await Promise.all(
      bots
        .filter((b) => b.pending)
        .map(async (b) => [b.id, await api(b.id + "/pending", {})]),
    ),
  );
}
async function renderHome() {
  const active = bots.filter((b) => b.name);
  $("section").innerHTML =
    `<div class="hero"><div id="orbit"></div><h1 id="headline"></h1>${commandBar(active)}</div><div class="deck"><div class="rack" ${active.length ? "" : "hidden"}><h2 class="sr-only">Agents</h2><div id="rack"></div></div>
 <div class="side"><div class="needs"><h2>Needs you</h2><div id="needs"></div></div><div><div class="row between"><h2>Models</h2>${btn("endpoints", "Manage", "", "plain")}</div><ul id="models"></ul></div><div><h2>Resources</h2><div id="usage"></div></div></div></div>`;
  paintHome();
  await Promise.all([readWaiting(), readUsage()]).catch(() => {});
  if (current !== null) return;
  paintHome();
  timer = setInterval(refreshHome, 3500);
  if (endpoints.endpoints.some((e) => e.enabled && !e.status)) {
    endpoints = await api("endpoints", { action: "check" });
    if (current === null) paintHome();
  }
}
async function refreshHome() {
  if (current !== null || modal.open || document.hidden) return;
  try {
    const next = await api("bots");
    if (current !== null) return;
    const names = (list) => list.map((b) => [b.name, b.active, b.pausing].join()).join("|");
    const changed = names(next) !== names(bots);
    bots = next;
    await Promise.all([readWaiting(), readUsage()]);
    if (current !== null) return;
    paintHome();
    if (changed) refillAgents();
  } catch {}
}
// An agent was paused or resumed elsewhere: update the "To" list, keep the draft.
function refillAgents() {
  const old = $("#command");
  if (!old) return;
  const text = old.elements.text.value,
    slot = old.elements.slot.value,
    typing = document.activeElement === old.elements.text;
  const box = document.createElement("div");
  box.innerHTML = commandBar(bots.filter((b) => b.name));
  const fresh = box.querySelector("#command");
  if (!fresh) return;
  old.replaceWith(fresh);
  fresh.elements.text.value = text;
  if ([...fresh.elements.slot.options].some((o) => o.value === slot))
    fresh.elements.slot.value = slot;
  if (typing) fresh.elements.text.focus();
}
document.addEventListener("click", async (e) => {
  const menu = e.target.closest("[data-menu]");
  if (menu) {
    const open = menu.parentElement.classList.toggle("open");
    menu.setAttribute("aria-expanded", String(open));
    return;
  }
  const b = e.target.closest("[data-power],[data-stop]");
  if (!b) return;
  b.disabled = true;
  try {
    const bot = bots.find((x) => x.id === (b.dataset.power || b.dataset.stop));
    await api(bot.id + "/" + (b.dataset.stop ? "stop" : powerAction(bot)), {});
    await refreshHome();
  } catch (err) {
    notice(err.message);
  } finally {
    b.disabled = false;
  }
});
document.addEventListener("keydown", (e) => {
  if (
    e.target.matches("#command textarea") &&
    e.key === "Enter" &&
    !e.shiftKey &&
    !e.isComposing
  ) {
    e.preventDefault();
    e.target.form.requestSubmit();
  }
});
document.addEventListener("submit", async (e) => {
  if (e.target.id !== "command") return;
  e.preventDefault();
  const f = e.target,
    text = f.elements.text.value.trim(),
    slot = f.elements.slot.value,
    button = f.querySelector("button");
  if (!text) return f.elements.text.focus();
  button.disabled = true;
  try {
    const after = bots.find((b) => b.id === slot)?.said?.id || 0;
    await api(slot + "/chat", { text, mode: "chat" });
    sent = { slot, after, at: Date.now() };
    if (f.isConnected) f.elements.text.value = "";
    await refreshHome();
  } catch (err) {
    notice(err.message);
  } finally {
    button.disabled = false;
  }
});
// The glow beside each agent is right on every page. Overview reads the list itself, and an open agent its own state.
let glowing = false;
setInterval(async () => {
  if (glowing || current === null || current === "login" || document.hidden || !$("aside [data-act^='bot:']")) return;
  glowing = true;
  try {
    const next = await api("bots");
    if (current === null || current === "login") return;
    for (const b of next) {
      const known = bots.find((x) => x.id === b.id);
      if (!known?.name || known.name !== b.name) continue;
      Object.assign(known, { busy: b.busy, active: b.active, pausing: b.pausing, pending: b.pending, away: b.away, title: b.title });
      if (b.id !== current) paintLink(known);
    }
  } catch {
    // Resonance is restarting. The next round tries again.
  } finally {
    glowing = false;
  }
}, 4000);
// Move an agent in the list, by dragging its handle or with the arrow keys.
let moving = null;
const movable = (li) => li?.matches(".channel") && li.querySelector("[data-grip]");
async function keepOrder(focus) {
  const before = teamState.order;
  const rack = $("#rack");
  teamState.order = [...rack.querySelectorAll("[data-place]")].map((li) => li.dataset.place);
  delete rack.dataset.html;
  const rail = (ids) => {
    for (const id of ids) {
      const link = $(`aside [data-act="bot:${id}"]`)?.closest(".agent-link");
      link?.parentElement.insertBefore(link, $('aside [data-act="new"]'));
    }
  };
  rail(teamState.order);
  try {
    Object.assign(teamState, await api("team/order", { order: teamState.order }));
  } catch (err) {
    teamState.order = before;
    notice(err.message);
    rail(inOrder(bots.filter((b) => b.name)).map((b) => b.id));
  }
  if (current !== null) return;
  paintHome();
  if (focus) $(`[data-grip="${focus}"]`)?.focus();
}
document.addEventListener("pointerdown", (e) => {
  const grip = e.target.closest("[data-grip]");
  if (!grip || e.button) return;
  e.preventDefault();
  moving = { li: grip.closest("li"), id: e.pointerId, changed: false };
  moving.li.classList.add("moving");
});
document.addEventListener("pointermove", (e) => {
  if (!moving || e.pointerId !== moving.id) return;
  const { li } = moving,
    middle = (x) => x.getBoundingClientRect().top + x.offsetHeight / 2,
    up = li.previousElementSibling,
    down = li.nextElementSibling;
  if (movable(up) && e.clientY < middle(up)) up.before(li);
  else if (down && e.clientY > middle(down)) down.after(li);
  else return;
  moving.changed = true;
});
function letGo(e) {
  if (!moving || e.pointerId !== moving.id) return;
  const { li, changed } = moving;
  moving = null;
  li.classList.remove("moving");
  if (changed) keepOrder();
}
document.addEventListener("pointerup", letGo);
document.addEventListener("pointercancel", letGo);
document.addEventListener("keydown", (e) => {
  const grip = e.target.closest?.("[data-grip]");
  if (!grip || !["ArrowUp", "ArrowDown"].includes(e.key)) return;
  e.preventDefault();
  const li = grip.closest("li"),
    up = e.key === "ArrowUp",
    next = up ? li.previousElementSibling : li.nextElementSibling;
  if (!movable(next)) return;
  if (up) next.before(li);
  else next.after(li);
  keepOrder(grip.dataset.grip);
});
