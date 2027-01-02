// Guided setup: one new agent, one page at a time. The server keeps the draft,
// so leaving and coming back continues where the owner stopped.
let setups = { drafts: [], tools: {}, pages: [], lead: null },
  setupOpen = null, // which draft is on screen
  setupPage = null; // null shows the first page that is not confirmed yet
const setupPages = {
  role: ["Role", "Who it is and what it should do."],
  personality: ["Personality", "How it talks and sounds."],
  engine: ["Engine", "What it runs on, and which model answers."],
  internet: ["Internet", "Whether it can look things up."],
  tools: ["Tools", "What it can do by itself."],
  connections: ["Connections", "Your devices, services and tool servers."],
  contacts: ["Other agents", "Who it can message, and who can message it."],
  schedule: ["Schedule", "Whether it works without being asked."],
  review: ["Create", "Check everything once more."],
};
const setupItem = () => setups.drafts.find((d) => d.id === setupOpen);
const setupNext = (d) => setups.pages.find((p) => !d.confirmed.includes(p)) || "review";

async function renderGuided() {
  [setups, links] = await Promise.all([api("guided"), api("connections")]);
  if (current !== "guided") return;
  await readTalk();
  if (current !== "guided") return;
  drawGuided();
  clearInterval(timer);
  timer = setInterval(followTalk, 2000);
}
let setupDrawn = ""; // the page's values when it was drawn, to tell whether the owner typed since
const setupNow = () => JSON.stringify(setupValues($("[data-setup-form]") || { dataset: {} }) || null);
function drawGuided() {
  const d = setupItem();
  if (!d) drawSetupStart();
  else if (d.state === "draft") drawSetupPage(d);
  else drawSetupProgress(d);
  setupDrawn = setupNow();
  placeTalk();
  mark();
}

// The overseer's chat beside the setup. The panel is one element that moves
// along when the page is redrawn, so a half-written message stays.
let talk = { slot: null, messages: [], busy: false, revision: null, asked: false },
  talkBox = null;
