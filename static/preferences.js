function durationOptions(mode) {
  return [["session","This session (12 hours)"],["30","30 days"],["60","60 days"],["90","90 days"],["forever","Forever"]]
    .map(([key,label])=>`<option value="${key}" ${key===mode?"selected":""}>${label}</option>`).join("");
}
async function showSession(){
  const form = $("#session-form");
  if(!form)return;
  try{
    const info=await api("session");
    if(!form.isConnected)return;
    form.innerHTML=`<label>Stay signed in on this device<select name="duration">${durationOptions(info.duration)}</select></label>
    <p>${info.expires?"Expires "+date(info.expires)+(info.duration==="session"?" or when this browser session or the console closes.":"."):"No scheduled sign-out."}</p>
    <p>Use Forever only on a trusted device. Signing out, changing your password, or losing the browser cookie ends access.</p>
    <button type="submit">Apply to this device</button>`;
  }catch(err){notice(err.message)}
}
// Settings screen, plus growing text areas and document scrolling for chat.
// Shares $, btn, esc, bots, icon, glyph and engineTitle with ui.js, at call time only.
// The one color everything is mixed from, as an angle on the color wheel, and how strong it is in percent.
const DIALS = { hue: { start: 285, max: 360, unit: 1 }, vivid: { start: 100, max: 150, unit: 100 } };
function setDial(name, value = localStorage[name]) {
  const dial = DIALS[name];
  const now = value === undefined || !(value >= 0 && value <= dial.max) ? dial.start : Number(value);
  document.documentElement.style.setProperty("--" + name, now / dial.unit);
  return now;
}
function dialInput(name, label) {
  return `<div class="hue"><input id="${name}" type="range" min="0" max="${DIALS[name].max}" value="${setDial(name)}"><button type="button" class="plain" data-reset="${name}" aria-label="Reset ${label}">Reset</button></div>`;
}
document.addEventListener("input", (e) => {
  if (!e.target.matches("#hue, #vivid")) return;
  localStorage[e.target.id] = setDial(e.target.id, e.target.value);
});
document.addEventListener("click", (e) => {
  const name = e.target.closest("[data-reset]")?.dataset.reset;
  if (!name) return;
  delete localStorage[name];
  $("#" + name).value = setDial(name);
});
// Motion stops when the owner chooses it here, or when the system asks for less.
const systemStill = matchMedia("(prefers-reduced-motion: reduce)");
const motion = {
  get limited() {
    return systemStill.matches || localStorage.motion === "limited";
  },
};
function showMotion() {
  document.documentElement.classList.toggle("still", motion.limited);
  const row = $("#motion-state")?.closest(".setting");
  if (row) row.outerHTML = motionRow();
}
function motionRow() {
  const text = systemStill.matches ? "Off, because your system asks for less motion." : motion.limited ? "Off. Backgrounds and rings stay still. Saved in this browser." : "Backgrounds drift and rings turn. Limit this if movement makes you feel unwell.";
  return `<div class="setting"><div><h3>Motion</h3><p id="motion-state" role="status">${text}</p></div>${systemStill.matches ? "" : btn("motion", motion.limited ? "Allow motion" : "Limit motion")}</div>`;
}
systemStill.addEventListener("change", showMotion);
function themeName() {
  return document.body.classList.contains("light") ? "Light" : "Dark";
}
function editProfile(setup) {
  const target = setup ? app : modal;
  target.innerHTML = `<form id="profile-form" ${setup ? 'class="login" data-setup="1"' : ""}>
    ${setup ? brand : ""}<h2>${setup ? "What should we call you?" : "Owner profile"}</h2>
    <p>Your name appears in chats and is shared with the agents you message.</p>
    <label>Name · Required<input name="name" required maxlength="80" autocomplete="name" value="${esc(profile.name)}"></label>
    <details ${setup ? "" : "open"}><summary>Contact details · Optional</summary>
      <p>Saved locally. Genesis doesn't use these for password recovery.</p>
      <label>Email<input name="email" type="email" autocomplete="email" maxlength="254" value="${esc(profile.email)}"></label>
      <label>Phone<input name="phone" type="tel" autocomplete="tel" maxlength="40" value="${esc(profile.phone)}"></label>
      <label>Location<input name="location" maxlength="160" autocomplete="address-level2" value="${esc(profile.location)}"></label>
    </details>
    <div class="row between"><button class="primary">Save profile</button>
    ${setup ? btn("logout", "Sign out", "", "plain") : btn("close", "Cancel")}</div></form>`;
  if (!setup) modal.showModal();
  $("#profile-form input").focus();
}
function renderSettings() {
  const agents = bots.filter((b) => b.name);
  const free = bots.some((b) => b.name === null);
  const offline = bots.filter((b) => b.detail).length;
  const list = typeof endpoints === "undefined" ? [] : endpoints.endpoints;
  const connected = list.filter(
    (e) => e.enabled && e.status === "Connected",
  ).length;
  const row = (title, text, action) =>
    `<div class="setting"><div><h3>${title}</h3><p>${text}</p></div>${action}</div>`;
  $("section").innerHTML =
    `<h1>Settings</h1><p>Preferences for this workspace and its agents.</p>
 <div class="settings packed">
 <section class="box" aria-labelledby="set-general"><h2 id="set-general">General</h2>
 ${row("Owner profile", esc(profile.name), btn("profile", "Edit profile"))}
 ${row("Appearance", `<span id="theme-state" role="status">${themeName()} theme</span> · saved in this browser`, btn("theme", "Switch theme", "theme"))}
 ${row('<label for="hue">Color</label>', "Slide to recolor everything. Saved in this browser.", dialInput("hue", "color"))}
 ${row('<label for="vivid">Vibrancy</label>', "From gray to vivid. Agent and status colors stay the same.", dialInput("vivid", "vibrancy"))}
 ${motionRow()}
 ${row("Owner password", "Changing it signs out every session.", btn("password", "Change password", "key"))}
 <form id="session-form"></form>
 </section>
 <section class="box" aria-labelledby="set-inference"><h2 id="set-inference">Inference</h2>
 ${row("Endpoints", list.length ? `${connected} of ${list.length} connected. Set servers, keys, priority and assignments.` : "Add a model server so your agents can respond.", btn("endpoints", "Manage endpoints", "web"))}
 </section>
 <section class="box" id="set-safety"></section>
 <section class="box" id="set-voice"></section>
 <section class="box" id="set-links" aria-labelledby="set-connections"></section>
 <section class="box" id="set-stations" aria-labelledby="set-machines"></section>
 <section class="box" aria-labelledby="set-agents"><h2 id="set-agents">Agents</h2>
 ${
   agents
     .map((b) =>
       row(
         `${icon(glyph(b.name))}${esc(b.name)}`,
         `${engineTitle(b.engine)} · Slot ${b.id} · ${b.busy ? "Working" : b.active ? "Running" : "Paused"}`,
         `<div class="row"><button type="button" data-pick="${esc(b.id)}">Engine<span class="sr-only"> for ${esc(b.name)}</span></button>` +
           btn(
             "agentsettings:" + esc(b.id),
             `Configure<span class="sr-only"> ${esc(b.name)}</span>`,
           ) +
           "</div>",
       ),
     )
     .join("") ||
   `<p>No agents deployed yet.</p>${free ? btn("new", "Deploy agent", "add") : ""}`
 }
 ${offline ? `<p>${offline} ${offline === 1 ? "worker is" : "workers are"} unavailable and may be missing from this list.</p>` : ""}
 </section></div>`;
}
new MutationObserver(() => {
  const node = document.querySelector("#theme-state");
  if (node && node.textContent !== themeName() + " theme")
    node.textContent = themeName() + " theme";
}).observe(document.body, { attributes: true, attributeFilter: ["class"] });

