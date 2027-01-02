// Connections are set up once here, then given to agents one by one.
let links = [];
const kinds = {
  ha: ["Home Assistant", "Lights, switches and sensors in your home", "http://homeassistant.local:8123"],
  mcp: ["MCP server", "Any tool server that speaks MCP over HTTP", "https://example.com/mcp"],
  api: ["Web API", "One web address an agent may call", "https://example.com/status"],
  browser: ["Web browser", "Agents open web pages, read them, click and fill in forms. Passwords and payments stay with you."],
  google: ["Google", "Your Gmail, calendar, Drive and tasks. Tick what agents may do, then sign in."],
  microsoft: ["Microsoft", "Your Outlook mail, calendar, OneDrive and To Do. Tick what agents may do, then sign in."],
  workspace: ["Slack workspace", "Your Slack channels: search, read and write as you. Tick what agents may do, then paste your app's token."],
  telegram: ["Telegram", "Talk with your agents through a bot of yours. It can write to people who have messaged it."],
  discord: ["Discord", "Posts in one channel on your server."],
  slack: ["Slack channel", "Posts in one channel in your workspace."],
  ntfy: ["Phone notifications", "Pops up on your phone through the free ntfy app.", "https://ntfy.sh/a-long-random-name"],
  email: ["Email", "Sends from your own mail account."],
};
const channels = ["telegram", "discord", "slack", "ntfy", "email"];
const isChannel = (item) => channels.includes(item.kind);
// One fixed destination, so there is nothing to choose from.
const single = (item) => ["api", "discord", "slack", "ntfy"].includes(item.kind);
// What to paste in the key box, and where to find it.
const keyHelp = {
  ha: ["Access token", "In Home Assistant, open your profile, then Security, and create a long-lived access token."],
  telegram: ["Bot token", "In Telegram, write to @BotFather, send /newbot and copy the token. Then send your new bot a message, and load the list."],
  discord: ["Webhook address", "In Discord, open the channel's settings, then Integrations and Webhooks. Create one and copy its URL."],
  slack: ["Webhook address", "At api.slack.com/apps, create an app, turn on Incoming Webhooks, add one to a channel and copy its URL."],
  ntfy: ["Access token", "Leave empty on ntfy.sh. Anyone who knows the topic's name can read it, so make it long and random."],
  email: ["Password", "Use an app password if your provider offers one. Gmail and most others require it."],
};
const catalog = {}; // what each connection's service listed, by connection
const access = (item, slot) => item.agents[slot] || "";
const things = (item, n) =>
  isChannel(item) ? (n === 1 ? "person" : "people") : item.kind === "ha" ? (n === 1 ? "device" : "devices") : n === 1 ? "tool" : "tools";
// No saved scope means everything on the connection, as older grants had.
const scopeOf = (item, slot) => {
  const scope = item.scopes?.[slot];
  return scope ? item.allow.filter((x) => scope.includes(x)) : [...item.allow];
};
function scopeText(item, slot) {
  if (single(item)) return isChannel(item) ? "Can send messages here" : "This one address";
  const n = scopeOf(item, slot).length,
    all = item.allow.length;
  if (!n) return `No ${things(item, 0)} left`;
  return n === all
    ? all === 1
      ? `Its only ${things(item, 1)}`
      : `All ${all} ${things(item, all)}`
    : `${n} of ${all} ${things(item, all)}`;
}
// What an agent may use, and whether it asks first. One button opens the window that changes both.
const grantText = (item, slot) => `${scopeText(item, slot)}. ${access(item, slot) === "allow" ? "Allowed" : "Asks you each time"}`;
function grantControls(item, b) {
  const label = access(item, b.id) ? "Edit access" : "Give access";
  return `<div class="grant">${browserOpener(item, b)}<button type="button" data-scope="${item.id},${b.id}" aria-label="${label}: ${esc(b.name)}, ${esc(item.name)}">${label}</button></div>`;
}
const covers = (i) =>
  isChannel(i)
    ? kinds[i.kind][0] + (single(i) ? "" : `, ${i.allow.length} ${things(i, i.allow.length)}`)
    : single(i)
    ? `${i.method} ${i.url}`
    : i.account
    ? `${i.account.signed ? i.account.account || "Signed in" : "Not signed in"}, ${i.allow.length} ${things(i, i.allow.length)}`
    : `${i.allow.length} ${things(i, i.allow.length)}${i.kind === "ha" ? (i.write ? ", can switch lights and switches" : ", read only") : ""}`;