const talkLead = () => (setups.lead?.ready ? setups.lead : null);
async function readTalk() {
  const lead = talkLead();
  if (!lead) return;
  const s = await api(lead.slot + "/state", {});
  if (talk.slot !== lead.slot) talkBox = null;
  talk = { ...talk, slot: lead.slot, messages: s.messages, busy: s.busy, revision: s.logs[0]?.id, asked: talk.asked || s.busy };
}
function placeTalk() {
  const lead = talkLead(),
    guide = $(".guide");
  if (!guide) return;
  if (!lead) {
    if (setupItem()?.state === "draft")
      guide.querySelector("h1").parentElement.insertAdjacentHTML("afterend", `<p class="setup-hint">${setups.lead ? `Resume ${esc(setups.lead.name)} and approve its instructions to talk to it while you do this.` : "Choose an overseer to talk to it while you do this."} ${setups.lead ? btn("bot:" + setups.lead.slot, "Open " + esc(setups.lead.name), "", "plain inline") : btn("settings", "Open Settings", "", "plain inline")}</p>`);
    return;
  }
  if (!setupItem() && !talk.asked) return;
  if (!talkBox) {
    talkBox = document.createElement("div");
    talkBox.className = "box talk";
    talkBox.role = "complementary";
    talkBox.ariaLabel = "Chat with " + lead.name;
    talkBox.innerHTML = `<div class="row between"><h2>${esc(lead.name)}</h2>${btn("bot:" + lead.slot, "Full chat", "", "plain")}</div><div class="talk-feed" tabindex="0" role="region" aria-label="Messages"><div data-talk-feed aria-live="polite"></div>${latestButton}</div>
 <form data-setup-talk><textarea name="text" required rows="2" maxlength="8000" aria-label="Message ${esc(lead.name)}" placeholder="Ask anything, or say what to change"></textarea><button class="primary">Send</button>${stopButton("data-talk-stop hidden")}</form>`;
  }
  const split = document.createElement("div");
  split.className = "setup-split";
  guide.replaceWith(split);
  split.append(guide, talkBox);
  drawTalk();
}
function drawTalk() {
  const lead = talkLead();
  if (!talkBox || !lead) return;
  talkBox.querySelector("[data-talk-feed]").innerHTML =
    conversation(talk.messages, lead.name, lead.slot) +
    (talk.busy ? `<p role="status">Working…</p>` : "") ||
    `<p>${esc(lead.name)} sees the page you are on. It can explain the choices and fill in or change any page. You still confirm each one.</p>`;
  showPictures(talkBox);
  showDrawings(talkBox);
  talkBox.querySelector("form .primary").hidden = talk.busy;
  talkBox.querySelector("[data-talk-stop]").hidden = !talk.busy;
}
async function followTalk() {
  const lead = talkLead();
  if (current !== "guided" || !lead || document.hidden || modal.open || !talkBox?.isConnected) return;
  try {
    const s = await api(lead.slot + "/status", {});
    if (s.busy === talk.busy && s.revision === talk.revision) return;
    const [next] = await Promise.all([api("guided"), readTalk()]);
    if (current !== "guided") return;
    drawTalk();
    takeSetups(next, lead.name);
  } catch {} // it may be restarting. The next round tries again
}
const setupParts = {
  role: ["name", "instructions"], engine: ["engine", "endpoint"], internet: ["fetch", "search"], tools: ["tools"],
  connections: ["connections"], contacts: ["contacts"], schedule: ["interval", "at", "task", "timezone"],
};
// Shows what the overseer changed, but never over something the owner is typing.
function takeSetups(next, who) {
  const before = setupItem(),
    known = setups.drafts.map((d) => d.id);
  setups = next;
  const d = setupItem();
  if (!before) {
    const fresh = talk.asked && next.drafts.find((x) => x.source === talk.slot && x.state === "draft" && !known.includes(x.id));
    if (!fresh) return;
    setupOpen = fresh.id;
    setupPage = null;
    return setupTop();
  }
  if (!d) return drawGuided();
  if (d.state !== "draft") return;
  const changed = Object.keys(setupParts).filter((p) => setupParts[p].some((k) => JSON.stringify(d.plan[k]) !== JSON.stringify(before.plan[k])));
  if (!changed.length && JSON.stringify([d.notes, d.confirmed]) === JSON.stringify([before.notes, before.confirmed])) return;
  const form = $("[data-setup-form]"),
    page = form.dataset.setupForm;
  if (setupNow() !== setupDrawn && changed.includes(page)) {
    form.querySelector("[data-setup-theirs]")?.remove();
    return form.querySelector(".setup-fields").insertAdjacentHTML("beforebegin", `<div class="why" data-setup-theirs role="status"><strong>${esc(who)} changed this page while you were typing</strong><button type="button" data-setup-take>Use its version</button></div>`);
  }
  const typed = changed.includes(page) || setupNow() === setupDrawn ? null : form.querySelector(".setup-fields"),
    drawn = setupDrawn,
    key = form.elements.key?.value;
  setupPage = page;
  drawGuided();
  const now = $("[data-setup-form]");
  if (typed && now.dataset.setupForm === page) {
    now.querySelector(".setup-fields").replaceWith(typed);
    setupDrawn = drawn;
  } else if (key && now.elements.key) now.elements.key.value = key;
  if (changed.length) notice(`${who} changed ${changed.map((p) => setupPages[p][0]).join(", ")}`);
}
async function sendTalk(text, form) {
  const page = form?.dataset.setupForm,
    values = page && page !== "review" ? setupValues(form) : null;
  if (values) delete values.key; // never part of a chat
  const d = await api("guided", { action: "ask", text, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone, ...(setupItem() ? { id: setupOpen, page, values } : {}) });
  talk.asked = true;
  talk.busy = true;
  if (d.id) {
    setups.drafts = setups.drafts.map((x) => (x.id === d.id ? d : x));
    // What was typed is kept now, unless it could not be used yet.
    if (!page || setupParts[page]?.every((k) => values[k] === undefined || JSON.stringify(values[k]) === JSON.stringify(d.plan[k]))) setupDrawn = setupNow();
  }
  await readTalk();
  if (current === "guided") talkBox?.isConnected ? drawTalk() : drawGuided();
}

