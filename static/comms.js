// Which agents may message each other, and everything they said.
let mail = { waiting: [] },
  book = null,
  communicationMap = null;
const mailState = {
  waiting: ["Needs your approval", "ask"],
  queued: ["Waiting for the agent to be free", ""],
  working: ["Being answered", "busy"],
  delivered: ["", "on"],
  denied: ["You denied this", "bad"],
  blocked: ["Not delivered", "bad"],
  failed: ["No answer", "bad"],
  expired: ["Expired", "bad"],
};
// Decisions about messages, for the home screen and Approvals.
function mailCards() {
  return mail.waiting
    .map(
      (m) =>
        `<article class="box review"><h3>${esc(m.src_name)} wants to message ${esc(m.dst_name)}</h3><pre>${esc(m.text)}</pre>${mailChoice(m)}</article>`,
    )
    .join("");
}
const mailChoice = (m) =>
  `<div class="row"><button type="button" class="primary" data-mail="${m.id},yes">Deliver</button><button type="button" data-mail="${m.id},no">Deny</button></div>`;
// Links made a moment ago glow, on the map and in the list, until they have been seen.
const newLinks = new Map(),
  GLOW = 15000;
const isNew = (l) => performance.now() - (newLinks.get(l.src + "," + l.dst) ?? -GLOW) < GLOW;
const known = (slot) => bots.find((b) => b.id === slot && b.name);
function linkRows() {
  const live = book.links.filter((l) => known(l.src) && known(l.dst));
  return (
    live
      .map(
        (l) =>
          `<div class="link ${isNew(l) ? "new" : ""}"><span><strong>${esc(known(l.src).name)}</strong> can message <strong>${esc(known(l.dst).name)}</strong></span><select aria-label="How ${esc(known(l.src).name)} can message ${esc(known(l.dst).name)}" data-link="${l.src},${l.dst}"><option value="ask" ${l.mode === "ask" ? "selected" : ""}>Ask me each time</option><option value="allow" ${l.mode === "allow" ? "selected" : ""}>Send freely</option></select><button type="button" class="plain" data-unlink="${l.src},${l.dst}">Remove<span class="sr-only"> permission</span></button></div>`,
      )
      .join("") || "<p>No agent can message another yet.</p>"
  );
}
// Conversations show only their last message until opened.
const openThreads = new Set();
const longMail = (m) => m.text.length > 260 || m.text.split("\n").length > 6;
function threads() {
  const groups = new Map();
  for (const m of book.messages) {
    if (!groups.has(m.thread)) groups.set(m.thread, []);
    groups.get(m.thread).push(m);
  }
  // Newest conversation first, messages inside it in order.
  return (
    [...groups.values()]
      .sort((a, b) => b.at(-1).id - a.at(-1).id)
      .map(
        (list) => {
          const id = String(list[0].thread), all = openThreads.has(id);
          // A message that needs a decision is always shown in full.
          const shown = all ? list : list.filter((m) => m === list.at(-1) || m.state === "waiting");
          const cut = (m) => !all && m.state !== "waiting" && longMail(m);
          const more = all ? list.length > 1 || list.some(longMail) : shown.length < list.length || shown.some(cut);
          const label = all ? "Show less" : list.length > 1 ? `Show all ${list.length} messages` : "Show full message";
          return `<article class="box thread">${shown
            .map((m) => {
              const [text, look] = mailState[m.state] || [m.state, ""];
              const reply = m.kind === "reply" || m.kind === "result";
              return `<div class="mail ${reply ? "answer" : ""}"><div class="row between"><span><strong class="own-name" ${tinted(m.src)}>${esc(m.src_name)}</strong> to <strong class="own-name" ${tinted(m.dst)}>${esc(m.dst_name)}</strong></span><small>${ago(m.t)}</small></div><div class="said ${cut(m) ? "cut" : ""}">${esc(m.text)}</div>${text ? `<small class="state"><span class="lamp ${look}" aria-hidden="true"></span>${text}${m.detail ? ". " + esc(m.detail) : ""}</small>` : ""}${m.state === "waiting" ? mailChoice(m) : ""}</div>`;
            })
            .join("")}${more ? `<button type="button" class="plain" data-thread="${esc(id)}" aria-expanded="${all}">${label}<span class="sr-only"> between ${esc(list[0].src_name)} and ${esc(list[0].dst_name)}</span></button>` : ""}</article>`;
        },
      )
      .join("") ||
    `<div class="empty"><h2>No messages yet</h2><p>Allow a pair above, then ask an agent in chat to talk to the other one.</p></div>`
  );
}
function linkForm() {
  const all = bots.filter((b) => b.name),
    from = all;
  if (all.length < 2)
    return `<p>You need two agents before they can talk.</p>${btn("new", "Deploy agent", "add")}`;
  const list = (items) =>
    items.map((b) => `<option value="${b.id}">${esc(b.name)}${twin(b.id) ? ", slot " + b.id : ""}</option>`).join("");
  const other = all.find((b) => b.id !== from[0].id);
  return `<form id="link"><label>From<select name="from">${list(from)}</select></label><label>To<select name="to">${all.map((b) => `<option value="${b.id}" ${b === other ? "selected" : ""}>${esc(b.name)}${twin(b.id) ? ", slot " + b.id : ""}</option>`).join("")}</select></label><label>Messages<select name="mode"><option value="ask">Ask me each time</option><option value="allow">Send freely</option></select></label><label class="both"><input type="checkbox" name="both"> Both ways</label><button class="primary">Allow</button></form>`;
}
async function renderComms() {
  [book, links] = await Promise.all([api("comms"), api("connections")]);
  if (current !== "comms") return;
  $("section").innerHTML =
    `<h1>Communications</h1><p>Choose who can start a conversation. Replies and overseer tasks have separate return paths.</p>
 <div id="communication-map"></div>
 <div class="box"><h2>Who can talk</h2><div id="links" class="fit">${linkRows()}</div>${linkForm()}</div>
 <div class="box" id="channels" style="margin-top:20px"></div>
 <h2 class="feed-title">Messages</h2><div id="threads" class="fit cards" aria-live="polite">${threads()}</div>`;
  drawChannels();
  communicationMap = drawCommunicationMap($("#communication-map"), book);
  timer = setInterval(async () => {
    if (current !== "comms" || document.hidden || modal.open) return;
    try {
      const prior = book;
      const next = await api("comms?seen=" + encodeURIComponent(prior.version));
      if (current === "comms" && book === prior && !next.same) showBook(next);
    } catch {}
  }, 3000);
}
function showBook(next) {
  if (book?.links) {
    const had = new Set(book.links.map((l) => l.src + "," + l.dst));
    for (const l of next.links) if (!had.has(l.src + "," + l.dst)) newLinks.set(l.src + "," + l.dst, performance.now());
  }
  book = next;
  mail = { waiting: next.waiting };
  const badge = $("aside [data-act=comms] b");
  if (badge) badge.textContent = mail.waiting.length || "";
  if (current !== "comms") return;
  communicationMap?.update(next);
  put("#links", linkRows());
  put("#threads", threads());
}
// No free slot: the host helper adds more. The console restarts, so sign in again.
function makeRoom() {
  const now = bots.length,
    max = engineState.max_slots || 12;
  const sizes = [now + 1, now + 3, now + 7].filter((n) => n <= max);
  modal.innerHTML = `<div class="row between"><h2>Make room for more agents</h2>${btn("close", "Close", "", "plain")}</div>
 ${
   !sizes.length
     ? `<p>Genesis has room for ${now} agents, the most you can add here.</p>`
     : engineState.online
       ? `<p>All ${now === 1 ? "of your room, one agent, is" : now + " places are"} in use. Each extra place needs about 60 MB of memory. Genesis restarts for a few seconds and you sign in again. Your agents and chats stay.</p><div class="row">${sizes.map((n, i) => `<button type="button" class="${i === Math.min(1, sizes.length - 1) ? "primary" : ""}" data-slots="${n}">Room for ${n}</button>`).join("")}</div><p id="room-state" role="status"></p>`
       : '<p class="warn">The Genesis helper is not running, so room cannot be added. On Windows, run Start Genesis. On Linux, run <b>python3 engine_host.py start</b> in the Genesis folder.</p>'
 }`;
  modal.showModal();
}
async function addRoom(count) {
  await api("engines", { slots: count });
  const node = $("#room-state");
  node.textContent = "Making room. This takes up to a minute.";
  for (let i = 0; i < 80; i++) {
    await new Promise((r) => setTimeout(r, 1500));
    if (!node.isConnected || !modal.open) return;
    try {
      const s = await api("engines");
      if (!s.pending && s.failed) return (node.textContent = s.message);
    } catch {
      if ($("#login")) return; // restarted: api() already showed the sign-in screen
    }
  }
}
document.addEventListener("click", (e) => {
  const id = e.target.closest("[data-thread]")?.dataset.thread;
  if (id === undefined) return;
  if (!openThreads.delete(id)) openThreads.add(id);
  put("#threads", threads());
  $(`[data-thread="${CSS.escape(id)}"]`)?.focus();
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-mail],[data-unlink],[data-slots]");
  if (!b) return;
  b.disabled = true;
  try {
    if (b.dataset.slots) return await addRoom(Number(b.dataset.slots));
    if (b.dataset.mail) {
      const [id, answer] = b.dataset.mail.split(",");
      showBook(
        await api("comms", {
          action: "decide",
          id: Number(id),
          approve: answer === "yes",
        }),
      );
      if (current === null) paintHome();
      if (current === "approvals") await load("approvals");
    } else {
      const [from, to] = b.dataset.unlink.split(",");
      showBook(await api("comms", { action: "link", from, to, mode: null }));
    }
  } catch (err) {
    notice(err.message);
    b.disabled = false;
  }
});
document.addEventListener("change", async (e) => {
  if (!e.target.matches("[data-link]")) return;
  const [from, to] = e.target.dataset.link.split(",");
  try {
    showBook(
      await api("comms", { action: "link", from, to, mode: e.target.value }),
    );
    notice("Permission saved");
  } catch (err) {
    notice(err.message);
  }
});
document.addEventListener("submit", async (e) => {
  if (e.target.id !== "link") return;
  e.preventDefault();
  const v = e.target.elements,
    pair = { action: "link", mode: v.mode.value };
  const from = v.from.value,
    to = v.to.value;
  try {
    showBook(await api("comms", { ...pair, from, to }));
    if (v.both.checked)
      showBook(await api("comms", { ...pair, from: to, to: from }));
    notice("Permission saved");
  } catch (err) {
    notice(err.message);
  }
});
