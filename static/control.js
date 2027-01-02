// What the overseer may change in other agents' engines, and its requests. Shares api, esc, btn, notice, bots and date with the other scripts, at call time only.
let reach;
// The same names as in engine_config.py, for cards drawn without the page's data.
const areaNames = { replies: "Replies and thinking", memory: "Memory and context", work: "Schedules", tools: "Tools and terminal", channels: "Channels and contacts", addons: "Connections, plugins and skills", other: "Everything else" };
const reachArea = (id) => areaNames[id] || id;
const reachValue = (v) => (v === undefined ? "The engine’s default" : typeof v === "string" ? v || "(empty)" : JSON.stringify(v));
const reachChanges = (r) =>
  `<dl class="changes">${r.changes
    .map((c) => `<div><dt>${esc(c.name)} <small>${areaNames[c.area] || ""}</small></dt><dd><small>Now</small> ${esc(reachValue(c.before.value))}</dd><dd><small>${r.state === "done" ? "Became" : "Would be"}</small> <strong>${esc(reachValue(c.value))}</strong></dd></div>`)
    .join("")}</dl>`;
// On the Approvals page and in the overseer's chat.
function changeCards(slot) {
  const lead = bots.find((b) => b.id === slot);
  return (lead?.changes || [])
    .map(
      (r) => `<article class="box review"><h3>Change ${esc(r.name)}’s ${engineTitle(r.engine)} settings?</h3>
 <p>${esc(lead.name)} asks for this. Its reason: ${esc(r.reason)}</p>${reachChanges(r)}
 ${r.careful ? `<p class="why">Look closely. ${esc(r.careful[0].toUpperCase() + r.careful.slice(1))}.</p>` : ""}
 ${r.state === "asked" ? `<p><small>${esc(r.name)} restarts when it applies. If it does not start, the old settings are put back.</small></p><div class="row">${btn("room-change:" + r.id, "Approve change", "", "primary")}${btn("room-keep:" + r.id, "Deny")}</div>` : `<strong class="queued" role="status"><span class="lamp busy" aria-hidden="true"></span>${r.state === "applying" ? "Changing it now" : `Allowed. Applies when ${esc(r.name)} is free`}</strong>`}</article>`,
    )
    .join("");
}
async function renderControl() {
  reach = await api("control");
  if (current !== "control") return;
  drawControl();
  timer = setInterval(async () => {
    if (current !== "control" || modal.open || document.hidden) return;
    try {
      const next = await api("control");
      if (current !== "control") return;
      reach = next;
      $("#reach-log").innerHTML = reachLog();
      $("#reach-docs").innerHTML = reachDocs();
    } catch {}
  }, 4000);
}
const reachTicks = (kind, chosen, slot = "") =>
  `<div class="reach-areas">${reach.areas.map((a) => `<label class="check"><input type="checkbox" data-reach="${kind}" data-slot="${slot}" value="${a.id}" ${chosen.includes(a.id) ? "checked" : ""}><span>${esc(a.title)}${a.risky ? ' <em class="tag">Powerful</em>' : ""}<small>${esc(a.about)}</small></span></label>`).join("")}</div>`;
