const $ = (s) => document.querySelector(s),
  app = $("#app"),
  modal = $("#modal");
const esc = (s) =>
  String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
const paths = {
  book: "M12 6c-2-1.500-5-2-9-2v14c4 0 7 .5 9 2c2-1.500 5-2 9-2V4c-4 0-7 .5-9 2v14",
  genesis: "M4 12a8 8 0 1 0 16 0a8 8 0 1 0-16 0M5 11C-9 31 33 3 20 5L17 6",
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  bot: "M4 7h16v13H4zM12 7V3M10 3h4M9 12v3M15 12v3M2 12v3M22 12v3",
  theme: "M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0M12 3v18M15 5v14M18 6v12",
  exit: "M10 4H4v16h6M10 12h12M17 7l5 5-5 5",
  check: "M5 12.5l4.5 4.5L19 7.5",
  bell: "M6 10a6 6 0 0 1 12 0v4l2 3H4l2-3zM10 20h4",
  minus: "M6 12h12",
  panelleft: "M4 4h16v16H4zM10 4v16",
  panelright: "M4 4h16v16H4zM14 4v16",
  add: "M12 4v16M4 12h16",
  stop: "M6 6h12v12H6z",
  down: "M12 4v16M5 13l7 7 7-7",
  page: "M6 3h8l5 5v13H6zM14 3v5h5M9 13h7M9 17h7",
  key: "M2 8a5 5 0 1 0 10 0a5 5 0 1 0-10 0M11 11l10 10M16 16l3-3M19 19l3-3",
  go: "M3 12h18M14 5l7 7-7 7",
  sky: "M12 2l2 8 8 2-8 2-2 8-2-8-8-2 8-2z",
  web: "M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0M3 12h18M12 3q-8 8 0 18q8-10 0-18",
  link: "M9 3v6M15 3v6M6 9h12v3a6 6 0 0 1-12 0zM12 18v3",
  smile: "M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18M8 14a4.5 4.5 0 0 0 8 0M9 9.5h.01M15 9.5h.01",
  grip: "M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01",
  tune: "M4 7h9M17 7h3M4 17h3M11 17h9M13 7a2 2 0 1 0 4 0a2 2 0 1 0-4 0M7 17a2 2 0 1 0 4 0a2 2 0 1 0-4 0",
  mail: "M3 5h13v9H9l-4 4v-4H3zM19 9h2v9h-2v3l-3-3h-5",
  mic: "M12 3a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM5 11a7 7 0 0 0 14 0M12 18v3",
  wave: "M3 10v4M7.5 6v12M12 3v18M16.5 7v10M21 10v4",
  folder: "M3 6h6l2 2h10v11H3z",
  up: "M12 19V5M6 11l6-6 6 6",
  spark: "M11 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2zM19 16v5M16.5 18.5h5",
  sound: "M4 9v6h4l5 4V5L8 9zM16.5 8.5a5 5 0 0 1 0 7M19 6a8.5 8.5 0 0 1 0 12",
  mute: "M4 9v6h4l5 4V5L8 9zM17 9l5 6M22 9l-5 6",
  chart: "M4 20V11M10 20V4M16 20v-7M21 20H3",
  cloud: "M7 18h10a4.5 4.5 0 0 0 .6-9A6 6 0 0 0 6 10.2 4 4 0 0 0 7 18z",
  home: "M3 11l9-8 9 8v10H3zM9 21v-7h6v7",
};
const icon = (k) =>
  `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="${paths[k]}"/></svg>`;
const brand = `<div class="brand">${icon("genesis")}Resonance</div>`;
const btn = (act, text, ico = "", cls = "") =>
  `<button type="button" class="${cls}" data-act="${act}">${ico ? icon(ico) : ""}${text}</button>`;
// Stop is always the same square. Its name is read aloud and shown on hover.
const stopButton = (attrs, name = "Stop") => `<button type="button" class="halt" title="${name}" aria-label="${name}" ${attrs}>${icon("stop")}</button>`;
// Shown in a chat while the reader is away from its end.
const latestButton = `<div class="latest"><button type="button" class="primary" hidden data-latest title="Newest message" aria-label="Newest message">${icon("down")}</button></div>`;
const glyph = (n) =>
  /web/i.test(n)
      ? "web"
      : /house|home/i.test(n)
        ? "home"
        : "bot";
let bots = [],
  profile = {},
  current = null,
  state,
  tab = "Chat",
  timer,
  noticeTimer;
