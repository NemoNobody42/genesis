// Insights: tokens over time, what each agent did, and the full searchable log. Also the firewall choice in Settings.
let insightDays = 7,
  insightData = null;
const PERIODS = [[1, "24 hours"], [7, "7 days"], [30, "30 days"], [90, "90 days"]];
const whole = (n) => Math.round(n || 0).toLocaleString();
const took = (ms) => (!ms ? "–" : ms < 1000 ? "under 1 s" : ms < 60000 ? Math.round(ms / 1000) + " s" : Math.round(ms / 60000) + " min");
const many = (n, one, more = one + "s") => `${whole(n)} ${n === 1 ? one : more}`;
const nameOf = (slot) => bots.find((b) => b.id === slot)?.name || "";
const dayLabel = (t) =>
  insightDays === 1 ? clock(t) : new Date(t * 1000).toLocaleDateString([], { weekday: insightDays === 7 && innerWidth > 700 ? "short" : undefined, month: "short", day: "numeric" });
async function renderInsights() {
  $("section").innerHTML = `<div class="row between"><h1>Insights</h1><div class="row periods" role="group" aria-label="Period">${PERIODS.map(([n, text]) => `<button type="button" data-period="${n}" aria-pressed="${n === insightDays}">${text}</button>`).join("")}</div></div>
 <div id="insight-body"><p role="status">Counting.</p></div>
 <section class="box" id="full-log"><div class="row between"><h2>Activity log</h2><button type="button" data-export>Save as CSV</button></div>
 <form class="row log-filter"><input type="search" name="q" aria-label="Search the log" placeholder="Search" maxlength="100"><select name="slot" aria-label="Agent"><option value="">Every agent</option>${bots.filter((b) => b.name).map((b) => `<option value="${b.id}">${esc(b.name)}${twin(b.id) ? ", slot " + b.id : ""}</option>`).join("")}</select><select name="kind" aria-label="Kind"><option value="">Everything</option><option value="task">Tasks</option><option value="tool">Tools</option><option value="approval">Approvals</option><option value="firewall">Firewall</option><option value="owner">What you did</option></select></form>
 <div id="log-rows" class="log-rows"></div><button type="button" id="log-more" data-more hidden>Show older</button></section>`;
  await Promise.all([drawInsights(), readLog()]);
  timer = setInterval(() => {
    if (current === "insights" && !document.hidden && !modal.open && !document.activeElement.matches("#insight-body input")) drawInsights().catch(() => {});
  }, 30000);
}
async function drawInsights() {
  const asked = insightDays,
    got = await api(`insights?days=${asked}&offset=${new Date().getTimezoneOffset()}`);
  if (current !== "insights" || asked !== insightDays) return;
  insightData = got;
  const slots = Object.keys(got.agents).filter(nameOf),
    sum = (key) => slots.reduce((n, s) => n + (got.agents[s][key] || 0), 0),
    cost = got.models.reduce((n, m) => n + (m.cost || 0), 0),
    fact = (label, value, more = "") => `<div><dt>${label}</dt><dd>${value}</dd>${more ? `<small>${more}</small>` : ""}</div>`;
  $("#insight-body").innerHTML = `<dl class="facts box">${fact("Tokens", amount(sum("input") + sum("output")), `${amount(sum("input"))} read, ${amount(sum("output"))} written`)}${fact("Tasks", whole(sum("tasks")), `${whole(sum("unfinished"))} not finished`)}${fact("Tool calls", whole(sum("uses")), many(sum("failed"), "failure"))}${fact("Your decisions", whole(sum("approved") + sum("denied")), `${whole(sum("approved"))} approved, ${whole(sum("denied"))} denied`)}${fact("Firewall", whole(sum("firewall")), sum("firewall") ? `<button type="button" class="plain" data-kind-link="firewall">See what it noticed</button>` : "Nothing suspicious")}${cost ? fact("Cost", cost.toFixed(2), "At the prices you set") : ""}</dl>
 <section class="box"><h2>Tokens by agent</h2>${chart(got, slots)}</section>
 <section class="box wide-table"><h2>Agents</h2><table class="usage stacked"><thead><tr><th scope="col">Agent</th><th scope="col">Tokens</th><th scope="col">Replies</th><th scope="col">Reply time</th><th scope="col">Tasks</th><th scope="col">Tool calls</th><th scope="col">Limit for 24 hours</th></tr></thead><tbody>${
   slots
     .map((s) => {
       const a = got.agents[s];
       return `<tr><th scope="row"><span class="key" ${tinted(s)}></span>${esc(nameOf(s))}</th><td data-label="Tokens">${a.calls && a.silent === a.calls ? '<span title="What it runs on does not say how many tokens it used">–</span>' : amount((a.input || 0) + (a.output || 0))}</td><td data-label="Replies">${whole(a.calls)}</td><td data-label="Reply time">${took(a.ms)}</td><td data-label="Tasks">${whole(a.tasks)}</td><td data-label="Tool calls">${whole(a.uses)}${a.failed ? ` <small>${whole(a.failed)} failed</small>` : ""}</td><td data-label="Limit for 24 hours"><form data-limit="${s}"><input name="limit" inputmode="numeric" pattern="[0-9,. ]*" aria-label="Token limit for ${esc(nameOf(s))}" placeholder="No limit" value="${a.limit ? whole(a.limit) : ""}" title="${whole(a.spent)} used in the last 24 hours. Press Enter to save."></form></td></tr>`;
     })
     .join("") || '<tr><td colspan="7">No agents yet.</td></tr>'
 }</tbody></table></section>
 <div class="fit cards insight-pair"><section class="box wide-table"><h2>Models</h2>${got.models.length ? `<table class="usage"><thead><tr><th scope="col">Model</th><th scope="col">Tokens</th><th scope="col">Replies</th><th scope="col">Reply time</th>${cost ? '<th scope="col">Cost</th>' : ""}</tr></thead><tbody>${got.models.map((m) => `<tr><th scope="row">${esc(m.model)}<small>${esc(m.server)}</small></th><td>${amount(m.input + m.output)}</td><td>${whole(m.calls)}</td><td>${took(m.ms)}</td>${cost ? `<td>${m.cost ? m.cost.toFixed(2) : "–"}</td>` : ""}</tr>`).join("")}</tbody></table>` : "<p>No model has answered in this period.</p>"}</section>
 <section class="box wide-table"><h2>Most used tools</h2>${toolTable(got, slots)}</section></div>`;
}
function toolTable(got, slots) {
  const all = new Map();
  for (const s of slots)
    for (const t of got.agents[s].tools || []) {
      const was = all.get(t.name) || { n: 0, failed: 0, ms: 0 };
      all.set(t.name, { n: was.n + t.n, failed: was.failed + t.failed, ms: was.ms + t.ms * t.n });
    }
  const rows = [...all].sort((a, b) => b[1].n - a[1].n).slice(0, 10);
  return rows.length
    ? `<table class="usage"><thead><tr><th scope="col">Tool</th><th scope="col">Used</th><th scope="col">Failed</th><th scope="col">Time</th></tr></thead><tbody>${rows.map(([name, t]) => `<tr><th scope="row">${esc(name.replaceAll("_", " "))}</th><td>${whole(t.n)}</td><td>${whole(t.failed)}</td><td>${took(t.ms / t.n)}</td></tr>`).join("")}</tbody></table>`
    : "<p>No tool was used in this period.</p>";
}
// Stacked columns. Each agent keeps the color it has everywhere else.
function chart(got, slots) {
  const drawn = slots.filter((s) => got.series[s]),
    total = got.buckets.map((_, i) => drawn.reduce((n, s) => n + got.series[s][i][0] + got.series[s][i][1], 0)),
    top = nice(Math.max(...total, 0));
  if (!top) return "<p>No tokens were used in this period.</p>";
  const every = Math.ceil(got.buckets.length / (innerWidth < 700 ? 4 : 8));
  return `<div class="columns${got.buckets.length > 7 ? " dense" : ""}" role="img" aria-label="Tokens for each ${insightDays === 1 ? "hour" : "day"}. The table below has the totals."><div class="scale" aria-hidden="true"><span>${amount(top)}</span><span>${amount(top / 2)}</span><span>0</span></div><div class="plot" aria-hidden="true">${got.buckets
    .map((t, i) => `<div class="column" data-at="${i}">${drawn.map((s) => [s, got.series[s][i][0] + got.series[s][i][1]]).filter(([, n]) => n).map(([s, n]) => `<i ${tinted(s).replace(/"$/, `;height:${((n / top) * 100).toFixed(2)}%"`)}></i>`).join("")}${i % every === 0 ? `<small>${dayLabel(t)}</small>` : ""}</div>`)
    .join("")}<output class="tip" hidden></output></div></div>
 ${drawn.length > 1 ? `<div class="legend row">${drawn.map((s) => `<span><span class="key" ${tinted(s)}></span>${esc(nameOf(s))}</span>`).join("")}</div>` : ""}`;
}
function nice(n) {
  if (!n) return 0;
  const unit = 10 ** Math.floor(Math.log10(n));
  return [1, 2, 4, 5, 10].map((x) => x * unit).find((x) => x >= n);
}
document.addEventListener("pointermove", (e) => {
  const tip = $(".plot .tip");
  if (!tip) return;
  const col = e.target.closest?.(".column");
  tip.hidden = !col;
  if (!col) return;
  const i = Number(col.dataset.at),
    rows = Object.entries(insightData.series).filter(([s, v]) => nameOf(s) && v[i][0] + v[i][1]);
  tip.innerHTML = `<strong>${dayLabel(insightData.buckets[i])}</strong>${rows.map(([s, v]) => `<span><span class="key" ${tinted(s)}></span>${esc(nameOf(s))} <b>${amount(v[i][0] + v[i][1])}</b></span>`).join("") || "<span>No tokens</span>"}`;
  tip.classList.toggle("left", i > insightData.buckets.length / 2);
  tip.style.setProperty("--at", ((i + 0.5) / insightData.buckets.length) * 100 + "%");
});

const logKinds = { tool: "Tool", task: "Task", firewall: "Firewall", held: "Approval", approval: "Approval", owner: "You" };
const logQuery = (more) => {
  const f = $(".log-filter").elements;
  return new URLSearchParams({ q: f.q.value.trim(), slot: f.slot.value, kind: f.kind.value, ...more });
};
let logAsk = 0,
  logNext = null;
async function readLog(older = false) {
  const turn = ++logAsk,
    got = await api("log?" + logQuery({ limit: 60, ...(older && logNext ? { before: logNext } : {}) })),
    node = $("#log-rows");
  if (turn !== logAsk || !node) return;
  logNext = got.more;
  const html = got.rows
    .map((r) => `<div class="log-row${r.ok ? "" : " bad"}"><small>${date(r.t)}</small><small class="who">${r.slot && nameOf(r.slot) ? `<span class="key" ${tinted(r.slot)}></span>${esc(nameOf(r.slot))}` : ""}</small><small>${r.kind === "owner" && !r.ok ? "Sign-in" : logKinds[r.kind] || ""}</small><span>${esc(plain(r.text))}</span></div>`)
    .join("");
  if (older) node.insertAdjacentHTML("beforeend", html);
  else node.innerHTML = html || "<p>Nothing matches.</p>";
  $("#log-more").hidden = !got.more;
}
async function exportLog() {
  const { rows } = await api("log?" + logQuery({ limit: 5000 }));
  // A leading sign would make a spreadsheet run the text as a formula.
  const cell = (v) => `"${String(v ?? "").replace(/^[=+\-@\t\r]/, "'$&").replaceAll('"', '""')}"`;
  const text = [["Time", "Agent", "Kind", "Worked", "What happened"], ...rows.map((r) => [new Date(r.t * 1000).toISOString(), nameOf(r.slot), logKinds[r.kind] || "", r.ok ? "yes" : "no", r.text])].map((r) => r.map(cell).join(",")).join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["\ufeff" + text], { type: "text/csv" }));
  a.download = `genesis-log-${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-period],[data-more],[data-export],[data-kind-link]");
  if (!b) return;
  try {
    if (b.dataset.period) {
      insightDays = Number(b.dataset.period);
      for (const x of document.querySelectorAll("[data-period]")) x.setAttribute("aria-pressed", x === b);
      await drawInsights();
    } else if (b.dataset.kindLink) {
      $(".log-filter").elements.kind.value = b.dataset.kindLink;
      await readLog();
      $("#full-log").scrollIntoView({ block: "start" });
    } else if ("more" in b.dataset) await readLog(true);
    else await exportLog();
  } catch (err) {
    notice(err.message);
  }
});
let logTyping;
document.addEventListener("input", (e) => {
  if (!e.target.closest(".log-filter")) return;
  clearTimeout(logTyping);
  logTyping = setTimeout(() => readLog().catch((err) => notice(err.message)), 250);
});
document.addEventListener("submit", async (e) => {
  if (!e.target.dataset.limit) return;
  e.preventDefault();
  const field = e.target.elements.limit,
    n = Number(field.value.replace(/[^0-9]/g, ""));
  try {
    await api("safety", { slot: e.target.dataset.limit, limit: n || null });
    field.blur();
    notice(n ? `Limited to ${whole(n)} tokens in 24 hours` : "Limit removed");
    await drawInsights();
  } catch (err) {
    notice(err.message);
  }
});

