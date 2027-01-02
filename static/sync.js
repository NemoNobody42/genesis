// Panel edits are suggestions. Only the review button can commit a revision.
// Never rebuild the workspace to show or close a review: chat may have drafts
// or unsent files. Use an independent dialog above the engine picker.
const trackPanel = (() => {
  const watching = new Map(),
    queue = new Set();
  let active, debounce;
  function pump() {
    if (active || document.hidden || !queue.size) return;
    const slot = queue.values().next().value;
    queue.delete(slot);
    const panel = watching.get(slot);
    if (
      !panel ||
      panel.session !== profile ||
      panel.engine !== agent(slot)?.engine ||
      current === "login"
    ) {
      watching.delete(slot);
      return pump();
    }
    // The final focus event also fires after a tab closes. Scan it once more.
    for (const tab of panel.tabs)
      if (!tab || tab.closed) panel.tabs.delete(tab);
    if (!panel.tabs.size) watching.delete(slot);
    review(slot, false, panel);
  }
  const agent = (slot) => bots.find((b) => b.id === slot);
  const value = (x) =>
    esc(
      x == null || x === ""
        ? "Not set"
        : typeof x === "object"
          ? JSON.stringify(x, null, 2)
          : String(x),
    );
  // The engine calls Resonance's own model route by an internal name.
  const shown = (key, x) =>
    key === "model" && x === "genesis/genesis"
      ? "Chosen by Resonance"
      : value(x);
  const label = (key) => esc(key.replaceAll("_", " "));
  const read = (slot) => api("sync?slot=" + encodeURIComponent(slot));
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const valid = (ticket) =>
    active === ticket &&
    ticket.session === profile &&
    current !== "login" &&
    agent(ticket.slot)?.engine === ticket.engine;
  function done(ticket) {
    if (active !== ticket) return;
    active = null;
    ticket.observer.disconnect();
    ticket.dialog.close();
    ticket.dialog.remove();
    queueMicrotask(pump);
  }
  function show(ticket, result = {}, message = "", busy = false) {
    if (!valid(ticket)) return done(ticket);
    const { dialog, slot, engine } = ticket;
    const changes = result.changes || [];
    const saved = Object.entries(result.accepted || {});
    const match = result.match;
    const review =
      !busy &&
      !message &&
      !result.error &&
      result.revision &&
      (changes.length || match);
    const record = saved
      .map(
        ([key, v]) =>
          `<dt><small>${label(key)}</small></dt><dd style="margin:0 0 10px;white-space:pre-wrap">${shown(key, v)}</dd>`,
      )
      .join("");
    dialog.innerHTML = `<div class="row between"><h2 id="import-title">${esc(agent(slot).name)} · ${esc(engineTitle(engine))}</h2>
      <button type="button" data-later autofocus>${review ? "Later" : "Close"}</button></div>
      <div style="overflow-wrap:anywhere">
      ${
        message || result.error
          ? `<p role="status">${esc(message || result.error)}</p>`
          : changes.length
            ? `<p>These settings changed in ${esc(engineTitle(engine))} and are already in use there. Accepting only notes them here, so you are not asked again. It does not change ${esc(engineTitle(engine))} or how Resonance is set up${changes.some((c) => c.key === "name" && c.after) ? ", apart from the agent’s name" : ""}.</p>
      ${changes.some((c) => c.key === "model" && c.after && c.after !== "genesis/genesis") ? `<p class="warn">This agent no longer uses the model chosen in Resonance. To go back, open Runs on and choose Sync settings.</p>` : ""}
      ${changes
        .map(
          (
            c,
          ) => `<div style="border-top:1px solid var(--border);padding:12px 0"><strong>${label(c.key)}</strong>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(180px,100%),1fr));gap:10px;margin-top:6px">
      <div><small>Before</small><div style="white-space:pre-wrap">${shown(c.key, c.key === "name" ? agent(slot).name : c.before)}</div></div>
      <div><small>Now in ${esc(engineTitle(engine))}</small><div style="white-space:pre-wrap;color:var(--green)">${shown(c.key, c.after)}</div></div></div></div>`,
        )
        .join("")}`
            : "<p>Nothing has changed in the engine since you last looked.</p>"
      }
      ${review && match ? `<label><input type="checkbox" data-bind> Also route this agent through ${esc(match.name)}</label><p>Leave unchecked to keep the existing inference route.</p>` : ""}
      ${review ? `<div class="row"><button type="button" class="primary" data-accept ${changes.length ? "" : "disabled"}>${changes.length ? "Accept changes" : "Apply endpoint"}</button></div>` : ""}
      ${record ? `<details style="margin-top:16px" ${changes.length ? "" : "open"}><summary>Last accepted settings</summary><dl>${record}</dl></details>` : ""}
      </div>`;
    const close = dialog.querySelector("[data-later]");
    close.onclick = () => done(ticket);
    const accept = dialog.querySelector("[data-accept]"),
      bind = dialog.querySelector("[data-bind]");
    if (bind && !changes.length)
      bind.onchange = () => {
        accept.disabled = !bind.checked;
      };
    if (accept)
      accept.onclick = async () => {
        if (!valid(ticket) || accept.disabled) return;
        accept.disabled = true;
        close.disabled = true;
        if (bind) bind.disabled = true;
        dialog.oncancel = (e) => e.preventDefault();
        accept.textContent = "Saving…";
        try {
          const updated = await api("sync", {
            action: "accept",
            slot,
            revision: result.revision,
            bind: !!bind?.checked,
          });
          if (!valid(ticket)) return done(ticket);
          if (updated.error) throw Error(updated.error);
          refreshLabels(slot, bind?.checked ? match.id : null).catch(() => {});
          show(ticket, updated, "Noted. You will only be asked about new changes.");
        } catch (e) {
          show(
            ticket,
            result,
            e.message + " Close this window and review again before retrying.",
          );
        } finally {
          dialog.oncancel = null;
        }
      };
    if (!dialog.open) {
      document.body.append(dialog);
      dialog.showModal();
    }
  }

  async function refreshLabels(slot, binding) {
    const session = profile;
    const latest = (await api("bots")).find((b) => b.id === slot);
    if (!latest?.name || session !== profile || !agent(slot)) return;
    agent(slot).name = latest.name;
    if (binding) endpoints.bindings[slot] = binding;
    if (current === slot && state?.config) {
      state.config.name = latest.name;
      const title = $("main section h1");
      if (title) title.textContent = latest.name;
      const input = $("#chat textarea");
      if (input && latest.active)
        input.placeholder = "Message " + latest.name + "…";
    }
    for (const b of document.querySelectorAll("aside [data-act]")) {
      if (
        b.dataset.act === "bot:" + slot &&
        b.lastChild?.nodeType === Node.TEXT_NODE
      )
        b.lastChild.textContent = latest.name;
      if (b.dataset.act === "agentsettings:" + slot)
        b.title = b.ariaLabel = "Configure " + latest.name;
    }
    const title = modal.querySelector("h2");
    if (
      modal.open &&
      title &&
      modal.querySelector("[data-sync-review]")?.dataset.syncReview === slot
    )
      title.textContent = `What should ${latest.name} run on?`;
  }
  async function review(slot, manual, panel) {
    if (active || current === "login" || !agent(slot)?.name) return;
    const dialog = document.createElement("dialog");
    dialog.setAttribute("aria-labelledby", "import-title");
    const ticket = (active = {
      slot,
      dialog,
      session: profile,
      engine: agent(slot).engine,
      observer: new MutationObserver(() => {
        if (!valid(ticket)) done(ticket);
      }),
    });
    ticket.observer.observe(app, { childList: true });
    dialog.onclose = () => done(ticket);
    let snapshot = {};
    try {
      if (manual) {
        show(ticket, {}, "Reading the last review…", true);
        snapshot = await read(slot);
        if (!valid(ticket)) return done(ticket);
        show(ticket, snapshot, "Checking for engine changes…", true);
      }
      let result = snapshot.pending
        ? snapshot
        : await api("sync", { action: "scan", slot });
      const deadline = Date.now() + 30000;
      while (result.pending) {
        if (Date.now() >= deadline)
          throw Error(
            "The engine is still busy. Review settings again in a moment.",
          );
        await sleep(850);
        if (!valid(ticket)) return done(ticket);
        result = await read(slot);
      }
      if (!valid(ticket)) return done(ticket);
      if (String(result.slot) !== slot || result.engine !== ticket.engine)
        throw Error("This agent’s engine changed. Reopen its settings.");
      // A scan's one-use revision is fresh even when the actual diff is unchanged.
      const diff = JSON.stringify([result.changes, result.match]);
      if (!manual) {
        if (result.error) throw Error(result.error);
        if (!result.changes?.length || diff === panel.last) {
          panel.last = diff;
          return done(ticket);
        }
        if (document.hidden || modal.open) {
          notice(
            "Engine changes are available. Review them from the agent’s engine menu.",
          );
          return done(ticket);
        }
      }
      if (panel && !result.error) panel.last = diff;
      show(ticket, result);
    } catch (e) {
      if (manual && valid(ticket)) show(ticket, snapshot, e.message);
      else {
        if (valid(ticket)) notice(e.message);
        done(ticket);
      }
    }
  }

  function onReturn() {
    if (!watching.size || document.hidden) return;
    clearTimeout(debounce);
    debounce = setTimeout(() => {
      if (document.hidden) return;
      for (const slot of watching.keys())
        if (slot !== active?.slot) queue.add(slot);
      pump();
    }, 300);
  }
  window.addEventListener("focus", onReturn);
  document.addEventListener("visibilitychange", onReturn);
  document.addEventListener("click", (e) => {
    const button = e.target.closest("[data-sync-review]");
    if (!button) return;
    if (active) return notice("Already checking engine settings.");
    const slot = button.dataset.syncReview;
    queue.delete(slot);
    review(slot, true, watching.get(slot));
  });
  return (slot, tab) => {
    const engine = agent(slot)?.engine;
    const prior = watching.get(slot);
    if (!prior || prior.session !== profile || prior.engine !== engine)
      watching.set(slot, { engine, session: profile, tabs: new Set() });
    watching.get(slot).tabs.add(tab);
  };
})();
