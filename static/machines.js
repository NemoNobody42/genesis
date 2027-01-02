// Agents on other machines or at an address of their own. Shares api, esc, icon, btn, notice, bots, meter and bytes with the other scripts, at call time only.
let outside = { machines: [], addresses: [], offers: [], address: "" };
let pairTimer, pairCode;
const offerOf = (ref) => outside.offers.find((o) => o.ref === ref);
// What an agent runs on, in words.
function runsOn(slot) {
  const b = bots.find((x) => x.id === slot);
  return b?.engine === "outside" && b.outside ? `${b.outside.title}${b.outside.kind === "engine" || b.outside.kind === "acp" ? " on " + b.outside.where : ""}` : engineTitle(b?.engine);
}
// Whose model answers: the owner's own, a company's, or that of a system of its own. In one or two words, with a fitting icon.
const COMPANY = { antigravity: "Gemini" };
function origin(b) {
  if (b.engine === "outside") {
    const at = b.outside;
    if (!at) return ["link", "Elsewhere", "Runs outside Resonance"];
    return at.ref.startsWith("at:") ? ["link", "Own system", `Runs on a system of its own, at ${at.where}`] : ["link", at.title, `Runs on ${at.title} on ${at.where}`];
  }
  if (COMPANY[b.engine]) return ["cloud", COMPANY[b.engine], `Runs on ${engineTitle(b.engine)}. Messages go to its maker`];
  const engine = ["openclaw", "hermes"].includes(b.engine) ? engineTitle(b.engine) : "",
    on = endpoints.endpoints.filter((e) => e.enabled),
    server = on.find((e) => e.id === endpoints.bindings[b.id]) || on[0],
    away = server?.where === "an outside service",
    place = server ? (away ? server.name : "Local") : "No model";
  return [away ? "cloud" : "home", engine ? `${engine}, ${place.replace("Local", "local")}` : place, `Runs on ${engineTitle(b.engine)}${server ? ` with ${server.model}, ${away ? "from an outside service" : "on " + (server.where === "this computer" ? "this computer" : "your own network")}` : ""}`];
}
function originMark(b, words = true) {
  const [ico, name, long] = origin(b);
  return `<span class="origin" title="${esc(long)}">${icon(ico)}<span ${words ? "" : 'class="sr-only"'}>${esc(name)}</span></span>`;
}
const isAway = (b) => b.engine === "outside" && b.outside && !b.outside.online;
const usesTools = (slot) => {
  const b = bots.find((x) => x.id === slot);
  return b?.engine !== "outside" || ["engine", "acp"].includes(b.outside?.kind) || !!b.outside?.made;
};
const atAddress = (b) => b?.engine === "outside" && !!b.outside?.ref.startsWith("at:");
// On the Tools page of an agent at an address: the key it needs to use anything here.
const keyBox = (b) =>
  `<div class="box"><h2>Tools key</h2><p>${
    b.outside.made
      ? `${esc(b.name)} can use what you choose here. Its key was made ${date(b.outside.made)}. A new key stops this one.`
      : `${esc(b.name)} works by itself, with its own tools. Give it a key and it can also use connections you choose here, message other agents and be the overseer.`
  }</p><div class="row"><button type="button" ${b.outside.made ? "" : 'class="primary"'} data-station="key" data-slot="${b.id}">${icon("key")}${b.outside.made ? "New tools key" : "Create tools key"}</button>${b.outside.made ? `<button type="button" class="plain danger" data-station="keyless" data-slot="${b.id}">Stop this key</button>` : ""}</div></div>`;
