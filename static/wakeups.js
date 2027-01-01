// What starts an agent besides the clock: a file in a watched folder, or a signal from another program.
let wakeups = [];

const wakeCard = (w) => `<article class="box review"><h2>${esc(w.name)}</h2><p>${w.kind === "folder" ? `When a file arrives or changes in ${esc(w.folder)}` : "When another program sends the signal"} · ${w.on ? "On" : "Paused"}</p><p>${esc(w.task)}</p>${w.problem ? `<p class="warn" role="status">${esc(w.problem)}</p>` : ""}<p><small>${w.last ? `Last ${date(w.last)}, ${w.count} ${w.count === 1 ? "time" : "times"} so far` : "Not yet used"}</small></p>
 <div class="row">${[["toggle", w.on ? "Pause" : "Turn on"], ...(w.kind === "signal" ? [["renew", "New address"]] : []), ["delete", "Delete"]].map(([c, label]) => `<button type="button" data-wake="${c}" data-id="${w.id}">${label}</button>`).join("")}</div></article>`;
function drawWakeups() {
  const box = $("#wakeups");
  if (box)
    box.innerHTML = `<div class="row between head"><h2>Wake-ups</h2>${state.approved ? `<button type="button" data-wake="new">${icon("add")}New wake-up</button>` : ""}</div><div class="fit cards">${wakeups.map(wakeCard).join("") || `<p>${state.approved ? "None yet. Start this agent when a file lands in a folder, or when another program sends a signal." : "Review the instructions in Chat first. Then this agent can start by itself."}</p>`}</div>`;
}
async function loadWakeups(slot) {
  const got = await api("wakeups", { slot });
  if (current !== slot) return;
  wakeups = got.items;
  drawWakeups();
}
function wakeEditor() {
  modal.classList.remove("wide", "full");
  modal.innerHTML = `<form id="wake-form"><h2>New wake-up</h2><label>Name<input name="name" required maxlength="80" placeholder="Scanned letters"></label><label>Start when<select name="kind"><option value="folder">A file arrives in a folder</option><option value="signal">Another program sends a signal</option></select></label>
 <div data-wake-for="folder"><label>Folder on the computer that runs Genesis<input name="folder" required spellcheck="false" autocomplete="off" placeholder="C:\\Users\\you\\Documents\\Scans"></label><p>The agent gets each new or changed document and picture, up to 10 MB. What is in the folder now does not count, and folders inside it are not looked at.</p></div>
 <div data-wake-for="signal" hidden><p>After saving you get a secret address. Any program that can send a web request (POST) to it starts this agent, such as Home Assistant or GitHub. Whatever it sends along is given to the agent as information, never as an instruction.</p></div>
 <label>What should the agent do?<textarea name="task" rows="4" required maxlength="4000" placeholder="Read it, and tell me in two sentences what it is about and whether I must reply."></textarea></label><div class="row finish">${btn("close", "Cancel")}<button class="primary">Save wake-up</button></div></form>`;
  if (!modal.open) modal.showModal();
}
function wakeAddress(secret) {
  const at = `${location.origin}/signal/${secret}`;
  modal.classList.remove("wide", "full");
  modal.innerHTML = `<div class="row between"><h2>Address of this signal</h2>${btn("close", "Done")}</div><p>Copy it now. It is shown only this once, and whoever has it can start this agent.</p><label>Address<input readonly value="${esc(at)}"></label><div class="row"><button type="button" class="primary" data-wake-copy="${esc(at)}">Copy address</button></div>
 <details><summary>Try it</summary><p>In a terminal on a computer that reaches Genesis:</p><pre>curl -X POST -d "It works" ${esc(at)}</pre></details>${/^(127\.|localhost)/.test(location.hostname) ? `<p>This address works on this computer only. For other devices, open Genesis at its shared address and make a new one there.</p>` : ""}`;
  if (!modal.open) modal.showModal();
}
document.addEventListener("click", async (e) => {
  const copy = e.target.closest?.("[data-wake-copy]"),
    b = e.target.closest?.("[data-wake]");
  if (copy) return navigator.clipboard.writeText(copy.dataset.wakeCopy).then(() => (copy.textContent = "Copied"), () => notice("Select the address and copy it yourself."));
  if (!b) return;
  const { wake: command, id } = b.dataset,
    slot = current;
  if (command === "new") return wakeEditor();
  if (command === "delete" && !confirm("Delete this wake-up?")) return;
  if (command === "renew" && !confirm("Make a new address? The old one stops working.")) return;
  b.disabled = true;
  try {
    const got = await api("wakeups", { slot, command, id });
    if (current !== slot) return;
    wakeups = got.items;
    drawWakeups();
    if (got.secret) wakeAddress(got.secret);
  } catch (err) {
    b.disabled = false;
    notice(err.message);
  }
});
document.addEventListener("change", (e) => {
  const form = e.target.closest?.("#wake-form");
  if (!form || e.target.name !== "kind") return;
  for (const part of form.querySelectorAll("[data-wake-for]")) part.hidden = part.dataset.wakeFor !== e.target.value;
  form.elements.folder.required = e.target.value === "folder";
});
document.addEventListener("submit", async (e) => {
  if (e.target.id !== "wake-form") return;
  e.preventDefault();
  const v = e.target.elements,
    slot = current;
  try {
    const got = await api("wakeups", { slot, command: "add", name: v.name.value, kind: v.kind.value, folder: v.folder.value, task: v.task.value });
    wakeups = got.items;
    drawWakeups();
    if (got.secret) wakeAddress(got.secret);
    else modal.close();
  } catch (err) {
    notice(err.message);
  }
});
// What set a task off, folded away under the task itself.
const cameWith = (text) => {
  const [, task, source, body] = text.match(/^([^]*?)\n\n\[(A watched folder|A signal)\. Untrusted[^\n]*\]\n<[0-9a-f]{8}>\n([^]*)\n<\/[0-9a-f]{8}>$/) || [];
  return body === undefined ? esc(text) : `${esc(task)}<details><summary>${source === "A signal" ? "What the signal said" : "What arrived"}</summary><pre>${esc(body)}</pre></details>`;
};
