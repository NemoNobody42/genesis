// Bringing chats along from ChatGPT, Claude and Gemini. The export is opened here in the browser, and only its words are sent.
const exportHelp = {
  ChatGPT: ["https://chatgpt.com/#settings/DataControls", "Settings, Data controls, Export data. A link to a zip file comes by email."],
  Claude: ["https://claude.ai/settings/privacy", "Settings, Privacy, Export data. A link to a zip file comes by email."],
  Gemini: ["https://takeout.google.com/", "Deselect all, then choose My Activity. Under All activity data included choose only Gemini Apps, and under Multiple formats set activity records to JSON."],
};
const seconds = (v) => {
  const n = typeof v === "number" ? v : Date.parse(v) / 1000;
  return Number.isFinite(n) ? Math.floor(n) : 0;
};
const plainText = (html) =>
  String(html)
    .replace(/<(script|style)[\s\S]*?<\/\1>/gi, "")
    .replace(/<li[^>]*>/gi, "\n- ")
    .replace(/<br[^>]*>|<\/(p|div|h\d|tr|pre|ul|ol)>/gi, "\n")
    .replace(/<[^>]+>/g, "")
    .replace(/&#(x?)([0-9a-f]+);/gi, (_, x, n) => {
      const code = parseInt(n, x ? 16 : 10);
      return code > 0 && code < 0x110000 ? String.fromCodePoint(code) : "";
    })
    .replace(/&(nbsp|lt|gt|quot|apos|amp);/g, (_, n) => ({ nbsp: " ", lt: "<", gt: ">", quot: '"', apos: "'", amp: "&" })[n])
    .replace(/\n{3,}/g, "\n\n")
    .trim();
