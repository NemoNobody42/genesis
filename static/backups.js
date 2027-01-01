// Backups: the box in Settings. The helper beside Docker makes them, this only says where and when.
let backupState = null,
  backupWatch = null;
const sized = (n) => (n < 1e6 ? Math.max(1, Math.round(n / 1e3)) + " KB" : n < 1e9 ? (n / 1e6).toFixed(n < 1e7 ? 1 : 0) + " MB" : (n / 1e9).toFixed(1) + " GB");
function backupText() {
  const b = backupState;
  if (!b.online) return "The Genesis helper is not running, so no backups are made.";
  if (b.step) return esc(b.step) + "…";
  if (b.waiting) return "Starting…";
  if (b.failed) return `<strong>${esc(b.message)}</strong>`;
  if (b.good) return `Last backup ${date(b.good)}${b.files[0] ? `, ${sized(b.files[0].size)}` : ""}.`;
  return b.folder ? "No backup yet." : "Not set up. If this drive breaks, your agents and their memory are gone.";
}
function paintBackups() {
  const box = $("#backups");
  if (!box || !backupState) return;
  const b = backupState;
  box.innerHTML = `<h2>Backups</h2><p>A copy of every chat, memory, setting and key. Keep it private, on another drive than Genesis.</p>
 <form id="backup-form"><label>Folder<input name="folder" value="${esc(b.folder)}" maxlength="240" placeholder="D:\\Genesis backups" spellcheck="false" autocomplete="off"></label>
 <label class="check"><input type="checkbox" name="on" ${b.on ? "checked" : ""}> Back up every day</label>
 <div class="row"><label>At<input type="time" name="at" value="${esc(b.at)}" required></label><label>Keep<input type="number" name="keep" min="1" max="60" value="${b.keep}" required></label></div>
 <div class="row"><button class="primary">Save backups</button><button type="button" data-backup="now" ${b.folder && b.online && !b.waiting && !b.step ? "" : "disabled"}>Back up now</button></div></form>
 <p id="backup-status" role="status">${backupText()}</p>
 ${b.files.length ? `<details><summary>${b.files.length} kept</summary><ul>${b.files.map((f) => `<li>${esc(f.name)} · ${sized(f.size)}</li>`).join("")}</ul></details>` : ""}`;
  followBackup();
}
async function showBackups() {
  backupState = await api("backups");
  paintBackups();
}
function followBackup() {
  clearTimeout(backupWatch);
  if (!backupState.waiting && !backupState.step) return;
  backupWatch = setTimeout(async () => {
    if (!$("#backups")) return;
    const running = backupState;
    backupState = await api("backups").catch(() => running);
    // Only the words change while it runs, so what the owner is typing stays.
    if (backupState.waiting || backupState.step) {
      $("#backup-status").innerHTML = backupText();
      followBackup();
    } else if ($("#backup-form").contains(document.activeElement)) $("#backup-status").innerHTML = backupText();
    else paintBackups();
  }, 2000);
}
document.addEventListener("click", async (e) => {
  const button = e.target.closest("[data-backup]");
  if (!button) return;
  button.disabled = true;
  try {
    backupState = await api("backups", { action: "now" });
    paintBackups();
  } catch (err) {
    button.disabled = false;
    notice(err.message);
  }
});
document.addEventListener("submit", async (e) => {
  if (e.target.id !== "backup-form") return;
  e.preventDefault();
  const f = e.target.elements;
  try {
    backupState = await api("backups", { action: "save", folder: f.folder.value, on: f.on.checked, at: f.at.value, keep: Number(f.keep.value) });
    paintBackups();
    notice("Backups saved");
  } catch (err) {
    notice(err.message);
  }
});
