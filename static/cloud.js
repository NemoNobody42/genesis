// Signing in to Google or Microsoft with the owner's own app. Resonance keeps the sign-in, agents never see it.
const cloudKinds = ["google", "microsoft", "workspace"];
const cloudSteps = {
  google: [
    ["Open", "https://console.cloud.google.com/projectcreate", "Google Cloud", "and create a project. It is free."],
    ["Under", "https://console.cloud.google.com/apis/library", "APIs and services, Library", ", turn on the ones you need: Gmail API, Google Calendar API, Google Drive API, Google Tasks API."],
    ["Fill in the", "https://console.cloud.google.com/auth/overview", "consent screen", ". Choose External, then Publish app, or the sign-in ends every 7 days."],
    ["Under", "https://console.cloud.google.com/auth/clients", "Clients", ", create a client of type Desktop app. Copy its ID and secret here."],
  ],
  microsoft: [
    ["Open", "https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade", "App registrations", "and select New registration."],
    ["Choose accounts in any directory and personal accounts. Leave the redirect address empty."],
    ["On the app's Authentication page, set Allow public client flows to Yes."],
    ["Copy the Application (client) ID here."],
  ],
  workspace: [
    ["Open", "https://api.slack.com/apps?new_app=1&manifest_json=%7B%22display_information%22%3A%7B%22name%22%3A%22Resonance%22%2C%22description%22%3A%22Lets%20my%20own%20agents%20look%20things%20up%20in%20Slack%22%7D%2C%22oauth_config%22%3A%7B%22scopes%22%3A%7B%22user%22%3A%5B%22channels%3Ahistory%22%2C%22channels%3Aread%22%2C%22chat%3Awrite%22%2C%22groups%3Ahistory%22%2C%22groups%3Aread%22%2C%22search%3Aread%22%2C%22users%3Aread%22%5D%7D%7D%2C%22settings%22%3A%7B%22org_deploy_enabled%22%3Afalse%2C%22socket_mode_enabled%22%3Afalse%2C%22token_rotation_enabled%22%3Afalse%7D%7D", "this prepared Slack form", ", choose your workspace, then Next and Create. It is free."],
    ["Select Install to Workspace and allow it. Some workspaces ask an administrator first."],
    ["Under OAuth and Permissions, copy the User OAuth Token. It starts with xoxp-."],
  ],
};
const cloudHelp = (kind) =>
  `<ol>${cloudSteps[kind].map(([a, url, text, b]) => `<li>${a}${url ? ` <a href="${url}" target="_blank" rel="noopener noreferrer">${text}</a>${/^[,.]/.test(b) ? "" : " "}${b}` : ""}</li>`).join("")}</ol>`;
const cloudFields = (i) =>
  `<div data-for="google microsoft workspace"><details class="cloud-steps" ${i.account ? "" : "open"}><summary>How to get these</summary><div id="cloud-help"></div></details><label id="app-box"><span id="app-label"></span><input name="app" required autocomplete="off" spellcheck="false" value="${esc(i.account?.app || "")}"></label><label><span id="extra-label"></span><input name="extra" autocomplete="off" spellcheck="false" value="${esc(i.account?.extra || "")}"></label></div>`;
function cloudForm(f, kind) {
  if (kind === "browser") {
    f.querySelector("[data-discover]").hidden = true;
    f.menu = f.loaded = true;
    return api("connections", { action: "discover", kind }).then((list) => f.isConnected && f.menu && f.box.show(list), (err) => notice(err.message));
  }
  if (!cloudKinds.includes(kind)) {
    if (f.menu) f.box.show([]);
    f.menu = false;
    f.querySelector("[data-discover]").hidden = false;
    return;
  }
  $("#cloud-help").innerHTML = cloudHelp(kind);
  $("#app-label").textContent = kind === "google" ? "Client ID" : "Application (client) ID";
  $("#app-box").hidden = kind === "workspace";
  f.elements.app.disabled = kind === "workspace"; // so an empty box does not stop the form
  $("#extra-label").textContent = kind === "workspace" ? "User OAuth token" : kind === "google" ? "Client secret" : "Directory (tenant) ID, only if the app is for one organization";
  f.elements.extra.type = kind === "microsoft" ? "text" : "password";
  f.querySelector("[data-discover]").hidden = true; // the list is always the same
  f.menu = f.loaded = true;
  api("connections", { action: "discover", kind })
    .then((list) => f.isConnected && f.menu && f.box.show(list))
    .catch((err) => notice(err.message));
}
function cloudNote(i) {
  if (!i.account) return "";
  const a = i.account;
  if (a.problem) return `<p class="cloud-note">${esc(a.problem)}</p>`;
  return a.signed && a.missing.length ? `<p class="cloud-note">Sign in again to allow: ${esc(a.missing.join(", ").toLowerCase())}.</p>` : "";
}
const cloudButton = (i) =>
  !i.account ? "" : `<button type="button" data-cloud-in="${i.id}" ${i.account.signed && !i.account.missing.length ? "" : 'class="primary"'}>${i.account.signed ? "Sign in again" : "Sign in"}</button>${i.account.signed ? `<button type="button" class="plain" data-cloud-out="${i.id}">Sign out</button>` : ""}`;
