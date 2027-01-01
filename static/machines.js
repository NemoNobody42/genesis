// Agents on other machines or at an address of their own. Shares api, esc, icon, btn, notice, bots, meter and bytes with the other scripts, at call time only.
let outside = { machines: [], addresses: [], offers: [], address: "" };
let pairTimer, pairCode;
const offerOf = (ref) => outside.offers.find((o) => o.ref === ref);
// What an agent runs on, in words.
function runsOn(slot) {
  const b = bots.find((x) => x.id === slot);
  return b?.engine === "outside" && b.outside ? `${b.outside.title}${b.outside.kind === "engine" || b.outside.kind === "acp" ? " on " + b.outside.where : ""}` : engineTitle(b?.engine);
}
const isAway = (b) => b.engine === "outside" && b.outside && !b.outside.online;
const usesTools = (slot) => {
  const b = bots.find((x) => x.id === slot);
  return b?.engine !== "outside" || ["engine", "acp"].includes(b.outside?.kind);
};
const stationUsers = (slots) => slots.map((s) => esc(bots.find((b) => b.id === s)?.name || "")).filter(Boolean).join(", ");

function showStations() {
  const on = outside.machines.filter((m) => m.online).length;
  $("#set-stations").innerHTML = `<div class="row between"><h2 id="set-machines">Machines</h2>${btn("machines", "Manage machines", "link")}</div><p>${outside.machines.length ? `${on} of ${outside.machines.length} online. Agents can run on ${esc(outside.machines.map((m) => m.name).join(", "))}.` : "Run agents on your other laptops and servers, or use one that is already running somewhere."}</p>`;
}
async function renderMachines() {
  outside = await api("machines");
  if (current === "machines") drawMachines();
  timer = setInterval(async () => {
    if (current !== "machines" || modal.open || document.hidden) return;
    try {
      outside = await api("machines");
      if (current === "machines" && !modal.open) drawMachines();
    } catch {}
  }, 10000);
}
function machineCard(m) {
  const u = m.usage,
    seen = m.seen ? "Last here " + date(m.seen) : "Not here yet";
  return `<article class="box station"><div class="row between"><div><h2><span class="lamp ${m.online ? "on" : ""}" aria-hidden="true"></span>${esc(m.name)}</h2><small>${m.online ? "Online" : "Offline. " + seen} · ${esc(m.system)}</small></div>
 <div class="row"><button type="button" class="plain" data-station="rename" data-id="${m.id}">Rename</button><button type="button" class="plain danger" data-station="disconnect" data-id="${m.id}">Disconnect</button></div></div>
 ${m.online && u ? `<div class="meters">${meter("CPU", u.cpu, Math.round(u.cpu) + "%")}${share("Memory", u.memory)}${u.disks.slice(0, 2).map((d) => share("Disk " + esc(d.name), d)).join("")}</div>` : ""}
 ${m.behind ? `<p class="warn">Its connector is older than this Genesis. Run this there to update it:</p>${shellLines((home) => `"${home}/.genesis-connector/genesis-connector.pyz" update`)}` : ""}
 <h3>What it offers</h3>${m.offers.length ? `<ul class="offers">${m.offers.map((o) => `<li><strong>${esc(o.title)}</strong><small>${o.boxed ? "In Docker, sealed off" : o.kind === "acp" ? "Runs directly on it" : "Already running there"}</small></li>`).join("")}</ul>` : "<p>Nothing yet. Start Docker there for OpenClaw and Hermes, or install an agent program such as Codex or Gemini CLI.</p>"}
 <p><small>${m.agents.length ? "Used by " + stationUsers(m.agents) : "No agent runs here yet. Choose it when you deploy an agent, or select “Runs on” on an agent’s page."}</small></p></article>`;
}
function drawMachines() {
  $("section").innerHTML = `<div class="row between"><h1>Machines</h1><div class="row"><button type="button" data-station="address">${icon("link")}Add an address</button><button type="button" class="primary" data-station="add">${icon("add")}Add a machine</button></div></div>
 <p>Run agents on your other laptops and servers. Their permissions, approvals and keys stay here.</p>
 <div class="cards stations">${outside.machines.map(machineCard).join("")}</div>
 ${outside.machines.length ? "" : `<div class="empty"><h2>No other machines yet</h2><p>Add one with a single command. It needs Python 3.10 or newer, and Docker for OpenClaw and Hermes.</p></div>`}
 ${outside.addresses.length ? `<h2>Agents at an address</h2><div class="cards stations">${outside.addresses.map((a) => `<article class="box station"><div class="row between"><div><h2>${esc(a.name)}</h2><small>${a.kind === "a2a" ? "A2A" : "Chat address"} · ${esc(a.url)}${a.model ? " · " + esc(a.model) : ""}</small></div><div class="row"><button type="button" class="plain" data-station="address" data-id="${a.id}">Edit</button><button type="button" class="plain danger" data-station="remove" data-id="${a.id}">Remove</button></div></div><p><small>${a.agents.length ? "Used by " + stationUsers(a.agents) : "Not used yet"}</small></p></article>`).join("")}</div>` : ""}`;
}
// The same command for each system, with a button to copy it.
const shellLine = (name, text) => `<div class="shell"><small>${name}</small><code>${esc(text)}</code><button type="button" class="plain" data-station="copy" data-text="${esc(text)}">Copy</button></div>`;
const shellLines = (rest) => shellLine("Linux and macOS", "python3 " + rest("$HOME")) + shellLine("Windows PowerShell", "python " + rest("$HOME"));
function addMachine() {
  clearInterval(pairTimer);
  const guess = outside.address || (location.protocol === "https:" ? location.origin : "");
  modal.innerHTML = `<form id="station-form"><div class="row between"><h2>Add a machine</h2>${btn("close", "Close", "", "plain")}</div>
 <p>The machine calls this Genesis, so it must be able to reach it. Over Tailscale, that is the https address you open Genesis with from your phone.</p>
 <label>This Genesis’ address<input name="address" type="url" required placeholder="https://your-computer.your-tailnet.ts.net:8443" value="${esc(guess)}"></label>
 <small>To add this same computer, use ${esc(location.hostname === "127.0.0.1" || location.hostname === "localhost" ? location.origin : "http://127.0.0.1:8787")}.</small>
 <div class="row"><button class="primary">Get the command</button></div><div data-pairing role="status"></div></form>`;
  modal.showModal();
}
async function invite(form) {
  const known = new Set(outside.machines.map((m) => m.id)),
    got = await api("machines", { action: "invite", address: form.elements.address.value.trim() }),
    node = form.querySelector("[data-pairing]");
  const line = (python, join) => `${join === ";" ? "curl.exe" : "curl"} -fsSL ${got.address}/connector.pyz -o genesis-connector.pyz${join === ";" ? ";" : " &&"} ${python} genesis-connector.pyz pair ${got.address} ${got.code}`;
  node.innerHTML = `<h3>Run this on the other machine</h3>${shellLine("Linux and macOS", line("python3", "&&"))}${shellLine("Windows PowerShell", line("python", ";"))}
 <p class="job"><span class="lamp busy" aria-hidden="true"></span>Waiting for it to connect. The code works once, until ${new Date(got.expires * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}.</p>`;
  clearInterval(pairTimer);
  pairTimer = setInterval(async () => {
    if (!node.isConnected || !modal.open) return clearInterval(pairTimer);
    try {
      outside = await api("machines");
      const m = outside.machines.find((x) => !known.has(x.id) && x.online);
      if (!m) return;
      clearInterval(pairTimer);
      modal.close();
      notice(m.name + " is connected");
      if (current === "machines") drawMachines();
    } catch {}
  }, 3000);
}
function addressEditor(id) {
  const a = outside.addresses.find((x) => x.id === id) || {};
  modal.innerHTML = `<form id="address-form" data-id="${a.id || ""}"><div class="row between"><h2>${a.id ? "Edit address" : "Add an agent at an address"}</h2>${btn("close", "Cancel", "", "plain")}</div>
 <p>For an agent that is already running somewhere this computer can reach. It only chats: it cannot use Genesis tools or connections.</p>
 <label>Name<input name="name" required maxlength="48" value="${esc(a.name || "")}"></label>
 <label>It speaks<select name="kind"><option value="chat">OpenAI-style chat</option><option value="a2a" ${a.kind === "a2a" ? "selected" : ""}>A2A</option></select></label>
 <label>Address<input name="url" type="url" required maxlength="300" placeholder="https://server.example:8000/v1" value="${esc(a.url || "")}"></label>
 <label>Key<input name="token" type="password" autocomplete="off" placeholder="${a.has_key ? "Saved. Leave blank to keep it" : "Optional"}"></label>
 <label data-model>Model or agent name<input name="model" maxlength="200" placeholder="Found automatically" value="${esc(a.model || "")}"></label>
 <div class="row"><button class="primary">Check and save</button></div></form>`;
  const f = $("#address-form"),
    show = () => (f.querySelector("[data-model]").hidden = f.elements.kind.value !== "chat");
  f.elements.kind.onchange = show;
  show();
  modal.showModal();
}
// In "What should it run on?"
function outsideChoices(b) {
  const now = b.outside,
    setting = outside.note || (now && !now.ready);
  const rows = outside.offers.map((o) => {
    const mine = now?.ref === o.ref,
      used = mine && b.engine === "outside";
    return `<div class="setting"><div><h3>${esc(o.title)} <small>${o.kind === "engine" || o.kind === "acp" || !o.ref.startsWith("at:") ? "on " : "at "}${esc(o.where)}</small></h3><p>${esc(o.about)}${o.size && !mine ? ` Downloads about ${esc(o.size)} the first time.` : ""}</p></div><div class="row">${mine && !now.ready ? `<small>${esc(outside.note || "Setting up")}</small>` : ""}${mine && !used && now.ready ? `<button type="button" class="plain" data-station="uninstall" data-slot="${b.id}">Uninstall</button>` : ""}${used ? '<span class="tag">In use</span>' : `<button type="button" class="primary" data-station="use" data-slot="${b.id}" data-ref="${esc(o.ref)}" ${o.online && !setting ? "" : "disabled"}>${o.online ? "Switch" : "Offline"}</button>`}</div></div>`;
  });
  return `<h3 class="more">Elsewhere</h3>${rows.join("") || "<p>Nothing yet.</p>"}<div class="row">${btn("machines", "Manage machines", "", "plain")}</div>`;
}
async function useOutside(button) {
  const { slot, ref } = button.dataset,
    b = bots.find((x) => x.id === slot),
    o = offerOf(ref);
  if (b.outside && b.outside.ref !== ref && !confirm(`This removes ${b.outside.title} and its own notes from ${b.outside.where}. The chat in Genesis stays. Continue?`)) return;
  button.disabled = true;
  modal.innerHTML = `<h2>Setting up ${esc(o.title)}</h2><p class="job" role="status"><span class="lamp busy" aria-hidden="true"></span><span data-note>Starting</span></p><p>${o.size ? "The first time can take several minutes. " : ""}You can close this.</p><div class="row">${btn("close", "Close")}</div>`;
  const note = modal.querySelector("[data-note]"),
    ask = setInterval(() => api("machines").then((s) => s.note && (note.textContent = s.note), () => {}), 3000);
  try {
    await api("machines", { action: "use", slot, ref });
    notice(`${b.name} now runs on ${o.title}`);
  } finally {
    clearInterval(ask);
    if (note.isConnected) modal.close();
  }
  if (current === slot) await load(slot);
}
// Questions from a program while it works.
const asked = (list, slot) => {
  const b = list.find((x) => x.id === slot);
  return b?.outside?.permits || b?.permits || [];
};
const permitCards = (slot) =>
  asked(bots, slot)
    .map(
      (p) => `<article class="box review"><h3>${esc(p.title)}</h3><p>${esc(runsOn(slot))} wants to do this ${bots.find((b) => b.id === slot)?.outside ? "there" : "in its sealed container"}. It waits for your answer until ${date(p.expires)}.</p>${p.details ? `<pre>${esc(p.details)}</pre>` : ""}${p.why ? `<p class="why">Look closely: ${esc(p.why)}.</p>` : ""}
 <div class="row"><button type="button" class="primary" data-station="permit" data-id="${p.id}" data-slot="${slot}" data-allow="1">Allow once</button><button type="button" data-station="permit" data-id="${p.id}" data-slot="${slot}">Deny</button></div></article>`,
    )
    .join("");