const setupEngines = () => [{ id: "genesis", title: "Resonance", about: "Built in. The only engine with graph memory and file reviews." }, ...engineState.catalog];
// One button for each kind of agent, here or on another machine. It starts the pages with that engine chosen.
function deployTile(id, title, about, ready = true) {
  return `<div class="deploy"><h3>${esc(title)}</h3><p>${about}</p><button type="button" data-setup-start="${esc(id)}" ${ready ? "" : "disabled"}>Deploy ${esc(title)}</button></div>`;
}
// Where its thinking happens: on the owner's own machines, or somewhere else.
function thinksOn(engine) {
  if (hasAccount(engine)) return " <small>Cloud.</small>";
  const first = endpoints.endpoints.find((e) => e.enabled);
  return first ? ` <small>${first.where === "an outside service" ? "Cloud" : "Local"}, answers come from ${esc(first.name)}.</small>` : "";
}
const deployTiles = () =>
  setupEngines().map((e) => deployTile(e.id, e.title, esc(e.about) + thinksOn(e.id) + (e.size ? ` <small>First one downloads about ${esc(e.size)}.</small>` : ""), e.id === "genesis" || engineState.online)).join("") +
  outside.offers.map((o) => deployTile(o.ref, o.title, `${esc(o.where)}${o.online ? "" : " (offline)"}. ${esc(o.about)}`, o.online)).join("") +
  '<div class="deploy"><h3>Custom agent</h3><p>One of your own that already runs, such as Noesis, at an address this computer can reach.</p><button type="button" data-station="custom">Add custom agent</button></div>';
function drawSetupStart() {
  const lead = setups.lead,
    open = setups.drafts.filter((d) => d.state !== "done");
  $("section").innerHTML = `<div class="guide"><h1>Set up an agent</h1>
 <p>Go through each setting one page at a time. Nothing is created until the end. The <button type="button" class="plain inline" data-act="handbook">handbook</button> explains every choice.</p>
 <div class="box"><div class="row between"><h2>Deploy a new agent</h2>${btn("quick", "Use the short form", "", "plain")}</div>${engineState.online ? "" : '<p class="warn">The Resonance helper is not running, so only Resonance agents can be created on this computer now.</p>'}<div class="deploys">${deployTiles()}</div></div>
 <div class="fit cards">${
   lead?.ready
     ? `<form class="box" data-setup-ask><h2>Tell ${esc(lead.name)} what you want</h2><p>${esc(lead.name)} knows your models, connections and agents. It drafts the whole setup first, then asks only what it cannot know.</p><textarea name="goal" required maxlength="4000" rows="3" aria-label="What should the new agent do?" placeholder="Watch my home sensors and tell me if something looks wrong"></textarea><button class="primary">Start with ${esc(lead.name)}</button></form>`
     : `<div class="box"><h2>Let an overseer fill it in</h2><p>${lead ? `${esc(lead.name)} is your overseer. Resume it and approve its instructions first, then it can plan new agents with you.` : "Choose an overseer, and it can ask what you want and fill in the pages for you."}</p>${lead ? btn("bot:" + lead.slot, "Open " + esc(lead.name)) : btn("settings", "Choose an overseer")}</div>`
 }
 <div class="box"><h2>Adopt one you already have</h2><p>Finds OpenClaw and Hermes agents on this computer and copies one into Resonance. The original is only read, never changed.</p><div data-setup-found>${foundView()}</div></div>
 ${open.length ? `<div class="box"><h2>Not finished</h2>${open.map((d) => `<div class="setting"><div><h3>${esc(d.plan.name || "Unnamed agent")}</h3><p>${setupState(d)}</p></div><div class="row"><button type="button" class="plain" data-setup-discard="${d.id}" ${d.state === "creating" ? "disabled" : ""}>Discard</button><button type="button" data-setup-open="${d.id}">Continue</button></div></div>`).join("")}</div>` : ""}</div></div>`;
}
let looking = false;
const some = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
function foundView() {
  if (looking) return `<p role="status">Looking for agents. This can take a minute.</p>`;
  const again = `<div class="row"><button type="button" data-setup-look ${engineState.online ? "" : "disabled"}>${setups.found ? "Look again" : "Look for agents"}</button> <button type="button" data-station="custom">Add manually</button></div>`;
  if (!engineState.online) return `<p class="warn">The Resonance helper is not running on this computer.</p>${again}`;
  if (!setups.found) return again;
  return (
    (setups.found
      .map((f) => `<div class="setting"><div><h3>${esc(f.name)}</h3><p>${engineTitle(f.engine)}, ${some(f.memory, "note")}, ${some(f.skills, "skill")}<br><small>${esc(f.where)}</small></p></div><button type="button" data-setup-adopt="${esc(f.id)}">Adopt<span class="sr-only"> ${esc(f.name)}</span></button></div>`)
      .join("") || "<p>No agents found in your home folder or in Docker.</p>") + again
  );
}
async function lookForAgents() {
  looking = true;
  drawGuided();
  try {
    await api("guided", { action: "look" });
    do {
      await new Promise((r) => setTimeout(r, 1500));
      engineState = await api("engines");
    } while (engineState.pending);
    if (engineState.failed) throw Error(engineState.message);
    setups = await api("guided");
  } finally {
    looking = false;
    if (current === "guided" && !setupItem()) $("[data-setup-found]").innerHTML = foundView();
  }
}
const setupState = (d) =>
  d.state === "creating"
    ? "Being created"
    : d.state === "failed"
      ? "Stopped with a problem"
      : `${d.confirmed.length} of ${setups.pages.length} pages confirmed`;

