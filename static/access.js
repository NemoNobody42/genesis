// Internet access for any agent, and OpenClaw or Hermes tools and common settings.
// Shares api, esc, icon, notice, bots and engineTitle with ui.js, at call time only.
const ACCESS_POLL = 1500,
  ACCESS_WAIT = 180000; // stop asking after three minutes
const engineKnobs = {
  web_fetch: ["Read web pages", "The engine's own page reader."],
  web_search: ["Search the web", "Usually needs a search provider set up in the engine's panel."],
  web: ["Search and read the web", "The engine's own web tools. Usually needs a search provider set up in its panel."],
  browser: ["Use a browser", "Opens and clicks through websites on its own."],
  temperature: ["Creativity", "0 is steady and repeatable, 2 is the most varied.", 0, 2, "any"],
  max_tokens: ["Longest reply", "In tokens, from 128 to 32768. One token is about four letters.", 128, 32768, 1],
};
const BRAVE = "https://api-dashboard.search.brave.com/";
const braveLink = `<a href="${BRAVE}" target="_blank" rel="noopener noreferrer">Get a key from Brave<span class="sr-only"> (opens a new tab)</span></a>`;
// Opens Settings at one of its cards, which are filled in after the page is there.
const settingLink = (card, text) => `<button type="button" class="link" data-setting="${card}">${text}</button>`;
async function openSetting(card) {
  await load("settings");
  for (let i = 0; i < 40 && !$(card)?.children.length; i++) await new Promise((r) => setTimeout(r, 100));
  const node = $(card);
  if (!node) return;
  node.scrollIntoView({ block: "center" });
  node.querySelector("input, button")?.focus({ preventScroll: true });
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-setting]");
  if (b) openSetting(b.dataset.setting).catch((err) => notice(err.message));
});
/* One key for every agent that has none of its own. */
async function showSearchKey(state) {
  const { has_key: has } = state || (await api("search-key"));
  const node = $("#set-search");
  if (!node) return;
  node.innerHTML = `<h2 id="set-web">Web search</h2><p>One Brave Search key for all your agents. You still choose which agents may search, under their Tools. Brave counts every search toward this key and may charge for them.</p>
 <form><label>Shared Brave Search key<input name="key" type="password" autocomplete="off" spellcheck="false" maxlength="512" placeholder="${has ? "Key saved. Enter a new one to replace it" : "Paste your key"}"></label><div class="row"><button class="primary">${has ? "Replace key" : "Save key"}</button>${has ? `<button type="button" data-try>Test key</button><button type="button" class="plain" data-drop>Remove key</button>` : braveLink}</div><p role="status"></p></form>`;
  const save = async (key, done) => {
    try {
      await showSearchKey(await api("search-key", { key }));
      notice(done);
    } catch (e) {
      notice(e.message);
    }
  };
  node.onsubmit = (e) => {
    e.preventDefault();
    e.stopPropagation(); // ui.js handles every other form on the page
    const field = e.target.elements.key;
    if (field.value.trim()) return save(field.value.trim(), "Key saved for all agents");
    field.focus();
    notice("Paste a key first");
  };
  node.onclick = async (e) => {
    const b = e.target.closest("button[type=button]");
    if (!b) return;
    if ("drop" in b.dataset) {
      if (confirm("Remove the shared Brave key? Agents without their own key can no longer search.")) save("", "Key removed");
      return;
    }
    const out = node.querySelector("[role=status]");
    b.disabled = true;
    out.textContent = "Testing…";
    try {
      out.textContent = (await api("search-key", { test: true })).result;
    } catch (err) {
      out.textContent = err.message;
    }
    b.disabled = false;
  };
}

