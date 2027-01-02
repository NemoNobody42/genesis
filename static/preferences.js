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
  keepLook();
});
document.addEventListener("click", (e) => {
  const name = e.target.closest("[data-reset]")?.dataset.reset;
  if (!name) return;
  delete localStorage[name];
  $("#" + name).value = setDial(name);
  keepLook();
});
// How Resonance looks follows the owner to every device. The browser keeps a copy, so a page starts in the right colors.
const LOOKS = ["theme", "hue", "vivid", "motion"];
let lookWaits = null;
const ownLook = () => Object.fromEntries(LOOKS.map((k) => [k, localStorage[k] === undefined ? null : k in DIALS ? Number(localStorage[k]) : localStorage[k]]));
function keepLook() {
  clearTimeout(lookWaits);
  lookWaits = setTimeout(async () => {
    try {
      await api("look", ownLook());
    } catch (err) {
      notice("The look is kept on this device only. " + err.message);
    }
    lookWaits = null;
  }, 500);
}
async function takeLook() {
  if (lookWaits) return;
  const kept = await api("look");
  if (lookWaits) return; // changed here in the meantime
  if (!Object.keys(kept).length) {
    // Nothing is kept yet. The first device with a look of its own shares it.
    if (Object.values(ownLook()).some((v) => v !== null)) keepLook();
    return;
  }
  if (JSON.stringify(kept) === JSON.stringify(ownLook())) return;
  for (const k of LOOKS) {
    if (kept[k] === null) delete localStorage[k];
    else localStorage[k] = kept[k];
  }
  document.body.classList.toggle("light", localStorage.theme === "light");
  for (const name in DIALS) {
    const now = setDial(name);
    if ($("#" + name)) $("#" + name).value = now;
  }
  showMotion();
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && profile.name && current !== "login") takeLook().catch(() => {});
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
  const text = systemStill.matches ? "Off, because your system asks for less motion." : motion.limited ? "Off. Backgrounds and rings stay still, on all your devices." : "Backgrounds drift and rings turn. Limit this if movement makes you feel unwell.";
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
      <p>Saved locally. Resonance doesn't use these for password recovery.</p>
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
 ${row("Appearance", `<span id="theme-state" role="status">${themeName()} theme</span> · on all your devices`, btn("theme", "Switch theme", "theme"))}
 ${row('<label for="hue">Color</label>', "Slide to recolor everything, on all your devices.", dialInput("hue", "color"))}
 ${row('<label for="vivid">Vibrancy</label>', "From gray to vivid. Agent and status colors stay the same.", dialInput("vivid", "vibrancy"))}
 ${motionRow()}
 ${row("Owner password", "Changing it signs out every session.", btn("password", "Change password", "key"))}
 <form id="session-form"></form>
 </section>
 <section class="box" aria-labelledby="set-inference"><h2 id="set-inference">Inference</h2>
 ${row("Endpoints", list.length ? `${connected} of ${list.length} connected. Set servers, keys, priority and assignments.` : "Add a model server so your agents can respond.", btn("endpoints", "Manage endpoints", "web"))}
 </section>
 <section class="box" id="set-search" aria-labelledby="set-web"></section>
 <section class="box" id="set-safety"></section>
 <section class="box" id="set-push"></section>
 <section class="box" id="set-voice"></section>
 <section class="box" id="set-links" aria-labelledby="set-connections"></section>
 <section class="box" id="set-stations" aria-labelledby="set-machines"></section>
 <section class="box" aria-labelledby="set-agents"><h2 id="set-agents">Agents</h2>${row("Agent slots", `${bots.length - bots.filter((b) => b.name === null).length} of ${bots.length} in use. Up to ${engineState.max_slots || 20}.`, `<button type="button" data-slots="open">${icon("add")}Add slots</button>`)}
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

// Messages scroll inside the chat, so the message box never moves. A chat opens
// at the newest message and stays there, unless the reader scrolls up. Then an
// arrow leads back. Other screens open at the top.
{
  const chats = ".stream, .talk-feed",
    seen = new WeakMap(); // each chat: whether it follows, and how it last looked
  const note = (box, s) => {
    Object.assign(s, { top: box.scrollTop, tall: box.scrollHeight, view: box.clientHeight });
    if (s.tall - s.view - s.top < 80) s.end = true;
    const arrow = box.querySelector("[data-latest]");
    if (arrow) arrow.hidden = s.end;
  };
  const keep = (box) => {
    const s = seen.get(box);
    if (!s) return;
    if (s.end) box.scrollTop = box.scrollHeight;
    note(box, s);
  };
  // Pictures that load late, a taller message box and a turned phone all land here.
  const sizes = new ResizeObserver((list) => new Set(list.map((x) => x.target.closest(chats))).forEach(keep));
  document.addEventListener(
    "scroll",
    (e) => {
      const box = e.target,
        s = seen.get(box);
      if (!s) return;
      // Only the reader moves up in a chat that kept its size.
      if (box.scrollTop < s.top - 1 && box.scrollHeight === s.tall && box.clientHeight === s.view) s.end = false;
      note(box, s);
    },
    { passive: true, capture: true },
  );
  document.addEventListener(
    "click",
    (e) => {
      const box = e.target.closest?.(chats),
        s = seen.get(box);
      if (!s) return;
      if (e.target.closest("[data-latest]")) {
        s.end = true;
        box.focus({ preventScroll: true }); // the arrow is about to go
        keep(box);
      } else if (e.target.closest("summary, button")) {
        s.end = false; // what was opened stays in view
        requestAnimationFrame(() => note(box, s));
      }
    },
    true,
  );
  // Whoever sends a message wants to see it arrive.
  document.addEventListener(
    "submit",
    (e) => {
      const box = e.target.matches("#chat, [data-setup-talk], [data-side-form]") && e.target.parentElement.querySelector(chats);
      if (!seen.has(box)) return;
      seen.get(box).end = true;
      keep(box);
    },
    true,
  );
  let feedNode = null,
    title = "";
  const watcher = new MutationObserver((changes) => {
    for (const box of document.querySelectorAll(chats)) {
      const opened = changes.some((c) => [...c.addedNodes].some((n) => n.contains(box)));
      if (opened || !seen.has(box)) {
        seen.set(box, { end: true });
        for (const node of [box, ...box.children]) sizes.observe(node);
      }
      if (opened || changes.some((c) => box.contains(c.target))) keep(box);
    }
    const node = document.querySelector("#feed"),
      heading = document.querySelector("header span")?.textContent ?? "";
    if (node ? node !== feedNode : heading !== title) window.scrollTo(0, 0);
    feedNode = node;
    title = heading;
  });
  for (const part of ["#app", "#companion"]) watcher.observe(document.querySelector(part), { childList: true, subtree: true });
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