async function checkPermits() {
  const slot = current,
    ids = (list) => asked(list, slot).map((p) => p.id).join(),
    before = ids(bots),
    next = await api("bots");
  if (current !== slot) return;
  bots = next;
  if (ids(bots) !== before && tab === "Chat") roomReview();
  paintLink(shown(slot));
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest?.("[data-station]");
  if (!b) return;
  const { station: act, id, slot } = b.dataset;
  try {
    if (act === "copy") {
      await navigator.clipboard.writeText(b.dataset.text);
      return notice("Copied");
    }
    if (act === "add") return addMachine();
    if (act === "address") return addressEditor(id);
    if (act === "use") return await useOutside(b);
    if (act === "permit") {
      b.disabled = true;
      await api("machines", { action: "permit", id, allow: !!b.dataset.allow });
      bots = await api("bots");
      if (agentId(current)) return roomReview();
      return await load(current);
    }
    const m = outside.machines.find((x) => x.id === id);
    if (act === "disconnect" && !confirm(`Disconnect ${m.name}? Its agents stop working right away, and their keys no longer work. To remove the connector and the engines' notes from it as well, run “leave” there.`)) return;
    if (act === "remove" && !confirm("Remove this address? Agents that use it stop working until you choose something else.")) return;
    if (act === "uninstall" && !confirm("Remove it from that machine, with its own notes? The chat in Genesis stays.")) return;
    let name;
    if (act === "rename" && !(name = prompt("Name for this machine", m.name)?.trim())) return;
    outside = await api("machines", { action: act, id, slot, name });
    if (modal.open) modal.close();
    if (current === "machines") {
      bots = await api("bots");
      drawMachines();
    } else await load(current);
  } catch (err) {
    b.disabled = false;
    notice(err.message);
  }
});
document.addEventListener("submit", async (e) => {
  if (!["station-form", "address-form"].includes(e.target.id)) return;
  e.preventDefault();
  const f = e.target,
    button = f.querySelector(".primary");
  button.disabled = true;
  try {
    if (f.id === "station-form") await invite(f);
    else {
      outside = await api("machines", { action: "add", id: f.dataset.id || undefined, ...Object.fromEntries(new FormData(f)) });
      modal.close();
      notice("Saved. Choose it under “Runs on” on an agent’s page");
      if (current === "machines") drawMachines();
    }
  } catch (err) {
    notice(err.message);
  } finally {
    button.disabled = false;
  }
});