// Settings: how strict the firewall is.
const SHIELD_LEVELS = [
  ["standard", "Standard", "Outside text is labelled as data. When it tries to give orders, your agent must ask before it changes anything for the rest of that task."],
  ["strict", "Strict", "Suspicious text is withheld. After reading anything from outside, an agent asks before every change."],
  ["off", "Off", "Outside text is still labelled, and saved keys still never leave. Nothing else is checked."],
];
async function showSafety() {
  const node = $("#set-safety");
  if (!node) return;
  const { level } = await api("safety");
  if (!node.isConnected) return;
  node.innerHTML = `<h2 id="safety-title">Prompt firewall</h2><p>Web pages, mail, files and tools can hold text written to trick an agent.</p><fieldset class="choices tall" aria-labelledby="safety-title">${SHIELD_LEVELS.map(([key, name, about]) => `<label class="check"><input type="radio" name="shield" value="${key}" ${key === level ? "checked" : ""}><span>${name}<small>${about}</small></span></label>`).join("")}</fieldset><div class="row">${btn("insights", "See what it noticed")}</div>`;
}
document.addEventListener("change", async (e) => {
  if (e.target.name !== "shield") return;
  try {
    await api("safety", { level: e.target.value });
    notice("Firewall level saved");
  } catch (err) {
    notice(err.message);
  }
  showSafety().catch(() => {});
});