let cloudWatch;
async function signIn(id, slot) {
  const item = links.find((x) => x.id === id),
    name = esc(item.login ? item.name : kinds[item.kind][0]);
  clearInterval(cloudWatch);
  let { accounts } = await api("cloud", { action: "start", id });
  const wait = accounts[id].waiting;
  if (!wait && accounts[id].signed) {
    links = await api("connections");
    redrawGrants();
    notice(`Signed in as ${accounts[id].account}`);
    return slot ? grantEditor(id, slot) : modal.close();
  }
  if (!wait) return notice(accounts[id].problem || "The sign-in did not start. Try again.");
  modal.classList.remove("wide", "full");
  const ask = item.login ? "Its own page asks whether Resonance may use your account there. Check that the address is the one you expect." : `${name} asks you to allow what you ticked. If it warns that the app is not verified, that is your own app: select Advanced, then continue.`;
  modal.innerHTML = `<div class="row between"><h2>Sign in to ${name}</h2>${btn("close", "Not now", "", "plain")}</div>
 ${wait.code ? `<p>Open the page, sign in and enter this code:</p><p class="cloud-code"><strong>${esc(wait.code)}</strong><button type="button" data-cloud-copy="${esc(wait.code)}">Copy</button></p>` : `<p>${ask}</p>`}
 <p><a class="button primary" href="${esc(wait.link)}" target="_blank" rel="noopener noreferrer">Open ${name}</a></p>
 <p role="status" id="cloud-state">Waiting for you to finish there.</p>
 ${wait.code ? "" : `<details class="cloud-steps"><summary>On another device?</summary><p>After you allow access, the browser shows a page that does not load. Copy its whole address and paste it here.</p><form id="cloud-paste" class="row"><input name="address" aria-label="Address of that page" required autocomplete="off"><button>Finish</button></form></details>`}`;
  if (!modal.open) modal.showModal();
  const here = $("#cloud-state");
  cloudWatch = setInterval(async () => {
    if (!here.isConnected || !modal.open) return clearInterval(cloudWatch);
    const now = await api("cloud").catch(() => null);
    const a = now?.accounts[id];
    if (!a || a.waiting || !here.isConnected) return;
    clearInterval(cloudWatch);
    links = await api("connections");
    redrawGrants();
    if (a.problem || !a.signed) {
      here.textContent = a.problem || "The time to sign in ran out. Close this and start again.";
      return;
    }
    notice(`Signed in${a.account ? " as " + a.account : ""}`);
    if (item.login && !item.allow.length) linkEditor(id, slot); // now its tools can be read
    else if (slot) grantEditor(id, slot);
    else modal.close();
  }, 2000);
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-cloud-in],[data-cloud-out],[data-cloud-copy]");
  if (!b) return;
  try {
    if (b.dataset.cloudCopy) {
      await navigator.clipboard.writeText(b.dataset.cloudCopy);
      b.textContent = "Copied";
    } else if (b.dataset.cloudIn) await signIn(b.dataset.cloudIn);
    else {
      if (!confirm("Sign out of this account? Agents can no longer use it until you sign in again.")) return;
      await api("cloud", { action: "forget", id: b.dataset.cloudOut });
      links = await api("connections");
      redrawGrants();
    }
  } catch (err) {
    notice(err.message);
  }
});
document.addEventListener("submit", async (e) => {
  if (e.target.id !== "cloud-paste") return;
  e.preventDefault();
  try {
    await api("cloud", { action: "finish", address: e.target.elements.address.value.trim() });
  } catch (err) {
    notice(err.message);
  }
});
