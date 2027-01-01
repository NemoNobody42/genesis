// Memory: changing and forgetting facts, and taking that back.
let factsShown = [],
  factsPast = [];
const factLine = (f) => f.map(esc).join(" → ");
const factList = (facts) => {
  factsShown = facts;
  return `<div class="fit narrow">${facts.map((f, i) => `<div class="line row between"><span>${factLine(f)}</span><span class="row"><button type="button" class="plain" data-fact="edit:${i}">Change</button><button type="button" class="plain" data-fact="forget:${i}">Forget</button></span></div>`).join("")}</div>`;
};
async function loadPast(slot) {
  const past = await request("graph", { past: true }).catch(() => []);
  const box = $("#past");
  if (!box || current !== slot) return;
  factsPast = past;
  box.innerHTML = past.length
    ? `<details><summary>Changed facts (${past.length})</summary>${past
        .map((p, i) => `<div class="line row between"><span><s>${factLine([p.a, p.b, p.c])}</s>${p.next ? "<br>Now: " + factLine([p.next.a, p.next.b, p.next.c]) : ""}<br><small>${p.next ? "Changed" : "Forgotten"} by ${p.who === "agent" ? esc(state.config.name) : "you"} · ${date(p.ended)}</small></span><span class="row"><button type="button" class="plain" data-fact="undo:${i}">Undo</button><button type="button" class="plain danger" data-fact="purge:${i}">Delete for good</button></span></div>`)
        .join("")}</details>`
    : "";
}
const asFact = ([a, b, c]) => ({ a, b, c });
async function changeFact(body, said) {
  const done = await request("graph", body);
  if (done.changed === false) throw Error("This fact is no longer there. Open Memory again.");
  const open = $("#past details")?.open;
  await panel();
  if (open && $("#past details")) $("#past details").open = true;
  notice(said);
}
document.addEventListener("click", async (e) => {
  const button = e.target.closest("[data-fact]");
  if (!button) return;
  const [what, i] = button.dataset.fact.split(":"),
    row = button.closest(".line");
  if (what === "edit") {
    row.innerHTML = `<form data-fact-form="${i}" class="row">${["Subject", "Relationship", "Object"].map((n, k) => `<input aria-label="${n}" value="${esc(factsShown[i][k])}" required maxlength="150">`).join("")}<button class="primary">Save</button><button type="button" data-fact="cancel:${i}">Cancel</button></form>`;
    return row.querySelectorAll("input")[2].focus();
  }
  if (what === "cancel") return panel();
  const p = factsPast[i];
  if (what === "purge" && !confirm("Delete this old fact for good? This cannot be undone.")) return;
  button.disabled = true;
  try {
    if (what === "forget") await changeFact({ change: asFact(factsShown[i]), to: null }, "Forgotten. Undo it under Changed facts.");
    if (what === "undo") await changeFact({ undo: { a: p.a, b: p.b, c: p.c } }, "Brought back");
    if (what === "purge") await changeFact({ purge: { a: p.a, b: p.b, c: p.c } }, "Deleted for good");
  } catch (err) {
    button.disabled = false;
    notice(err.message);
  }
});
document.addEventListener("submit", async (e) => {
  const i = e.target.dataset.factForm;
  if (i === undefined) return;
  e.preventDefault();
  const to = asFact([...e.target.querySelectorAll("input")].map((n) => n.value.trim()));
  await changeFact({ change: asFact(factsShown[i]), to }, "Changed. Undo it under Changed facts.").catch((err) => notice(err.message));
});