const dated = (chat) => {
  // A message without a time gets that of the one before it.
  let t = chat.t || chat.messages.find((m) => m.t)?.t || 0;
  for (const m of chat.messages) m.t = t = m.t || t;
  return { ...chat, t: chat.t || chat.messages[0]?.t || 0 };
};
function fromChatGPT(c) {
  const messages = [],
    seen = new Set();
  // Every edit and retry is a branch. The one the owner last saw ends at current_node.
  let at = c.current_node;
  if (!c.mapping[at]) at = Object.values(c.mapping).reduce((a, n) => ((n.message?.create_time || 0) >= (a?.message?.create_time || 0) ? n : a), null)?.id;
  while (c.mapping[at] && !seen.has(at)) {
    seen.add(at);
    const m = c.mapping[at].message,
      role = m?.author?.role,
      kind = m?.content?.content_type;
    if (["user", "assistant"].includes(role) && ["text", "multimodal_text"].includes(kind) && !m.metadata?.is_visually_hidden_from_conversation && (!m.recipient || m.recipient === "all")) {
      const text = (m.content.parts || [])
        .map((p) => (typeof p === "string" ? p : typeof p?.text === "string" ? p.text : p?.content_type === "image_asset_pointer" ? "[Picture]" : ""))
        .filter(Boolean)
        .join("\n")
        .replace(/\ue200[^\ue201]*\ue201/g, ""); // marks for sources, which only ChatGPT can show
      if (text.trim()) messages.push({ role, text, t: seconds(m.create_time) });
    }
    at = c.mapping[at].parent;
  }
  return dated({ ref: String(c.conversation_id || c.id), title: c.title, t: seconds(c.create_time), messages: messages.reverse() });
}
function fromClaude(c) {
  const messages = c.chat_messages.map((m) => {
    const said = (Array.isArray(m.content) ? m.content : []).filter((b) => b?.type === "text" && b.text).map((b) => b.text).join("\n\n") || m.text || "",
      files = [...(m.attachments || []), ...(m.files || [])].map((f) => f?.file_name && `[File: ${f.file_name}]`).filter(Boolean);
    return { role: m.sender === "human" ? "user" : "assistant", text: [said, ...files].join("\n").trim(), t: seconds(m.created_at) };
  });
  return dated({ ref: String(c.uuid), title: c.name, t: seconds(c.created_at), messages: messages.filter((m) => m.text) });
}
// Google keeps single questions with their answers, not conversations. What was asked within an hour belongs together.
function fromGemini(items) {
  const chats = [],
    byLink = {};
  const asked = items
    .map((i) => {
      const prompt = /^Prompted\s+/.test(i.title || ""),
        answer = (i.safeHtmlItem || []).map((h) => plainText(h?.html || "")).join("\n\n").trim();
      return { ask: (i.title || "").replace(/^Prompted\s+/, "").trim(), answer, ok: prompt || answer, t: seconds(i.time), link: /gemini\.google\.com\/app\/(\w+)/.exec(i.titleUrl || "")?.[1] };
    })
    .filter((i) => i.ok && i.ask && i.t)
    .sort((a, b) => a.t - b.t);
  for (const i of asked) {
    let chat = i.link ? byLink[i.link] : chats.at(-1);
    if (!chat || (!i.link && (chat.link || i.t - chat.last > 3600))) {
      chat = { ref: i.link || "at " + i.t, link: i.link, title: i.ask.split("\n")[0].slice(0, 80), t: i.t, messages: [] };
      chats.push(chat);
      if (i.link) byLink[i.link] = chat;
    }
    chat.last = i.t;
    chat.messages.push({ role: "user", text: i.ask, t: i.t });
    if (i.answer) chat.messages.push({ role: "assistant", text: i.answer, t: i.t });
  }
  return chats.map(({ ref, title, t, messages }) => ({ ref, title, t, messages }));
}
// The same records as a web page, which is what Google sends unless JSON is chosen.
function geminiPage(html) {
  const rows = html.split(/<div class="outer-cell/).slice(1),
    items = [];
  for (const row of rows) {
    const cell = /<div class="content-cell[^"]*mdl-typography--body-1">([\s\S]*?)<\/div><div class="content-cell/.exec(row)?.[1];
    if (!cell) continue;
    const lines = cell.split(/<br\s*\/?>/i),
      when = (l) => Date.parse(plainText(l).replace(/[\u202f\u00a0]/g, " ").replace(/\s+[A-Z]{2,5}$/, "")),
      at = lines.findIndex((l, i) => i && l.length < 90 && Number.isFinite(when(l)));
    if (at > 0) items.push({ title: plainText(lines.slice(0, at).join("\n")).replace(/^Prompted\s+/, "Prompted "), time: when(lines[at]) / 1000, safeHtmlItem: [{ html: lines.slice(at + 1).join("<br>") }] });
  }
  if (rows.length && !items.length) throw Error("This Gemini export is a web page in a form that cannot be read. Export it again with activity records set to JSON.");
  return items;
}
function chatsIn(name, text) {
  if (/\.html?$/i.test(name)) return { Gemini: fromGemini(geminiPage(text)) };
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    throw Error(`${name} is damaged or incomplete`);
  }
  const list = Array.isArray(data) ? data : Array.isArray(data?.conversations) ? data.conversations : [data],
    found = {
      ChatGPT: list.filter((c) => c?.mapping && typeof c.mapping === "object").map(fromChatGPT),
      Claude: list.filter((c) => Array.isArray(c?.chat_messages)).map(fromClaude),
      Gemini: fromGemini(list.filter((c) => c?.time && c.title && /Gemini|Bard/.test([c.header, ...(c.products || [])].join(" ")))),
    };
  for (const c of list)
    if (typeof c?.conversations_memory === "string" && c.conversations_memory.trim())
      found.Claude.push({ ref: "memory", title: "What Claude remembered about you", t: Math.floor(Date.now() / 1000), messages: [{ role: "user", text: c.conversations_memory, t: Math.floor(Date.now() / 1000) }] });
  return found;
}
const wanted = (path) => /(^|\/)(conversations([-_]\d+)?|memories)\.json$/i.test(path) || (/(Gemini|Bard)/i.test(path) && /\.(json|html)$/i.test(path));
// Reads only the directory of a zip and the files that hold chats, so an export full of pictures opens at once.
async function unzip(file) {
  const view = async (from, to) => new DataView(await file.slice(from, to).arrayBuffer()),
    tail = Math.max(0, file.size - 66000),
    end = await view(tail, file.size),
    big = (v, at) => Number(v.getBigUint64(at, true));
  let e = end.byteLength - 22;
  while (e >= 0 && end.getUint32(e, true) !== 0x06054b50) e--;
  if (e < 0) throw Error(`${file.name} is not a complete zip file. Download it again.`);
  let size = end.getUint32(e + 12, true),
    start = end.getUint32(e + 16, true);
  if (start === 0xffffffff || size === 0xffffffff || end.getUint16(e + 10, true) === 0xffff) {
    const at = big(end, e - 20 + 8),
      more = await view(at, at + 56);
    size = big(more, 40);
    start = big(more, 48);
  }
  const list = await view(start, start + size),
    out = [];
  for (let p = 0; p + 46 <= list.byteLength && list.getUint32(p, true) === 0x02014b50; ) {
    const n = list.getUint16(p + 28, true),
      extra = list.getUint16(p + 30, true),
      name = new TextDecoder().decode(new Uint8Array(list.buffer, p + 46, n));
    let packed = list.getUint32(p + 20, true),
      full = list.getUint32(p + 24, true),
      at = list.getUint32(p + 42, true);
    for (let x = p + 46 + n; x + 4 <= p + 46 + n + extra; x += 4 + list.getUint16(x + 2, true))
      if (list.getUint16(x, true) === 1) {
        let y = x + 4;
        if (full === 0xffffffff) (full = big(list, y)), (y += 8);
        if (packed === 0xffffffff) (packed = big(list, y)), (y += 8);
        if (at === 0xffffffff) at = big(list, y);
      }
    if (wanted(name)) {
      const head = await view(at, at + 30),
        from = at + 30 + head.getUint16(26, true) + head.getUint16(28, true),
        body = file.slice(from, from + packed),
        method = list.getUint16(p + 10, true);
      if (![0, 8].includes(method)) throw Error(`${name} is packed in a way that cannot be read`);
      if (full > 1e9) throw Error(`${name} is larger than 1 GB`);
      out.push([name, () => (method ? new Response(body.stream().pipeThrough(new DecompressionStream("deflate-raw"))).text() : body.text())]);
    }
    p += 46 + n + extra + list.getUint16(p + 32, true);
  }
  return out;
}
// Every chat in the chosen files, by where it was held.
async function readExports(files) {
  const all = { ChatGPT: new Map(), Claude: new Map(), Gemini: new Map() };
  for (const file of files) {
    const inside = /\.zip$/i.test(file.name) ? await unzip(file) : [[file.name, () => file.text()]];
    for (const [name, text] of inside) for (const [from, chats] of Object.entries(chatsIn(name, await text()))) for (const c of chats) if (c.messages.length && c.t) all[from].set(c.ref, c);
  }
  return Object.fromEntries(Object.entries(all).filter(([, m]) => m.size).map(([k, m]) => [k, [...m.values()].sort((a, b) => a.t - b.t)]));
}
// A few chats at a time, so that no request grows too large.
function* batches(chats, most = 3e6) {
  let now = [],
    size = 0;
  for (const c of chats) {
    const messages = c.messages.map((m) => ({ ...m, text: m.text.slice(0, 20000) }));
    let cost = messages.reduce((n, m) => n + m.text.length * 3 + 60, 300);
    while (cost > 9e6) cost -= messages.shift().text.length * 3 + 60; // the newest part of an endless chat
    if (now.length && size + cost > most) {
      yield now;
      now = [];
      size = 0;
    }
    now.push({ ...c, messages });
    size += cost;
  }
  if (now.length) yield now;
}

