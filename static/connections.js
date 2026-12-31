// Connections are set up once here, then given to agents one by one.
let links = [],
  offered = [];
const kinds = {
  ha: ["Home Assistant", "Lights, switches and sensors in your home", "http://homeassistant.local:8123"],
  mcp: ["MCP server", "Any tool server that speaks MCP over HTTP", "https://example.com/mcp"],
  api: ["Web API", "One web address an agent may call", "https://example.com/status"],
};
const named = {}; // friendly names by connection, once its service has listed them
const access = (item, slot) => item.agents[slot] || "";
const things = (item, n) =>
  item.kind === "ha" ? (n === 1 ? "device" : "devices") : n === 1 ? "tool" : "tools";
// No saved scope means everything on the connection, as older grants had.
const scopeOf = (item, slot) => {
  const scope = item.scopes?.[slot];
  return scope ? item.allow.filter((x) => scope.includes(x)) : [...item.allow];
};
function scopeText(item, slot) {
  if (item.kind === "api") return "This one address";
  const n = scopeOf(item, slot).length,
    all = item.allow.length;
  if (!n) return `No ${things(item, 0)} left. Choose again.`;
  return n === all
    ? all === 1
      ? `Its only ${things(item, 1)}`
      : `All ${all} ${things(item, all)}`
    : `${n} of ${all} ${things(item, all)}`;
}
// One agent's use of one connection: what it may use, and whether it asks first.
function grantControls(item, b) {
  const now = access(item, b.id),
    key = `${item.id},${b.id}`,
    who = `${esc(b.name)}, ${esc(item.name)}`;
  if (!now)
    return `<div class="grant"><button type="button" data-scope="${key}" aria-label="Give access: ${who}">Give access</button></div>`;
  return `<div class="grant">${item.kind === "api" ? "" : `<button type="button" class="plain" data-scope="${key}" aria-label="Choose ${things(item, 0)}: ${who}">Choose ${things(item, 0)}</button>`}<select data-give="${key}" class="given" aria-label="Permission: ${who}"><option value="ask" ${now === "ask" ? "selected" : ""}>Ask me each time</option><option value="allow" ${now === "allow" ? "selected" : ""}>Allowed</option><option value="">Remove access</option></select></div>`;
}
const covers = (i) =>
  i.kind === "api"
    ? `${i.method} ${i.url}`
    : `${i.allow.length} ${things(i, i.allow.length)}${i.kind === "ha" ? (i.write ? ", can switch lights and switches" : ", read only") : ""}`;