// The overseer's own words are shown as text, and marked as a suggestion.
const setupNote = (d, page) =>
  d.notes[page] ? `<blockquote class="why"><strong>${esc(d.plan.adopt ? "Adopting this agent" : (setups.lead?.name || "Your overseer") + " suggests")}</strong>${esc(d.notes[page])}</blockquote>` : "";

function drawSetupPage(d) {
  const all = [...setups.pages, "review"],
    next = setupNext(d),
    page = setupPage && all.indexOf(setupPage) <= all.indexOf(next) ? setupPage : next,
    at = all.indexOf(page);
  $("section").innerHTML = `<div class="guide"><div class="row between"><h1>${esc(d.plan.name || `New ${engineTitle(d.plan.engine)} agent`)}</h1><button type="button" class="plain" data-setup-close>Finish later</button></div>
 <ol class="stops">${all.map((p, i) => `<li><button type="button" data-setup-page="${p}" ${p === page ? 'aria-current="step"' : ""} ${i > all.indexOf(next) ? "disabled" : ""} class="${d.confirmed.includes(p) ? "ok" : ""}">${setupPages[p][0]}${d.confirmed.includes(p) ? '<span class="sr-only">, confirmed</span>' : ""}</button></li>`).join("")}</ol>
 <form class="box" data-setup-form="${page}" data-named="${esc(d.plan.name)}" novalidate><small>Page ${at + 1} of ${all.length}</small><h2 tabindex="-1">${setupPages[page][0]}</h2><p>${setupPages[page][1]}</p>
 ${setupNote(d, page)}<div class="setup-fields">${setupFields[page](d.plan, d)}</div><p class="warn" role="alert" data-setup-problem hidden></p>
 <div class="row between setup-nav">${at ? `<button type="button" data-setup-page="${all[at - 1]}">Back</button>` : "<span></span>"}<button class="primary">${page === "review" ? "Create agent" : "Looks good, next"}</button></div></form></div>`;
}

const setupModes = (name, now, none) =>
  `<select name="${name}">${[["", none], ["ask", "Ask me each time"], ["allow", "Allowed"]].map(([v, t]) => `<option value="${v}" ${(now || "") === v ? "selected" : ""}>${t}</option>`).join("")}</select>`;
const setupPeers = () => bots.filter((b) => b.name);
const setupZone = (p) =>
  p.timezone === "UTC" ? Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC" : p.timezone;