document.body.classList.toggle("light", localStorage.theme === "light");
setDial("hue");
setDial("vivid");
showMotion();
function notice(text) {
  let out = $("#notice");
  (modal.open ? modal : document.body).append(out);
  out.textContent = text;
  out.hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => (out.hidden = true), 4500);
}
modal.onclose = () => {
  let out = $("#notice");
  if (out) document.body.append(out);
};
async function api(path, body) {
  let r = await fetch("/api/" + path, {
    method: body ? "POST" : "GET",
    headers:
      body instanceof FormData
        ? { "x-genesis": "1" }
        : { "x-genesis": "1", "Content-Type": "application/json" },
    body: body instanceof FormData ? body : JSON.stringify(body),
  });
  let value = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401 && path !== "login") login();
    throw Error(value.detail || "Request failed");
  }
  return value;
}
const request = (action, data = {}) => api(current + "/" + action, data);
function login() {
  clearInterval(timer);
  current = "login";
  profile = {};
  modal.close();
  showSide();
  app.innerHTML = `<form class="login" id="login">${brand}<h2>Welcome back</h2><p>Sign in to run your agents.</p>${passwordField("Owner password", "password", true)}
    <label>Stay signed in on this device<select name="duration">${durationOptions("session")}</select></label>
    <button class="primary">Sign in</button></form>`;
}
const status = (b) =>
  `<span class="tag ${b.pausing ? "pausing" : b.active ? "" : "paused"}">${b.pausing ? "Pausing" : b.away || isAway(b) ? "Offline" : b.busy ? "Working" : b.active ? "Running" : "Paused"}</span>`;
// While it is pausing, the same button calls the pause off.
const powerLabel = (b) => (b.pausing ? "Cancel pause" : b.active ? "Pause" : "Resume");
const powerAction = (b) => (b.active && !b.pausing ? "pause" : "resume");
const power = () =>
  `${state.busy && tab !== "Chat" ? stopButton('data-act="stop"', "Stop work") : ""}${btn("toggle", powerLabel(state))}${btn("edit", "Settings", "tune")}`;