async function makeKey(slot) {
  const b = bots.find((x) => x.id === slot);
  if (b.outside.made && !confirm(`Make a new key for ${b.name}? The one it has now stops working right away.`)) return;
  const got = await api("machines", { action: "key", slot }),
    base = got.address || location.origin,
    field = (name, text) => `<div class="shell"><small>${name}</small><code>${esc(text)}</code><button type="button" class="plain" data-station="copy" data-text="${esc(text)}">Copy</button></div>`;
  modal.innerHTML = `<div class="row between"><h2>Tools key for ${esc(b.name)}</h2>${btn("close", "Done", "", "primary")}</div>
 <p>Add Resonance as an MCP server where ${esc(b.name)} runs, with this address and key. <strong>The key is shown only now.</strong></p>
 ${field("Address", `${base}/agent-link/${slot}/mcp`)}${field("Key", got.key)}
 ${base.startsWith("https:") ? "" : '<p class="warn">This address only works on this computer. For an agent on another one, share Resonance over Tailscale first, then make a new key.</p>'}
 <p><small>If it asks how the key is sent, choose Bearer. If it has a time limit for tools, set 1830 seconds, so it can wait for work it hands to other agents. The key opens only the tools of ${esc(b.name)}.</small></p>`;
  modal.showModal();
  bots = await api("bots");
  if (current === slot) await panel();
}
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
 ${m.behind ? `<p class="warn">Its connector is older than this Resonance. Run this there to update it:</p>${shellLines((home) => `"${home}/.genesis-connector/genesis-connector.pyz" update`)}` : ""}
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
 <p>The machine calls this Resonance, so it must be able to reach it. Over Tailscale, that is the https address you open Resonance with from your phone.</p>
 <label>This Resonance’ address<input name="address" type="url" required placeholder="https://your-computer.your-tailnet.ts.net:8443" value="${esc(guess)}"></label>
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
// What is known about Noesis, so the owner only needs its address and key.
const NOESIS = { name: "Noesis", model: "noesis" };
// `then` is "setup" when the owner comes from Set up an agent and goes on there.
function addressEditor(id, then = "") {
  const a = outside.addresses.find((x) => x.id === id) || {},
    noesis = a.kind === "chat" && (a.model === NOESIS.model || a.header?.toLowerCase().startsWith("x-noesis-"));
  modal.innerHTML = `<form id="address-form" data-id="${a.id || ""}" data-then="${then}"><div class="row between"><h2>${a.id ? "Edit address" : then ? "Add a custom agent" : "Add an agent at an address"}</h2>${btn("close", "Cancel", "", "plain")}</div>
 <p>For an agent that is already running somewhere this computer can reach. It keeps its own tools and memory. Once it is saved, a key on its Tools page also lets it use your connections and be the overseer.</p>
 <label>It speaks<select name="kind"><option value="chat">OpenAI-style chat</option><option value="noesis" ${noesis ? "selected" : ""}>Noesis</option><option value="a2a" ${a.kind === "a2a" ? "selected" : ""}>A2A</option></select></label>
 <p data-noesis><small>In the Noesis dashboard, open Integrations, then Agent hubs, and select Create key. It shows the address and the key to enter here. The address ends in /dashboard/agent/v1.</small></p>
 <label>Name<input name="name" required maxlength="48" value="${esc(a.name || "")}"></label>
 <label>Address<input name="url" type="url" required maxlength="300" placeholder="https://server.example:8000/v1" value="${esc(a.url || "")}"></label>
 <label>Key<input name="token" type="password" autocomplete="off" placeholder="${a.has_key ? "Saved. Leave blank to keep it" : "Optional"}"></label>
 <label data-model>Model or agent name<input name="model" maxlength="200" placeholder="Found automatically" value="${esc(a.model || "")}"></label>
 <label data-header>Header for the key<input name="header" maxlength="62" placeholder="Authorization, as usual" value="${esc(a.header || "")}"></label>
 <p><small>For an agent on this computer, write host.docker.internal in place of localhost.</small></p>
 <div class="row"><button class="primary">Check and save</button></div></form>`;
  const f = $("#address-form"),
    show = (e) => {
      const kind = f.elements.kind.value;
      for (const part of ["model", "header"]) f.querySelector(`[data-${part}]`).hidden = kind !== "chat";
      f.querySelector("[data-noesis]").hidden = kind !== "noesis";
      if (!e) return;
      // Fill in what is known, and take it away again when the owner picks something else.
      for (const [k, v] of Object.entries(NOESIS)) if (kind === "noesis" ? !f.elements[k].value : f.elements[k].value === v) f.elements[k].value = kind === "noesis" ? v : "";
    };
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
  if (b.outside && b.outside.ref !== ref && !confirm(`This removes ${b.outside.title} and its own notes from ${b.outside.where}. The chat in Resonance stays. Continue?`)) return;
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
// How often a program on the owner's own plan asks before it uses its own tools.
const trustChoice = (b) =>
  `<fieldset class="scope" id="trust"><legend>Before it uses its own tools</legend><div class="choices">${[
    ["ask", "Ask me each time", "Before every command, web page and file outside its folder."],
    ["looks", "Ask less", "It reads and lists files in its own folder without asking. It still asks before anything else."],
    ["all", "Allow everything", "It works without asking, also during scheduled work. It can reach the internet, so a harmful web page could make it send out what it knows, including its sign-in. It still asks when a step looks like a trick."],
  ]
    .map(([v, t, s]) => `<label class="check"><input type="radio" name="trust" value="${v}" data-slot="${b.id}" ${(b.trust || "ask") === v ? "checked" : ""}><span>${t}<small>${s}</small></span></label>`)
    .join("")}</div></fieldset>`;
document.addEventListener("change", async (e) => {
  if (e.target.name !== "trust" || !e.target.closest("#trust")) return;
  const { slot } = e.target.dataset,
    b = bots.find((x) => x.id === slot);
  try {
    b.trust = await api("machines", { action: "trust", slot, trust: e.target.value });
    notice(`Saved. ${b.name} follows this from its next step.`);
  } catch (x) {
    notice(x.message);
    $(`#trust [value="${b?.trust || "ask"}"]`).checked = true;
  }
});
const permitCards = (slot) =>
  asked(bots, slot)
    .map(
      (p) => `<article class="box review"><h3>${esc(p.title)}</h3><p>${esc(runsOn(slot))} wants to do this ${bots.find((b) => b.id === slot)?.outside ? "there" : "in its sealed container"}. It waits for your answer until ${date(p.expires)}.</p>${p.details ? `<pre>${esc(p.details)}</pre>` : ""}${p.why ? `<p class="why">Look closely: ${esc(p.why)}.</p>` : ""}
 <div class="row"><button type="button" class="primary" data-station="permit" data-id="${p.id}" data-slot="${slot}" data-allow="1">Allow once</button><button type="button" data-station="permit" data-id="${p.id}" data-slot="${slot}">Deny</button>${hasAccount(bots.find((b) => b.id === slot)?.engine) ? `<button type="button" class="plain" data-station="less" data-slot="${slot}">Ask less often</button>` : ""}</div></article>`,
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
    if (act === "less") {
      tab = "Tools";
      await load(slot);
      return $("#trust")?.scrollIntoView({ block: "center" });
    }
    if (act === "add") return addMachine();
    if (act === "address") return addressEditor(id);
    if (act === "custom") return addressEditor("", "setup");
    if (act === "use") return await useOutside(b);
    if (act === "key") return await makeKey(slot);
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
    if (act === "keyless" && !confirm("Stop this key? The agent can no longer use anything in Resonance. It can still chat here.")) return;
    if (act === "uninstall" && !confirm("Remove it from that machine, with its own notes? The chat in Resonance stays.")) return;
    let name;
    if (act === "rename" && !(name = prompt("Name for this machine", m.name)?.trim())) return;
    outside = await api("machines", { action: act, id, slot, name });
    if (modal.open) modal.close();
    if (current === "machines") {
      bots = await api("bots");
      drawMachines();
    } else if (act === "keyless") {
      bots = await api("bots");
      await panel();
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
      const sent = Object.fromEntries(new FormData(f)),
        known = new Set(outside.addresses.map((a) => a.id));
      outside = await api("machines", { action: "add", id: f.dataset.id || undefined, ...sent, kind: sent.kind === "noesis" ? "chat" : sent.kind });
      modal.close();
      const fresh = outside.addresses.find((a) => !known.has(a.id));
      if (f.dataset.then && fresh) {
        setupOpen = (await setupSend({ action: "start", engine: "at:" + fresh.id })).id;
        setupPage = null;
        return drawGuided();
      }
      notice("Saved. Choose it under “Runs on” on an agent’s page");
      if (current === "machines") drawMachines();
    }
  } catch (err) {
    notice(err.message);
  } finally {
    button.disabled = false;
  }
});