// The card on an agent's Memory page
let pastTimer;
const month = (t) => new Date(t * 1000).toLocaleDateString(undefined, { month: "short", year: "numeric" });
const span = (a, b) => (month(a) === month(b) ? month(a) : `${month(a)} to ${month(b)}`);
async function drawPast(slot) {
  clearTimeout(pastTimer);
  const node = $("#past-chats");
  if (!node || current !== slot) return;
  let s;
  try {
    s = await api(slot + "/past", {});
  } catch {
    return;
  }
  if (!node.isConnected || current !== slot) return;
  const total = s.sources.reduce((n, x) => n + x.chats, 0),
    read = s.sources.reduce((n, x) => n + x.read, 0),
    name = esc(state.config.name);
  node.innerHTML = `<div class="row between"><h2>Chats from before</h2><button type="button" data-past="import">${icon("add")}Import chats</button></div>
 ${total ? "" : `<p>Bring your chats from ChatGPT, Claude or Gemini along. They become part of your chat with ${name}, who reads them and remembers what matters.</p>`}
 ${s.sources.map((x) => `<div class="line row between"><span>${x.source}<br><small>${x.chats.toLocaleString()} ${x.chats === 1 ? "chat" : "chats"}, ${span(x.first, x.last)}. ${x.facts.toLocaleString()} facts learned</small></span><button type="button" class="plain danger" data-past="remove:${x.source}">Remove</button></div>`).join("")}
 ${total && read < total ? `<div class="row between"><p role="status">${s.paused ? "Reading is paused" : esc(s.why) || `${name} is reading them`}. ${read.toLocaleString()} of ${total.toLocaleString()} done. All of them can be searched already.</p><button type="button" class="plain" data-past="${s.paused ? "go" : "hold"}">${s.paused ? "Continue reading" : "Pause reading"}</button></div><progress max="${total}" value="${read}" aria-label="Chats read"></progress>` : ""}`;
  if (total && read < total && !s.paused) pastTimer = setTimeout(() => drawPast(slot), 10000);
}
function importWindow(slot) {
  modal.innerHTML = `<form id="past-form"><div class="row between"><h2>Import chats</h2>${btn("close", "Close", "", "plain")}</div>
 <p>Get your export first. Choose the zip file as it is.</p>
 ${Object.entries(exportHelp).map(([n, [url, how]]) => `<details><summary>${n}</summary><p>${how}</p><p><a href="${url}" target="_blank" rel="noopener noreferrer">Open ${n === "Gemini" ? "Google Takeout" : n + " settings"}<span class="sr-only"> (opens a new tab)</span></a></p></details>`).join("")}
 <label>Export files<input type="file" name="files" accept=".zip,.json,.html" multiple required></label>
 <div id="past-found" role="status"></div></form>`;
  const form = $("#past-form");
  form.slot = slot;
  form.elements.files.onchange = async (e) => {
    const out = $("#past-found");
    form.found = null;
    out.innerHTML = "<p>Opening…</p>";
    try {
      const found = await readExports([...e.target.files]);
      if (!form.isConnected) return;
      if (!Object.keys(found).length) throw Error("There are no ChatGPT, Claude or Gemini chats in this. Choose the zip file you got from them.");
      form.found = found;
      const chats = Object.values(found).flat().length,
        others = bots.filter((b) => b.name);
      out.innerHTML = `<fieldset class="scope"><legend>Found</legend>${Object.entries(found).map(([n, c]) => `<label class="check"><input type="checkbox" name="from" value="${n}" checked><span>${n}<small>${c.length.toLocaleString()} ${c.length === 1 ? "chat" : "chats"}, ${span(c[0].t, c.at(-1).t)}</small></span></label>`).join("")}</fieldset>
 <fieldset class="scope"><legend>Who should remember them?</legend>${others.map((b) => `<label class="check"><input type="checkbox" name="slot" value="${b.id}" ${b.id === slot ? "checked" : ""}><span>${esc(b.name)}</span></label>`).join("")}</fieldset>
 <p>Each agent reads the chats in the background with your model server, one at a time while it is free. ${chats > 200 ? "With this many that can take a day or more. " : ""}An agent on a cloud account also sends what it looks up in them to that company.</p>
 <div class="row finish"><button class="primary">Import chats</button></div>`;
    } catch (x) {
      out.innerHTML = `<p class="warn">${esc(x.message)}</p>`;
    }
  };
  modal.showModal();
}
document.addEventListener("submit", async (e) => {
  if (e.target.id !== "past-form") return;
  e.preventDefault();
  const form = e.target,
    pick = (n) => [...form.querySelectorAll(`[name=${n}]:checked`)].map((x) => x.value),
    slots = pick("slot"),
    from = pick("from");
  if (!form.found || !slots.length || !from.length) return notice("Choose what to import, and who should remember it");
  const button = form.querySelector(".primary"),
    total = from.reduce((n, f) => n + form.found[f].length, 0) * slots.length;
  let done = 0,
    fresh = 0;
  button.disabled = true;
  try {
    for (const slot of slots)
      for (const f of from)
        for (const some of batches(form.found[f])) {
          fresh += (await api(slot + "/past", { source: f, add: some })).new;
          done += some.length;
          button.textContent = `Importing, ${Math.round((100 * done) / total)}%`;
        }
    if (form.isConnected) modal.close();
    notice(fresh ? `Imported ${fresh.toLocaleString()} chats` : "All of these were imported before");
    if (agentId(current)) await load(current);
  } catch (x) {
    button.disabled = false;
    button.textContent = "Import chats";
    notice(x.message + ". What was already imported stays. You can import the same file again.");
  }
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest?.("[data-past]");
  if (!b) return;
  const [what, arg] = b.dataset.past.split(":"),
    slot = current;
  if (what === "import") return importWindow(slot);
  if (what === "remove" && !confirm(`Remove the chats from ${arg}? ${state.config.name} also forgets what it learned from them. This cannot be undone here, but you can import them again.`)) return;
  b.disabled = true;
  try {
    await api(slot + "/past", what === "remove" ? { remove: arg } : { paused: what === "hold" });
    if (what === "remove") return await load(slot);
    await drawPast(slot);
  } catch (x) {
    b.disabled = false;
    notice(x.message);
  }
});
// Where an old chat begins in the stream
const chatStart = (m, before) => (m.source && m.chat !== before?.chat ? `<p class="chat-start"><small>${esc(m.title)} · ${esc(m.source)}, ${new Date(m.t * 1000).toLocaleDateString()}</small></p>` : "");
