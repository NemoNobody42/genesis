// The owner's own sign-in for an engine that has one, such as Antigravity with Google.
// Shares api, esc, icon, btn, notice, bots, engineState and modal with the other scripts, at call time only.
let accountTimer;
// An engine without a settings page of its own is signed in to from Resonance instead.
const hasAccount = (engine) => engineState.catalog.some((e) => e.id === engine && !e.panel);
const accountOf = (slot) => engineState.catalog.find((e) => e.id === bots.find((b) => b.id === slot)?.engine) || {};
// What to know before signing in, where it is more than having an account.
const accountNotes = {
};
// The maker's own page for the account. It opens in the owner's browser, with whatever sign-in is there.
const accountPages = {
  antigravity: "https://myaccount.google.com/",
};
function accountCard(slot, a) {
  const { id, title, maker, account } = accountOf(slot);
  const accountWait = accountWaits(title, maker);
  const go = (act, label, cls = "") => `<button type="button" class="${cls}" data-account="${act}" data-slot="${slot}">${label}</button>`;
  if (accountWait[a.state])
    return `<div class="box job"><span class="lamp busy" aria-hidden="true"></span><div><strong>${accountWait[a.state]}${a.state === "preparing" && a.part ? `, ${a.part}%` : ""}</strong><p>You can leave this page.</p></div></div>`;
  if (a.state === "waiting" && a.code)
    return `<div class="box account"><h2>Sign in to ${account}</h2>
 <ol><li>Copy this code. It works for 15 minutes.<div class="row"><output class="sign-code">${esc(a.code)}</output><button type="button" data-copy-code="${esc(a.code)}">Copy</button></div></li>
 <li><a class="button primary" href="${esc(a.link)}" target="_blank" rel="noopener noreferrer">Open ${maker}'s sign-in page<span class="sr-only"> (opens a new tab)</span></a></li>
 <li>Sign in there and enter the code. This page notices when you are done.</li></ol>
 <div class="row">${go("cancel", "Cancel", "plain")}</div><small>Only enter this code on the page this button opens, and give it to no one.</small></div>`;
  if (a.state === "waiting")
    return `<form class="box account" data-account-form="${slot}"><h2>Sign in to ${account}</h2>
 <ol><li><a class="button primary" href="${esc(a.link)}" target="_blank" rel="noopener noreferrer">Open ${maker}'s sign-in page<span class="sr-only"> (opens a new tab)</span></a></li>
 <li><label>${maker} then shows a code. Paste it here.<input name="code" type="password" autocomplete="off" spellcheck="false" maxlength="3500" required></label></li></ol>
 <div class="row"><button class="primary">Finish sign-in</button>${go("cancel", "Cancel", "plain")}</div><small>Only paste a code from a page you opened with this button.</small></form>`;
  if (a.state === "failed") return `<div class="box"><h2>${title} is not ready</h2><p class="warn">${esc(a.why)}</p>${go("retry", "Try again", "primary")}</div>`;
  if (a.state === "out")
    return `<div class="box"><h2>Sign in to use this agent</h2>${a.why ? `<p class="warn">${esc(a.why)}</p>` : ""}<p>${title} runs on your ${account} account and uses what your plan includes. You sign in on ${maker}'s own page. Resonance never sees your password, and the sign-in stays in this agent's sealed container.</p>${accountNotes[id] ? `<p>${accountNotes[id]}</p>` : ""}<p>Messages to this agent go to ${maker}.</p>${go("start", "Sign in", "primary")}</div>`;
  return "";
}
const accountWaits = (title, maker) => ({
  preparing: `Getting ${title} from ${maker}`,
  checking: "Checking the sign-in",
  opening: `Asking ${maker} for a sign-in page`,
  finishing: "Finishing the sign-in",
});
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
  if (!a || a.state !== "in") accountTimer = setTimeout(() => watchAccount(slot), a && !accountWaits()[a.state] && a.state !== "waiting" ? 15000 : 2000);
}
function paintAccount(node, slot, a) {
  // A card that did not change stays, so that a half-typed code does too.
  const key = a ? [a.state, a.part, a.link, a.code, a.why].join() : "gone";
  if (node.dataset.key === key) return;
  node.dataset.key = key;
  node.innerHTML = a ? accountCard(slot, a) : `<div class="box job"><span class="lamp busy" aria-hidden="true"></span><div><strong>${accountOf(slot).title} is starting</strong></div></div>`;
}
async function accountWindow(slot) {
  const a = await api(slot + "/account", {}),
    { id, title, account } = accountOf(slot),
    page = accountPages[id] ? `<a class="button" href="${accountPages[id]}" target="_blank" rel="noopener noreferrer">Open ${account} account<span class="sr-only"> (opens a new tab)</span></a>` : "",
    name = esc(bots.find((b) => b.id === slot)?.name);
  modal.innerHTML = `<div class="row between"><h2>${name}'s ${account} account</h2>${btn("close", "Close", "", "plain")}</div>
 ${
   a.state !== "in"
     ? "<p>Not signed in. Close this window and use the card above the chat.</p>" + (page && `<div class="row">${page}</div>`)
     : `<p>Signed in. It uses what your ${account} plan includes.</p>
 ${a.models.length ? `<label>Model<select id="account-model">${a.models.map((m) => `<option value="${esc(m.id)}" ${m.id === a.model ? "selected" : ""}>${esc(m.name)}</option>`).join("")}</select></label>` : ""}
 <div class="row">${a.models.length ? `<button type="button" class="primary" data-account="model" data-slot="${slot}">Save model</button>` : ""}${page}<button type="button" data-account="out" data-slot="${slot}">Sign out of ${account}</button></div>`
 }<small class="engine-version">${title} ${esc(a.version)}</small>`;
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
  const code = e.target.closest("[data-copy-code]")?.dataset.copyCode;
  if (code)
    return navigator.clipboard?.writeText(code).then(() => notice("Code copied"), () => notice("Select the code and copy it")) ?? notice("Select the code and copy it");
  const b = e.target.closest("[data-account]");
  if (!b) return;
  const { account: action, slot } = b.dataset;
  if (action === "out" && !confirm(`Sign out of ${accountOf(slot).account}? This agent cannot answer until you sign in again.`)) return;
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
// An engine with an account brings its own models, so the guided setup asks for none.
document.addEventListener("change", (e) => {
  const model = e.target.name === "engine" && e.target.form?.querySelector("[data-own-models]");
  if (model) model.hidden = hasAccount(e.target.value);
});