function linkCard(i) {
  const active = bots.filter((b) => b.name);
  return `<article class="box"><div class="row between"><div><h2>${esc(i.name)}</h2><small>${esc(covers(i))}</small></div><div class="row"><button type="button" data-link-edit="${i.id}">Edit</button><button type="button" class="plain" data-link-drop="${i.id}">Remove</button></div></div>
 <div class="give fit">${active.map((b) => `<div class="setting"><div class="who">${lamp(b)}<div><h3>${esc(b.name)}</h3><p>${access(i, b.id) ? scopeText(i, b.id) : "No access"}</p></div></div>${grantControls(i, b)}</div>`).join("") || "<p>Deploy an agent to give it this connection.</p>"}</div></article>`;
}
function drawConnections() {
  const list = $("#link-list");
  if (list)
    list.innerHTML =
      links.map(linkCard).join("") ||
      `<div class="empty"><h2>No connections yet</h2><p>Add your home, a tool server or a web API once. Then choose which agents may use it.</p></div>`;
}
// Both screens show the same grants, so a change redraws whichever is open.
function redrawGrants(focus) {
  if (current === "connections") drawConnections();
  else if (current === "settings") drawLinkRows();
  else if ($("#agent-links")) drawAgentLinks();
  if (focus)
    (
      document.querySelector(`[data-give="${focus}"]`) ||
      document.querySelector(`[data-scope="${focus}"]`)
    )?.focus();
}
// The short list in Settings. Who may use each one is on the page behind it.
function drawLinkRows() {
  const node = $("#set-links");
  if (!node) return;
  const users = (i) => bots.filter((b) => b.name && access(i, b.id)).map((b) => esc(b.name)).join(", ");
  node.innerHTML = `<div class="row between"><h2 id="set-connections">Connections</h2><div class="row">${links.length ? btn("connections", "Choose who uses them", "link") : ""}<button type="button" data-link-edit="">${icon("add")}Add connection</button></div></div>${
    links.map((i) => `<div class="setting"><div><h3>${esc(i.name)}</h3><p>${esc(covers(i))}. ${users(i) ? "Used by " + users(i) : "No agent uses it yet"}.</p></div><button type="button" data-link-edit="${i.id}">Edit<span class="sr-only"> ${esc(i.name)}</span></button></div>`).join("") ||
    "<p>Add your home, a tool server or a web API once, then choose which agents may use it.</p>"
  }`;
}
async function showLinks() {
  links = await api("connections");
  if (current === "settings") drawLinkRows();
}
async function renderConnections() {
  links = await api("connections");
  if (current !== "connections") return;
  $("section").innerHTML =
    `<div class="row between"><h1>Connections</h1><button type="button" class="primary" data-link-edit="">${icon("add")}Add connection</button></div><p>Set up a service once, then choose who may use it. This works the same for Genesis, OpenClaw and Hermes agents.</p><div id="link-list"></div>`;
  drawConnections();
}
// The Tools tab on an agent's page.
function drawAgentLinks() {
  const b = bots.find((x) => x.id === current),
    given = links.filter((i) => access(i, b.id)),
    rest = links.filter((i) => !access(i, b.id));
  const row = (i) =>
    `<div class="setting"><div><h3>${esc(i.name)}</h3><p>${access(i, b.id) ? scopeText(i, b.id) : esc(covers(i))}</p></div>${grantControls(i, b)}</div>`;
  $("#agent-links").innerHTML = links.length
    ? `<div class="fit">${given.map(row).join("") || `<p class="none">${esc(b.name)} cannot use any connection yet.</p>`}</div>${rest.length ? `<h3 class="more">Available to give</h3><div class="fit">${rest.map(row).join("")}</div>` : ""}`
    : `<p class="none">No connections yet. Add your home, a tool server or a web API, then choose what ${esc(b.name)} may use.</p>`;
}
async function toolsPanel(node) {
  const slot = current;
  links = await api("connections");
  if (!node.isConnected || current !== slot) return;
  const b = bots.find((x) => x.id === slot),
    engine = state.config.engine,
    own = engine && engine !== "genesis";
  node.innerHTML = `<div id="agent-access"></div><div class="settings panels"><div class="box"><div class="row between"><h2>Connections</h2><div class="row">${btn("connections", "Manage all", "", "plain")}<button type="button" data-link-edit="" data-for-agent="${slot}">${icon("add")}Add connection</button></div></div><p>Choose exactly what ${esc(b.name)} may use. Changes apply from the next message.</p><div id="agent-links"></div></div>
 <div class="box"><h2>Other agents</h2><p>${esc(b.name)} can message the agents you choose.</p>${btn("comms", "Choose who it can message")}</div>
 ${own ? `<div class="box"><h2>${engineTitle(engine)}'s own panel</h2><p>Chat apps, search providers and anything not listed above are set up in its own panel. Tools you turn on there act without Genesis approvals.</p><button type="button" class="panel-open" data-panel="${slot}">${icon("tune")}${engineTitle(engine)} settings</button></div>` : ""}</div>`;
  drawAgentLinks();
  await renderAccess($("#agent-access"), slot, engine);
}
// Choose what one agent may use on one connection. Nothing is ticked for a new grant.
function grantEditor(id, slot) {
  const item = links.find((x) => x.id === id),
    b = bots.find((x) => x.id === slot);
  if (!item || !b) return notice("This connection or agent is no longer there");
  const now = access(item, slot),
    pick = item.kind !== "api";
  modal.innerHTML = `<form id="grant-form" data-key="${id},${slot}"><div class="row between"><h2>${esc(b.name)} and ${esc(item.name)}</h2>${btn("close", "Cancel", "", "plain")}</div>
 ${pick ? `<fieldset class="scope"><legend>What may ${esc(b.name)} use?</legend><div class="row between"><span id="scope-count" role="status"></span><div class="row"><button type="button" class="plain" data-scope-all="1">Select shown</button><button type="button" class="plain" data-scope-all="">Clear shown</button></div></div><input id="scope-filter" type="search" aria-label="Filter ${things(item, 0)}" placeholder="Filter" ${item.allow.length < 9 ? "hidden" : ""}><div class="picks"></div>${item.kind === "ha" && !item.write ? "<small>This connection is read only, so agents can check these devices but not switch them.</small>" : ""}</fieldset>` : `<p>${esc(item.method)} ${esc(item.url)}</p>${item.description ? `<p>${esc(item.description)}</p>` : ""}`}
 <fieldset class="scope"><legend>When it wants to use ${pick ? "one" : "it"}</legend><div class="choices"><label class="check"><input type="radio" name="policy" value="ask" ${now === "allow" ? "" : "checked"}><span>Ask me each time<small>It waits in Approvals until you decide.</small></span></label><label class="check"><input type="radio" name="policy" value="allow" ${now === "allow" ? "checked" : ""}><span>Allowed<small>It acts on its own, including during scheduled work.</small></span></label></div></fieldset>
 <div class="row finish"><button class="primary">${now ? "Save changes" : "Give access"}</button>${now ? `<button type="button" class="plain" data-revoke>Remove access</button>` : ""}</div></form>`;
  const f = $("#grant-form");
  f.item = item;
  f.chosen = new Set(now ? scopeOf(item, slot) : []);
  if (pick) {
    $("#scope-filter").oninput = drawScope;
    f.querySelector(".picks").onchange = (e) => {
      f.chosen[e.target.checked ? "add" : "delete"](e.target.value);
      countScope();
    };
    drawScope();
    nameThings(item, f);
  }
  if (!modal.open) modal.showModal();
}
const shownScope = (f) => {
  const word = $("#scope-filter").value.toLowerCase();
  return f.item.allow
    .map((id) => ({ id, name: named[f.item.id]?.get(id) || id }))
    .filter((o) => (o.id + " " + o.name).toLowerCase().includes(word));
};
function countScope() {
  const f = $("#grant-form");
  $("#scope-count").textContent = `${f.chosen.size} of ${f.item.allow.length} chosen`;
}
function drawScope() {
  const f = $("#grant-form");
  f.querySelector(".picks").innerHTML =
    pickRows(shownScope(f), f.chosen, f.item.kind) || "<p>Nothing matches.</p>";
  countScope();
}
// The library stores ids only. Ask the service for names, and keep the ids if it is offline.
async function nameThings(item, f) {
  if (named[item.id]) return;
  try {
    const list = await api("connections", {
      action: "discover",
      id: item.id,
      kind: item.kind,
      url: item.url,
      token: item.token,
    });
    named[item.id] = new Map(list.map((o) => [o.id, o.name]));
    if (f.isConnected) drawScope();
  } catch {}
}
async function assign(key, change) {
  const [id, slot] = key.split(",");
  links = await api("connections", { action: "assign", id, slot, ...change });
}
function linkEditor(id, slot) {
  const i = links.find((x) => x.id === id) || {
    kind: "ha",
    allow: [],
    agents: {},
    method: "GET",
  };
  offered = i.allow.map((x) => ({ id: x, name: x }));
  modal.innerHTML = `<form id="link-form" data-id="${i.id || ""}" data-slot-next="${slot || ""}"><div class="row between"><h2>${i.id ? "Edit connection" : "Add connection"}</h2>${btn("close", "Cancel", "", "plain")}</div>
 <div class="split"><div><label>Type<select name="kind" ${i.id ? "disabled" : ""}>${Object.entries(kinds)
   .map(([k, v]) => `<option value="${k}" ${k === i.kind ? "selected" : ""}>${v[0]}</option>`)
   .join("")}</select></label><p id="kind-help"></p>
 <label>Name<input name="name" maxlength="48" value="${esc(i.name)}"></label>
 <label>Address<input name="url" type="url" required value="${esc(i.url)}"></label>
 <label>Access token<input name="token" type="password" autocomplete="off" value="${esc(i.token)}"></label>
 <small id="token-help"></small>
 <div data-for="ha"><label class="check"><input type="checkbox" name="write" ${i.write ? "checked" : ""}> Let agents turn chosen lights and switches on and off</label></div>
 <div data-for="api"><label>Method<select name="method"><option>GET</option><option ${i.method === "POST" ? "selected" : ""}>POST</option></select></label><label>What it does, and what to send<textarea name="description" maxlength="500">${esc(i.description)}</textarea></label></div></div>
 <div data-for="ha mcp"><div class="row between"><h3 id="pick-title"></h3><button type="button" data-discover>Load list</button></div><input id="pick-filter" type="search" aria-label="Filter the list" placeholder="Filter" hidden><div id="picks"></div></div></div>
 <div class="row finish"><button class="primary">${i.id ? "Save changes" : "Add connection"}</button></div></form>`;
  const f = $("#link-form"),
    chosen = new Set(i.allow);
  f.chosen = chosen;
  f.elements.kind.onchange = () => {
    const k = f.elements.kind.value;
    $("#kind-help").textContent = kinds[k][1];
    f.elements.url.placeholder = kinds[k][2];
    f.elements.name.placeholder = kinds[k][0];
    $("#pick-title").textContent =
      k === "ha" ? "Devices you may give to agents" : "Tools you may give to agents";
    $("#token-help").textContent =
      k === "ha"
        ? "In Home Assistant, open your profile, then Security, and create a long-lived access token."
        : "Leave empty if the service does not need one.";
    for (const el of f.querySelectorAll("[data-for]"))
      el.hidden = !el.dataset.for.split(" ").includes(k);
  };
  f.elements.kind.onchange();
  $("#pick-filter").oninput = drawPicks;
  $("#picks").onchange = (e) =>
    chosen[e.target.checked ? "add" : "delete"](e.target.value);
  drawPicks();
  if (!modal.open) modal.showModal();
}
function drawPicks() {
  const f = $("#link-form"),
    word = $("#pick-filter").value.toLowerCase();
  $("#pick-filter").hidden = offered.length < 9;
  const show = offered.filter((o) =>
    (o.id + " " + o.name).toLowerCase().includes(word),
  );
  $("#picks").innerHTML =
    pickRows(show, f.chosen, f.elements.kind.value) ||
    `<p>${offered.length ? "Nothing matches." : "Enter the address and token, then load the list."}</p>`;
}
// Devices go by their friendly name, tools by their own name with the description below.
function pickRows(list, chosen, kind) {
  return list
    .slice(0, 300)
    .map((o) => {
      const [title, more] = kind === "mcp" ? [o.id, o.name] : [o.name, o.id];
      return `<label class="check"><input type="checkbox" value="${esc(o.id)}" ${chosen.has(o.id) ? "checked" : ""}><span>${esc(title)}${title === more ? "" : `<small>${esc(more)}</small>`}</span></label>`;
    })
    .join("") + (list.length > 300 ? `<p>Showing the first 300 of ${list.length}. Use the filter to find the rest.</p>` : "");
}
function linkBody(f, action) {
  const v = f.elements;
  return {
    action,
    id: f.dataset.id || undefined,
    kind: v.kind.value,
    name: v.name.value,
    url: v.url.value,
    token: v.token.value,
    allow: v.kind.value === "api" ? [] : [...f.chosen],
    write: v.kind.value === "ha" && v.write.checked,
    method: v.method.value,
    description: v.description.value,
  };
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest(
    "[data-link-edit],[data-link-drop],[data-discover],[data-scope],[data-scope-all],[data-revoke]",
  );
  if (!b) return;
  try {
    if ("discover" in b.dataset) {
      const f = $("#link-form");
      if (!f.elements.url.reportValidity()) return;
      b.disabled = true;
      b.textContent = "Loading";
      const list = await api("connections", linkBody(f, "discover"));
      const seen = new Set(list.map((o) => o.id));
      offered = [
        ...list,
        ...[...f.chosen].filter((x) => !seen.has(x)).map((x) => ({ id: x, name: x })),
      ];
      drawPicks();
    } else if ("scope" in b.dataset) grantEditor(...b.dataset.scope.split(","));
    else if ("scopeAll" in b.dataset) {
      const f = $("#grant-form");
      for (const o of shownScope(f)) f.chosen[b.dataset.scopeAll ? "add" : "delete"](o.id);
      drawScope();
    } else if ("revoke" in b.dataset) {
      const { key } = $("#grant-form").dataset;
      await assign(key, { policy: null });
      modal.close();
      redrawGrants(key);
      notice("Access removed");
    } else if ("linkEdit" in b.dataset)
      linkEditor(b.dataset.linkEdit, b.dataset.forAgent);
    else {
      const item = links.find((x) => x.id === b.dataset.linkDrop);
      if (!confirm(`Remove ${item.name}? Agents lose access, and its token is deleted.`)) return;
      links = await api("connections", { action: "delete", id: item.id });
      redrawGrants();
    }
  } catch (err) {
    notice(err.message);
  } finally {
    if ("discover" in b.dataset) {
      b.disabled = false;
      b.textContent = "Load list";
    }
  }
});
document.addEventListener("change", async (e) => {
  const s = e.target;
  if (!s.matches("[data-give]")) return;
  const key = s.dataset.give;
  s.disabled = true;
  try {
    // Without a scope, the agent keeps the tools or devices it already had.
    await assign(key, { policy: s.value || null });
    notice(s.value ? "Saved" : "Access removed");
  } catch (err) {
    notice(err.message);
  }
  redrawGrants(key);
});
document.addEventListener("submit", async (e) => {
  const f = e.target;
  if (f.id === "grant-form") {
    e.preventDefault();
    const pick = f.item.kind !== "api",
      save = f.querySelector("button.primary");
    if (pick && !f.chosen.size)
      return notice(`Choose at least one ${things(f.item, 1)}, or select Cancel`);
    save.disabled = true;
    try {
      await assign(f.dataset.key, {
        policy: f.elements.policy.value,
        ...(pick && { scope: f.item.allow.filter((x) => f.chosen.has(x)) }),
      });
      modal.close();
      redrawGrants(f.dataset.key);
      notice("Saved");
    } catch (err) {
      notice(err.message);
      save.disabled = false;
    }
    return;
  }
  if (f.id !== "link-form") return;
  e.preventDefault();
  try {
    const before = new Set(links.map((x) => x.id)),
      slot = f.dataset.slotNext;
    links = await api("connections", linkBody(f, "save"));
    delete named[f.dataset.id];
    const made = links.find((x) => !before.has(x.id));
    redrawGrants();
    // Added from an agent's page: go straight on to what that agent may use.
    if (slot && made) grantEditor(made.id, slot);
    else {
      modal.close();
      // A new one is of no use until an agent has it.
      if (made && current === "settings") await load("connections");
    }
  } catch (err) {
    notice(err.message);
  }
});
