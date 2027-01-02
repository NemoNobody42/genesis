// Choosing a folder on the computer that runs Resonance. The helper there shows the folders. Typing one still works.
const folderField = (attrs, placeholder) =>
  `<div class="folder-field"><label>Folder<input name="folder" ${attrs} maxlength="240" placeholder="${placeholder}" spellcheck="false" autocomplete="off"></label><button type="button" data-folder="open" aria-expanded="false">${icon("folder")}Browse</button></div><div class="folder-pick" hidden></div>`;
function paintFolders(box, seen) {
  box.seen = seen;
  const { path, parent, folders, more, usable } = seen;
  box.innerHTML = `<div class="row between"><strong>${path ? esc(path) : "Drives and folders"}</strong><div class="row">${path ? `<button type="button" data-folder="go" data-path="${esc(parent)}">${icon("up")}${parent ? "Up" : "All drives"}</button>` : ""}<button type="button" class="plain" data-folder="close">Close</button></div></div>
 <div class="folder-list">${folders.map((f) => `<button type="button" data-folder="go" data-path="${esc(f.path)}">${icon("folder")}<span>${esc(f.name)}</span></button>`).join("") || "<p>No folders in here.</p>"}</div>${more ? "<small>There are more. Type the folder to reach one that is not listed.</small>" : ""}
 ${path ? `<div class="row folder-new"><input maxlength="80" aria-label="Name of a new folder" placeholder="New folder name" spellcheck="false" autocomplete="off"><button type="button" data-folder="make">Create folder</button>${usable ? '<button type="button" class="primary" data-folder="use">Use this folder</button>' : ""}</div>` : ""}<p role="status"></p>`;
}
async function goFolder(box, body) {
  const says = box.querySelector("[role=status]");
  for (const b of box.querySelectorAll("button:not([data-folder=close])")) b.disabled = true;
  if (says) says.textContent = body.make ? "Creating…" : box.seen ? "Opening…" : "Opening. The first look can take a few seconds.";
  try {
    const seen = await api("folders", body);
    if (!box.isConnected || box.hidden) return;
    paintFolders(box, seen);
    box.querySelector(".folder-list button, button")?.focus({ preventScroll: true });
    if (body.make) {
      useFolder(box);
      notice("Folder created and filled in");
    }
  } catch (e) {
    if (!box.isConnected) return;
    for (const b of box.querySelectorAll("button")) b.disabled = false;
    if (says) says.textContent = e.message;
    return e;
  }
}
function useFolder(box) {
  const field = box.previousElementSibling.querySelector("input");
  field.value = box.seen.path;
  field.dispatchEvent(new Event("input", { bubbles: true }));
}
function shutFolders(box) {
  box.hidden = true;
  box.previousElementSibling.querySelector("[data-folder]").setAttribute("aria-expanded", "false");
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-folder]");
  if (!b) return;
  const act = b.dataset.folder,
    box = b.closest(".folder-pick") || b.closest(".folder-field").nextElementSibling;
  if (act === "close" || (act === "open" && !box.hidden)) return shutFolders(box);
  if (act === "go") return goFolder(box, { path: b.dataset.path });
  if (act === "use") {
    useFolder(box);
    return shutFolders(box);
  }
  if (act === "make") {
    const name = box.querySelector(".folder-new input");
    return name.value.trim() ? goFolder(box, { path: box.seen.path, make: name.value.trim() }) : name.focus();
  }
  box.hidden = false;
  b.setAttribute("aria-expanded", "true");
  box.innerHTML = '<p role="status"></p>';
  // Starts where the field points, and at the drives when that is not there.
  const typed = box.previousElementSibling.querySelector("input").value.trim();
  if (typed && !(await goFolder(box, { path: typed }))) return;
  const failed = await goFolder(box, { path: "" });
  if (failed) {
    shutFolders(box);
    notice(failed.message);
  }
});
document.addEventListener("keydown", (e) => {
  // Enter makes the folder. It must not save the form around it.
  if (e.key !== "Enter" || !e.target.closest?.(".folder-new input")) return;
  e.preventDefault();
  e.target.closest(".folder-new").querySelector("[data-folder=make]").click();
});