const setupFields = {
  role: (p) =>
    `<label>Name<input name="name" required maxlength="48" value="${esc(p.name)}"></label>
 <label>Title<input name="title" maxlength="40" value="${esc(p.title || "")}" placeholder="Optional, such as Research or Finance"></label>
 <label>Instructions<textarea name="instructions" required maxlength="12000" rows="6" placeholder="Its job, how it should work, and what it must never do.">${esc(p.instructions)}</textarea></label><small>It follows these from its first message. You can change them later.</small>`,
  personality: (p) => characterFields(p.persona, p.voice),
  engine: (p) =>
    `<fieldset class="choices"><legend class="sr-only">Engine</legend>${setupEngines().map((e) => `<label class="check"><input type="radio" name="engine" value="${e.id}" ${p.engine === e.id ? "checked" : ""}><span>${esc(e.title)}<small>${esc(e.about)}${e.size ? ` Installs at the end, and downloads about ${esc(e.size)} if this computer does not have it yet.` : ""}</small></span></label>`).join("")}</fieldset>
 ${engineState.online ? "" : '<p class="warn">The Resonance helper is not running, so only Resonance agents can be created now.</p>'}
 ${outside.offers.length ? `<fieldset class="choices"><legend>On another machine or address</legend>${outside.offers.map((o) => `<label class="check"><input type="radio" name="engine" value="${esc(o.ref)}" ${p.engine === o.ref ? "checked" : ""} ${o.online ? "" : "disabled"}><span>${esc(o.title)}, ${esc(o.where)}${o.online ? "" : " (offline)"}<small>${esc(o.about)}</small></span></label>`).join("")}</fieldset>` : ""}
 <label data-own-models ${hasAccount(p.engine) ? "hidden" : ""}>Model<select name="endpoint"><option value="">Automatic, in priority order</option>${endpoints.endpoints.map((e) => `<option value="${e.id}" ${p.endpoint === e.id ? "selected" : ""}>${esc(e.name)}, ${esc(e.model)}${e.enabled ? "" : " (disabled)"}</option>`).join("")}</select></label>`,
  internet: (p, d) =>
    `<div class="fit"><label class="switch"><input type="checkbox" role="switch" name="fetch" ${p.fetch ? "checked" : ""}><span><strong>Read web pages</strong><small>Public HTTPS pages only. No key needed. Each site sees the address requested and your internet address.</small></span></label>
 <label class="switch"><input type="checkbox" role="switch" name="search" ${p.search ? "checked" : ""}><span><strong>Search the web</strong><small>Uses Brave Search with ${d.shared_key && !d.has_key ? "the shared key from Settings" : "your own key"}. Brave may charge for searches.</small></span></label></div>
 <div data-setup-key ${p.search ? "" : "hidden"}>${d.shared_key && !d.has_key ? "<details><summary>Use a different key for this agent</summary>" : ""}<label>Brave Search API key<input name="key" type="password" autocomplete="off" spellcheck="false" maxlength="512" placeholder="${d.has_key ? "Key saved. Enter a new one to replace it" : "Paste your key"}"></label><p class="key-help">${braveLink}${d.shared_key && !d.has_key ? "</p></details>" : ` <small>To use one key for all agents, save it under ${settingLink("#set-search", "Settings, Web search")}.</small></p>`}</div>
 <p class="access-note">When on, it uses these without asking. Web pages can contain text written to mislead an agent.</p>`,
  tools: (p) => {
    if (p.engine.includes(":")) return `<p>${esc(engineTitle(p.engine))} has its own tools. Set those where it runs.</p>`;
    if (hasAccount(p.engine)) return `<p>${esc(engineTitle(p.engine))} has its own tools, in a sealed container. It asks you before it runs a command or opens a web page.</p>`;
    const groups = new Map();
    for (const t of setups.tools[p.engine])
      if (typeof t.enabled === "boolean") groups.set(t.group, [...(groups.get(t.group) || []), t]);
    return `<p>${p.engine === "genesis" ? "These are Resonance's own tools. None of them reach outside Resonance." : `Tools you turn on here act without Resonance approvals. Leave off anything it does not need.`}</p>${[...groups]
      .map(([g, rows]) => {
        const on = rows.filter((t) => p.tools.includes(t.id)).length;
        return `<details class="tool-group" ${on ? "open" : ""}><summary><span>${esc(g)}</span><small data-group-count>${on} of ${rows.length} on</small></summary><div class="tool-rows">${rows.map((t) => `<label class="switch tool"><input type="checkbox" role="switch" name="tool" value="${esc(t.id)}" ${p.tools.includes(t.id) ? "checked" : ""}><span><strong>${esc(t.name)}</strong><small>${esc(t.description)}</small></span></label>`).join("")}</div></details>`;
      })
      .join("")}`;
  },
  connections: (p) =>
    links.length
      ? `<div class="fit">${links
          .map((i) => {
            const got = p.connections.find((c) => c.id === i.id);
            return `<div class="setup-link" data-setup-link="${i.id}"><label class="switch"><input type="checkbox" role="switch" data-link-on ${got ? "checked" : ""}><span><strong>${esc(i.name)}</strong><small>${esc(covers(i))}</small></span></label>
 <div class="setup-scope" ${got ? "" : "hidden"}><label>When it wants to use ${single(i) ? "it" : "one"}<select data-link-policy><option value="ask">Ask me each time</option><option value="allow" ${got?.policy === "allow" ? "selected" : ""}>Allowed</option></select></label>
 ${single(i) ? "" : `<fieldset><legend>What may it use?</legend><div class="picks">${i.allow.map((x) => `<label class="check"><input type="checkbox" value="${esc(x)}" ${got?.scope.includes(x) ? "checked" : ""}><span>${esc(x)}</span></label>`).join("")}</div></fieldset>`}</div></div>`;
          })
          .join("")}</div>`
      : "<p>You have no connections yet. Confirm this page to go on, and give it some later in its Tools tab.</p>",
  contacts: (p) => {
    const peers = setupPeers();
    return peers.length
      ? `<p>${`Messages wait for you when set to "Ask me each time".`}</p><div class="fit">${peers
          .map((b) => {
            const c = p.contacts.find((x) => x.slot === b.id) || {};
            return `<div class="setup-peer" data-peer="${b.id}"><h3>${esc(b.name)}</h3><div class="grid"><label>It can message ${esc(b.name)}${setupModes("to", c.to, "No")}</label><label>${esc(b.name)} can message it${setupModes("from", c.from, "No")}</label></div></div>`;
          })
          .join("")}</div>`
      : "<p>This is your first agent, so there is no one to message yet.</p>";
  },
  schedule: (p) =>
    `${scheduleFields(p)}
 <label>Time zone<input name="timezone" required value="${esc(setupZone(p))}"></label>`,
  review: (p) => {
    const row = (page, text) =>
      `<div class="setting"><div><h3>${setupPages[page][0]}</h3><p>${text}</p></div><button type="button" class="plain" data-setup-page="${page}">Change<span class="sr-only"> ${setupPages[page][0].toLowerCase()}</span></button></div>`;
    const names = (setups.tools[p.engine] || []).filter((t) => p.tools.includes(t.id)).map((t) => esc(t.name)),
      model = endpoints.endpoints.find((e) => e.id === p.endpoint);
    return `<div class="fit summary">${row("role", `<strong>${esc(p.name)}${p.title ? ` <small class="title">${esc(p.title)}</small>` : ""}</strong><span class="setup-text">${esc(p.instructions)}</span>`)}
 ${row("personality", `${esc(p.persona) || "Plain and neutral"}${p.voice ? `<br>Voice: ${esc(p.voice)}` : ""}`)}
 ${row("engine", `${engineTitle(p.engine)}, ${model ? esc(model.name) : "automatic model"}`)}
 ${p.adopt ? `<div class="setting"><div><h3>Copied from</h3><p>${esc(p.adopt.where)}<br>${some(p.adopt.memory, "note")}, ${some(p.adopt.skills, "skill")}</p></div></div>` : ""}
 ${row("internet", p.search ? `Can ${p.fetch ? "read pages and search" : "search"} the web` : p.fetch ? "Can read web pages" : "No web access from Resonance")}
 ${row("tools", names.join(", ") || "None")}
 ${row("connections", p.connections.map((c) => { const i = links.find((x) => x.id === c.id); return i ? `${esc(i.name)}${single(i) ? "" : `: ${c.scope.map(esc).join(", ")}`} (${c.policy === "allow" ? "allowed" : "asks you"})` : "A connection that was removed"; }).join("<br>") || "None")}
 ${row("contacts", p.contacts.map((c) => { const n = esc(bots[c.slot]?.name || "An agent"), how = (m) => (m === "allow" ? "allowed" : "asks you"); return [c.to && `Can message ${n} (${how(c.to)})`, c.from && `${n} can message it (${how(c.from)})`].filter(Boolean).join("<br>"); }).join("<br>") || "No one")}
 ${row("schedule", p.interval ? `${repeats(p)}${p.at ? ` (${esc(p.timezone)})` : ""}: ${esc(p.task)}` : "Only when you ask")}</div>`;
  },
};

