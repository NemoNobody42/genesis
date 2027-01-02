// Talking with an agent: listen, think, speak. The owner picks how each end works in Settings, Voice.
let voice = null,
  ear = null, // what is recording or recognizing now
  playing = null, // stops the speech that is being read
  talking = null; // the agent of a hands-free talk
const Recognizer = window.SpeechRecognition || window.webkitSpeechRecognition;
const voiceReady = async () => (voice ??= await api("voice"));
const micProblem = () =>
  !window.isSecureContext
    ? "Browsers allow the microphone only on this computer's own address or over HTTPS."
    : voice.listen.mode === "browser" && !Recognizer
      ? "This browser cannot recognize speech. Choose a server under Settings, Voice."
      : voice.listen.mode === "server" && !navigator.mediaDevices?.getUserMedia
        ? "This browser cannot record sound."
        : "";

// Listening. Resolves with what was said, or "" for silence.
function hear(hands, level = () => {}) {
  return voice.listen.mode === "browser" ? hearBrowser() : hearServer(hands, level);
}
function hearBrowser() {
  return new Promise((done, fail) => {
    const r = new Recognizer();
    let said = "",
      wrong = "";
    r.lang = voice.listen.language || navigator.language;
    r.onresult = (e) => (said = [...e.results].map((x) => x[0].transcript).join(" "));
    r.onerror = (e) => {
      if (!["no-speech", "aborted"].includes(e.error)) wrong = e.error === "not-allowed" ? "The microphone is blocked. Allow it in your browser's site settings." : "The browser could not recognize speech.";
    };
    r.onend = () => {
      ear = null;
      wrong ? fail(Error(wrong)) : done(said.trim());
    };
    ear = { finish: () => r.stop(), cancel: () => ((said = ""), r.abort()) };
    r.start();
  });
}
async function hearServer(hands, level) {
  let dropped = false,
    recorder;
  // Pressing the button again before the microphone is ready still counts.
  ear = { finish: () => (dropped = true), cancel: () => (dropped = true) };
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  } catch {
    ear = null;
    throw Error("The microphone is blocked or missing. Allow it in your browser's site settings.");
  }
  const sound = new AudioContext(),
    parts = [];
  let watch;
  try {
    if (dropped) return "";
    const meter = sound.createAnalyser(),
      wave = new Float32Array(1024);
    sound.createMediaStreamSource(stream).connect(meter);
    const kind = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"].find((k) => MediaRecorder.isTypeSupported(k));
    recorder = new MediaRecorder(stream, kind ? { mimeType: kind } : {});
    recorder.ondataavailable = (e) => parts.push(e.data);
    const ended = new Promise((done) => (recorder.onstop = done));
    const stop = () => recorder.state !== "inactive" && recorder.stop();
    ear = { finish: stop, cancel: () => ((dropped = true), stop()) };
    recorder.start();
    // The room's own noise sets the bar. Speech is what rises well above it.
    const began = performance.now();
    let quiet = 0.01,
      spoke = 0,
      last = began;
    watch = setInterval(() => {
      meter.getFloatTimeDomainData(wave);
      const loud = Math.sqrt(wave.reduce((n, x) => n + x * x, 0) / wave.length),
        now = performance.now();
      level(Math.min(1, loud * 9));
      if (loud > Math.max(0.012, quiet * 2.6)) {
        spoke += 60;
        last = now;
      } else quiet = quiet * 0.95 + loud * 0.05;
      const heard = spoke > 180;
      if (now - began > 120000 || (hands && heard && now - last > 1300)) stop();
      if (hands && !heard && now - began > 45000) ear.cancel(); // nobody is there
    }, 60);
    await ended;
    if (dropped || (hands && spoke <= 180)) return "";
  } finally {
    clearInterval(watch);
    ear = null;
    level(0);
    for (const track of stream.getTracks()) track.stop();
    sound.close();
  }
  const clip = new Blob(parts, { type: (recorder.mimeType || "audio/webm").split(";")[0] }),
    r = await fetch("/api/voice/upload", { method: "POST", headers: { "x-genesis": "1", "content-type": clip.type }, body: clip }),
    got = await r.json().catch(() => ({}));
  if (!r.ok) throw Error(got.detail || "The voice server did not answer.");
  return got.text;
}