function linkCard(i) {
  const active = bots.filter((b) => b.name);
  return `<article class="box"><div class="row between"><div><h2>${esc(i.name)}</h2><small>${esc(covers(i))}</small>${cloudNote(i)}${browserNote(i)}</div><div class="row">${cloudButton(i)}${browserButton(i)}${isChannel(i) ? `<button type="button" data-link-test="${i.id}">Send ${single(i) ? "a test" : "test to " + esc(i.allow[0].split(" <")[0])}</button>` : ""}<button type="button" data-link-edit="${i.id}">Edit</button><button type="button" class="plain" data-link-drop="${i.id}">Remove</button></div></div>
 <div class="give fit">${active.map((b) => `<div class="setting"><div class="who">${lamp(b)}<div><h3>${esc(b.name)}</h3><p>${access(i, b.id) ? grantText(i, b.id) : "No access"}</p></div></div>${grantControls(i, b)}</div>`).join("") || "<p>Deploy an agent to give it this connection.</p>"}</div></article>`;
}
function drawConnections() {
  const list = $("#link-list");
  if (list)
    list.innerHTML =
      links.map(linkCard).join("") ||
      `<div class="empty"><h2>No connections yet</h2><p>Add your home, a tool server or a way to send messages once. Then choose which agents may use it.</p></div>`;
}
// Both screens show the same grants, so a change redraws whichever is open.
function redrawGrants(focus) {
  if (current === "connections") drawConnections();
  else if (current === "comms") drawChannels();
  else if (current === "settings") drawLinkRows();
  else if ($("#agent-links")) drawAgentLinks();
  if (focus)
    document.querySelector(`[data-scope="${focus}"]`)?.focus();
}
// Whether the owner can answer from there.
const wayBack = (i) => (i.kind !== "telegram" ? "" : i.trouble ? ` <span class="warn">${esc(i.trouble)}</span>` : i.listen ? ` ${esc(i.listen.split(" <")[0])} can write back.` : " One way. To write back, press Edit and choose yourself.");
const usersOf = (i) => bots.filter((b) => b.name && access(i, b.id)).map((b) => esc(b.name)).join(", ");
// On Communications: how agents reach people outside Resonance.
function drawChannels() {
  const node = $("#channels");
  if (!node) return;
  const list = links.filter(isChannel);
  node.innerHTML = `<div class="row between"><h2>Reach people outside Resonance</h2><div class="row">${list.length ? btn("connections", "Choose who uses them", "link") : ""}<button type="button" data-link-edit="" data-kind="telegram">${icon("add")}Add channel</button></div></div>${
    list.map((i) => `<div class="setting"><div><h3>${esc(i.name)}</h3><p>${esc(covers(i))}. ${usersOf(i) ? "Used by " + usersOf(i) : "No agent uses it yet"}.${wayBack(i)}</p></div><button type="button" data-link-edit="${i.id}">Edit<span class="sr-only"> ${esc(i.name)}</span></button></div>`).join("") ||
    "<p>Let agents send you, or people you choose, a message by Telegram, Discord, Slack, email or a phone notification.</p>"
  }`;
}
// The short list in Settings. Who may use each one is on the page behind it.
function drawLinkRows() {
  const node = $("#set-links");
  if (!node) return;
  const users = (i) => bots.filter((b) => b.name && access(i, b.id)).map((b) => esc(b.name) + (single(i) ? "" : ` (${scopeOf(i, b.id).length} of ${i.allow.length})`)).join(", ");
  node.innerHTML = `<div class="row between"><h2 id="set-connections">Connections</h2><div class="row">${links.length ? btn("connections", "Choose who uses them", "link") : ""}<button type="button" data-link-edit="">${icon("add")}Add connection</button></div></div>${
    links.map((i) => `<div class="setting"><div><h3>${esc(i.name)}</h3><p>${esc(covers(i))}. ${users(i) ? "Used by " + users(i) : "No agent uses it yet"}.</p>${cloudNote(i)}${browserNote(i)}</div><div class="row">${isBrowser(i) && !i.browser.installed ? browserButton(i) : ""}${i.account && !i.account.signed ? cloudButton(i) : ""}<button type="button" data-link-edit="${i.id}">Edit<span class="sr-only"> ${esc(i.name)}</span></button></div></div>`).join("") ||
    "<p>Add your home, a tool server, your Google or Microsoft account or a web API once, then choose which agents may use it.</p>"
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
    `<div class="row between"><h1>Connections</h1><button type="button" class="primary" data-link-edit="">${icon("add")}Add connection</button></div><p>Set up a service once, then choose who may use it. This works the same on every engine.</p><div id="link-list"></div>`;
  drawConnections();
}
// The Tools tab on an agent's page.
function drawAgentLinks() {
  const b = bots.find((x) => x.id === current),
    given = links.filter((i) => access(i, b.id)),
    rest = links.filter((i) => !access(i, b.id));
  const row = (i) =>
    `<div class="setting"><div><h3>${esc(i.name)}</h3><p>${access(i, b.id) ? grantText(i, b.id) : esc(covers(i))}</p></div>${grantControls(i, b)}</div>`;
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
  if (!usesTools(slot) && atAddress(b)) {
    node.innerHTML = keyBox(b);
    return;
  }
  if (!usesTools(slot)) {
    node.innerHTML = `<div class="box"><h2>Tools</h2><p>${esc(runsOn(slot))} works by itself, with its own tools. It cannot use Resonance tools, connections or other agents. Set its tools where it runs.</p></div>`;
    return;
  }
  node.innerHTML = `<div id="agent-access"></div><div class="settings panels"><div class="box"><div class="row between"><h2>Connections</h2><div class="row">${btn("connections", "Manage all", "", "plain")}<button type="button" data-link-edit="" data-for-agent="${slot}">${icon("add")}Add connection</button></div></div><p>Choose exactly what ${esc(b.name)} may use. Changes apply from the next message.</p><div id="agent-links"></div></div>
 <div class="box"><h2>Other agents</h2><p>${esc(b.name)} can message the agents you choose.</p>${btn("comms", "Choose who it can message")}</div>
 ${atAddress(b) ? keyBox(b) : engine === "outside" ? `<div class="box"><h2>Its own tools</h2><p>${esc(runsOn(slot))} also has tools of its own, such as running commands. Set those on that machine. When it asks before using one, the question appears here and under Approvals.</p></div>` : hasAccount(engine) ? `<div class="box"><h2>Its own tools</h2><p>${engineTitle(engine)} can also write files and run commands in its own sealed container, which cannot reach your files. Questions appear in its chat and under Approvals.</p>${trustChoice(b)}</div>` : own ? `<div class="box"><h2>${engineTitle(engine)}'s own panel</h2><p>Chat apps, search providers and anything not listed above are set up in its own panel. Tools you turn on there act without Resonance approvals.</p><button type="button" class="panel-open" data-panel="${slot}">${icon("tune")}${engineTitle(engine)} settings</button></div>` : ""}</div>`;
  drawAgentLinks();
  await renderAccess($("#agent-access"), slot, engine);
}
// Choose what one agent may use on one connection. Nothing is ticked for a new grant.
function grantEditor(id, slot) {
  const item = links.find((x) => x.id === id),
    b = bots.find((x) => x.id === slot);
  if (!item || !b) return notice("This connection or agent is no longer there");
  const now = access(item, slot),
    pick = !single(item);
  modal.innerHTML = `<form id="grant-form" data-key="${id},${slot}"><div class="row between"><h2>${esc(b.name)} and ${esc(item.name)}</h2>${btn("close", "Cancel", "", "plain")}</div>
 ${pick ? `<fieldset class="scope"><legend>What may ${esc(b.name)} use?</legend><div class="picker"></div>${item.kind === "ha" && !item.write ? "<small>This connection is read only, so agents can check these devices but not switch them.</small>" : ""}</fieldset>` : `<p>${isChannel(item) ? "It can send messages to this one place." : `${esc(item.method)} ${esc(item.url)}`}</p>${item.description ? `<p>${esc(item.description)}</p>` : ""}`}
 <fieldset class="scope"><legend>When it wants to use ${pick ? "one" : "it"}</legend><div class="choices"><label class="check"><input type="radio" name="policy" value="ask" ${now === "allow" ? "" : "checked"}><span>Ask me each time<small>${isBrowser(item) ? "Only before it clicks or types. Your yes covers that site for an hour. Looking at pages never asks." : "It waits in Approvals until you decide."}</small></span></label><label class="check"><input type="radio" name="policy" value="allow" ${now === "allow" ? "checked" : ""}><span>Allowed<small>${isBrowser(item) ? "It still asks before a step that looks final, such as buying, sending or deleting." : "It acts on its own, including during scheduled work."}</small></span></label></div></fieldset>
 <div class="row finish"><button class="primary">${now ? "Save changes" : "Give access"}</button>${now ? `<button type="button" class="plain" data-revoke>Remove access</button>` : ""}</div></form>`;
  const f = $("#grant-form");
  f.item = item;
  f.chosen = new Set(now ? scopeOf(item, slot) : []);
  if (pick) {
    const box = picker(f.querySelector(".picker"), { chosen: f.chosen });
    const show = () => box.show(sorted(item.allow, catalog[item.id]));
    show();
    if (!catalog[item.id] && item.kind !== "email")
      listThings(item)
        .then(() => f.isConnected && show())
        .catch(() => {}); // offline: the plain names still work
  }
  if (!modal.open) modal.showModal();
}
// Ids with their names and groups. Ones the service no longer lists stay visible at the end.
function sorted(ids, list = [], all = false) {
  const seen = new Set(list.map((o) => o.id)),
    want = new Set(ids);
  return [
    ...list.filter((o) => all || want.has(o.id)),
    ...ids.filter((x) => !seen.has(x)).map((x) => ({ id: x, name: x, group: list.length ? "No longer offered" : "" })),
  ];
}
// The library stores ids only, so the service is asked for the rest.
async function listThings({ id, kind, url, token }) {
  catalog[id] = await api("connections", { action: "discover", id, kind, url, token });
}
// Agents keep their own list, so what was just added to a connection reaches none of them yet.
const lacking = (item, fresh) => bots.filter((b) => b.name && access(item, b.id) && fresh.some((x) => !scopeOf(item, b.id).includes(x)));
function shareForm(item, fresh) {
  const n = fresh.length;
  modal.classList.remove("wide", "full"); // a short question after a wide list
  modal.innerHTML = `<form id="share-form"><div class="row between"><h2>Who gets the ${n > 1 ? n + " " : ""}new ${things(item, n)}?</h2></div><p>${esc(item.name)} is saved. Agents only get what you give them, so tick who should have the new ${things(item, n)}.</p>
 ${lacking(item, fresh).map((b) => `<label class="check"><input type="checkbox" name="agent" value="${b.id}"><span>${esc(b.name)}<small>${access(item, b.id) === "allow" ? "Uses this connection without asking you" : "Asks you each time"}</small></span></label>`).join("")}
 <div class="row finish"><button class="primary">Give access</button>${btn("close", "Not now", "", "plain")}</div></form>`;
  Object.assign($("#share-form"), { item, fresh });
}
async function assign(key, change) {
  const [id, slot] = key.split(",");
  links = await api("connections", { action: "assign", id, slot, ...change });
}
function linkEditor(id, slot, kind = "ha") {
  const i = links.find((x) => x.id === id) || {
    kind,
    allow: [],
    agents: {},
    method: "GET",
  };
  const mail = i.kind === "email" && i.url ? new URL(i.url.replace("smtp:", "http:")) : null;
  const port = mail ? i.url.match(/:(\d+)$/)?.[1] : ""; // URL() drops port 80
  const option = (k) => `<option value="${k}" ${k === i.kind ? "selected" : ""}>${kinds[k][0]}</option>`;
  modal.innerHTML = `<form id="link-form" data-id="${i.id || ""}" data-slot-next="${slot || ""}"><div class="row between"><h2>${i.id ? "Edit connection" : "Add connection"}</h2>${btn("close", "Cancel", "", "plain")}</div>
 <div class="split"><div><label>Type<select name="kind" ${i.id ? "disabled" : ""}><optgroup label="Tools and devices">${["ha", "mcp", "api", "browser"].map(option).join("")}</optgroup><optgroup label="Your accounts">${cloudKinds.map(option).join("")}</optgroup><optgroup label="Messages">${channels.map(option).join("")}</optgroup></select></label><p id="kind-help"></p>
 <label>Name<input name="name" maxlength="48" value="${esc(i.name)}"></label>
 <label data-for="ha mcp api ntfy">Address<input name="url" type="url" required value="${esc(mail ? "" : i.url)}"></label>
 <div data-for="email"><label>Mail server and port<input name="server" required placeholder="smtp.gmail.com:465" pattern="[A-Za-z0-9.\\-]+:[0-9]+" title="For example smtp.gmail.com:465" value="${esc(mail ? mail.hostname + ":" + port : "")}"></label><label>Your email address<input name="account" type="email" required autocomplete="off" value="${esc(mail ? decodeURIComponent(mail.username) : "")}"></label></div>
 ${cloudFields(i)}<div data-for="ha mcp api telegram discord slack ntfy email"><label><span id="token-label"></span><input name="token" type="password" autocomplete="off" value="${esc(i.token)}"></label>
 <small id="token-help"></small></div>
 <div data-for="mcp"><label class="check"><input type="checkbox" name="login" ${i.login ? "checked" : ""}><span>Sign in with my account<small>For servers that open a page where you allow access, instead of giving you a token.</small></span></label>
 <details class="cloud-steps" ${i.account?.client ? "open" : ""}><summary>The server gave me a client ID</summary><label>Client ID<input name="client" autocomplete="off" spellcheck="false" value="${esc(i.account?.client || "")}"></label><label>Client secret, if there is one<input name="secret" type="password" autocomplete="off" value="${esc(i.account?.secret || "")}"></label></details></div>
 <div data-for="ha"><label class="check"><input type="checkbox" name="write" ${i.write ? "checked" : ""}> Let agents turn chosen lights and switches on and off</label></div>
 <div data-for="api"><label>Method<select name="method"><option>GET</option><option ${i.method === "POST" ? "selected" : ""}>POST</option></select></label><label>What it does, and what to send<textarea name="description" maxlength="500">${esc(i.description)}</textarea></label></div></div>
 <div data-for="email"><label>People agents may write to, one address on each line<textarea name="people" rows="6" required spellcheck="false" placeholder="ann@example.com">${esc(i.kind === "email" ? i.allow.join("\n") : "")}</textarea></label></div>
 <div data-for="ha mcp telegram google microsoft workspace browser"><div class="row between"><h3 id="pick-title"></h3><button type="button" data-discover>Load list</button></div><div class="picker"></div><div data-for="telegram"><label>Who may write back to your agents<select name="listen"></select><small>Choose yourself. Anyone with that Telegram account can then give your agents tasks. Approvals still need you to open Resonance.</small></label></div></div></div>
 <div class="row finish"><button class="primary">${i.id ? "Save changes" : "Add connection"}</button></div></form>`;
  const f = $("#link-form"),
    chosen = new Set(i.allow);
  f.chosen = chosen;
  f.elements.kind.onchange = () => {
    const k = f.elements.kind.value;
    $("#kind-help").textContent = kinds[k][1];
    f.elements.url.placeholder = kinds[k][2] || "";
    f.elements.name.placeholder = kinds[k][0];
    $("#pick-title").textContent =
      k === "ha" ? "Devices you may give to agents" : k === "telegram" ? "People agents may write to" : cloudKinds.includes(k) || k === "browser" ? "What agents may do" : "Tools you may give to agents";
    const [label, help] = keyHelp[k] || ["Access token", "Leave empty if the service does not need one."];
    $("#token-label").textContent = label;
    $("#token-help").textContent = help;
    cloudForm(f, k);
    f.elements.token.required = ["telegram", "discord", "slack", "email"].includes(k);
    for (const el of f.querySelectorAll("[data-for]")) {
      el.hidden = !el.dataset.for.split(" ").includes(k);
      // A hidden required box would silently stop the form from saving.
      for (const input of el.querySelectorAll("input[required], textarea[required], [data-was]")) {
        input.dataset.was = "1";
        input.required = !el.hidden;
      }
    }
  };
  f.box = picker(f.querySelector(".picker"), { chosen, empty: "Fill in the boxes, then load the list." });
  // Only a person who is ticked above can write back, and never a group.
  const writers = () => {
    const pick = f.elements.listen,
      now = pick.options.length ? pick.value : i.listen || "";
    pick.innerHTML = `<option value="">Nobody</option>${[...chosen].filter((p) => /<\d+>$/.test(p)).map((p) => `<option value="${esc(p)}" ${p === now ? "selected" : ""}>${esc(p.split(" <")[0])}</option>`).join("")}`;
  };
  writers();
  f.querySelector(".picker").addEventListener("change", writers);
  f.querySelector(".picker").addEventListener("click", () => setTimeout(writers));
  f.elements.kind.onchange();
  f.box.show(sorted(i.allow, catalog[i.id]));
  if (!modal.open) modal.showModal();
  // A saved connection can list its things straight away.
  if (i.id && !single(i) && i.kind !== "email" && !catalog[i.id])
    listThings(i)
      .then(() => f.isConnected && !f.loaded && f.box.show(sorted([...chosen], catalog[i.id], true)))
      .catch(() => {});
  else if (catalog[i.id]) f.box.show(sorted([...chosen], catalog[i.id], true));
}
function linkBody(f, action) {
  const v = f.elements;
  return {
    action,
    id: f.dataset.id || undefined,
    kind: v.kind.value,
    name: v.name.value,
    url: v.kind.value === "email" ? `smtp://${encodeURIComponent(v.account.value.trim())}@${v.server.value.trim()}` : v.url.value,
    token: v.token.value,
    app: v.app.value,
    extra: v.extra.value,
    login: v.kind.value === "mcp" && v.login.checked,
    client: v.client.value,
    secret: v.secret.value,
    allow: single({ kind: v.kind.value }) ? [] : v.kind.value === "email" ? v.people.value.split("\n") : [...f.chosen],
    write: v.kind.value === "ha" && v.write.checked,
    method: v.method.value,
    listen: v.kind.value === "telegram" ? v.listen.value : "",
    description: v.description.value,
  };
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest(
    "[data-link-test],[data-link-edit],[data-link-drop],[data-discover],[data-scope],[data-revoke]",
  );
  if (!b) return;
  try {
    if ("discover" in b.dataset) {
      const f = $("#link-form");
      if (!f.elements.url.reportValidity() || !f.elements.token.reportValidity()) return;
      b.disabled = true;
      b.textContent = "Loading";
      const list = await api("connections", linkBody(f, "discover"));
      f.loaded = true;
      f.box.show(sorted([...f.chosen], list, true));
      if (!list.length && f.elements.kind.value === "telegram") notice("Nobody has written to this bot yet. Send it a message, then load the list again.");
    } else if ("linkTest" in b.dataset) {
      const item = links.find((x) => x.id === b.dataset.linkTest);
      b.disabled = true;
      await api("connections", { action: "test", id: item.id, to: item.allow[0] });
      notice("Test sent. Check that it arrived.");
    } else if ("scope" in b.dataset) grantEditor(...b.dataset.scope.split(","));
    else if ("revoke" in b.dataset) {
      const { key } = $("#grant-form").dataset;
      await assign(key, { policy: null });
      modal.close();
      redrawGrants(key);
      notice("Access removed");
    } else if ("linkEdit" in b.dataset)
      linkEditor(b.dataset.linkEdit, b.dataset.forAgent, b.dataset.kind);
    else {
      const item = links.find((x) => x.id === b.dataset.linkDrop);
      if (!confirm(`Remove ${item.name}? Agents lose access, and its token is deleted.`)) return;
      links = await api("connections", { action: "delete", id: item.id });
      redrawGrants();
    }
  } catch (err) {
    notice(err.message);
  } finally {
    if ("linkTest" in b.dataset) b.disabled = false;
    if ("discover" in b.dataset) {
      b.disabled = false;
      b.textContent = "Load list";
    }
  }
});
document.addEventListener("submit", async (e) => {
  const f = e.target;
  if (f.id === "share-form") {
    e.preventDefault();
    const to = [...f.querySelectorAll("[name=agent]:checked")].map((x) => x.value);
    if (!to.length) return notice("Tick at least one agent, or select Not now");
    const save = f.querySelector("button.primary");
    save.disabled = true;
    try {
      for (const slot of to) {
        const item = links.find((x) => x.id === f.item.id),
          want = new Set([...scopeOf(item, slot), ...f.fresh]);
        await assign(`${item.id},${slot}`, { policy: access(item, slot), scope: item.allow.filter((x) => want.has(x)) });
      }
      modal.close();
      notice("Access given");
    } catch (err) {
      notice(err.message);
      save.disabled = false;
    }
    redrawGrants();
    return;
  }
  if (f.id === "grant-form") {
    e.preventDefault();
    const pick = !single(f.item),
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
      slot = f.dataset.slotNext,
      had = links.find((x) => x.id === f.dataset.id)?.allow || [];
    links = await api("connections", linkBody(f, "save"));
    delete catalog[f.dataset.id];
    const made = links.find((x) => !before.has(x.id));
    redrawGrants();
    // Added from an agent's page: go straight on to what that agent may use.
    const kept = links.find((x) => x.id === f.dataset.id),
      fresh = kept ? kept.allow.filter((x) => !had.includes(x)) : [];
    if (made?.account || (kept?.login && !kept.account.signed)) {
      if (["settings", "comms"].includes(current)) await load("connections");
      await signIn((made || kept).id, slot);
    } else if (slot && (made || kept)) grantEditor((made || kept).id, slot);
    else if (fresh.length && lacking(kept, fresh).length) shareForm(kept, fresh);
    else if (made && isBrowser(made)) {
      modal.close();
      await load("connections");
      if (!made.browser.installed) notice("Saved. Now select Install browser.");
    } else {
      modal.close();
      // A new one is of no use until an agent has it.
      if (made && ["settings", "comms"].includes(current)) await load("connections");
    }
  } catch (err) {
    notice(err.message);
  }
});