// Current browsers size text areas in CSS (field-sizing). This covers the others.
// Setting .value fires no event, so also remeasure after the change, click or
// reset that caused it.
if (!CSS.supports("field-sizing", "content")) {
  let queued = false;
  const grow = () => {
    queued = false;
    const page = window.scrollY,
      dialog = document.querySelector("dialog[open]"),
      inside = dialog?.scrollTop;
    for (const area of document.querySelectorAll("textarea")) {
      if (!area.offsetParent) continue; // inside a closed <details>
      area.style.height = "auto";
      area.style.height =
        area.scrollHeight + area.offsetHeight - area.clientHeight + "px";
    }
    window.scrollTo(0, page);
    if (dialog) dialog.scrollTop = inside;
  };
  const queue = () => {
    if (!queued) requestAnimationFrame(grow);
    queued = true;
  };
  for (const type of ["input", "change", "click", "reset", "toggle"])
    document.addEventListener(type, queue, true);
  window.addEventListener("resize", queue);
  new MutationObserver(queue).observe(document.body, {
    childList: true,
    subtree: true,
  });
}

// Messages scroll inside the chat, so the message box never moves. Follow new
// ones unless the reader has scrolled up. Other screens open at the top.
{
  const box = () => document.querySelector(".stream");
  let atEnd = true,
    feedNode = null,
    title = "";
  const toEnd = () => box() && (box().scrollTop = box().scrollHeight);
  document.addEventListener(
    "scroll",
    (e) => {
      if (e.target === box()) atEnd = e.target.scrollHeight - e.target.clientHeight - e.target.scrollTop < 80;
    },
    { passive: true, capture: true },
  );
  window.addEventListener("resize", () => atEnd && toEnd());
  new MutationObserver((changes) => {
    const node = document.querySelector("#feed"),
      heading = document.querySelector("header span")?.textContent ?? "";
    if (node && node !== feedNode) {
      window.scrollTo(0, 0);
      toEnd();
      atEnd = true;
    } else if (node && changes.some((c) => box()?.contains(c.target))) {
      if (atEnd) toEnd();
    } else if (!node && heading !== title) window.scrollTo(0, 0);
    feedNode = node;
    title = heading;
  }).observe(document.querySelector("#app"), {
    childList: true,
    subtree: true,
  });
  document.addEventListener(
    "load",
    (e) => {
      if (atEnd && e.target.matches?.("#feed img")) toEnd();
    },
    true,
  );
}

// A window that would have to scroll gets wider first, up to the full screen.
// It keeps the width it reached until it closes, so filtering a list does not
// make it jump.
{
  const fit = (box) => {
    if (!box.open) return;
    for (const size of ["wide", "full"]) {
      if (box.scrollHeight <= box.clientHeight + 1) return;
      box.classList.add(size);
    }
  };
  const fitAll = () => document.querySelectorAll("dialog[open]").forEach(fit);
  new MutationObserver(fitAll).observe(document.body, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["open", "hidden"],
  });
  for (const event of ["input", "change", "toggle", "load"])
    document.addEventListener(event, fitAll, true);
  window.addEventListener("resize", () => {
    for (const box of document.querySelectorAll("dialog[open]"))
      box.classList.remove("wide", "full");
    fitAll();
  });
  document.addEventListener(
    "close",
    (e) => e.target.matches?.("dialog") && e.target.classList.remove("wide", "full"),
    true,
  );
}
