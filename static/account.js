// The owner's own sign-in for an engine that has one, such as Antigravity with Google.
// Shares api, esc, icon, btn, notice, bots, engineState and modal with the other scripts, at call time only.
let accountTimer;
// An engine without a settings page of its own is signed in to from Genesis instead.
const hasAccount = (engine) => engineState.catalog.some((e) => e.id === engine && !e.panel);
const accountWait = {
  preparing: "Getting Antigravity from Google",
  checking: "Checking the sign-in",
  opening: "Asking Google for a sign-in page",
  finishing: "Finishing the sign-in",
};
function accountCard(slot, a) {
  const go = (act, label, cls = "") => `<button type="button" class="${cls}" data-account="${act}" data-slot="${slot}">${label}</button>`;
  if (accountWait[a.state])
    return `<div class="box job"><span class="lamp busy" aria-hidden="true"></span><div><strong>${accountWait[a.state]}${a.state === "preparing" && a.part ? `, ${a.part}%` : ""}</strong><p>You can leave this page.</p></div></div>`;
  if (a.state === "waiting")
    return `<form class="box account" data-account-form="${slot}"><h2>Sign in to Google</h2>
 <ol><li><a class="button primary" href="${esc(a.link)}" target="_blank" rel="noopener noreferrer">Open Google's sign-in page<span class="sr-only"> (opens a new tab)</span></a></li>
 <li><label>Google then shows a code. Paste it here.<input name="code" type="password" autocomplete="off" spellcheck="false" maxlength="3500" required></label></li></ol>
 <div class="row"><button class="primary">Finish sign-in</button>${go("cancel", "Cancel", "plain")}</div><small>Only paste a code from a page you opened with this button.</small></form>`;
  if (a.state === "failed") return `<div class="box"><h2>Antigravity is not ready</h2><p class="warn">${esc(a.why)}</p>${go("retry", "Try again", "primary")}</div>`;
  if (a.state === "out")
    return `<div class="box"><h2>Sign in to use this agent</h2>${a.why ? `<p class="warn">${esc(a.why)}</p>` : ""}<p>Antigravity runs on your Google account and uses what your plan includes. You sign in on Google's own page. Genesis never sees your password, and the sign-in stays in this agent's sealed container.</p><p>Messages to this agent go to Google.</p>${go("start", "Sign in", "primary")}</div>`;
  return "";
}
// Shown above the chat until the agent is signed in.
async function watchAccount(slot) {
  clearTimeout(accountTimer);
  const node = $("#account");
  if (!node || current !== slot || !hasAccount(state.config?.engine)) return;
  let a = null;
  try {
    a = await api(slot + "/account", {});
  } catch {}
  if (current !== slot || !node.isConnected) return;
  paintAccount(node, slot, a);
  if (!a || a.state !== "in") accountTimer = setTimeout(() => watchAccount(slot), a && !accountWait[a.state] && a.state !== "waiting" ? 15000 : 2000);
}
function paintAccount(node, slot, a) {
  // A card that did not change stays, so that a half-typed code does too.
  const key = a ? [a.state, a.part, a.link, a.why].join() : "gone";
  if (node.dataset.key === key) return;
  node.dataset.key = key;
  node.innerHTML = a ? accountCard(slot, a) : '<div class="box job"><span class="lamp busy" aria-hidden="true"></span><div><strong>Antigravity is starting</strong></div></div>';
}
async function accountWindow(slot) {
  const a = await api(slot + "/account", {}),
    name = esc(bots.find((b) => b.id === slot)?.name);
  modal.innerHTML = `<div class="row between"><h2>${name}'s Google account</h2>${btn("close", "Close", "", "plain")}</div>
 ${
   a.state !== "in"
     ? "<p>Not signed in. Close this window and use the card above the chat.</p>"
     : `<p>Signed in. It uses what your Google plan includes.</p>
 ${a.models.length ? `<label>Model<select id="account-model">${a.models.map((m) => `<option value="${esc(m.id)}" ${m.id === a.model ? "selected" : ""}>${esc(m.name)}</option>`).join("")}</select></label>` : ""}
 <div class="row">${a.models.length ? `<button type="button" class="primary" data-account="model" data-slot="${slot}">Save model</button>` : ""}<button type="button" data-account="out" data-slot="${slot}">Sign out of Google</button></div>`
 }<small>Antigravity ${esc(a.version)}</small>`;
  if (!modal.open) modal.showModal();
}
async function accountChange(slot, body) {
  const a = await api(slot + "/account", body),
    node = $("#account");
  if (node && current === slot) paintAccount(node, slot, a);
  watchAccount(slot);
  return a;
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-account]");
  if (!b) return;
  const { account: action, slot } = b.dataset;
  if (action === "out" && !confirm("Sign out of Google? This agent cannot answer until you sign in again.")) return;
  b.disabled = true;
  try {
    if (action === "open") return await accountWindow(slot);
    await accountChange(slot, { action, ...(action === "model" ? { model: $("#account-model").value } : {}) });
    if (action === "model" || action === "out") {
      modal.close();
      notice(action === "out" ? "Signed out" : "Model saved");
    }
  } catch (err) {
    notice(err.message);
  } finally {
    b.disabled = false;
  }
});
document.addEventListener("submit", async (e) => {
  const form = e.target.closest?.("[data-account-form]");
  if (!form) return;
  e.preventDefault();
  const button = form.querySelector("button.primary");
  button.disabled = true;
  try {
    await accountChange(form.dataset.accountForm, { action: "code", code: form.elements.code.value.trim() });
  } catch (err) {
    notice(err.message);
    button.disabled = false;
  }
});