// What the page says now, in the server's own shape.
function setupValues(form) {
  const f = form.elements;
  switch (form.dataset.setupForm) {
    case "role":
      return { name: f.name.value, title: f.title.value, instructions: f.instructions.value };
    case "personality":
      return { persona: f.persona.value, voice: f.voice.value };
    case "engine":
      return { engine: f.engine.value, endpoint: f.endpoint.value };
    case "internet":
      return { fetch: f.fetch.checked, search: f.search.checked, ...(f.key.value.trim() ? { key: f.key.value.trim() } : {}) };
    case "tools":
      return { tools: [...form.querySelectorAll('[name="tool"]:checked')].map((x) => x.value) };
    case "connections":
      return {
        connections: [...form.querySelectorAll("[data-setup-link]")]
          .filter((x) => x.querySelector("[data-link-on]").checked)
          .map((x) => ({
            id: x.dataset.setupLink,
            policy: x.querySelector("[data-link-policy]").value,
            scope: [...x.querySelectorAll("fieldset input:checked")].map((i) => i.value),
          })),
      };
    case "contacts":
      return {
        contacts: [...form.querySelectorAll("[data-peer]")].map((x) => ({
          slot: x.dataset.peer,
          to: x.querySelector('[name="to"]').value || null,
          from: x.querySelector('[name="from"]').value || null,
        })),
      };
    case "schedule":
      return {
        ...scheduleValues(form),
        timezone: f.timezone.value,
      };
  }
}

