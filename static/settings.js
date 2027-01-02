let endpoints = { endpoints: [], bindings: {}, last: {} },
  checking = false;
function passwordField(label, name, existing = false) {
  return `<label for="pw-${name}">${label}</label><div class="secret"><input id="pw-${name}" type="password" name="${name}" required ${existing ? 'autocomplete="current-password"' : 'minlength="14" autocomplete="new-password"'}><button type="button" aria-label="Show ${label.toLowerCase()}" aria-pressed="false" data-peek="${name}">Show</button></div>`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-peek]");
  if (!b) return;
  const field = b.previousElementSibling;
  const visible = field.type === "password";
  field.type = visible ? "text" : "password";
  b.textContent = visible ? "Hide" : "Show";
  b.setAttribute("aria-pressed", String(visible));
  b.setAttribute(
    "aria-label",
    b.textContent +
      " " +
      document
        .querySelector('label[for="' + field.id + '"]')
        .textContent.toLowerCase(),
  );
});
function options(slot) {
  const fixed = endpoints.bindings[slot];
  return (
    `<option value="">Automatic · priority order</option>` +
    endpoints.endpoints
      .map(
        (e) =>
          `<option value="${e.id}" ${fixed === e.id ? "selected" : ""}>${esc(e.name)} · ${esc(e.model)}${e.enabled ? "" : " (disabled)"}</option>`,
      )
      .join("")
  );
}
function summary() {
  const ready = endpoints.endpoints.filter(
    (e) => e.enabled && e.status === "Connected",
  );
  return ready.length ? ready.length + " connected" : "Endpoints";
}
function drawEndpoints() {
  if (current !== "endpoints") return;
  const list = endpoints.endpoints;
  const header = $("header [data-act=endpoints]");
  if (header) header.innerHTML = icon("genesis") + summary();
  const assigned = bots.filter((b) => b.name);
  const ready = list.filter((e) => e.enabled && e.status === "Connected");
  $("section").innerHTML =
    `<div class="row between"><h1>Inference endpoints</h1>${btn("ep-new", "Add endpoint", "add", "primary")}</div>
 <p>Choose where your agents send requests. Automatic routing tries enabled servers in order.</p>
 <div class="row between"><strong>${ready.length} of ${list.length} connected</strong><div class="row">${btn("ep-discover", "Find local servers")}${btn("ep-refresh", checking ? "Checking…" : "Refresh")}</div></div>
 <div id="discoveries"></div>
 <div class="ep-list fit cards">${
   list
     .map((e, i) => {
       const status = !e.enabled ? "Disabled" : e.status || "Not checked";
       return `<div class="box ep-card"><div class="row between"><div class="row"><span class="rank">${i + 1}</span><strong>${esc(e.name)}</strong><span class="tag ${status === "Connected" ? "" : "paused"}">${esc(status)}</span></div>
 <small>${e.enabled && e.checked ? date(e.checked) + " · " + e.ms + " ms" : ""}</small></div>
 <p>${esc(e.url)}</p><div class="row between"><span>${esc(e.model)} · ${e.files ? "Text & files" : "Text only"}</span><div class="row ep-actions">
 ${i ? btn("ep-up:" + e.id, "↑ Higher") : ""}${i < list.length - 1 ? btn("ep-down:" + e.id, "↓ Lower") : ""}${btn("ep-toggle:" + e.id, e.enabled ? "Disable" : "Enable")}${btn("ep-edit:" + e.id, "Edit")}${btn("ep-delete:" + e.id, "Remove", "", "plain")}</div></div>
 ${e.models?.length && e.enabled ? `<details><summary>Available models (${e.models.length})</summary><small>${e.models.map(esc).join(" · ")}</small></details>` : ""}</div>`;
     })
     .join("") ||
   '<div class="box">Add an OpenAI-compatible server to start.</div>'
 }</div>
 <h2>Agent assignments</h2><p>Pin an agent to keep its requests on one server. Pinned agents never fall back to another endpoint.</p>
 <div class="fit">${assigned.map((b) => `<div class="row between line"><div><strong>${esc(b.name)}</strong><br><small>${endpoints.last[b.id] ? "Last used " + esc(endpoints.last[b.id].name) + " · " + date(endpoints.last[b.id].time) : "No requests since startup"}</small></div><select aria-label="Endpoint for ${esc(b.name)}" data-slot="${b.id}">${options(b.id)}</select></div>`).join("") || "<small>Deploy an agent to assign an endpoint.</small>"}</div>
 <p class="ep-note">Connected means the server listed the selected model. Generation and vision support depend on the model. Automatic routing can send conversation history and tool results to another enabled endpoint. File requests only use endpoints approved for files.</p>`;
}
async function refreshEndpoints() {
  if (checking) return;
  checking = true;
  const el = $('[data-act="ep-refresh"]');
  if (el) el.textContent = "Checking…";
  try {
    endpoints = await api("endpoints", { action: "check" });
  } finally {
    checking = false;
    if (!modal.open && !document.activeElement.matches("[data-slot]"))
      drawEndpoints();
  }
}
function endpointEditor(e = {}) {
  modal.innerHTML = `<form id="endpoint-form" data-id="${e.id || ""}"><div class="row between"><h2>${e.id ? "Edit endpoint" : "Add endpoint"}</h2>${btn("close", "Cancel", "", "plain")}</div>
 <div class="split even"><div><label>Name<input name="titleField" required maxlength="64" placeholder="Office GPU" value="${esc(e.name)}"></label>
 <label>OpenAI-compatible base URL<input name="url" type="url" required placeholder="http://host.docker.internal:11434/v1" value="${esc(e.url)}"></label>
 <small>Localhost refers to the computer running Docker. Use HTTPS for remote servers.</small>
 <label>API key<input type="password" autocomplete="off" name="token" placeholder="${e.has_key ? "Saved · leave blank to keep" : "Optional"}"></label>
 ${e.has_key ? '<label><input type="checkbox" name="clear"> Remove saved key</label>' : ""}
 </div><div><div class="row">${btn("ep-test", "Test connection")}<small id="test-result"></small></div>
 <label>Model ID<input name="model" required maxlength="256" list="model-list" value="${esc(e.model)}" placeholder="Test to list models, or enter an ID"></label>
 <datalist id="model-list"></datalist><div id="model-options"></div>
 <label>Context size in tokens<input name="context" type="number" min="1024" max="20000000" placeholder="Detected automatically" value="${e.context || ""}"></label>
 <div class="split even"><label>Price per million tokens read<input name="price_in" type="number" min="0" max="10000" step="any" placeholder="Free" value="${e.price_in || ""}"></label><label>Per million written<input name="price_out" type="number" min="0" max="10000" step="any" placeholder="Free" value="${e.price_out || ""}"></label></div>
 <label><input type="checkbox" name="filesAllowed" ${e.files ? "checked" : ""}> Allow files and skycam images</label><br>
 <label><input type="checkbox" name="enabled" ${e.enabled === false ? "" : "checked"}> Enable for inference</label>
 </div></div><div class="row between finish"><small>Only enable servers you trust.</small><button class="primary">Save endpoint</button></div></form>`;
  showModels(e.models || []);
  modal.showModal();
}
function showModels(models) {
  $("#model-list").innerHTML = models
    .map((m) => `<option value="${esc(m)}"></option>`)
    .join("");
  const target = $("#model-options");
  target.innerHTML = models.length
    ? `<label>Available models<select aria-label="Available models"><option value="">Select a model…</option>${models.map((m) => `<option>${esc(m)}</option>`).join("")}</select></label>`
    : "";
  if (models.length)
    target.querySelector("select").onchange = (e) => {
      if (e.target.value)
        $("#endpoint-form").elements.model.value = e.target.value;
    };
}
function formEndpoint(action) {
  const f = $("#endpoint-form"),
    v = f.elements;
  return {
    action,
    id: f.dataset.id,
    name: v.titleField.value.trim(),
    model: v.model.value.trim(),
    url: v.url.value.trim(),
    token: v.token.value,
    clear_key: !!v.clear?.checked,
    files: v.filesAllowed.checked,
    context: Number(v.context.value) || null,
    price_in: Number(v.price_in.value) || null,
    price_out: Number(v.price_out.value) || null,
    enabled: v.enabled.checked,
  };
}
let found = [];
async function endpointAction(act, id) {
  let action = act.slice(3);
  if (action === "new") return endpointEditor();
  if (action === "edit")
    return endpointEditor(endpoints.endpoints.find((e) => e.id === id));
  if (action === "found")
    return endpointEditor({
      ...found[id],
      name: "Local " + new URL(found[id].url).port,
      model: found[id].models[0],
    });
  if (action === "refresh") return refreshEndpoints();
  if (action === "test") {
    let node = $("#test-result");
    node.textContent = "Checking…";
    const r = await api("endpoints", formEndpoint("test"));
    if (!node.isConnected) return;
    node.textContent = r.status + " · " + r.ms + " ms";
    showModels(r.models);
    if (!$("#endpoint-form").elements.model.value && r.models.length)
      $("#endpoint-form").elements.model.value = r.models[0];
    return;
  }
  if (action === "discover") {
    let box = $("#discoveries");
    box.textContent = "Checking common model ports on this computer…";
    found = await api("endpoints", { action: "discover" });
    box.innerHTML =
      found
        .map((e, i) =>
          btn(
            "ep-found:" + i,
            esc(e.url) +
              " · " +
              (e.models.length ? e.models.length + " models" : "Key required"),
          ),
        )
        .join("") ||
      "<small>No compatible servers found on this computer. You can still add a URL manually.</small>";
    return;
  }
  if (action === "delete" && !confirm("Remove this endpoint from Resonance?"))
    return;
  endpoints = await api("endpoints", { action, id });
  drawEndpoints();
  if (action === "toggle") await refreshEndpoints();
}
document.addEventListener("change", async (e) => {
  if (!e.target.matches("[data-slot]")) return;
  try {
    endpoints = await api("endpoints", {
      action: "bind",
      slot: e.target.dataset.slot,
      endpoint: e.target.value,
    });
    notice("Assignment saved");
  } catch (err) {
    notice(err.message);
  }
  drawEndpoints();
});