function reachAgent(a) {
  const level = (id, title) => `<option value="${id}" ${a.access === id ? "selected" : ""}>${title}</option>`;
  return `<article class="box"><div class="row between"><div><h3>${esc(a.name)}${twin(a.slot) ? `, slot ${a.slot}` : ""}</h3><small>${esc(a.engine === "outside" ? runsOn(a.slot) : engineTitle(a.engine))}</small></div>
 ${a.can ? `<label>Access<select data-reach="level" data-slot="${a.slot}">${level("none", "No access")}${level("partial", "Partial")}${level("full", "Full")}</select></label>` : ""}</div>
 ${!a.can ? `<p>${a.engine === "genesis" ? "Runs on Resonance, so it has no engine settings. Change it with its own Settings." : "Its settings stay on its own machine. The overseer can only read the documentation."}</p>` : a.access === "partial" ? `<fieldset><legend>${a.areas.length ? "It may see and change" : "Choose what it may see and change"}</legend>${reachTicks("area", a.areas, a.slot)}</fieldset>` : `<p>${a.access === "full" ? "It may see and change every setting that is not locked." : "It cannot see or change any engine settings."}</p>`}</article>`;
}
const reachStates = { asked: "Waiting for you", approved: "Waiting for the agent", applying: "Changing it now", done: "Changed", failed: "Not changed", denied: "Denied", undone: "Undone" };
function reachLog() {
  return reach.requests.length
    ? reach.requests
        .map(
          (r) => `<details class="box" data-request="${r.id}"><summary><strong>${esc(r.name)}</strong>: ${esc(r.changes.map((c) => c.name).join(", "))} <small>${reachStates[r.state]}${r.alone ? ", without asking" : ""} · ${date(r.t)}</small></summary>
 <p>${r.by === "owner" ? "You undid an earlier change." : esc(r.reason)}</p>${r.error ? `<p class="warn">${esc(r.error)}</p>` : ""}${reachChanges(r)}${r.state === "done" && r.by !== "owner" ? `<div class="row"><button type="button" data-reach="undo" data-id="${r.id}">Undo this change</button></div>` : ""}</details>`,
        )
        .join("")
    : "<p>No changes yet.</p>";
}
function reachDocs() {
  return reach.docs
    .map(
      (d) => `<div class="setting"><div><h3>${esc(d.title)}</h3><p>${d.busy ? "Downloading…" : d.error ? esc(d.error) : d.pages ? `${d.pages} pages, from ${new Date(d.t * 1000).toLocaleDateString()}${d.version ? ". Matches the installed version" : ""}` : `Not downloaded yet, ${d.size}`}</p></div>
 <button type="button" data-reach="docs" data-id="${d.id}" ${d.busy ? "disabled" : ""}>${d.pages ? "Download again" : "Download"}<span class="sr-only"> ${esc(d.title)}</span></button></div>`,
    )
    .join("");
}
function drawControl() {
  const lead = bots.find((b) => b.id === reach.overseer);
  const modes = [
    ["ask", "Ask me every time", "Each change waits on the Approvals page."],
    ["list", "Allow list", "The areas you choose change without asking. The rest waits for you."],
    ["all", "Allow all", "Everything you opened below changes without asking."],
  ];
  const open = [...document.querySelectorAll("#reach-log details[open]")].map((d) => d.dataset.request);
  $("section").innerHTML = `<h1>Overseer access</h1><p>${lead ? `${esc(lead.name)} can look up each engine’s documentation and change other agents’ OpenClaw and Hermes settings, as far as you allow here.` : "Choose an overseer in Settings first. These choices apply to it."} Keys, security and the link to Resonance are always locked.</p>
 ${reach.online ? "" : `<p class="warn">The Resonance helper is not running, so engine settings cannot be read or changed. Start Resonance again to start it.</p>`}
 <div class="box"><h2 id="reach-how">When it wants to change something</h2><div class="reach-modes" role="radiogroup" aria-labelledby="reach-how">${modes.map(([id, title, about]) => `<label class="check"><input type="radio" name="reach-mode" data-reach="mode" value="${id}" ${reach.mode === id ? "checked" : ""}><span>${title}<small>${about}</small></span></label>`).join("")}</div>
 ${reach.mode === "list" ? `<fieldset><legend>May change without asking</legend>${reachTicks("allow", reach.allow)}</fieldset>` : ""}
 <p><small>If the overseer read something suspicious, its change waits for you whatever you choose here.</small></p></div>
 <h2>Agents</h2><div class="reach-agents">${reach.agents.map(reachAgent).join("") || "<p>No other agents yet.</p>"}</div>
 <h2>Changes</h2><div id="reach-log">${reachLog()}</div>
 <div class="box"><h2>Documentation</h2><p>From each maker, kept on this computer. It downloads by itself when an agent first needs it.</p><div id="reach-docs">${reachDocs()}</div></div>`;
  open.forEach((id) => $(`[data-request="${id}"]`)?.setAttribute("open", ""));
}
async function setReach(el) {
  const kind = el.dataset.reach,
    slot = el.dataset.slot;
  const ticked = (k) => [...document.querySelectorAll(`[data-reach="${k}"][data-slot="${slot || ""}"]:checked`)].map((x) => x.value);
  const agent = reach.agents.find((a) => a.slot === slot);
  let body;
  if (kind === "mode" || kind === "allow") {
    const mode = kind === "mode" ? el.value : "list",
      allow = kind === "allow" ? ticked("allow") : reach.allow;
    const bold = allow.filter((id) => reach.areas.find((a) => a.id === id).risky && (reach.mode !== "list" || !reach.allow.includes(id)));
    const warning =
      mode === "all" && reach.mode !== "all"
        ? "Allow all lets the overseer change every setting you opened without asking, including tools, terminal access and who can message an agent. Turn it on?"
        : mode === "list" && bold.length
          ? `Let the overseer change “${bold.map(reachArea).join("”, “")}” without asking? These settings can give an agent more power.`
          : "";
    if (warning && !confirm(warning)) return drawControl();
    body = { action: "mode", mode, allow, confirm: !!warning };
  } else if (kind === "level") body = { action: "access", slot, access: el.value, areas: agent.areas };
  else if (kind === "area") body = { action: "access", slot, access: "partial", areas: ticked("area") };
  else if (kind === "undo") {
    if (!confirm("Put the earlier settings back? The agent restarts when it is free.")) return;
    body = { action: "undo", id: el.dataset.id };
  } else body = { action: "docs", engine: el.dataset.id };
  reach = await api("control", body);
  if (current !== "control") return;
  const at = `[data-reach="${kind}"][data-slot="${slot || ""}"]${kind === "level" ? "" : `[value="${el.value}"]`}`;
  drawControl();
  if (["mode", "allow", "level", "area"].includes(kind)) $(kind === "mode" ? `[data-reach="mode"][value="${el.value}"]` : at)?.focus();
}
const reachOn = async (e) => {
  const el = e.target.closest?.("[data-reach]");
  if (!el || (e.type === "click") !== (el.tagName === "BUTTON")) return;
  try {
    await setReach(el);
  } catch (err) {
    notice(err.message);
    if (current === "control") drawControl();
  }
};
document.addEventListener("click", reachOn);
document.addEventListener("change", reachOn);
