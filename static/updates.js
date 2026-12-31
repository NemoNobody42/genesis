async function renderUpdates(state) {
  const s = state || await api("updates");
  if (current !== "updates" || !$("section")) return;
  const { release: r, host } = s;
  const busy = s.pending || (s.online && host.busy);
  const canInstall = s.newer && s.ready && r?.packaged && !busy;
  $("section").innerHTML = `
    <article class="card" id="updates">
      <h2>Genesis ${esc(s.installed)}</h2>
      <p>Check a public GitHub repository for stable releases. You approve each installation.</p>
      <label for="updateRepo">Release repository</label>
      <input id="updateRepo" autocomplete="off" placeholder="owner/repository" value="${esc(s.repo)}" ${busy ? "disabled" : ""}>
      <div class="row">
        <button data-update="save" ${busy ? "disabled" : ""}>Save</button>
        <button class="primary" data-update="check" ${busy ? "disabled" : ""}>Check for updates</button>
        <button data-update="refresh">Refresh status</button>
      </div>
      <h3>Host updater · ${s.online ? esc(host.repo) : "Offline"}</h3>
      <p>${s.pending ? "Waiting for host verification…" : esc(host.message)}</p>
      ${s.ready ? "" : "<p>To install, start the host updater for this repository using the publisher’s trusted public key. See UPDATES.md in the installation folder.</p>"}
      ${r?.empty ? "<p>No stable releases published yet.</p>" : r ? `<h3>${esc(r.tag)} · ${s.newer ? "Update available" : "Up to date"}</h3>
        <small>Checked ${esc(new Date(r.checked * 1000).toLocaleString())}</small>
        <p style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(r.notes || "No release notes provided.")}</p>
        ${s.newer && !r.packaged ? "<p>Missing package or signature. Installation unavailable.</p>" : ""}
        ${s.newer ? `<button class="primary" data-update="install" ${canInstall ? "" : "disabled"}>Verify and install ${esc(r.tag)}</button>` : ""}` : ""}
    </article>`;
  const panel = $("#updates");
  panel.onclick = async (event) => {
    const button = event.target.closest("[data-update]");
    if (!button || button.disabled) return;
    const action = button.dataset.update;
    const repo = $("#updateRepo").value.trim();
    if (action === "install") {
      if (repo !== s.repo) return notice("Check the new repository first.");
      if (!confirm(`Install Genesis ${r.tag} from ${repo}? Genesis will restart. Save your work and back up data first.`)) return;
    }
    button.disabled = true;
    try {
      const next = await api("updates", action === "refresh" ? undefined : {action, repo, tag:r?.tag});
      if (panel.isConnected) await renderUpdates(next);
    } catch (err) {
      notice(err.message);
    } finally {
      button.disabled = false;
    }
  };
}