function drawSetupProgress(d) {
  const name = esc(d.plan.name),
    now = d.steps.find((s) => !s.done);
  $("section").innerHTML = `<div class="guide"><h1>${d.state === "done" ? `${name} is ready` : d.state === "failed" ? `${name} is not finished` : `Creating ${name}`}</h1>
 <div class="box"><ol class="setup-steps" role="status">${d.steps.map((s) => `<li class="${s.done ? "ok" : s === now ? d.state : ""}"><span class="lamp ${s.done ? "on" : s === now ? (d.state === "failed" ? "bad" : "busy") : ""}" aria-hidden="true"></span><span>${s.title}${s.done ? '<span class="sr-only">, done</span>' : s === now && d.state === "creating" && s.id === "engine" && engineState.message ? `<small>${esc(engineState.message)}</small>` : ""}</span></li>`).join("")}</ol>
 ${d.state === "failed" ? `<p class="warn" role="alert">${esc(d.error)}</p><p>${d.slot === null ? "Nothing was created." : "What is already done stays. The agent is paused until this is finished."}</p><div class="row"><button type="button" class="primary" data-setup-retry>Try again</button><button type="button" class="plain" data-setup-discard="${d.id}">Stop here</button></div>` : d.state === "done" ? `<div class="row">${btn("bot:" + d.slot, "Open " + name, "", "primary")}<button type="button" class="plain" data-setup-discard="${d.id}">Set up another</button></div>` : "<p>You can leave this page. It carries on by itself.</p>"}</div></div>`;
  if (d.state === "creating") setTimeout(() => followSetup(d.id), 1500);
}
async function followSetup(id) {
  if (current !== "guided" || setupOpen !== id) return;
  try {
    [setups, engineState, outside] = await Promise.all([api("guided"), api("engines"), api("machines")]);
    if (setupItem()?.state === "done") bots = await api("bots");
  } catch {
    // Resonance may be restarting to make room. Signed out means the login page is showing.
    if ($("#login")) return;
    return setTimeout(() => followSetup(id), 3000);
  }
  if (current !== "guided" || setupOpen !== id) return;
  if (setupItem()?.state === "done") {
    // The menu needs the new agent too.
    return await load("guided");
  }
  drawGuided();
}

// In the overseer's chat: the setup it has drafted.
function setupCards(slot) {
  return setups.drafts
    .filter((d) => d.source === slot && d.state !== "done")
    .map((d) => `<article class="box review"><h3>Setup for ${esc(d.plan.name)}</h3><p>${d.state === "draft" ? "Check each page, then create it. To change something, tell me here or edit the page yourself." : setupState(d)}</p><div class="row"><button type="button" class="primary" data-setup-open="${d.id}">${d.confirmed.length ? "Continue" : "Walk through it"}</button><button type="button" data-setup-discard="${d.id}" ${d.state === "creating" ? "disabled" : ""}>Discard</button></div></article>`)
    .join("");
}

