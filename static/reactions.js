// Emoji on a message: yours on what an agent says, its own on what it was told. See reactions.py.
const REACTIONS = { like: ["👍", "Like"], heart: ["❤️", "Heart"], care: ["🫂", "Hug"], laugh: ["😂", "Laugh"], cry: ["😢", "Cry"], mad: ["😠", "Mad"] };
const reactionName = (emoji) => Object.values(REACTIONS).find(([e]) => e === emoji)?.[1] || "Reaction";
const reactPicker = (m, slot) =>
  m.role === "assistant" && m.id > 0
    ? `<details class="react"><summary title="React" aria-label="React to this message">${icon("smile")}</summary><div role="group" aria-label="Reactions">${Object.entries(REACTIONS)
        .map(([kind, [emoji, name]]) => `<button type="button" class="plain" data-react="${slot}/${m.id}/${kind}" title="${name}" aria-label="${name}" aria-pressed="${m.reactions?.owner === emoji}">${emoji}</button>`)
        .join("")}</div></details>`
    : "";
// `name` is the agent whose chat this is.
function reactionRow(m, slot, name) {
  const all = Object.entries(m.reactions || {});
  if (!all.length) return "";
  return `<div class="reactions">${all
    .map(([who, emoji]) => {
      if (who === "owner" && m.id > 0) {
        const kind = Object.keys(REACTIONS).find((k) => REACTIONS[k][0] === emoji);
        return `<button type="button" data-react="${slot}/${m.id}/${kind}" title="Your reaction. Select to take it back" aria-label="Your reaction: ${reactionName(emoji)}. Take it back">${emoji}</button>`;
      }
      const by = esc(who === "me" ? name : who === "owner" ? "You" : who);
      return `<span title="${by}: ${reactionName(emoji)}" role="img" aria-label="${by} reacted: ${reactionName(emoji)}">${emoji}</span>`;
    })
    .join("")}</div>`;
}
document.addEventListener("click", async (e) => {
  for (const open of document.querySelectorAll(".react[open]")) if (!open.contains(e.target)) open.open = false;
  const button = e.target.closest("[data-react]");
  if (!button) return;
  const [slot, id, kind] = button.dataset.react.split("/"),
    lists = [current === slot && state?.messages, older.slot === slot && older.rows, side.slot === slot && side.state?.messages, talkBox && talk.slot === slot && talk.messages].filter(Boolean),
    rows = lists.flatMap((l) => l.filter((m) => m.id === Number(id)));
  const again = rows[0]?.reactions?.owner === REACTIONS[kind][0]; // the same one takes it back
  try {
    const now = await api(slot + "/react", { id: Number(id), kind: again ? null : kind });
    for (const m of rows) m.reactions = now.reactions;
    if (current === slot && tab === "Chat") feed();
    if (side.slot === slot && !side.box.hidden) await readSide();
    if (talkBox) drawTalk();
  } catch (err) {
    notice(err.message);
  }
});