async function renderAccess(node, slot, engine) {
  const own = engine && engine !== "genesis",
    title = own ? engineTitle(engine) : "Resonance",
    name = bots.find((b) => b.id === slot)?.name || "this agent",
    run = (node.accessRun = {}), // a later call takes over from this one
    live = () => node.isConnected && node.accessRun === run;
  let data, // what the server last said
    polling = false;
  node.classList.add("access");
  node.innerHTML = `<section class="box" data-part="web" aria-labelledby="access-title-${slot}"><h2 id="access-title-${slot}">Internet access</h2><div data-body><p role="status">Checking internet access.</p></div></section><section class="box" data-part="engine" aria-labelledby="engine-title-${slot}"><h2 id="engine-title-${slot}">${own ? `${title} tools and settings` : "Built-in tools"}</h2><div data-body></div></section>`;
  const web = node.querySelector('[data-part="web"] [data-body]'),
    knobs = node.querySelector('[data-part="engine"] [data-body]');
  if (engine === "outside" || hasAccount(engine)) node.querySelector('[data-part="engine"]').remove(); // its own tools are set where it runs

  // One row: a switch, what it does, and what it sends where.
  const toggle = (key, label, about, extra) =>
    `<div class="access-row"><label class="switch"><input type="checkbox" role="switch" data-web="${key}" ${data[key] ? "checked" : ""}><span><strong>${label}</strong><small>${about}</small></span></label>${extra}</div>`;
  const tester = (key, label) =>
    `<div class="access-test"><button type="button" data-test="${key}" ${data[key] ? "" : "disabled"}>${label}</button><p data-result="${key}" role="status"></p></div>`;

  function drawWeb() {
    lock(web, false);
    web.innerHTML = `<p>Off until you turn it on. When on, ${esc(name)} uses it without asking, including during scheduled work.</p>
 <div class="access-rows">${toggle("fetch", "Read web pages", "Public HTTPS pages only. No key needed. Each site sees the address requested and your internet address.", tester("fetch", "Test with example.com"))}
 ${toggle(
   "search",
   "Search the web",
   "Uses Brave Search. Search words go to Brave under your key, and Brave may charge for them.",
   `${data.shared_key && !data.has_key ? `<p>Uses the ${settingLink("#set-search", "shared key from Settings")}.</p><details><summary>Use a different key for ${esc(name)}</summary>` : ""}<form data-key-form><label>Brave Search API key<input name="key" type="password" autocomplete="off" spellcheck="false" maxlength="512" placeholder="${data.has_key ? "Key saved. Enter a new one to replace it" : "Paste your key"}"></label><div class="row"><button>${data.has_key ? "Replace key" : "Save key and turn on"}</button>${data.has_key ? `<button type="button" class="plain" data-key-clear>Remove key</button>` : braveLink}</div></form>${data.shared_key && !data.has_key ? "</details>" : ""}${tester("search", "Test a search")}`,
 )}</div>
 <p class="access-note">Web pages can contain text written to mislead an agent, and an agent could put details from your chats into a search or web address. Turn this on only for agents you would trust with that.</p>`;
  }

  async function saveWeb(change, done) {
    lock(web, true);
    try {
      const next = await api("access", { slot, fetch: data.fetch, search: data.search, ...change });
      // Keep what the engine form was drawn from: it may hold unsaved edits.
      data = { ...data, fetch: next.fetch, search: next.search, has_key: next.has_key, shared_key: next.shared_key };
      if (live()) notice(done);
    } catch (err) {
      if (live()) notice(err.message);
    }
    if (live()) drawWeb(); // also puts a refused switch back
  }

  function lock(part, on) {
    part.setAttribute("aria-busy", on);
    for (const el of part.querySelectorAll("button,input,select")) el.disabled = on;
  }

  const known = () =>
    Object.keys(engineKnobs).filter((k) => data.native && k in data.native);
  function knob(key) {
    const [label, about, min, max, step] = engineKnobs[key],
      now = data.native[key],
      id = `knob-${slot}-${key}`;
    const field =
      min === undefined
        ? `<select id="${id}" name="${key}">${now === null ? '<option value="">Engine default</option>' : ""}<option value="true" ${now === true ? "selected" : ""}>On</option><option value="false" ${now === false ? "selected" : ""}>Off</option></select>`
        : `<input id="${id}" name="${key}" type="number" inputmode="decimal" min="${min}" max="${max}" step="${step}" value="${now ?? ""}" placeholder="Engine default" ${now === null ? "" : "required"}>`;
    return `<div class="setting"><div><label for="${id}">${label}</label><p>${about}</p></div>${field}</div>`;
  }
  // Tools shown as a quick setting above are not repeated in the library.
  const library = () =>
    (Array.isArray(data.native?.catalog) ? data.native.catalog : []).filter(
      (t) => t && typeof t.id === "string" && !known().includes(t.id),
    );
  const onCount = (list) => `${list.filter((t) => t.enabled === true).length} of ${list.length} on`;
  // Rows refer to tools by position, so an id is never written into the page as code.
  function toolRow(t, n) {
    const label = String(t.name || t.id),
      about = `<strong>${esc(label)}</strong><small>${esc(String(t.description || "").slice(0, 300))}${label === t.id ? "" : ` <code>${esc(t.id)}</code>`}</small>`;
    return typeof t.enabled === "boolean"
      ? `<label class="switch tool"><input type="checkbox" role="switch" data-tool="${n}" ${t.enabled ? "checked" : ""}><span>${about}</span></label>`
      : `<div class="switch tool fixed"><span>${about}<em>${t.note ? esc(t.note) : `Set in ${title}'s own panel.`}</em></span></div>`;
  }
  function drawLibrary() {
    const tools = library();
    if (!tools.length) return "";
    const groups = new Map();
    tools.forEach((t, n) => {
      const g = String(t.group || "Other");
      groups.set(g, [...(groups.get(g) || []), [t, n]]);
    });
    return `<div class="tool-library"><div class="row between"><h3>${own ? "Built-in tools" : "What it can do by itself"}</h3><small data-tool-count>${onCount(tools)}</small></div>
 ${own ? `<p>What ${title} can do by itself. Tools you turn on act without Resonance approvals.</p>${tools.some((t) => typeof t.enabled === "boolean") ? "" : `<p class="warn">${title} uses its own tool rules, so Resonance leaves them alone. Change them in its panel.</p>`}` : `<p>Connections, web access and messages to other agents have their own switches on this page.</p>`}
 <input type="search" data-tool-search aria-label="Search built-in tools" placeholder="Search tools" autocomplete="off">
 ${[...groups].map(([g, rows]) => `<details class="tool-group"><summary><span>${esc(g)}</span><small data-group-count>${onCount(rows.map((x) => x[0]))}</small></summary><div class="tool-rows">${rows.map((x) => toolRow(...x)).join("")}</div></details>`).join("")}
 <p data-no-tools role="status" hidden>No tool matches.</p></div>`;
  }
  function searchTools(field) {
    const word = field.value.trim().toLowerCase(),
      box = field.closest(".tool-library");
    let any = false;
    for (const group of box.querySelectorAll(".tool-group")) {
      if (word && !("was" in group.dataset)) group.dataset.was = group.open ? "1" : "";
      const whole = group.querySelector("summary span").textContent.toLowerCase().includes(word);
      let hits = 0;
      for (const row of group.querySelectorAll(".tool")) {
        row.hidden = !whole && !row.textContent.toLowerCase().includes(word);
        hits += !row.hidden;
      }
      group.hidden = !hits;
      any ||= hits > 0;
      if (word) group.open = true;
      else if ("was" in group.dataset) {
        group.open = !!group.dataset.was;
        delete group.dataset.was;
      }
    }
    box.querySelector("[data-no-tools]").hidden = any;
  }
  // Counts follow the switches, before anything is saved.
  function countTools(box) {
    const count = (part) => {
      const all = part.querySelectorAll(".tool").length;
      return `${part.querySelectorAll("[data-tool]:checked").length} of ${all} on`;
    };
    box.querySelector("[data-tool-count]").textContent = count(box);
    for (const g of box.querySelectorAll(".tool-group"))
      g.querySelector("[data-group-count]").textContent = count(g);
  }
  function drawKnobs(message = "") {
    lock(knobs, false);
    const problem = message || data.error;
    const warn = problem ? `<p class="warn" role="alert">${esc(problem)}</p>` : "";
    if (data.pending)
      knobs.innerHTML = `<p class="access-wait" role="status"><span class="lamp busy" aria-hidden="true"></span>${run.applying ? `Saving and restarting ${title}. This can take a minute.` : `Reading ${title}'s settings.`}</p>`;
    else if (!data.online)
      knobs.innerHTML = `${warn}<p>The Resonance helper is not running, so these settings cannot be read or changed. Start Resonance again on the computer it runs on.</p><button type="button" data-again>Check again</button>`;
    else if (!data.native)
      knobs.innerHTML = `${warn}<p>Choose ${title}'s built-in tools and common settings here. Its own panel has the rest.</p><button type="button" data-read>${icon("tune")}Show settings</button>`;
    else {
      const keys = known(),
        tools = drawLibrary();
      knobs.innerHTML = `${warn}${own ? `<p>These belong to ${title} and are separate from Internet access above.</p>` : ""}
 ${keys.length || tools ? `<form data-knobs>${keys.length ? `<div class="knob-rows">${keys.map(knob).join("")}</div>` : ""}${tools}<div class="row access-save"><button class="primary" disabled>${own ? `Save and restart ${title}` : "Save changes"}</button><button type="button" class="plain" data-read>Reload</button><small data-changed role="status"></small></div></form>` : `<p>${title} has no settings to change here. Use its own panel.</p>`}`;
    }
  }

  // Only what differs from the saved values, or null when a field is not valid.
  function changes(form) {
    const out = {};
    for (const key of known()) {
      const field = form.elements[key];
      if (field.value === "" && data.native[key] === null && !field.validity.badInput) continue;
      if (!field.checkValidity()) return null;
      const value = field.tagName === "SELECT" ? field.value === "true" : Number(field.value);
      if (value !== data.native[key]) out[key] = value;
    }
    const all = library(),
      tools = [...form.querySelectorAll("[data-tool]")]
        .map((x) => [all[x.dataset.tool], x.checked])
        .filter(([t, on]) => t.enabled !== on);
    if (tools.length) out.tools = Object.fromEntries(tools.map(([t, on]) => [t.id, on]));
    return out;
  }

  // Name every change before a restart, since engine tools skip Resonance approvals.
  function review(diff) {
    const names = new Map(library().map((t) => [t.id, String(t.name || t.id)])),
      on = [],
      off = [],
      set = [];
    for (const [key, value] of Object.entries(diff)) {
      if (key === "tools")
        for (const [id, enable] of Object.entries(value)) (enable ? on : off).push(names.get(id));
      else if (typeof value === "boolean") (value ? on : off).push(engineKnobs[key][0]);
      else set.push(`${engineKnobs[key][0]}: ${value}`);
    }
    const list = (heading, items) =>
      items.length ? `<h3>${heading}</h3><ul>${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "";
    modal.innerHTML = `<form class="access-review"><h2>Save and restart ${title}?</h2>
 ${list("Turning on", on)}${on.length ? `<p class="warn">${esc(name)} can use ${on.length === 1 ? "this" : "these"} without asking you, including during scheduled work. File, shell, code and browser tools can change or delete anything ${title} can reach, or send it elsewhere. Text on a web page or in a file could trick the agent into doing that.</p>` : ""}${list("Turning off", off)}${list("Settings", set)}
 <p>Only ${title} for ${esc(name)} restarts. Other agents keep running.</p>
 <div class="row"><button class="primary">Save and restart</button><button type="button" data-act="close">Cancel</button></div></form>`;
    modal.firstElementChild.onsubmit = (e) => {
      e.preventDefault();
      e.stopPropagation();
      modal.close();
      if (live()) native({ action: "apply", changes: diff });
    };
    if (!modal.open) modal.showModal();
  }

  async function native(body) {
    run.applying = body.action === "apply";
    lock(knobs, true);
    try {
      data = await api("access", { slot, ...body });
    } catch (err) {
      if (live()) {
        lock(knobs, false);
        // A failed save keeps the edits. A failed read has nothing to keep.
        if (run.applying) notice(err.message);
        else drawKnobs(err.message);
      }
      return;
    }
    if (live()) await settle();
  }
  // Wait for the helper on the computer to finish.
  async function settle() {
    if (polling) return;
    polling = true;
    const until = Date.now() + ACCESS_WAIT;
    let misses = 0;
    drawKnobs();
    while (live() && data.pending && Date.now() < until) {
      await new Promise((r) => setTimeout(r, ACCESS_POLL));
      if (!live()) break;
      try {
        const next = await api("access?slot=" + encodeURIComponent(slot));
        // Leave the web card alone: someone may be typing a key there.
        data = { ...data, native: next.native, online: next.online, pending: next.pending, error: next.error };
        misses = 0;
      } catch {
        if (++misses > 4) break;
      }
    }
    polling = false;
    if (!live()) return;
    const late = data.pending;
    data.pending = false;
    drawKnobs(
      late
        ? `${title} has not answered yet. It may still finish, so check again in a minute.`
        : !data.native && !data.error && data.online
          ? `${title} did not answer. Try again.`
          : "",
    );
    if (!late && !data.error && data.native && run.applying) notice(own ? `${title} settings saved` : "Tools saved");
    run.applying = false;
  }

  async function start() {
    try {
      data = await api("access?slot=" + encodeURIComponent(slot));
    } catch (err) {
      if (!live()) return;
      web.innerHTML = `<p class="warn" role="alert">${esc(err.message)}</p><button type="button" data-again>Try again</button>`;
      if (knobs) knobs.innerHTML = "<p>Not available yet.</p>";
      return;
    }
    if (!live()) return;
    drawWeb();
    if (data.pending) await settle();
    // Once per opening. If it fails, the owner decides whether to try again.
    else if (data.online && !data.native && !data.error) await native({ action: "read" });
    else drawKnobs();
  }

  // Assigned, not added, so drawing the same container again never doubles them.
  node.onchange = (e) => {
    const key = e.target.dataset.web;
    if (!key) return;
    if (key === "search" && e.target.checked && !data.has_key && !data.shared_key) {
      e.target.checked = false;
      web.querySelector('[name="key"]').focus();
      return notice("Add a Brave Search key first");
    }
    const on = e.target.checked;
    saveWeb({ [key]: on }, `${key === "fetch" ? "Reading web pages" : "Web search"} is ${on ? "on" : "off"}`).then(
      () => live() && web.querySelector(`[data-web="${key}"]`)?.focus(),
    );
  };
  node.oninput = (e) => {
    const form = e.target.closest("[data-knobs]");
    if (!form) return;
    if ("toolSearch" in e.target.dataset) return searchTools(e.target);
    if ("tool" in e.target.dataset) countTools(e.target.closest(".tool-library"));
    const diff = changes(form),
      n = diff ? Object.keys(diff).length + (diff.tools ? Object.keys(diff.tools).length - 1 : 0) : 0;
    form.querySelector(".primary").disabled = !!diff && !n;
    form.querySelector("[data-changed]").textContent = !diff
      ? "Check the numbers"
      : n
        ? `${n} unsaved ${n === 1 ? "change" : "changes"}`
        : "";
    form.classList.toggle("dirty", !diff || n > 0);
  };
  node.onsubmit = (e) => {
    e.preventDefault();
    e.stopPropagation(); // ui.js handles every other form on the page
    const form = e.target;
    if ("keyForm" in form.dataset) {
      const key = form.elements.key.value.trim();
      if (!key) {
        form.elements.key.focus();
        return notice("Paste a key first");
      }
      return saveWeb(
        { key, search: data.has_key ? data.search : true },
        data.has_key ? "Key replaced" : "Key saved. Web search is on",
      );
    }
    const diff = changes(form);
    if (!diff) return form.reportValidity();
    if (!Object.keys(diff).length) return;
    // Resonance's own tools need no restart and never skip an approval.
    own ? review(diff) : native({ action: "apply", changes: diff });
  };
  node.onclick = async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if ("again" in b.dataset) {
      b.disabled = true;
      return start();
    }
    if ("read" in b.dataset) return native({ action: "read" });
    if ("keyClear" in b.dataset) {
      if (confirm(data.shared_key ? `Remove this key? ${name} then uses the shared key from Settings.` : "Remove the saved Brave key? Web search turns off."))
        saveWeb({ key: "", ...(data.shared_key ? {} : { search: false }) }, "Key removed");
      return;
    }
    const kind = b.dataset.test;
    if (!kind) return;
    const out = web.querySelector(`[data-result="${kind}"]`);
    b.disabled = true;
    out.className = "";
    out.textContent = "Testing.";
    try {
      const { result } = await api("access", { slot, test: kind });
      out.textContent = result.length > 500 ? result.slice(0, 500) + "…" : result || "It worked, but nothing came back.";
    } catch (err) {
      out.className = "warn";
      out.textContent = err.message;
    }
    b.disabled = !data[kind];
  };
  await start();
}
