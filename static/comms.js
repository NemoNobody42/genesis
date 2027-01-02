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
        `<article class="box review"><h3>${esc(m.src_name)} wants to message ${esc(m.dst_name)}</h3><pre>${esc(m.text)}</pre>${mailFiles(m)}${mailChoice(m)}</article>`,
    )
    .join("");
}
const mailFiles = (m) =>
  m.files?.length
    ? `<p class="mail-files"><small>With ${m.files.map((f) => `${esc(f.name)} (${f.left ? "too large to send" : docSize(f.size)})`).join(", ")}</small></p>`
    : "";
const mailChoice = (m) =>
  `<div class="row"><button type="button" class="primary" data-mail="${m.id},yes">Deliver</button><button type="button" data-mail="${m.id},no">Deny</button></div>`;
const known = (slot) => bots.find((b) => b.id === slot && b.name);
// Who may message whom: the sender's row, the receiver's column.
const grants = {
  allow: ["Freely", "check", "can message {to} freely"],
  ask: ["You approve", "bell", "can message {to}, and you approve each message"],
  off: ["Off", "minus", "cannot message {to}"],
};
const granted = (from, to) => book.links.find((l) => l.src === from && l.dst === to)?.mode || "off";
// A new permission starts with asking, so one click never lets messages go freely.
const nextGrant = { off: "ask", ask: "allow", allow: "off" };
const grantWords = (from, to, how) => `${known(from).name} ${grants[how][2].replace("{to}", () => known(to).name)}`;
function permissionGrid() {
  const all = bots.filter((b) => b.name),
    lead = known(teamState.overseer);
  if (all.length < 2) return `<p>You need two agents before they can talk.</p>${btn("new", "Deploy agent", "add")}`;
  const title = (b) => `${lamp(b)}<span>${esc(b.name)}${twin(b.id) ? `<small>Slot ${b.id}</small>` : ""}</span>`;
  const busy = new Set(book.messages.filter((m) => m.state === "working").map((m) => m.src + "," + m.dst));
  const cell = (a, b) => {
    if (a === b) return '<td><div class="self">Self</div></td>';
    const how = granted(a.id, b.id),
      pair = a.id + "," + b.id,
      words = esc(grantWords(a.id, b.id, how));
    return `<td><button type="button" class="grant ${how} ${busy.has(pair) ? "live" : ""}" data-grant="${pair}" title="${words}" aria-label="${words}. Change">${icon(grants[how][1])}<span>${grants[how][0]}</span></button></td>`;
  };
  return `<div class="grants ${all.length > 6 ? "many" : ""}" tabindex="0" role="region" aria-label="Who can message whom"><table style="--n:${all.length}"><thead><tr><th scope="col"><small>From</small></th>${all.map((b) => `<th scope="col" title="${esc(b.name)}"><small>To</small><span class="who">${title(b)}</span></th>`).join("")}</tr></thead><tbody>${all.map((a) => `<tr><th scope="row" title="${esc(a.name)}"><span class="who">${title(a)}</span></th>${all.map((b) => cell(a, b)).join("")}</tr>`).join("")}</tbody></table></div>
 <div class="grant-key">${Object.entries({ allow: "Sends freely", ask: "You approve each message", off: "Cannot message" }).map(([how, text]) => `<span class="${how}">${icon(grants[how][1])}<small>${text}</small></span>`).join("")}</div>${lead ? `<small>${esc(lead.name)} is the overseer, and can always give the others tasks.</small>` : ""}`;
}
// Conversations show only their last message until opened.
const openThreads = new Set();
const longMail = (m) => m.text.length > 260 || m.text.split("\n").length > 6;
function threads(messages = book.messages, empty = "Allow a pair above, then ask an agent in chat to talk to the other one.") {
  const groups = new Map();
  for (const m of messages) {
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
              return `<div class="mail ${reply ? "answer" : ""}"><div class="row between"><span><strong class="own-name" ${tinted(m.src)}>${esc(m.src_name)}</strong> to <strong class="own-name" ${tinted(m.dst)}>${esc(m.dst_name)}</strong></span><small>${ago(m.t)}</small></div><div class="said ${cut(m) ? "cut" : ""}">${esc(m.text)}</div>${mailFiles(m)}${text ? `<small class="state"><span class="lamp ${look}" aria-hidden="true"></span>${text}${m.detail ? ". " + esc(m.detail) : ""}</small>` : ""}${m.state === "waiting" ? mailChoice(m) : ""}</div>`;
            })
            .join("")}${more ? `<button type="button" class="plain" data-thread="${esc(id)}" aria-expanded="${all}">${label}<span class="sr-only"> between ${esc(list[0].src_name)} and ${esc(list[0].dst_name)}</span></button>` : ""}</article>`;
        },
      )
      .join("") ||
    `<div class="empty"><h2>No messages yet</h2><p>${empty}</p></div>`
  );
}
// The same log on an agent's own page: only what it sent and received.
let letters = { slot: null, messages: [], version: "", who: "" };
function lettersPanel(p, slot) {
  letters = { slot, messages: [], version: "", who: letters.slot === slot ? letters.who : "" };
  p.innerHTML = `<div class="row between" style="margin-bottom:16px"><div><h2 style="margin:0">Messages with other agents</h2><small>What ${esc(state.config.name)} sent and received.</small></div><div class="row"><span id="letters-who"></span>${btn("comms", "Who can message whom", "mail")}</div></div><div id="letters" class="fit cards" aria-live="polite"><p role="status">Loading…</p></div>`;
  return readLetters();
}
async function readLetters() {
  const { slot, version } = letters;
  const next = await api(`comms?agent=${slot}&seen=${encodeURIComponent(version)}`);
  if (letters.slot !== slot || letters.version !== version || next.same) return;
  Object.assign(letters, next);
  showLetters();
}
function showLetters() {
  const other = (m) => (m.src === letters.slot ? [m.dst, m.dst_name] : [m.src, m.src_name]),
    people = new Map(letters.messages.map(other));
  if (!people.has(letters.who)) letters.who = "";
  put("#letters-who", people.size > 1 ? `<select data-letters aria-label="Show messages with" style="width:auto;margin:0"><option value="">Everyone</option>${[...people].map(([id, name]) => `<option value="${id}" ${id === letters.who ? "selected" : ""}>${esc(name)}</option>`).join("")}</select>` : "");
  put("#letters", threads(letters.messages.filter((m) => !letters.who || other(m)[0] === letters.who), "Allow it to message another agent under Communications, then ask it in chat to talk to them."));
}
document.addEventListener("change", (e) => {
  if (!e.target.matches("[data-letters]")) return;
  letters.who = e.target.value;
  showLetters();
  $("[data-letters]")?.focus();
});
async function renderComms() {
  [book, links] = await Promise.all([api("comms"), api("connections")]);
  if (current !== "comms") return;
  $("section").innerHTML =
    `<h1>Communications</h1><p>Choose who can start a conversation. Replies and overseer tasks have separate return paths.</p>
 <div id="communication-map"></div>
 <div class="box"><h2>Who can message whom</h2><p>Read across: the agent on the left sends, the agent on top receives. Click a square to change it.</p><div id="grants">${permissionGrid()}</div></div>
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
  book = next;
  mail = { waiting: next.waiting };
  const badge = $("aside [data-act=comms] b");
  if (badge) badge.textContent = mail.waiting.length || "";
  if (current !== "comms") return;
  communicationMap?.update(next);
  const held = document.activeElement?.dataset.grant;
  put("#grants", permissionGrid());
  if (held) $(`[data-grant="${held}"]`)?.focus();
  put("#threads", threads());
}
// No free slot: the host helper adds more. The console restarts, so sign in again.
function makeRoom() {
  const now = bots.length,
    max = engineState.max_slots || 20,
    free = bots.filter((b) => b.name === null).length,
    busy = bots.filter((b) => b.name && b.busy).map((b) => b.name);
  modal.innerHTML = `<div class="row between"><h2>Agent slots</h2>${btn("close", "Close", "", "plain")}</div>
 ${
   now >= max
     ? `<p>Resonance has room for ${now} agents, the most you can add here.</p>`
     : engineState.online
       ? `<p>You have ${now} ${now === 1 ? "slot" : "slots"}, ${free ? `${free} of them free` : "all in use"}. You can go up to ${max}. Each one needs about 60 MB of memory, and more while its agent works. They cannot be taken away again here.</p><p>Resonance restarts for a few seconds, and you may have to sign in again. Your agents and chats stay.</p>${busy.length ? `<p class="warn">${esc(busy.join(", "))} ${busy.length === 1 ? "is" : "are"} working. Wait until that is done, or it is cut off.</p>` : ""}<div class="row slot-pick"><label>Slots<select id="slot-count">${Array.from({ length: max - now }, (_, i) => `<option>${now + i + 1}</option>`).join("")}</select></label><button type="button" class="primary" data-slots>Add slots</button></div><p id="room-state" role="status"></p>`
       : '<p class="warn">The Resonance helper is not running, so room cannot be added. On Windows, run Start Resonance. On Linux, run <b>python3 engine_host.py start</b> in the Resonance folder.</p>'
 }`;
  if (!modal.open) modal.showModal();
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
      const next = await api("bots");
      if (next.length >= count) {
        // Whoever stays signed in over the restart never sees the sign-in screen.
        engineState = s;
        bots = next;
        modal.close();
        notice(`There is room for ${next.length} agents now`);
        return await load(current);
      }
    } catch {
      if ($("#login")) return; // restarted: api() already showed the sign-in screen
    }
  }
  if (node.isConnected) node.textContent = "This is taking longer than usual. Close this and look again in a few minutes.";
}
document.addEventListener("click", (e) => {
  const id = e.target.closest("[data-thread]")?.dataset.thread;
  if (id === undefined) return;
  if (!openThreads.delete(id)) openThreads.add(id);
  $("#letters") ? showLetters() : put("#threads", threads());
  $(`[data-thread="${CSS.escape(id)}"]`)?.focus();
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-mail],[data-grant],[data-slots]");
  if (!b) return;
  b.disabled = true;
  try {
    if (b.dataset.slots === "open") {
      b.disabled = false;
      return makeRoom();
    }
    if ("slots" in b.dataset) return await addRoom(Number($("#slot-count").value));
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
      if ($("#letters")) await readLetters();
    } else {
      const [from, to] = b.dataset.grant.split(","),
        how = nextGrant[granted(from, to)];
      showBook(await api("comms", { action: "link", from, to, mode: how === "off" ? null : how }));
      $(`[data-grant="${b.dataset.grant}"]`)?.focus();
      notice(grantWords(from, to, how));
    }
  } catch (err) {
    notice(err.message);
    b.disabled = false;
  }
});
// How long an agent has to say who its answer is for, and how much two agents may say to each other.
async function showReplyRules(rules) {
  rules = rules || (await api("comms?brief=true")).rules;
  const node = $("#set-replies");
  if (!node) return;
  const pick = (name, label, text, values, words) =>
    `<div class="setting"><div><h3><label for="rule-${name}">${label}</label></h3><p>${text}</p></div><select id="rule-${name}" data-rule="${name}">${[...new Set([...values, rules[name]])]
      .sort((a, b) => a - b)
      .map((v) => `<option value="${v}" ${v === rules[name] ? "selected" : ""}>${words(v)}</option>`)
      .join("")}</select></div>`;
  node.innerHTML = `<h2>Agents talking to each other</h2><p>When another agent answers, yours chooses who its next words are for: that agent, you, or nobody.</p>
 ${pick("wait", "Time to choose", "If it does not choose in time, nothing is sent and its words stay in your chat.", [30, 60, 120, 300, 600], (v) => (v < 120 ? `${v} seconds` : `${Math.round(v / 60)} minutes`))}
 ${pick("share", "Messages each", "How many messages two agents may send each other in the period below, answers included. Older ones drop out one by one, so they can talk again. The agents see how many they have left. What you ask for in chat always goes through.", [0, 1, 2, 3, 5, 10, 20], (v) => (v ? String(v) : "No limit"))}
 ${pick("span", "Period", "The time over which those messages are counted.", [900, 1800, 3600, 10800, 21600, 43200, 86400], (v) => (v < 3600 ? `${Math.round(v / 60)} minutes` : v === 3600 ? "1 hour" : `${Math.round(v / 3600)} hours`))}`;
}
document.addEventListener("change", async (e) => {
  const rule = e.target.dataset?.rule;
  if (!rule) return;
  try {
    await api("comms", { action: "rules", [rule]: Number(e.target.value) });
    notice("Saved");
  } catch (err) {
    notice(err.message);
    showReplyRules().catch(() => {});
  }
});
