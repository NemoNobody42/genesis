// The agents' web browser: installing it, and a live view in which the owner can take over.
const isBrowser = (i) => i.kind === "browser";
function browserNote(i) {
  const b = i.browser;
  if (!b) return "";
  if (b.pending) return `<p class="cloud-note" role="status">${esc(b.message || "Getting ready")}…</p>`;
  if (b.installed) return b.failed ? `<p class="cloud-note">The last change to the browser did not work. ${esc(b.message)}</p>` : "";
  return `<p class="cloud-note">${b.failed ? esc(b.message) + " " : ""}The browser is not installed yet. It is a download of about 250 MB, takes 1 GB on the disk, and runs in a sealed container.</p>`;
}
const browserButton = (i) =>
  !i.browser || i.browser.pending ? "" : i.browser.installed ? `<button type="button" class="plain" data-browser="install" title="Downloads the newest version with its security updates">Update browser</button><button type="button" class="plain" data-browser="remove">Uninstall</button>` : `<button type="button" class="primary" data-browser="install">Install browser</button>`;
const browserOpener = (i, b) => (isBrowser(i) && i.browser?.installed && access(i, b.id) ? `<button type="button" data-browser="watch" data-slot="${b.id}" aria-label="Open ${esc(b.name)}’s browser">Open its browser</button>` : "");
let browserWatch, browserBusy;
async function watchInstall() {
  clearTimeout(browserWatch);
  links = await api("connections").catch(() => links);
  redrawGrants();
  if (links.some((i) => i.browser?.pending)) browserWatch = setTimeout(watchInstall, 4000);
}
const liveKeys = { Enter: "Enter", Tab: "Next field", Backspace: "Delete back", Escape: "Escape" };
function liveView(slot) {
  const b = bots.find((x) => x.id === slot);
  modal.classList.remove("full");
  modal.classList.add("wide");
  modal.innerHTML = `<div class="live" data-slot="${slot}"><div class="row between"><h2>${esc(b.name)}’s browser</h2>${btn("close", "Done", "", "plain")}</div>
 <form id="live-open" class="row"><button type="button" data-live="back" aria-label="Back">←</button><input name="url" aria-label="Address" placeholder="https://" autocomplete="off" spellcheck="false"><button>Open</button></form>
 <button type="button" class="live-page" aria-label="The page. Click in it where you want to click"><img alt=""></button>
 <p id="live-state" role="status">Opening</p>
 <form id="live-type" class="row"><input name="text" type="password" aria-label="Text to type into the page" placeholder="Click a field in the picture, then type here" autocomplete="off"><label class="check"><input type="checkbox" name="show"> Show</label><button>Type it</button>${Object.entries(liveKeys).map(([k, label]) => `<button type="button" data-live="key" data-key="${k}">${label}</button>`).join("")}<button type="button" data-live="scroll" data-up="1">Up</button><button type="button" data-live="scroll">Down</button></form>
 <details><summary>About this view</summary><p>You see what ${esc(b.name)} sees. Once you click or type, ${esc(b.name)} waits until you are done. Sign in to a site here yourself, and ${esc(b.name)} stays signed in there. What you type is not logged, and ${esc(b.name)} is not told.</p><button type="button" data-live="forget">Sign out everywhere and close its pages</button></details></div>`;
  if (!modal.open) modal.showModal();
  live({ command: "look" });
}
async function live(body) {
  const box = $(".live");
  if (!box || (browserBusy && body.command === "look")) return;
  clearTimeout(browserWatch);
  browserBusy = true;
  try {
    const now = await api("browser", { slot: box.dataset.slot, ...body });
    if (!box.isConnected) return;
    box.querySelector("img").src = "data:image/jpeg;base64," + now.picture;
    const at = $("#live-open").elements.url;
    if (document.activeElement !== at) at.value = now.url === "about:blank" ? "" : now.url;
    $("#live-state").textContent = now.mine ? "You are at the wheel. Select Done to hand it back." : now.url === "about:blank" ? "No page is open." : now.title;
  } catch (err) {
    if (box.isConnected) $("#live-state").textContent = err.message;
  } finally {
    browserBusy = false;
  }
  if (box.isConnected && modal.open) browserWatch = setTimeout(() => live({ command: "look" }), 1500);
}
modal.addEventListener("close", () => {
  const box = $(".live");
  if (!box) return;
  clearTimeout(browserWatch);
  api("browser", { slot: box.dataset.slot, command: "release" }).catch(() => {});
  modal.innerHTML = "";
});
document.addEventListener("click", async (e) => {
  const page = e.target.closest?.(".live-page"),
    b = e.target.closest?.("[data-browser],[data-live]");
  if (page) {
    if (!e.detail) return; // from the keyboard there is no place to click
    const r = page.querySelector("img").getBoundingClientRect();
    return live({ command: "click", x: Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), y: Math.min(1, Math.max(0, (e.clientY - r.top) / r.height)) });
  }
  if (!b) return;
  try {
    if (b.dataset.live === "forget") {
      if (!confirm("Sign this browser out of every site?")) return;
      await api("browser", { slot: $(".live").dataset.slot, command: "forget" });
      modal.close();
      notice("Signed out everywhere");
    } else if (b.dataset.live) await live({ command: b.dataset.live, key: b.dataset.key, up: Boolean(b.dataset.up) });
    else if (b.dataset.browser === "watch") liveView(b.dataset.slot);
    else {
      if (b.dataset.browser === "remove" && !confirm("Uninstall the browser? Agents can no longer use it. Their sign-ins are kept.")) return;
      b.disabled = true;
      await api("browser", { command: b.dataset.browser });
      await watchInstall();
    }
  } catch (err) {
    b.disabled = false;
    notice(err.message);
  }
});
document.addEventListener("submit", async (e) => {
  if (!["live-open", "live-type"].includes(e.target.id)) return;
  e.preventDefault();
  if (e.target.id === "live-open") return live({ command: "open", url: e.target.elements.url.value });
  const field = e.target.elements.text,
    text = field.value;
  field.value = "";
  await live({ command: "text", text });
});
document.addEventListener("change", (e) => {
  if (e.target.name === "show" && e.target.form?.id === "live-type") e.target.form.elements.text.type = e.target.checked ? "text" : "password";
});
// A step that waits for approval, in words.
const browserStep = (r) => {
  const text = r.args.text === undefined ? "" : `<pre>${esc(r.args.text)}</pre>`;
  return `<p>${esc(r.args.what)} on this page. Expires ${date(r.expires)}</p><p><small>${esc(r.args.page)}</small></p>${text}${r.args.hour ? `<p>Your yes also lets it click and type on this site for the next hour. It still asks before final steps.</p>` : ""}`;
};
