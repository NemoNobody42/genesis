// Goals an agent works on by itself, its follow-ups, and the notes it keeps.
const goalStates = { working: "Working on it", paused: "Paused", blocked: "Needs you", done: "Done" };

function goalCard(g) {
  const done = g.steps.filter((s) => s.done).length,
    act = (command, label, cls = "") => `<button type="button" class="${cls}" data-goal="${command}" data-id="${g.id}">${label}</button>`;
  return `<article class="box review goal ${g.state}"><div class="row between"><h2>${esc(g.outcome)}</h2><strong class="goal-state">${goalStates[g.state]}</strong></div>
 ${g.steps.length ? `<progress max="${g.steps.length}" value="${done}" aria-label="${done} of ${g.steps.length} steps done"></progress><ol>${g.steps.map((s) => `<li class="${s.done ? "done" : ""}">${esc(s.text)}${s.done ? `<span class="sr-only">, done</span>` : ""}</li>`).join("")}</ol>` : ""}
 ${g.why ? `<p class="why">${esc(g.why)}</p>` : ""}${g.note ? `<details><summary>Its latest note</summary><p class="goal-note">${esc(g.note)}</p></details>` : ""}
 <p>${g.used} of ${g.most} sittings used.${g.next ? ` Next ${g.next * 1000 < Date.now() ? "as soon as it is free" : date(g.next)}.` : ""}</p>
 <div class="row">${g.state === "working" ? act("pause", "Pause goal") : ["paused", "blocked"].includes(g.state) ? act("continue", "Continue", "primary") : ""}${act("delete", "Remove")}</div></article>`;
}

function goalPanel() {
  if (state.config.engine !== "genesis") return "";
  const open = state.goals.filter((g) => g.state !== "done"),
    ended = state.goals.filter((g) => g.state === "done");
  return `<div class="row between head"><h2>Goals</h2>${state.approved ? `<button type="button" data-goal="new">${icon("add")}New goal</button>` : ""}</div>
 <div class="fit cards">${open.map(goalCard).join("") || `<p>${state.approved ? "Nothing under way. Ask in chat for something bigger, or select New goal. The agent keeps at it until it is done." : "Review the instructions in Chat first. Then this agent can take on goals."}</p>`}</div>
 ${ended.length ? `<details class="ended"><summary>${ended.length} finished</summary><div class="fit cards">${ended.map(goalCard).join("")}</div></details>` : ""}
 ${state.later.length ? `<div class="box review"><h2>Follow-ups</h2>${state.later.map((f) => `<div class="line row between"><span><small>${date(f.t)}</small> &nbsp; ${esc(f.what)}</span><button type="button" class="plain" data-goal="forget" data-id="${f.id}">Remove</button></div>`).join("")}</div>` : ""}
 <h2 class="head">Protocols</h2>`;
}

function notePanel() {
  if (!state.notes.length) return "";
  return `<div class="box"><h2>Notes</h2><p>Longer texts it keeps for itself.</p>${state.notes
    .map((n) => `<details class="kept"><summary>${esc(n.name)} <small>${date(n.t)}</small></summary><pre>${esc(n.text)}</pre><div class="row"><button type="button" data-goal="keep" data-id="${esc(n.name)}">Download</button><button type="button" data-goal="unnote" data-id="${esc(n.name)}">Delete note</button></div></details>`)
    .join("")}</div>`;
}

function goalEditor() {
  modal.innerHTML = `<form id="goal-form"><h2>New goal</h2><label>What should be true when it is done?<textarea name="outcome" rows="3" required maxlength="2000"></textarea></label><label>Steps, one per line<textarea name="steps" rows="5" placeholder="Leave empty and the agent plans them"></textarea></label><label>Sittings at most<input name="most" type="number" min="1" max="60" value="12" required></label><p>A sitting is one stretch of work. When they are used up, the agent stops and asks you. Approvals work as usual.</p><div class="row finish">${btn("close", "Cancel")}<button class="primary">Start goal</button></div></form>`;
  modal.showModal();
}

async function goalChange(body) {
  const slot = current;
  await api(slot + "/goal", body);
  if (current !== slot) return;
  state = await api(slot + "/state", {});
  await panel();
}

document.addEventListener("click", async (e) => {
  const b = e.target.closest?.("[data-goal]");
  if (!b) return;
  const { goal: command, id } = b.dataset;
  if (command === "new") return goalEditor();
  if (command === "keep") {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([state.notes.find((n) => n.name === id).text], { type: "text/markdown" }));
    link.download = id.replace(/[^\p{L}\p{N} _-]+/gu, " ").trim() + ".md";
    link.click();
    return setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }
  if (command === "delete" && !confirm("Remove this goal? What was already done stays done.")) return;
  if (command === "unnote" && !confirm("Delete this note?")) return;
  b.disabled = true;
  try {
    await goalChange({ command, id });
  } catch (err) {
    b.disabled = false;
    notice(err.message);
  }
});
document.addEventListener("submit", async (e) => {
  if (e.target.id !== "goal-form") return;
  e.preventDefault();
  const f = e.target.elements;
  try {
    await goalChange({ command: "create", outcome: f.outcome.value, steps: f.steps.value.split("\n").map((s) => s.trim()).filter(Boolean), most: +f.most.value });
    modal.close();
    notice("Goal started");
  } catch (err) {
    notice(err.message);
  }
});