async function setupSend(body) {
  const d = await api("guided", body);
  setups.drafts = d.id ? [...setups.drafts.filter((x) => x.id !== d.id), d] : setups.drafts.filter((x) => x.id !== body.id);
  return d;
}
function setupTop() {
  drawGuided();
  scrollTo(0, 0);
  $("section h2")?.focus({ preventScroll: true });
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const s = b.dataset;
  try {
    if ("setupStart" in s) {
      setupOpen = (await setupSend({ action: "start", engine: s.setupStart })).id;
      setupPage = null;
      setupTop();
    } else if ("setupLook" in s) {
      await lookForAgents();
    } else if (s.setupAdopt) {
      setupOpen = (await setupSend({ action: "adopt", found: s.setupAdopt })).id;
      setupPage = null;
      setupTop();
    } else if (s.setupOpen) {
      setupOpen = s.setupOpen;
      setupPage = null;
      await load("guided");
    } else if ("setupClose" in s) {
      setupOpen = null;
      talk.asked = false;
      drawGuided();
    } else if ("setupTake" in s) {
      setupPage = b.closest("form").dataset.setupForm;
      drawGuided();
    } else if ("talkStop" in s) {
      b.disabled = true;
      await api(talk.slot + "/stop", {});
      b.disabled = false;
      await readTalk();
      drawTalk();
    } else if (s.setupPage) {
      setupPage = s.setupPage;
      setupTop();
    } else if ("setupRetry" in s) {
      b.disabled = true;
      await setupSend({ action: "create", id: setupOpen });
      drawGuided();
    } else if (s.setupDiscard) {
      const d = setups.drafts.find((x) => x.id === s.setupDiscard);
      if (d?.state === "draft" && !confirm(`Discard the setup for ${d.plan.name || "this agent"}?`)) return;
      await setupSend({ action: "discard", id: s.setupDiscard });
      if (setupOpen === s.setupDiscard) setupOpen = null;
      if (current === "guided") drawGuided();
      else roomReview();
    }
  } catch (err) {
    b.disabled = false;
    notice(err.message);
  }
});
document.addEventListener("input", (e) => {
  const form = e.target.closest("[data-setup-form]");
  if (!form) return;
  form.querySelector("[data-setup-problem]").hidden = true;
  const show = (part, on) => (part.hidden = !on);
  if (e.target.name === "search") show(form.querySelector("[data-setup-key]"), e.target.checked);
  if ("linkOn" in e.target.dataset) show(e.target.closest("[data-setup-link]").querySelector(".setup-scope"), e.target.checked);
  if (e.target.name === "tool") {
    const group = e.target.closest(".tool-group");
    group.querySelector("[data-group-count]").textContent =
      `${group.querySelectorAll(":checked").length} of ${group.querySelectorAll(".tool").length} on`;
  }
});
// Before the page-wide handler in ui.js, which knows nothing about these forms.
document.addEventListener(
  "submit",
  async (e) => {
    const form = e.target;
    if (!["setupAsk", "setupTalk", "setupForm"].some((k) => k in form.dataset)) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    const button = form.querySelector(".primary");
    button.disabled = true;
    try {
      if ("setupAsk" in form.dataset) {
        await sendTalk("Help me set up a new agent. This is what I want: " + form.elements.goal.value.trim());
        form.reset();
        button.disabled = false;
        return;
      }
      if ("setupTalk" in form.dataset) {
        await sendTalk(form.elements.text.value.trim(), $("[data-setup-form]"));
        form.reset();
        button.disabled = false;
        return;
      }
      const page = form.dataset.setupForm;
      if (page === "review") await setupSend({ action: "create", id: setupOpen });
      else await setupSend({ action: "confirm", id: setupOpen, page, values: setupValues(form) });
      setupPage = null;
      setupTop();
    } catch (err) {
      button.disabled = false;
      const p = form.querySelector("[data-setup-problem]");
      if (!p) return notice(err.message);
      p.textContent = err.message;
      p.hidden = false;
    }
  },
  true,
);
document.addEventListener("keydown", (e) => {
  if (!e.target.matches("[data-setup-talk] textarea") || e.key !== "Enter" || e.shiftKey || e.isComposing) return;
  e.preventDefault();
  if (!talk.busy) e.target.form.requestSubmit();
});