// The open agent in the same shape as the agent list.
const shown = (id) => ({ ...state, id, title: state.config.title, pending: bots.find((b) => b.id === id)?.removals?.length || [...(state.requests || []), state.draft].some((r) => r && !r.ok) });
// Shows a new state without redrawing the page, so a half-written message stays.
async function follow(id = current) {
  const next = await request("state");
  if (id !== current) return;
  const changed =
    next.busy !== state.busy ||
    next.pausing !== state.pausing ||
    next.active !== state.active ||
    next.logs[0]?.id !== state.logs[0]?.id ||
    next.asks.length !== state.asks.length ||
    next.away !== state.away;
  state = next;
  $("#status").innerHTML = status(state);
  $(".agent-who .lamp").outerHTML = lamp(shown(id));
  paintLink(shown(id));
  if (!changed) return;
  if (id === teamState.overseer) [setups, bots] = await Promise.all([api("guided"), api("bots")]);
  if (id !== current) return;
  paintLink(shown(id));
  const focused = $("#power").contains(document.activeElement) && document.activeElement.dataset.act;
  $("#power").innerHTML = power();
  if (focused) $(`#power [data-act="${focused}"]`)?.focus();
  if (tab === "Chat") feed();
  else if (!["Memory", "Tools", "Communications"].includes(tab)) await panel();
}
// The address remembers the open page, so a refresh returns to it and Back works.
const agentId = (id) => /^\d+$/.test(id || "");
function place() {
  if (current === null) return "";
  if (agentId(current)) return `agent/${current}/${tab}`;
  if (current === "guided" && setupItem()) return ["guided", setupOpen, $("[data-setup-form]")?.dataset.setupForm].filter(Boolean).join("/");
  if (current === "handbook" && bookPage) return "handbook/" + encodeURIComponent(bookPage);
  return current;
}
function mark() {
  if (current === "login") return;
  const at = place(),
    now = location.hash.slice(1);
  if (at !== now) history[now || at ? "pushState" : "replaceState"](null, "", location.pathname + location.search + (at ? "#" + at : ""));
}
async function goTo(at) {
  let [page, one, two] = at.split("/");
  if (page === "agent" && one && !agentId(one)) one = bots.find((b) => b.name?.toLowerCase() === decodeURIComponent(one).toLowerCase())?.id; // as agents write it
  if (page === "agent" && agentId(one)) {
    tab = ["Chat", "Tools", "Memory", "Protocols", "Communications", "Activity"].includes(two) ? two : "Chat";
    return load(one);
  }
  if (page === "guided") {
    setupOpen = one || null;
    setupPage = two in setupPages ? two : null;
  }
  if (page === "handbook") bookPage = one ? decodeURIComponent(one) : "";
  const pages = ["settings", "templates", "approvals", "comms", "connections", "guided", "handbook", "endpoints", "insights", "machines", "control"];
  if (["updates", "backups"].includes(page)) {
    await load("settings");
    return setTimeout(() => $("#" + page)?.scrollIntoView({ block: "center" }), 400); // its boxes arrive one by one
  }
  return load(pages.includes(page) ? page : null);
}
// A page link is followed here, so that going back does not land on the link's own address again.
document.addEventListener("click", (e) => {
  const a = e.target.closest?.('a[href^="#"]');
  if (!a || e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault();
  goTo(a.hash.slice(1)).catch((err) => notice(err.message));
});
addEventListener("popstate", () => {
  if (current === "login") return;
  modal.close();
  goTo(location.hash.slice(1)).catch((e) => notice(e.message));
});
async function load(id = null) {
  clearInterval(timer);
  if (!profile.name) {
    profile = await api("profile");
    if (!profile.name) return editProfile(true);
    pushAgain().catch(() => {});
  }
  [bots,endpoints,templates,teamState,engineState,mail,release,outside]=await Promise.all(["bots","endpoints","templates","team","engines","comms?brief=1","updates","machines"].map(path=>api(path)));
  takeLook().catch(() => {});
  // A bookmarked agent may have been deleted since.
  if (agentId(id) && !bots.find((b) => b.id === id)?.name) id = null;
  current = id;
  if (!["guided", "handbook"].includes(id)) mark(); // those two mark their own page
  let active = bots.filter((b) => b.name),
    free = bots.find((b) => b.name === null);
  shell(id,active,free);
  if(id==="settings") return workspaceSettings();
  if(id==="templates") return renderLibrary();
  if(id==="approvals") return await approvals(active);
  if(id==="comms") return await renderComms();
  if(id==="connections") return await renderConnections();
  if(id==="guided") return await renderGuided();
  if(id==="handbook") return await renderHandbook();
  if(id==="insights") return await renderInsights();
  if(id==="machines") return await renderMachines();
  if(id==="control") return await renderControl();
  if (id === "endpoints") {
    drawEndpoints();
    await refreshEndpoints();
    if (current === "endpoints")
      timer = setInterval(() => {
        if (!modal.open && !document.hidden && !$("#discoveries")?.textContent)
          refreshEndpoints().catch((e) => notice(e.message));
      }, 30000);
    return;
  }
  if (id === null) {
    await renderHome();
    if(current===null) offerReconnect();
    return;
  }
  state = await request("state");
  if (id === teamState.overseer) setups = await api("guided");
  if (id !== current) return;
  $("section").innerHTML =
    `<div class="agent-bar"><div class="row between"><div class="agent-who">${lamp(shown(id))}<h1>${esc(state.config.name)}</h1>${teamMenu(shown(id))}${twin(id) ? `<small>Slot ${id}</small>` : ""}<span id="status">${status(state)}</span> <button type="button" class="plain" data-pick="${id}">Runs on ${esc(runsOn(id))}<span class="sr-only">, change engine</span></button>${["genesis","outside"].includes(state.config.engine)?"":hasAccount(state.config.engine)?`<button type="button" data-account="open" data-slot="${id}">${icon("tune")}${accountOf(id).account} account</button>`:`<button type="button" class="panel-open" data-panel="${id}">${icon("tune")}${engineTitle(state.config.engine)} settings</button>`}</div><div class="row" id="power">${power()}</div></div><nav>${["Chat", "Tools", "Memory", "Protocols", "Communications", "Activity"].map((t) => btn("tab:" + t, t, "", t === tab ? "selected" : "")).join("")}</nav></div><div id="engine-job" role="status"></div><div id="account" aria-live="polite"></div><div id="panel"></div>`;
  await panel();
  watchEngine(id);
  watchAccount(id);
  timer = setInterval(async () => {
    if (current !== id || modal.open) return;
    try {
      if (state.config.engine === "outside" || hasAccount(state.config.engine)) await checkPermits();
      if (tab === "Communications") await readLetters();
      let summary = await request("status");
      if (
        summary.busy === state.busy &&
        summary.revision === state.logs[0]?.id &&
        state.active === summary.active &&
        state.pausing === summary.pausing
      )
        return;
      await follow(id);
    } catch {}
  }, 3500);
}
const date = (t) => new Date(t * 1000).toLocaleString();
function setupFiles() {
  const input = $("#chat input"),
    list = $("#files"),
    zone = $("#panel");
  let files = [];
  // What it takes slides out while the file window is open.
  const attach = input.closest(".attach");
  input.addEventListener("click", () => attach.classList.add("open"));
  for (const done of ["change", "cancel", "blur"]) input.addEventListener(done, () => attach.classList.remove("open"));
  $("#chat").addEventListener("clearfiles", () => {
    files = [];
  });
  function render() {
    let data = new DataTransfer();
    list.replaceChildren();
    files.forEach((f, i) => {
      data.items.add(f);
      let chip = document.createElement("button");
      chip.type = "button";
      chip.textContent = f.name + " ×";
      chip.title = "Remove " + f.name;
      chip.onclick = () => {
        files.splice(i, 1);
        render();
      };
      list.append(chip);
    });
    input.files = data.files;
    if (files.length) {
      let info = document.createElement("small");
      info.textContent =
        "Tools off · 6 files / 50 MB total. Video uses sampled frames without sound. Large documents are excerpted.";
      list.append(info);
    }
  }
  function add(incoming) {
    let next = files.concat([...incoming]);
    if (next.length > 6 || next.reduce((n, f) => n + f.size, 0) > 50000000)
      notice("Choose up to six files totaling 50 MB.");
    else files = next;
    render();
  }
  input.onchange = () => add(input.files);
  zone.ondragover = (e) => e.preventDefault();
  zone.ondrop = (e) => {
    e.preventDefault();
    add(e.dataTransfer.files);
  };
  $("#chat textarea").onpaste = (e) => {
    if (e.clipboardData.files.length) {
      e.preventDefault();
      add(e.clipboardData.files);
    }
  };
}
// Agents write light Markdown. The text is escaped first, so this only adds emphasis.
// They may link to pages of this app, and to nothing else.
const inApp = /^(overview|approvals|comms|insights|guided|templates|handbook|settings|connections|machines|endpoints|control|updates|backups|agent\/.+)$/;
const styled = (text) =>
  esc(text)
    .replace(/^#{1,4} +(.+)$/gm, "<strong>$1</strong>")
    .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[\s(])\*([^*\s][^*\n]*)\*(?=$|[\s.,;:!?)])/gm, "$1<em>$2</em>")
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(/\[([^\]\n]{1,80})\]\(#([a-z]+(?:\/[^)\n"]{1,80})?)\)/g, (all, name, to) => (inApp.test(to) ? `<a href="#${to}">${name}</a>` : name))
    .replace(/^( *)[-*] +/gm, "$1• ");
const bubble = (m, name, slot, color = slot, chat = name) =>
  `<div class="bubble ${m.role}"><small>${m.role === "user" ? esc(m.sender || profile.name || "Owner") : `<strong class="own-name" ${tinted(color)}>${esc(name)}</strong>${m.sender ? " " + esc(m.sender) : ""}`} · ${date(m.t)}</small>${m.role === "assistant" && m.id ? `<button type="button" class="plain read" data-voice="read:${m.id}" data-slot="${slot}" title="Read aloud" aria-label="Read aloud">${icon("sound")}</button>` : ""}${reactPicker(m, slot)}<br>${m.image ? `<img alt="Observation" src="${esc(m.image)}">` : ""}${pictureRow(slot, m.pictures)}${m.role === "user" ? cameWith(m.text) : styled(m.text)}${docRow(slot, m.documents)}${m.choices?.length ? `<div class="choose" role="group" aria-label="Answers">${m.choices.map((c) => `<button type="button" data-choose="${slot}">${esc(c)}</button>`).join("")}<small>Or type something else.</small></div>` : ""}${reactionRow(m, slot, chat)}</div>`;
// A clicked answer is sent like any message.
document.addEventListener("click", async (e) => {
  const button = e.target.closest("[data-choose]");
  if (!button) return;
  const all = [...button.parentElement.querySelectorAll("button")];
  for (const b of all) b.disabled = true;
  try {
    // Beside the setup, the overseer needs to know which page and draft the answer is about.
    if (talkBox?.contains(button)) return await sendTalk(button.textContent, $("[data-setup-form]"));
    await api(button.dataset.choose + "/chat", { text: button.textContent, mode: "chat" });
    if (current === button.dataset.choose) await follow();
    if (side.slot === button.dataset.choose) await readSide();
  } catch (err) {
    for (const b of all) b.disabled = false;
    notice(err.message);
  }
});
// Pages of older messages, kept while this agent stays open.
let older = { slot: null, rows: [], end: false };
function feed() {
  const node = $("#feed");
  if (older.slot !== current) older = { slot: current, rows: [], end: false };
  const first = state.messages[0]?.id,
    past = older.rows.filter((m) => first === undefined || m.id < first),
    // Chats from before have negative numbers, and only follow the messages they were read with.
    gap = past.length && (past.at(-1).id < 0 ? state.messages.length >= 40 && older.first !== first : past.at(-1).id !== first - 1);
  if (gap) older = { slot: current, rows: [], end: false }; // new messages moved on: read back again
  node.innerHTML =
    ((state.messages.length >= 40 || state.imported) && !older.end ? '<button type="button" class="plain earlier" data-act="earlier">Show earlier messages</button>' : "") +
    conversation([...(gap ? [] : past), ...state.messages], state.config.name, current, chatStart) + (state.busy ? `<p role="status">${state.pausing ? "Finishing the current step, then pausing. Stop ends it now." : "Working…"}</p>` : "") +
    (state.asks.length ? `<div class="asks">${state.asks.map((a) => `<div><small>${state.away ? "Waits for " + esc(state.away) : "Read next"}</small><span>${esc(a.text)}</span><button type="button" class="plain" data-act="unask:${a.id}" aria-label="Remove this message">×</button></div>`).join("")}</div>` : "") ||
    '<div class="empty"><h2>Start a conversation</h2><p>Ask a question, paste an image or drop files here.</p></div>';
  showPictures(node);
  showDrawings(node);
  answered();
  roomReview();
  const send = $("#send"),
    stop = $("#stop"),
    focused = [send, stop].includes(document.activeElement);
  send.disabled = !state.active;
  send.textContent = state.busy ? "Send next" : "Send";
  stop.hidden = !state.busy;
  if (focused && stop.hidden && document.activeElement !== send) send.focus();
  $("#chat textarea").placeholder = state.active
    ? "Message " + state.config.name + "…"
    : "Resume this agent to chat";
}
async function panel() {
  let p = $("#panel"),
    c = state.config;
  if (tab === "Chat") {
    p.innerHTML = `<div class="stream" tabindex="0" role="region" aria-label="Messages"><div id="feed"></div><div id="review"></div>${latestButton}</div><form id="chat" class="box composer"><label class="attach" title="Attach files">${icon("add")}<span class="sr-only">Attach files</span><small aria-hidden="true">Pictures, video, documents &amp; data</small><input type="file" class="sr-only" multiple></label><textarea aria-label="Message" placeholder="${state.active ? "Message " + esc(c.name) + "…" : "Resume this agent to chat"}" rows="1"></textarea><select aria-label="Conversation mode" name="mode"><option value="chat">Chat</option><option value="draft">Draft instructions</option><option value="manage">Manage protocols</option></select>${voiceButtons()}<button id="send" class="primary">Send</button>${stopButton('id="stop" data-act="stop" hidden')}<div id="files"></div></form>`;
    setupFiles();
    $("#chat textarea").value = drafts.of(current);
    feed();
    if (state.imported && state.messages.length < 10 && !older.rows.length) $("#feed .earlier").click(); // the chat goes on where it was left elsewhere
  } else if (tab === "Tools") await toolsPanel(p);
  else if (tab === "Communications") await lettersPanel(p, current);
  else if (tab === "Activity")
    p.innerHTML = timelineView(state.logs, current, state.busy);
  else if(tab==="Protocols") {
    p.innerHTML=protocolPanel()+`<div id="wakeups"></div>`;
    loadWakeups(current).catch((err) => notice(err.message));
  }
  else {
    let facts = await request("graph");
    if (tab !== "Memory") return;
    let names = [...new Set(facts.slice(0, 10).flatMap(([a, b, c]) => [a, c]))];
    let point = (n) => {
      let t = (2 * Math.PI * names.indexOf(n)) / names.length;
      return [300 + 210 * Math.cos(t), 145 + 115 * Math.sin(t)];
    };
    p.innerHTML = `<div class="box"><h2>Memory graph</h2><p>The ten latest facts, and everything recalled below.</p>${
      names.length
        ? `<svg class="graph" viewBox="0 0 600 290">${facts
            .slice(0, 10)
            .map(
              ([a, b, c]) =>
                `<path d="M${point(a)} L${point(c)}" stroke="var(--accent)" fill="none"><title>${esc(b)}</title></path>`,
            )
            .join(
              "",
            )}${names.map((n) => `<g transform="translate(${point(n)})"><circle r="7" fill="var(--green)"/><text text-anchor="middle" y="22" fill="currentColor" font-size="12">${esc(n.slice(0, 20))}</text></g>`).join("")}</svg>`
        : ""
    }<form id="fact"><div class="grid">${["Subject", "Relationship", "Object"].map((n) => `<input aria-label="${n}" placeholder="${n}" required maxlength="150">`).join("")}</div><button>Add fact</button></form>${factList(facts)}<div id="past"></div></div><div class="box" id="past-chats"></div><div class="box" id="documents" hidden></div><div class="box" id="gallery" hidden></div>${notePanel()}`;
    const slot = current;
    await Promise.all([loadPast(slot), drawPast(slot), loadDocuments(slot), loadGallery(slot)]);
  }
}

const engineTitle = (n) =>
  engineState.catalog.find((e) => e.id === n)?.title || (n === "outside" ? "an outside agent" : n?.includes(":") ? offerOf(n)?.title || "an outside agent" : "Resonance");
// The agent whose settings window is open. It opens over any page, so this is
// not always the agent on screen.
let configured = null;
function configure(edit,selected=null,who={...state,id:current}) {
  configured = edit ? who : null;
  let free = bots.filter((x) => x.name === null),
    local = free.find((x) => !x.gateway) || free[0];
  if(!edit&&!local)return makeRoom();
  let b = edit ? bots.find((x) => x.id === who.id) : local,
    c = edit ? who.config : {};
  modal.innerHTML = `<form id="config" class="wide-form" data-id="${b.id}"><div class="row between"><h2>${edit ? "Configure " + esc(c.name) : "Deploy agent"}</h2>${btn("close", "Cancel", "", "plain")}</div>
 <div class="form-columns"><div>
 ${edit ? "" : `<label>Template<select id="template">${templateOptions(selected?.id)}</select></label>`}
 <label>Name<input name="botname" value="${esc(c.name)}" required maxlength="48"></label>
 <label>Title<input name="title" value="${esc(c.title || "")}" maxlength="40" placeholder="Optional, such as Research or Finance"></label>
 <label>Standing instructions<textarea name="prompt" maxlength="12000" rows="6" ${edit ? "required" : ""}>${esc(c.prompt)}</textarea><small>${edit ? "You review changes before they take effect." : "Optional. You can also work these out in chat."}</small></label>
 </div><div>
 <label>Engine<select id="engine" ${edit ? "disabled" : ""}>${(edit ? [c.engine || "genesis"] : engineList()).map((n) => `<option value="${n}">${engineTitle(n)}</option>`).join("")}</select><small id="enginehelp"></small></label>
 <label>Model<select name="endpoint">${options(b.id)}</select></label>
 <h3>Recurring task</h3>
 ${scheduleFields(c)}
 <label>Time zone<input name="zone" required value="${esc(c.timezone||Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC')}"></label>
 ${b.sky ? `<label class="check"><input type="checkbox" name="sky" ${c.sky ? "checked" : ""}><span>Scan the image folder every five seconds</span></label>` : ""}
 <h3>Personality and voice</h3>
 ${characterFields(c.persona, undefined, edit ? b.id : "")}
 </div></div>
 <div class="row between form-end">${edit ? `<div class="row">${btn("assign-tools", "Assign tools", "tune")}${btn("tpl-agent", "Save as template", "", "plain")}${btn("delete", "Delete agent", "", "plain danger")}</div>` : "<small>Choose tools after deployment, in the Tools tab.</small>"}<button class="primary">${edit ? "Save changes" : "Deploy agent"}</button></div></form>`;
  $("#config").addEventListener("input", e=>e.currentTarget.dataset.dirty="yes");
  const engine = $("#engine");
  engine.onchange = () => {
    let external = engine.value !== "genesis";
    let target = edit
      ? b
      : external
        ? free.find((x) => x.gateway === engine.value) || local
        : local;
    const install = !edit && external && target.gateway !== engine.value;
    $("#config").dataset.id = target.id;
    if (!edit) $("#config").elements.endpoint.innerHTML = options(target.id);
    // Its models come from the owner's own account, and are chosen there.
    $("#config").elements.endpoint.parentElement.hidden = hasAccount(engine.value);
    let sky = $('#config [name="sky"]');
    if (sky) {
      sky.disabled = external;
      sky.parentElement.hidden = external;
    }
    $("#enginehelp").textContent = external
      ? engineTitle(engine.value) +
        " handles chat and scheduled tasks, and can use your connections. It keeps its own memory." +
        (hasAccount(engine.value) ? ` You sign in to ${engineState.catalog.find((e) => e.id === engine.value).account} after it is installed, and messages to it go to ${engineState.catalog.find((e) => e.id === engine.value).maker}.` : "") +
        (install
          ? engineState.online
            ? " It installs after you deploy, and the agent runs on Resonance until then."
            : " It is not installed, and the Resonance helper is not running. The agent will start on Resonance."
          : "")
      : "Built in. Adds graph memory, file reviews and image monitoring.";
  };
  engine.onchange();
  if(!edit){
    $("#template").onchange=e=>applyTemplate($("#config"),templates.find(t=>t.id===e.target.value));
    if(selected)applyTemplate($("#config"),selected);
  }
  modal.showModal();
}
// Says exactly what goes, and needs the name typed, because it cannot be undone.
function deleteForm() {
  const slot = configured.id,
    c = configured.config,
    request = configured.request,
    own = c.engine && c.engine !== "genesis",
    lead = teamState.overseer === slot;
  modal.innerHTML = `<form id="delete-form"><h2>${request ? "Confirm again: delete" : "Delete"} ${esc(c.name)}?</h2>${twin(slot) ? `<p><strong>Another agent has the same name. This is the one in slot ${slot}, on ${engineTitle(c.engine)}.</strong></p>` : ""}<p>This cannot be undone. It removes:</p>
 <ul><li>Its chat, activity and instructions</li><li>Its memory${own ? `, including ${engineTitle(c.engine)}'s notes, skills, saved sign-ins and settings` : ""}</li><li>Its schedule and protocols</li><li>Its access to connections and other agents</li></ul>
 <p>Your connections, templates and other agents stay.${configured.busy ? " Its current work is stopped." : ""}${lead ? " It is your overseer, so choose another one afterwards." : ""}</p>
 <label>Type <strong>${esc(c.name)}</strong> to confirm<input name="confirm" required autocomplete="off" spellcheck="false"></label>
 <p class="warn" role="alert" hidden></p>
 <div class="row finish">${btn("close", "Keep agent")}<button class="danger solid" disabled>Delete agent</button></div></form>`;
  const f = $("#delete-form"),
    go = f.querySelector(".solid"),
    field = f.elements.confirm;
  field.oninput = () => (go.disabled = field.value.trim() !== c.name.trim());
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    e.stopPropagation();
    go.disabled = true;
    go.textContent = "Deleting";
    try {
      await api(slot + "/delete", { confirm: c.name, ...(request ? { request } : {}) });
      modal.close();
      await load();
      notice(c.name + " was deleted");
      followWipe(c.name);
    } catch (err) {
      go.disabled = false;
      go.textContent = "Delete agent";
      const warn = f.querySelector(".warn");
      warn.hidden = false;
      warn.textContent = err.message;
    }
  });
  if (!modal.open) modal.showModal();
  field.focus();
}
// The engine goes in the background. Only a problem is worth saying.
async function followWipe(name) {
  for (let n = 0; n < 60; n++) {
    try {
      engineState = await api("engines");
      if (!engineState.wiping) return;
      if (!engineState.pending) {
        if (engineState.failed) notice(engineState.message);
        return;
      }
    } catch {}
    await new Promise((r) => setTimeout(r, 3000));
  }
}
document.addEventListener("click", async (e) => {
  let button = e.target.closest("[data-act]");
  if (!button) return;
  let [act, arg] = button.dataset.act.split(":");
  try {
    if(["settings","templates","approvals","comms","connections","handbook","insights","machines","control"].includes(act))return await load(act);
    if(act==="assign-tools"){
      const f=$("#config");
      if(f.dataset.dirty
         && !confirm("Discard unsaved configuration changes and open Tools?"))return;
      modal.close();tab="Tools";return await load(configured.id)
    }
    if(act==="agentsettings")return configure(true,null,{...await api(arg+"/state",{}),id:arg})
    if(act.startsWith("room-"))return await roomAction(act,arg);
    if(act==="tpl-agent" && $("#config")?.dataset.dirty && !confirm("Discard unsaved changes and make a template from the saved settings?"))return;
    if(act.startsWith("tpl-"))return await templateAction(act,arg);
    if (act === "endpoints") return await load("endpoints");
    if (act.startsWith("ep-")) return await endpointAction(act, arg);
    if (act === "theme") {
      localStorage.theme = document.body.classList.toggle("light")
        ? "light"
        : "dark";
      keepLook();
    }
    if (act === "motion") {
      if (motion.limited) delete localStorage.motion;
      else localStorage.motion = "limited";
      showMotion();
      keepLook();
      $('[data-act="motion"]')?.focus();
    }
    if (act === "logout") {
      await api("logout", {});
      drafts.clear();
      history.replaceState(null, "", location.pathname);
      login();
    }
    if (act === "profile") return editProfile(false);
    if (act === "home") await load();
    if (act === "bot") {
      tab = "Chat";
      await load(arg);
    }
    if (act === "tab") {
      tab = arg;
      await load(current);
    }
    if (act === "toggle") {
      await request(powerAction(state));
      await follow();
    }
    if (act === "unask") {
      await request("unask", { id: arg });
      await follow();
      feed();
    }
    if (act === "earlier") {
      const slot = current,
        box = $(".stream"),
        height = box.scrollHeight,
        rows = await request("history", { before: older.rows[0]?.id ?? state.messages[0]?.id ?? 0 });
      if (slot !== current) return;
      older = { slot, rows: [...rows, ...older.rows], end: rows.length < 40, first: state.messages[0]?.id };
      feed();
      box.scrollTop += box.scrollHeight - height; // stay on the message being read
    }
    if (act === "stop") {
      e.target.closest("button").disabled = true;
      try {
        await request("stop");
        await follow();
      } finally {
        const stop = $("#stop");
        if (stop) stop.disabled = false;
      }
    }
    if (act === "delete") deleteForm();
    if (act === "new") {
      setupOpen = null;
      await load("guided");
    }
    if (act === "edit" || act === "quick") configure(act === "edit");
    if (act === "close") modal.close();
    if (act === "password") {
      modal.innerHTML = `<form id="password"><h2>Change password</h2><p>Use at least 14 characters. Saving signs out all sessions.</p>${passwordField("Current password", "current", true)}${passwordField("New password", "password")}${passwordField("Confirm new password", "confirm")}<div id="pw-hint" role="status"></div><div class="row between">${btn("close", "Cancel")}<button class="primary">Save password</button></div></form>`;
      $("#password").oninput = () => {
        let v = $("#password").elements,
          ok = v.password.value === v.confirm.value;
        $("#pw-hint").textContent = v.confirm.value
          ? ok
            ? "Passwords match"
            : "New passwords do not match"
          : "";
        v.confirm.setCustomValidity(ok ? "" : "New passwords do not match");
      };
      modal.showModal();
    }
  } catch (err) {
    notice(err.message);
  }
});
document.addEventListener("keydown", (e) => {
  if (e.target.matches("#chat textarea") && e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    if (!$("#send").disabled) $("#chat").requestSubmit();
  }
});
document.addEventListener("submit", async (e) => {
  e.preventDefault();
  let f = e.target;
  try {
    if (f.id === "session-form") {
      const button=f.querySelector("button");
      button.disabled=true;
      try{
        await api("session",{duration:f.elements.duration.value});
        await showSession();
        notice("Sign-in duration updated for this device");
      }finally{button.disabled=false}
      return;
    }
    if (f.id === "login") {
      await api("login", { password: f.elements.password.value, duration: f.elements.duration.value });
      await goTo(location.hash.slice(1)).catch(() => load());
    }
    if (f.id === "profile-form") {
      profile = await api("profile", Object.fromEntries(new FormData(f)));
      modal.close();
      return await load(f.dataset.setup ? null : "settings");
    }
    if (f.id === "password") {
      await api("password", Object.fromEntries(new FormData(f)));
      login();
    }
    if (f.id === "endpoint-form") {
      endpoints = await api("endpoints", formEndpoint("save"));
      modal.close();
      drawEndpoints();
      await refreshEndpoints();
    }
    if(f.id==="template-form")return await saveTemplate(f);
    if(f.id==="instructions")return await saveInstructions(f);
    if(f.id==="team")return await saveTeam(f);
    if (f.id === "config") {
      const wanted = $("#engine").value,
        // Only a new agent gets its engine afterwards. An existing one keeps the one it has.
        later =
          !configured &&
          wanted !== "genesis" &&
          bots.find((b) => b.id === f.dataset.id).gateway !== wanted;
      let d = {
        endpoint: f.elements.endpoint.value,
        engine: later ? "genesis" : wanted,
        name: f.botname.value.trim(),
        title: f.elements.title.value.trim(),
        room:true,seed:!!f.prompt.value.trim(),timezone:f.zone.value.trim(),prompt:f.prompt.value.trim()||"You are a helpful assistant.",
        ...scheduleValues(f),
        persona: f.elements.persona.value.trim(),
        sky: !f.sky?.disabled && !!f.sky?.checked,
      };
      await api(f.dataset.id + "/save", d);
      const sound = f.elements.voice.value.trim();
      if (sound !== (voice?.agents[f.dataset.id]?.voice || "")) voice = await api("voice/agent", { slot: f.dataset.id, voice: sound });
      modal.close();
      if (configured) {
        // Stay on the page and tab the owner was on.
        const review = d.prompt !== configured.config.prompt;
        if (current !== "guided") await load(current);
        return notice(review ? "Saved. Review the new instructions in its Chat" : "Changes saved");
      }
      tab = "Chat";
      if (later && engineState.online) await useEngine(f.dataset.id, wanted);
      else await load(f.dataset.id);
    }
    if (f.id === "fact") {
      await request("graph", { a: f[0].value, b: f[1].value, c: f[2].value });
      await panel();
    }
    if (f.id === "chat") {
      let input = f.querySelector("input"),
        text = f.querySelector("textarea").value.trim();
      if (!input.files.length && !text) return;
      let target = current;
      if (input.files.length && state.busy) return notice("Files can be sent when the current work is done.");
      if (input.files.length) {
        if(f.elements.mode.value!=="chat")return notice("Switch to Chat to send attachments.");
        let data = new FormData();
        data.append("text", text);
        for (let file of input.files) data.append("files", file);
        let send = f.querySelector("#send");
        send.disabled = true;
        send.textContent = "Reading…";
        try {
          await request("upload", data);
          drafts.sent(target, text);
        } finally {
          send.disabled = false;
          send.textContent = "Send";
        }
      } else {
        await request("chat", { text, mode: f.elements.mode.value });
        drafts.sent(target, text);
        // Anything typed since stays.
        const box = f.isConnected && f.querySelector("textarea");
        if (box && box.value.trim() !== text) {
          state = await request("state");
          return feed();
        }
      }
      if (current !== target || !f.isConnected) return;
      $("#files").replaceChildren();
      f.dispatchEvent(new Event("clearfiles"));
      f.reset();
      state = await request("state");
      feed();
    }
  } catch (err) {
    notice(err.message);
  }
});
async function boot() {
  const result = await fetch("/signed-in", {cache:"no-store"});
  if (result.ok && (await result.json()) === true) return goTo(location.hash.slice(1)).catch(() => load());
  login();
}
boot().catch(err=>{ login(); notice(err.message); });