// Speaking. Code, links and marks are not read out.
function speakable(text) {
  return plain(text)
    .replace(/```[\s\S]*?(```|$)/g, " Code is in the chat. ")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/https?:\/\/\S+/g, " link ")
    .replace(/^\s*[|:\- ]+$/gm, "")
    .replace(/[*_`#>|~]+/g, " ")
    .replace(/[ \t]+/g, " ")
    .trim()
    .slice(0, 12000);
}
// Whole sentences, so the first words are heard while the rest is still being made.
function pieces(text, first = 160, most = 600) {
  const out = [];
  let now = "";
  for (const part of text.match(/[^.!?…\n]+[.!?…]*[\n\s]*|\S/g) || []) {
    if (now && (now + part).length > (out.length ? most : first)) {
      out.push(now.trim());
      now = "";
    }
    now += part;
    while (now.length > most) {
      const at = now.lastIndexOf(" ", most) + 1 || most;
      out.push(now.slice(0, at).trim());
      now = now.slice(at);
    }
  }
  if (now.trim()) out.push(now.trim());
  return out.filter(Boolean);
}
function hush() {
  playing?.();
  playing = null;
}
async function speak(text, slot, chosen) {
  await voiceReady();
  hush();
  let over = false,
    stopNow = () => {};
  const mine = () => {
    over = true;
    stopNow();
    if (window.speechSynthesis) speechSynthesis.cancel();
  };
  playing = mine;
  drawSpeaking();
  try {
    const list = pieces(speakable(text));
    if (voice.speak.mode === "browser") {
      const named = chosen || voice.agents[slot]?.voice || voice.speak.voice;
      for (const part of list) {
        if (over) break;
        await new Promise((done) => {
          const u = new SpeechSynthesisUtterance(part);
          u.voice = speechSynthesis.getVoices().find((v) => v.name === named) || null;
          u.lang = u.voice?.lang || voice.listen.language || document.documentElement.lang;
          u.rate = voice.speak.speed;
          u.onend = u.onerror = done;
          stopNow = done;
          speechSynthesis.speak(u);
        });
      }
    } else {
      const make = async (part) => {
        const r = await fetch("/api/voice/speak", { method: "POST", headers: { "x-genesis": "1", "content-type": "application/json" }, body: JSON.stringify({ text: part, slot, voice: chosen }) });
        if (!r.ok) throw Error((await r.json().catch(() => ({}))).detail || "The voice server did not answer.");
        return r.blob();
      };
      let next = list.length ? make(list[0]) : null;
      for (let i = 0; i < list.length && !over; i++) {
        const blob = await next;
        next = list[i + 1] ? make(list[i + 1]) : null;
        next?.catch(() => {}); // heard at its turn, if it comes to that
        if (over) break;
        const url = URL.createObjectURL(blob),
          a = new Audio(url);
        try {
          await new Promise((done, fail) => {
            a.onended = done;
            a.onerror = () => fail(Error("The voice server's sound could not be played."));
            stopNow = () => (a.pause(), done());
            a.play().catch(() => fail(Error("The browser blocked the sound. Press the speaker button once.")));
          });
        } finally {
          URL.revokeObjectURL(url);
        }
      }
    }
  } finally {
    if (playing === mine) playing = null;
    drawSpeaking();
  }
}
const drawSpeaking = () => {
  const b = $("#hush");
  if (b) b.hidden = !playing;
};

// In a chat: a microphone, a hands-free talk, and a speaker on each answer.
const voiceButtons = () =>
  `<button type="button" id="mic" class="tool" data-voice="mic" title="Dictate a message" aria-label="Dictate a message" aria-pressed="false">${icon("mic")}</button><button type="button" class="tool" data-voice="talk" title="Talk hands-free" aria-label="Talk hands-free">${icon("wave")}</button><button type="button" id="hush" class="tool" data-voice="hush" title="Stop reading" aria-label="Stop reading" ${playing ? "" : "hidden"}>${icon("mute")}</button>`;
let heardId = {}; // the newest answer already seen, by agent
function answered() {
  // New answers are read aloud when the owner asked for that. A talk reads its own.
  const last = state.messages.filter((m) => m.role === "assistant").at(-1)?.id || 0,
    before = heardId[current];
  heardId[current] = last;
  if (before === undefined || last <= before || talking || !voice?.aloud || voice.speak.mode === "off" || document.hidden) return;
  speak(state.messages.find((m) => m.id === last).text, current).catch((err) => notice(err.message));
}
async function dictate(button) {
  if (ear) return ear.finish();
  await voiceReady();
  if (voice.listen.mode === "off") return voiceEditor();
  const trouble = micProblem();
  if (trouble) throw Error(trouble);
  hush();
  const f = $("#chat"),
    area = f.querySelector("textarea");
  button.setAttribute("aria-pressed", "true");
  button.title = "Finish";
  try {
    const said = await hear(false, (n) => button.style.setProperty("--level", n));
    if (!said || !f.isConnected) return;
    area.value = [area.value.trim(), said].filter(Boolean).join(" ");
    area.dispatchEvent(new Event("input", { bubbles: true }));
    area.focus();
    if (voice.send && !$("#send").disabled) f.requestSubmit();
  } finally {
    button.setAttribute("aria-pressed", "false");
    button.title = "Dictate a message";
  }
}
async function talkFree() {
  await voiceReady();
  if (voice.listen.mode === "off" || voice.speak.mode === "off") return voiceEditor();
  const trouble = micProblem();
  if (trouble) throw Error(trouble);
  if (!state.active) throw Error("Resume this agent to talk with it.");
  const slot = current,
    name = state.config.name;
  hush();
  ear?.cancel();
  const me = (talking = { slot });
  modal.classList.remove("wide", "full");
  modal.innerHTML = `<div class="talk-room" ${tinted(slot)}><h2>${esc(name)}</h2><button type="button" class="orb" data-voice="turn" aria-label="Finish speaking, or interrupt"></button><p id="talk-state" role="status"></p><p id="talk-text"></p>${btn("close", "End talk")}</div>`;
  if (!modal.open) modal.showModal();
  const orb = modal.querySelector(".orb"),
    live = () => talking === me && modal.open && orb.isConnected,
    say = (mode, text) => {
      if (!live()) return;
      orb.dataset.mode = mode;
      $("#talk-state").textContent = text;
    };
  try {
    while (live()) {
      say("listen", "Listening. Pause when you are done.");
      const said = await hear(true, (n) => orb.style.setProperty("--level", n));
      if (!live()) break;
      if (!said) {
        if (voice.listen.mode === "server") break; // long silence
        continue;
      }
      $("#talk-text").textContent = said;
      say("think", `${name} is thinking.`);
      const before = (await api(slot + "/state", {})).messages.at(-1)?.id || 0;
      await api(slot + "/chat", { text: said, mode: "chat" });
      let answer = null;
      while (live() && !answer) {
        await new Promise((r) => setTimeout(r, 700));
        const now = await api(slot + "/state", {});
        const found = now.messages.filter((m) => m.role === "assistant" && m.id > before).at(-1);
        if (!now.busy && !now.asks.length) {
          answer = found?.text || "I have no answer to that.";
          if (now.pending) answer += " Something is waiting for your approval.";
        }
      }
      if (!live()) break;
      $("#talk-text").textContent = plain(answer).slice(0, 600);
      say("speak", `${name} is speaking. Press the circle to interrupt.`);
      await speak(answer, slot);
    }
  } finally {
    if (talking === me) talking = null;
    ear?.cancel();
    if (orb.isConnected && modal.open) modal.close();
    if (current === slot) follow().catch(() => {});
  }
}
// Leaving a page or closing the window ends listening and speaking.
document.addEventListener("close", () => {
  if (!talking || modal.open) return; // told late, about a window that was open before
  talking = null;
  ear?.cancel();
  hush();
}, true); // close does not bubble
addEventListener("hashchange", () => {
  if (!talking) ear?.cancel();
  hush();
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-voice]");
  if (!b) return;
  try {
    const [act, arg] = b.dataset.voice.split(":");
    if (act === "mic") await dictate(b);
    else if (act === "talk") await talkFree();
    else if (act === "hush") hush();
    else if (act === "turn") playing ? hush() : ear?.finish();
    else if (act === "settings") await voiceEditor();
    else if (act === "inline") {
      if (b.form?.dataset.dirty !== "yes" || confirm("Leave without saving your changes?")) await voiceEditor();
    } else if (act === "sample") {
      const f = b.form.elements,
        name = (f.botname || f.name)?.value?.trim() || b.form.dataset.named;
      await speak(`Hello${name ? `, I am ${name}` : ""}. This is how I sound.`, "", f.voice.value);
    }
    else if (act === "read") {
      await voiceReady();
      if (voice.speak.mode === "off") return voiceEditor();
      const slot = b.dataset.slot,
        lists = [slot === current ? [...older.rows, ...state.messages] : [], slot === side.slot ? side.state?.messages : [], slot === talk.slot ? talk.messages : []];
      const m = lists.flat().find((x) => String(x?.id) === arg);
      if (m) await speak(m.text, slot);
    } else if (act === "try") {
      const f = $("#voice-form");
      voice = await api("voice", voiceBody(f));
      b.disabled = true;
      await speak("Hello. This is how I sound.", b.dataset.slot || "");
    } else if (act === "hear") {
      voice = await api("voice", voiceBody($("#voice-form")));
      if (voice.listen.mode === "off") throw Error("Choose how speech becomes text first.");
      const trouble = micProblem();
      if (trouble) throw Error(trouble);
      if (ear) return ear.finish();
      b.textContent = "Listening, press to finish";
      const said = await hear(voice.listen.mode === "server");
      $("#heard").textContent = said ? `Heard: ${said}` : "Heard nothing.";
    }
  } catch (err) {
    notice(err.message);
  } finally {
    b.disabled = false;
    if (b.dataset.voice === "hear" && !ear) b.textContent = "Test listening";
  }
});

// Settings
async function showVoice() {
  const node = $("#set-voice");
  if (!node) return;
  voice = await api("voice");
  if (!node.isConnected) return;
  const how = { off: "off", browser: "this browser", server: "your server", kokoro: voice.kokoro.installed ? "Kokoro" : "Kokoro, not ready yet" };
  node.innerHTML = `<h2>Voice</h2><div class="setting"><div><h3>Talk with your agents</h3><p>Listening: ${how[voice.listen.mode]}. Speaking: ${how[voice.speak.mode]}.</p></div><button type="button" data-voice="settings">${icon("mic")}Set up voice</button></div>`;
}
// Kokoro's names say where a voice is from: af_heart is an American woman.
const ACCENTS = { a: "American", b: "British", e: "Spanish", f: "French", h: "Hindi", i: "Italian", j: "Japanese", p: "Brazilian", z: "Chinese" };
function voiceTitle(name) {
  const [, from, who, own] = name.match(/^([abefhijpz])([fm])_([a-z0-9_]+)$/) || [];
  return own ? `${own[0].toUpperCase()}${own.slice(1).replaceAll("_", " ")}, ${ACCENTS[from]} ${who === "f" ? "woman" : "man"}` : name;
}
function kokoroNote() {
  const k = voice.kokoro;
  if (k.pending) return `<p role="status">${esc(k.message || "Getting ready")}. You can close this window. Resonance restarts for a few seconds at the end.</p>`;
  if (k.installed) return `<div class="row between"><p>Installed on this computer.</p><button type="button" class="plain" data-kokoro="remove">Uninstall</button></div>`;
  return `${k.failed ? `<p class="warn">${esc(k.message)}</p>` : ""}<p>A free download of about 1.6 GB, which needs about 5 GB on the disk and 1.6 GB of memory. No graphics card needed. What is read stays on this computer. Resonance restarts for a few seconds at the end, so wait until no agent is working.</p><button type="button" class="primary" data-kokoro="install">Install Kokoro</button>`;
}
async function watchKokoro() {
  const box = $("#kokoro");
  if (!box || !modal.open) return;
  try {
    voice.kokoro = (await api("voice")).kokoro;
  } catch {
    if ($("#login")) return; // restarted: api() already showed the sign-in screen
  }
  if (!box.isConnected) return;
  box.innerHTML = kokoroNote();
  voiceModes();
  if (voice.kokoro.pending) setTimeout(watchKokoro, 3000);
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-kokoro]");
  if (!b) return;
  const install = b.dataset.kokoro === "install";
  if (!install && b.textContent === "Uninstall") return void (b.textContent = "Uninstall and restart Resonance?");
  b.disabled = true;
  try {
    voice = { ...voice, ...(await api("voice/kokoro", { install })) };
    watchKokoro();
  } catch (err) {
    b.disabled = false;
    notice(err.message);
  }
});
const modeChoice = (side, now, about) =>
  `<fieldset class="choices tall"><legend class="sr-only">${side}</legend>${[["off", "Off", ""], ["browser", "This browser", about], ...(side === "speak" ? [["kokoro", "Kokoro", "Natural voices, made on this computer."]] : []), ["server", "A server of yours", "Any with OpenAI's audio addresses."]].map(([k, name, more]) => `<label class="check"><input type="radio" name="${side}-mode" value="${k}" ${k === now ? "checked" : ""}><span>${name}${more ? `<small>${more}</small>` : ""}</span></label>`).join("")}</fieldset>`;
async function voiceEditor() {
  voice = await api("voice");
  const { listen: l, speak: s } = voice,
    named = bots.filter((b) => b.name);
  modal.classList.remove("full");
  modal.classList.add("wide");
  modal.innerHTML = `<form id="voice-form"><div class="row between"><h2>Voice</h2>${btn("close", "Cancel", "", "plain")}</div>
 <div class="voice-path"><section><h3>${icon("mic")}Listen</h3><p>Turns what you say into text.</p>${modeChoice("listen", l.mode, "Chrome and Edge may send the sound to Google or Microsoft.")}
 <div data-mode="listen server"><label>Address<input name="listen-url" type="url" placeholder="http://localhost:8000/v1" value="${esc(l.url)}"></label><div class="voice-pair"><label>Model<input name="listen-model" value="${esc(l.model)}"></label><label>Key<input name="listen-token" type="password" autocomplete="off" placeholder="If it needs one" value="${esc(l.token)}"></label></div></div>
 <div data-mode="listen browser server"><label>Language<input name="language" placeholder="Automatic" maxlength="8" value="${esc(l.language)}"></label><label class="check"><input type="checkbox" name="send" ${voice.send ? "checked" : ""}><span>Send right after speaking</span></label><button type="button" data-voice="hear">Test listening</button><p id="heard" role="status"></p></div></section>
 <section><h3>${icon("wave")}Think</h3><p>Your agent answers with its own model, tools and permissions. Actions that need your approval still wait for a click.</p>${btn("endpoints", "Choose models")}</section>
 <section><h3>${icon("sound")}Speak</h3><p>Reads answers aloud.</p>${modeChoice("speak", s.mode, "Free. The voices of this device.")}
 <div data-mode="speak server"><label>Address<input name="speak-url" type="url" placeholder="http://localhost:8880/v1" value="${esc(s.url)}"></label><div class="voice-pair"><label>Model<input name="speak-model" value="${esc(s.model)}"></label><label>Key<input name="speak-token" type="password" autocomplete="off" placeholder="If it needs one" value="${esc(s.token)}"></label></div></div>
 <div data-mode="speak kokoro" id="kokoro">${kokoroNote()}</div>
 <div data-mode="speak browser kokoro server"><label>Voice<input name="voice" list="voices" placeholder="Default" value="${esc(s.voice)}"></label><label>Speed <output id="pace">${s.speed}</output><input name="speed" type="range" min="0.5" max="2" step="0.05" value="${s.speed}"></label><label class="check"><input type="checkbox" name="aloud" ${voice.aloud ? "checked" : ""}><span>Read every new answer aloud<small>In the chat you have open.</small></span></label><button type="button" data-voice="try">Test speaking</button></div></section></div>
 <datalist id="voices"></datalist>
 ${named.length ? `<div data-mode="speak browser kokoro server"><h3>A voice for each agent</h3><div class="voice-agents">${named.map((b) => `<label>${esc(b.name)}<input name="agent-${b.id}" list="voices" placeholder="Same as above" value="${esc(voice.agents[b.id]?.voice || "")}"></label>`).join("")}</div></div>` : ""}
 <div class="row finish"><button class="primary">Save voice</button></div></form>`;
  if (!modal.open) modal.showModal();
  voiceModes();
  if (voice.kokoro.pending) setTimeout(watchKokoro, 3000);
}
function voiceModes() {
  const f = $("#voice-form"),
    v = f.elements;
  for (const el of f.querySelectorAll("[data-mode]")) {
    const [side, ...modes] = el.dataset.mode.split(" ");
    const mode = v[side + "-mode"].value;
    el.hidden = !modes.includes(mode) || (mode === "kokoro" && el.id !== "kokoro" && !voice.kokoro.installed);
  }
  for (const side of ["listen", "speak"]) v[side + "-url"].required = v[side + "-model"].required = v[side + "-mode"].value === "server";
  listVoices().catch(() => {});
}
async function listVoices() {
  const mode = $("#voice-form").elements["speak-mode"].value;
  const draw = (names) => {
    const list = $("#voices");
    if (list) list.innerHTML = names.map((n) => `<option value="${esc(n)}" label="${esc(voiceTitle(n))}">`).join("");
  };
  if (mode === "browser" && window.speechSynthesis) {
    const now = () => draw(speechSynthesis.getVoices().map((v) => v.name));
    speechSynthesis.onvoiceschanged = now; // they arrive late the first time
    now();
  } else if (mode === voice.speak.mode && (mode === "server" || (mode === "kokoro" && voice.kokoro.installed))) draw(await api("voice/voices"));
}
function voiceBody(f) {
  const v = f.elements;
  return {
    listen: { mode: v["listen-mode"].value, url: v["listen-url"].value, model: v["listen-model"].value, token: v["listen-token"].value, language: v.language.value.trim() },
    speak: { mode: v["speak-mode"].value, url: v["speak-url"].value, model: v["speak-model"].value, token: v["speak-token"].value, voice: v.voice.value.trim(), speed: Number(v.speed.value) },
    send: v.send.checked,
    aloud: v.aloud.checked,
    agents: Object.fromEntries([...v].filter((x) => x.name.startsWith("agent-")).map((x) => [x.name.slice(6), { voice: x.value.trim() }])),
  };
}
document.addEventListener("input", (e) => {
  if (e.target.name === "speed" && e.target.form?.id === "voice-form") $("#pace").textContent = e.target.value;
  if (e.target.name?.endsWith("-mode") && e.target.form?.id === "voice-form") voiceModes();
});
document.addEventListener("submit", async (e) => {
  if (e.target.id !== "voice-form") return;
  e.preventDefault();
  try {
    voice = await api("voice", voiceBody(e.target));
    modal.close();
    notice("Voice saved");
    if (current === "guided") drawGuided(); // its voice choices depend on this
    showVoice().catch(() => {});
  } catch (err) {
    notice(err.message);
  }
});
