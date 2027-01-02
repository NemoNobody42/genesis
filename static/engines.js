// Choose what an agent runs on. Installing happens on the host, never in the app.
let engineState = { catalog: [], online: false, pending: false };
let enginePoll;
const engineList = () => ["genesis", ...engineState.catalog.map((e) => e.id)];
function engineOption(b, e) {
  const running = b.engine === e.id,
    ready = e.id === "genesis" || b.gateway === e.id;
  const action = running
    ? '<span class="tag">In use</span>'
    : `<button type="button" class="primary" data-engine="${b.id},${e.id}" ${ready || engineState.online ? "" : "disabled"}>${ready ? "Switch" : "Install and switch"}</button>`;
  const spare =
    b.gateway === e.id && !running && b.engine === "genesis"
      ? `<button type="button" class="plain" data-engine="${b.id},genesis,remove" ${engineState.online ? "" : "disabled"}>Uninstall</button>`
      : "";
  return `<div class="setting"><div><h3>${esc(e.title)}</h3><p>${esc(e.about)}${ready ? "" : ` Downloads about ${esc(e.size)} the first time.`}</p></div><div class="row">${spare}${action}</div></div>`;
}
async function pickEngine(slot) {
  [engineState, outside] = await Promise.all([api("engines"), api("machines")]);
  const b = bots.find((x) => x.id === slot);
  if (!b?.name) return;
  const own = {
    id: "genesis",
    title: "Resonance",
    about:
      "Built in. The only engine with graph memory and file reviews.",
  };
  modal.innerHTML = `<div class="row between"><h2>What should ${esc(b.name)} run on?</h2>${btn("close", "Close", "", "plain")}</div>
 <p>Chat history and connections stay with the agent.</p>
 ${b.engine!=="genesis"&&b.engine===b.gateway&&!hasAccount(b.engine)?`<div class="setting"><div><h3>Sync from Resonance</h3><p>Restore the default model route and Resonance tool connection. This restarts only this engine. Native tools, channels and skills stay as configured.</p></div><div class="row"><button type="button" data-sync-review="${b.id}">Review engine settings</button><button type="button" data-sync-engine="${b.id}" ${engineState.can_sync&&!engineState.pending&&!b.busy?"":"disabled"}>Sync settings</button></div></div>`:""}
 ${[own, ...engineState.catalog].map((e) => engineOption(b, e)).join("")}
 ${engineState.online ? "" : '<p class="warn">The Resonance helper is not running, so nothing new can be installed. On Windows, run Start Resonance. On Linux, run <b>python3 engine_host.py start</b> in the Resonance folder.</p>'}
 ${outsideChoices(b)}`;
  if (!modal.open) modal.showModal();
}
async function useEngine(slot, engine, remove) {
  engineState = await api("engines", { slot, engine, remove: !!remove });
  if (modal.open) modal.close();
  await load(slot);
  if (!engineState.pending)
    notice(remove ? "Removed" : "Now running on " + engineTitle(engine));
}
// Shown on the agent page while its engine is installing, even after a page reload.
async function watchEngine(slot) {
  clearTimeout(enginePoll);
  const node = $("#engine-job");
  if (!node || current !== slot) return;
  const was = engineState.pending;
  try {
    engineState = await api("engines");
  } catch {}
  if (current !== slot || !node.isConnected) return;
  const mine = engineState.slot === slot;
  if (mine && engineState.pending) {
    node.innerHTML = `<div class="box job"><span class="lamp busy" aria-hidden="true"></span><div><strong>${esc(engineState.message || "Waiting for the helper")}</strong><p>You can leave this page. ${esc(bots.find((b) => b.id === slot)?.name)} restarts when it is ready.</p></div></div>`;
    enginePoll = setTimeout(() => watchEngine(slot), 3000);
  } else if (mine && was) {
    await load(slot);
    notice(engineState.failed ? engineState.message : "Engine ready");
  } else
    node.innerHTML =
      mine && engineState.failed
        ? `<p class="warn">${esc(engineState.message)}</p>`
        : "";
}
// The panel opens in its own tab and address. The tab must open during the click.
async function openPanel(slot) {
  const tab = window.open("about:blank");
  try {
    const { url } = await api("panel", { slot });
    if (!tab) return notice("Allow pop-ups for Resonance to open this panel");
    trackPanel(slot, tab);
    tab.opener = null;
    tab.location.replace(url);
  } catch (err) {
    tab?.close();
    notice(err.message);
  }
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-engine],[data-pick],[data-panel],[data-sync-engine]");
  if (!b) return;
  if (b.dataset.panel) return openPanel(b.dataset.panel);
  try {
    if (b.dataset.syncEngine) {
      const slot = b.dataset.syncEngine;
      const engine = bots.find(x=>x.id===slot).engine;
      if(!confirm("Replace this engine’s default model and Resonance tool connection, then restart the engine? A backup will be kept."))return;
      engineState = await api("engines",{slot,engine,sync:true});
      modal.close();
      tab="Chat";
      return await load(slot);
    }
    if (b.dataset.pick) return await pickEngine(b.dataset.pick);
    const [slot, engine, remove] = b.dataset.engine.split(",");
    b.disabled = true;
    await useEngine(slot, engine, remove);
  } catch (err) {
    notice(err.message);
    b.disabled = false;
  }
});


function offerReconnect(){
  const slot = new URLSearchParams(location.search).get("resume-panel");
  if(slot===null) return;
  history.replaceState(null,"",location.pathname);
  const b=bots.find(item=>item.id===slot && item.name && item.engine===item.gateway);
  if(!b || !["openclaw","hermes"].includes(b.engine))return notice("This engine is no longer active.");
  modal.innerHTML=`<h2>Reconnect ${esc(b.name)}?</h2><p>Open ${engineTitle(b.engine)} settings in this tab with a new sign-in link.</p><div class="row">${btn("close","Cancel")}<button class="primary" type="button" id="resume-panel">Reconnect</button></div>`;
  $("#resume-panel").onclick=async e=>{
    e.target.disabled=true;
    try{
      const {url}=await api("panel",{slot});
      location.replace(url);
    }catch(error){
      e.target.disabled=false;
      notice(error.message);
    }
  };
  modal.showModal();
}
