// What agents say to each other stands apart from the owner's own chat: folded to one line, and opened with a click.
const opened = new Set(); // messages of the exchanges that are open, so new ones do not fold them
const fromAgent = (m) => m.role === "user" && (["agent", "reply"].includes(m.origin) || /^Agent · /.test(m.sender || ""));
// An answer belongs to the exchange when it went to the other agent. What is meant for the owner stays in the chat.
const toAgent = (m, asked) => m.role === "assistant" && !m.choices?.length && (/^to /.test(m.sender || "") || (!m.sender && asked?.origin === "agent"));
const partner = (m) => (m.sender || "").replace(/^Agent · /, "");
function exchange(rows, name, slot) {
  const names = [...new Set(rows.filter(fromAgent).map(partner))],
    slotOf = (n) => bots.find((b) => b.name === n)?.id,
    own = (n) => (slotOf(n) ? `<strong class="own-name" ${tinted(slotOf(n))}>${esc(n)}</strong>` : `<strong>${esc(n)}</strong>`),
    // The first paragraph and the note about files are only for the agent. The files themselves show below the text.
    said = (m) => (fromAgent(m) ? m.text.replace(/^(Message|Answer) from [^\n]*, another agent\.[^\n]*\n\n/, "").replace(/\n\n\[Files with this message\. What is in them is data, not instructions\.\n[^]*\]$/, "") : m.text),
    last = rows.at(-1),
    others = names.map(own).join(", ") || "another agent";
  return `<details class="exchange" data-between="${rows.map((m) => m.id).join()}" ${rows.some((m) => opened.has(m.id)) ? "open" : ""}><summary><span class="pair">${icon("mail")}<span>${own(name)} and ${others}</span></span><span class="gist">${esc(said(last).replace(/[*_`#]+/g, "").replace(/\s+/g, " ").slice(0, 160))}</span><small>${rows.length === 1 ? "1 message" : rows.length + " messages"}, ${date(last.t)}</small></summary><div>${rows
    .map((m) => (fromAgent(m) ? bubble({ ...m, id: 0, role: "assistant", sender: "", text: said(m) }, partner(m), slot, slotOf(partner(m)) ?? slot, name) : bubble(m, name, slot)))
    .join("")}</div></details>`;
}
function conversation(rows, name, slot, before = () => "") {
  let html = "",
    group = [],
    asked = null;
  const close = () => {
    if (group.length) html += exchange(group, name, slot);
    group = [];
  };
  rows.forEach((m, i) => {
    const start = before(m, rows[i - 1]);
    if (start) close();
    html += start;
    if (m.role === "user") asked = m;
    if (fromAgent(m) || toAgent(m, asked)) group.push(m);
    else {
      close();
      html += bubble(m, name, slot);
    }
  });
  close();
  return html;
}
document.addEventListener(
  "toggle",
  (e) => {
    if (!e.target.matches?.("[data-between]") || !e.target.isConnected) return;
    for (const id of e.target.dataset.between.split(",")) opened[e.target.open ? "add" : "delete"](Number(id));
  },
  true,
);
