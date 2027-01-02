// The chat on the right of every page. It starts with the overseer. A tap on the name switches to another agent.
const side = { slot: null, pick: null, state: null, open: false, box: document.querySelector("#companion") };
const sideRoom = matchMedia("(min-width: 1280px)"); // enough to keep it beside the page
// The left sidebar folds to its icons. Each one is then named when pointed at.
function foldRail(change) {
  if (change) localStorage.rail = localStorage.rail === "slim" ? "full" : "slim";
  const slim = localStorage.rail === "slim";
  document.body.classList.toggle("slim", slim);
  for (const b of document.querySelectorAll("aside .rail button, aside .fold")) {
    const name = b.matches(".fold") ? (slim ? "Show the sidebar" : "Hide the sidebar") : b.textContent.trim().replace(/\s+/g, " ");
    if (b.matches(".fold")) {
      b.setAttribute("aria-label", name);
      b.setAttribute("aria-expanded", !slim);
    }
    if (b.matches(".fold") || (slim && name)) b.title = name;
    else if (name) b.removeAttribute("title");
  }
}
document.addEventListener("click", (e) => e.target.closest("[data-fold]") && foldRail(true));
const sideDocked = () => sideRoom.matches && localStorage.companion !== "closed";
function sideAgent() {
  const named = bots.filter((b) => b.name);
  return named.find((b) => b.id === side.pick) || named.find((b) => b.id === teamState.overseer) || named[0];
}
// An agent's own Chat page and the guided setup have their chat already.
const sideFits = () => !document.body.classList.contains("reading") && current !== "login" && current !== "guided" && Boolean(sideAgent()) && (sideAgent().id !== current || tab !== "Chat");
function showSide() {
  if (!profile.name || current === "login") closePane(); // signed out
  const fits = Boolean(profile.name) && sideFits(),
    shown = fits && (sideDocked() || side.open);
  document.body.classList.toggle("beside", shown && sideDocked());
  side.box.hidden = !shown;
  document.body.classList.toggle("tucked", fits && !shown);
  document.querySelector("#side-rail").hidden = !fits || shown;
  for (const b of document.querySelectorAll("[data-side=open]")) {
    b.hidden = !fits || shown;
    if (!fits) continue;
    b.title = "Chat with " + sideAgent().name;
    if (b.matches(".fold")) b.setAttribute("aria-label", b.title);
    b.innerHTML = b.matches(".fold") ? icon("panelright") + lamp(sideAgent()) : `${lamp(sideAgent())}<span><span class="ask-word">Chat with </span>${esc(sideAgent().name)}</span>`;
  }
  if (!shown) return;
  if (side.slot !== sideAgent().id) frameSide(sideAgent());
  drawSwitch();
  const text = side.box.querySelector("form textarea");
  if (text !== document.activeElement) text.value = drafts.of(side.slot);
  readSide().catch(() => {});
}
function frameSide(b) {
  side.slot = b.id;
  side.state = null;
  side.box.setAttribute("aria-label", "Chat with " + b.name);
  side.box.innerHTML = `<div class="side-head"><details class="switch"><summary></summary><div></div></details>${btn("bot:" + b.id, "Full chat", "", "plain")}<button type="button" class="plain" data-side="close" title="Hide this chat" aria-label="Hide this chat">${icon("panelright")}</button></div>
 <div class="talk-feed" tabindex="0" role="region" aria-label="Messages"><div data-side-feed aria-live="polite"></div>${latestButton}</div>
 <form data-side-form><textarea name="text" required rows="1" maxlength="16000" aria-label="Message ${esc(b.name)}"></textarea><button class="primary">Send</button>${stopButton('data-side="stop" hidden')}</form>`;
}
function drawSwitch() {
  const now = sideAgent(),
    row = (b) => `<button type="button" data-side="pick" data-slot="${b.id}" ${b === now ? 'aria-current="true"' : ""}>${lamp(b)}<span>${esc(b.name)}<small>${[esc(titles(b)), twin(b.id) && "Slot " + b.id, glowText(b)].filter(Boolean).join(", ")}</small></span></button>`;
  side.box.querySelector(".switch summary").innerHTML = `${lamp(now)}<strong>${esc(now.name)}</strong><span class="sr-only">, switch agent</span>`;
  side.box.querySelector(".switch div").innerHTML = bots.filter((b) => b.name).map(row).join("");
}
async function readSide() {
  const slot = side.slot,
    next = await api(slot + "/state", {});
  if (slot !== side.slot) return;
  side.state = next;
  const b = bots.find((x) => x.id === slot);
  if (b) Object.assign(b, { busy: next.busy, active: next.active, pausing: next.pausing });
  drawSwitch();
  const s = side.state;
  const feed = side.box.querySelector("[data-side-feed]");
  feed.innerHTML =
    conversation(s.messages, s.config.name, slot) +
      (s.busy ? `<p role="status">${s.pausing ? "Finishing the current step, then pausing." : "Working…"}</p>` : "") +
      (s.asks || []).map((a) => `<p><small>Read next</small> ${esc(a.text)}</p>`).join("") +
      cards(slot, s) || `<div class="empty"><p>Ask ${esc(s.config.name)} anything.</p></div>`;
  showPictures(side.box);
  showDrawings(side.box);
  const form = side.box.querySelector("form"),
    text = form.elements.text;
  text.disabled = form.querySelector(".primary").disabled = !s.active;
  text.placeholder = s.active ? "Message " + s.config.name + "…" : s.config.name + " is paused";
  form.querySelector(".primary").textContent = s.busy ? "Send next" : "Send";
  form.querySelector("[data-side=stop]").hidden = !s.busy;
}
setInterval(async () => {
  const s = side.state;
  if (side.box.hidden || document.hidden || modal.open || !s) return;
  try {
    const now = await api(side.slot + "/status", {});
    if (now.busy !== s.busy || now.active !== s.active || now.pausing !== s.pausing || now.revision !== s.logs[0]?.id) await readSide();
  } catch {} // it may be restarting. The next round tries again
}, 3500);
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-side]");
  if (!b) {
    side.box.querySelector(".switch[open]:not(:hover)")?.removeAttribute("open");
    // On a small screen the chat covers the page, so going somewhere closes it.
    if (e.target.closest("[data-act^='bot:']") && side.box.contains(e.target)) side.open = false;
    return;
  }
  const what = b.dataset.side;
  try {
    if (what === "stop") {
      await api(side.slot + "/stop", {});
      return await readSide();
    }
    if (what === "pick") {
      side.pick = b.dataset.slot;
      // Whose page is open needs no second chat beside it.
      if (!sideFits()) notice(sideAgent().name + "’s chat is the page you are on");
    } else {
      side.open = what === "open";
      if (sideRoom.matches) localStorage.companion = side.open ? "open" : "closed";
    }
    showSide();
    if (what !== "close") side.box.querySelector(matchMedia("(hover: hover)").matches ? "textarea" : ".talk-feed")?.focus();
    else [...document.querySelectorAll("[data-side=open]")].find((x) => x.offsetParent)?.focus();
  } catch (err) {
    notice(err.message);
  }
});
side.box.addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = e.target.elements.text,
    said = text.value.trim();
  if (!said) return;
  const slot = side.slot;
  text.value = "";
  try {
    await api(slot + "/chat", { text: said, mode: "chat" });
    drafts.sent(slot, said);
    await readSide();
  } catch (err) {
    if (!text.value) text.value = said;
    notice(err.message);
  }
});
side.box.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !sideDocked()) return side.box.querySelector("[data-side=close]").click();
  if (!e.target.matches("textarea") || e.key !== "Enter" || e.shiftKey || e.isComposing) return;
  e.preventDefault();
  e.target.form.requestSubmit();
});
sideRoom.addEventListener("change", () => current !== "login" && profile.name && showSide());
