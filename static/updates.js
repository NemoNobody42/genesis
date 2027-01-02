// Software updates: the box in Settings, and the notice on Overview when a new version is out.
// Shares ago with console.js.
let release = null; // what the server last said, shared with the sidebar and Overview
function updateCard() {
  if (!release?.notice) return "";
  return `<article class="box review"><h3>Resonance ${esc(release.release.version)} is available</h3><p>You have ${esc(release.installed)}.</p><div class="row">${btn("settings", "See update", "", "primary")}<button type="button" data-update="later">Later</button></div></article>`;
}
function updateText() {
  const { release: r, newer, problem, busy, message, failed } = release;
  if (busy) return esc(message || "Waiting for the Resonance helper.");
  if (failed && newer) return esc(message);
  if (problem) return esc(problem);
  if (newer) return `Version ${esc(r.version)} is available.`;
  if (r.empty) return `No releases published yet. Checked ${ago(r.checked)}.`;
  return r.version ? `Up to date. Checked ${ago(r.checked)}.` : "Not checked yet.";
}
function paintUpdates() {
  const box = $("#updates");
  if (!box || !release) return;
  const { release: r, newer, blocked, busy, hours, installed, page } = release;
  const row = (title, text, action) => `<div class="setting"><div><h3>${title}</h3><p>${text}</p></div>${action}</div>`;
  box.innerHTML = `<h2>Software updates</h2>
 ${row("Resonance " + esc(installed), `<span role="status">${updateText()}</span>`, `<button type="button" data-update="check" ${busy ? "disabled" : ""}>Check now</button>`)}
 ${row('<label for="update-hours">Automatic checks</label>', "Hours between checks. 0 turns them off. Only GitHub is asked, and nothing about you is sent.", `<input id="update-hours" type="number" min="0" max="168" step="1" value="${hours}">`)}
 ${newer ? `<details ${blocked ? "" : "open"}><summary>What is new in ${esc(r.version)}</summary><p class="notes">${esc(r.notes || "No release notes.")}</p></details>
 ${blocked ? `<p>${esc(blocked)}</p>` : ""}<div class="row">${blocked ? "" : `<button type="button" class="primary" data-update="install" ${busy ? "disabled" : ""}>Install ${esc(r.version)}</button>`}<a href="${esc(page)}" target="_blank" rel="noopener noreferrer">Open on GitHub</a></div>` : ""}
 ${row("Something not working?", "You see and edit the whole report before it goes to GitHub.", `<button type="button" data-report>Report a problem</button>`)}`;
}
// While an update runs, the console restarts, so failed reads are expected.
async function followUpdate() {
  while (release?.busy && current === "settings") {
    await new Promise((done) => setTimeout(done, 3000));
    try {
      const before = release.installed;
      release = await api("updates");
      if (release.installed !== before) return location.reload();
      if ($("#updates")) paintUpdates();
    } catch {}
  }
}
async function changeUpdates(body) {
  try {
    release = await api("updates", body);
  } catch (err) {
    notice(err.message);
    release = await api("updates").catch(() => release);
  }
  paintUpdates();
  if (current === null) paintHome();
}
document.addEventListener("click", async (e) => {
  const button = e.target.closest("[data-update]");
  if (!button || button.disabled) return;
  const action = button.dataset.update;
  if (action === "install" && !confirm(`Install Resonance ${release.release.version}? It checks the download first, then Resonance restarts and may ask you to sign in again. Your agents and settings are kept.`)) return;
  button.disabled = true;
  if (action === "check") button.textContent = "Checking…";
  await changeUpdates({ action, tag: release.release.tag });
  if (action === "install") followUpdate();
});
document.addEventListener("change", (e) => {
  if (e.target.id !== "update-hours") return;
  changeUpdates({ action: "hours", hours: e.target.value === "" ? -1 : Number(e.target.value) });
});
