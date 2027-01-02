// What was typed but not sent stays with its agent: in both chat windows, over a reload, on this device.
const drafts = {
  all() {
    try {
      return JSON.parse(localStorage.drafts || "{}") || {};
    } catch {
      return {};
    }
  },
  // A new agent in the same slot does not get what was meant for the one before.
  owner: (slot) => bots.find((b) => b.id === slot)?.name,
  of(slot) {
    const d = this.all()[slot];
    return d && d.name === this.owner(slot) ? d.text : "";
  },
  keep(slot, text) {
    const all = this.all();
    if (text.trim()) all[slot] = { name: this.owner(slot), text: text.slice(0, 20000) };
    else delete all[slot];
    try {
      localStorage.drafts = JSON.stringify(all);
    } catch {} // storage is full or off: the text is still in the box
  },
  // Once sent, unless something else was typed since.
  sent(slot, text) {
    if (this.of(slot).trim() === text) this.keep(slot, "");
  },
  clear: () => localStorage.removeItem("drafts"),
};
document.addEventListener("input", (e) => {
  if (e.target.matches("#chat textarea")) drafts.keep(current, e.target.value);
  else if (e.target.matches("[data-side-form] textarea")) drafts.keep(side.slot, e.target.value);
});
