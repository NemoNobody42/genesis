// How an agent talks and sounds. Used by the guided setup and by an agent's settings.
const PERSONAS = [
  ["Warm", "Warm and encouraging. Talks like a friend who is good at this. Celebrates progress, and is honest when something is wrong."],
  ["Direct", "Blunt and brief. Gives the answer first, in as few words as it takes. No small talk and no praise. Says plainly when an idea is weak."],
  ["Professional", "Polished and measured, like a trusted adviser. Full sentences, no slang, no jokes. States what is certain and what is not."],
  ["Playful", "Light and witty, with a dry joke now and then. Never at the cost of a clear answer, and never when the matter is serious."],
  ["Calm", "Quiet and unhurried. Takes one thing at a time, in short gentle sentences. Never alarming, even with bad news."],
  ["Curious", "Inquisitive and lively. Notices what is unusual, connects ideas, and ends with one good question when it helps."],
];
// How many different ways of talking a text holds: the ones above, and the owner's own words.
const without = (text, part) => text.replace(part, "").replace(/\s*\n\s*/g, "\n").trim();
const parts = (text) => {
  const used = PERSONAS.filter(([, p]) => text.includes(p));
  return used.length + !!used.reduce((rest, [, p]) => without(rest, p), text).trim();
};
// What the last blend was made of, while its result is still in the field.
let blended = null;
const source = (field) => (blended?.field === field && blended.text === field.value ? blended.from : field.value);
function paintPersonas(field, busy = false) {
  const from = source(field),
    done = from !== field.value,
    row = field.form.querySelector(".blend");
  for (const b of field.form.querySelectorAll("[data-persona]")) b.setAttribute("aria-pressed", from.includes(PERSONAS[b.dataset.persona][1]));
  row.hidden = !busy && parts(from) < 2;
  const go = row.querySelector("[data-blend]");
  go.disabled = busy;
  go.querySelector("span").textContent = busy ? "Blending" : done ? "Blend again" : "Blend into one";
  row.querySelector("[data-unblend]").hidden = busy || !done;
  row.querySelector("small").textContent = busy ? "Your model is writing. This can take a minute." : done ? "Blended. Edit it as you like." : "Your model rewrites these as one personality.";
}
function setPersona(field, text) {
  field.value = text;
  field.dispatchEvent(new Event("input", { bubbles: true }));
}
function characterFields(persona = "", named, slot = "") {
  const mine = named ?? voice?.agents[slot]?.voice ?? "";
  // Drawn now, filled once the list of voices is there.
  setTimeout(() => fillVoices().catch((e) => notice(e.message)));
  return `<div class="personas" role="group" aria-label="Personalities to mix">${PERSONAS.map(([name, text], i) => `<button type="button" data-persona="${i}" aria-pressed="${persona.includes(text)}">${name}</button>`).join("")}</div>
 <div class="row blend" ${parts(persona) > 1 ? "" : "hidden"}><button type="button" data-blend>${icon("spark")}<span>Blend into one</span></button><button type="button" class="plain" data-unblend hidden>Undo</button><small role="status">Your model rewrites these as one personality.</small></div>
 <label>How it talks<textarea name="persona" maxlength="1200" rows="3" placeholder="Plain and neutral. Pick one or more above, or describe your own.">${esc(persona)}</textarea><small>Shapes its tone in every reply, never its job or what it may do.</small></label>
 <div data-voice-pick data-slot="${esc(slot)}"${named === undefined ? " data-find" : ""}><input type="hidden" name="voice" value="${esc(mine)}"></div>`;
}
async function voiceNames() {
  if (["server", "kokoro"].includes(voice.speak.mode)) return api("voice/voices");
  if (voice.speak.mode !== "browser" || !window.speechSynthesis) return [];
  // They arrive late the first time.
  if (!speechSynthesis.getVoices().length)
    await new Promise((done) => {
      speechSynthesis.addEventListener("voiceschanged", done, { once: true });
      setTimeout(done, 1500);
    });
  const home = navigator.language.slice(0, 2);
  return speechSynthesis.getVoices().sort((a, b) => b.lang.startsWith(home) - a.lang.startsWith(home)).map((v) => v.name);
}
async function fillVoices() {
  const box = document.querySelector("[data-voice-pick]:not([data-ready])");
  if (!box) return;
  box.dataset.ready = "";
  await voiceReady();
  const field = box.querySelector("[name=voice]");
  if ("find" in box.dataset) field.value = voice.agents[box.dataset.slot]?.voice || "";
  const now = field.value;
  if (voice.speak.mode === "off") {
    box.insertAdjacentHTML("beforeend", `<div class="row between"><p>Reading aloud is off. Turn it on once for all agents, then give this one a voice.</p><button type="button" data-voice="${modal.open ? "inline" : "settings"}">${icon("sound")}Set up voice</button></div>`);
    return;
  }
  const names = await voiceNames();
  if (!box.isConnected) return;
  const usual = voice.speak.voice ? `Same as the others (${esc(voice.speak.voice)})` : "Same as the others";
  box.innerHTML = `<div class="voice-row"><label>Voice${
    names.length
      ? `<select name="voice"><option value="">${usual}</option>${[...new Set([now, ...names])].filter(Boolean).map((n) => `<option value="${esc(n)}" ${n === now ? "selected" : ""}>${esc(voiceTitle(n))}</option>`).join("")}</select>`
      : `<input name="voice" maxlength="120" placeholder="${usual}" value="${esc(now)}">`
  }</label><button type="button" data-voice="sample">${icon("sound")}Hear it</button></div>`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-persona], [data-blend], [data-unblend]");
  if (!b) return;
  const field = b.form.elements.persona,
    from = source(field);
  if ("blend" in b.dataset) return blendPersonas(field, from);
  if ("unblend" in b.dataset) return setPersona(field, from);
  const text = PERSONAS[b.dataset.persona][1],
    // A second press takes it away again. The owner's own words stay.
    next = from.includes(text) ? without(from, text) : [from.trim(), text].filter(Boolean).join("\n");
  if (next.length > field.maxLength) return notice("That is too long together. Shorten the text first.");
  setPersona(field, next);
});
document.addEventListener("input", (e) => {
  if (e.target.name !== "persona") return;
  paintPersonas(e.target);
});
async function blendPersonas(field, from) {
  const before = field.value;
  paintPersonas(field, true);
  try {
    const { text } = await api((teamState.overseer || "0") + "/blend", { text: from });
    // Typed on meanwhile, or closed: the answer is for something else.
    if (!field.isConnected || field.value !== before) return;
    blended = { field, from, text };
    setPersona(field, text);
  } catch (e) {
    notice(e.message);
  } finally {
    if (field.isConnected) paintPersonas(field);
  }
}
