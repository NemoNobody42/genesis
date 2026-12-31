// An agent's activity as a line through time. Each stop is one piece of work.
const timelineOrder = () => (localStorage.getItem("activity-order") === "newest" ? "newest" : "oldest");
let timelineAll = null; // the agent whose earlier stops are open
const STOPS = 11;

// Entries arrive newest first. A stop ends with an answer, a quiet spell or midnight.
function timelineStops(logs) {
  const stops = [];
  let stop = null,
    ended = true;
  for (const l of [...logs].reverse()) {
    const day = new Date(l.t * 1000).toDateString();
    if (ended || l.t - stop.end > 120 || day !== stop.day) {
      stop = { start: l.t, end: l.t, day, steps: [] };
      stops.push(stop);
    }
    stop.end = l.t;
    ended = l.text === "Response completed";
    timelineStep(stop.steps, l);
  }
  return stops;
}
// A tool's request and its result become one step, and repeats are counted.
function timelineStep(steps, l) {
  const [, verb, tool] = l.text.match(/^(Requested|Completed) (.+)$/) || [];
  if (verb === "Completed") {
    const asked = steps.findLast((s) => s.waiting === tool);
    if (asked) return Object.assign(asked, { waiting: "", text: "Used " + tool.replaceAll("_", " "), took: l.t - asked.t });
  }
  const failed = l.ok === 0 || /^(Did not run|Could not|Unavailable|Tool failed|Model request failed)|failed/.test(l.text);
  if (failed) {
    const asked = steps.findLast((s) => s.waiting && l.text.startsWith("Did not run: " + s.waiting));
    if (asked) steps.splice(steps.indexOf(asked), 1);
  }
  const text = verb ? (verb === "Requested" ? "Asked for " : "Used ") + tool.replaceAll("_", " ") : l.text.replace(/^Bot (paused|resumed)$/, "Agent $1"),
    last = steps.at(-1);
  if (last?.text === text && !verb) return void (last.count += 1);
  steps.push({
    t: l.t,
    text,
    count: 1,
    waiting: verb === "Requested" ? tool : "",
    look: failed ? "bad" : ["approval", "held", "firewall"].includes(l.kind) ? "ask" : /^(Response|Approved action) completed$/.test(l.text) ? "done" : "",
  });
}
function timelineSpan(s) {
  if (s < 60) return s + " s";
  if (s < 3600) return Math.round(s / 60) + " min";
  if (s < 86400) return Math.floor(s / 3600) + " h" + (Math.floor((s % 3600) / 60) ? " " + Math.floor((s % 3600) / 60) + " min" : "");
  const days = Math.round(s / 86400);
  return days + (days === 1 ? " day" : " days");
}
function timelineDay(day) {
  const now = new Date(),
    before = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
  if (day === now.toDateString()) return "Today";
  if (day === before.toDateString()) return "Yesterday";
  return new Date(day).toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
}
function timelineView(logs, slot, busy) {
  if (!logs.length) return '<div class="empty"><h2>Nothing yet</h2><p>What this agent does appears here, step by step.</p></div>';
  const order = timelineOrder(),
    clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }),
    all = timelineStops(logs),
    hidden = timelineAll === slot ? 0 : Math.max(0, all.length - STOPS),
    stops = all.slice(hidden);
  let items = stops.map((s, i) => {
    const wait = i + hidden ? s.start - all[i + hidden - 1].end : 0,
      long = s.end - s.start;
    return {
      day: s.day,
      html: `<li class="moment" style="--age:${Math.round(35 + (65 * (i + 1)) / stops.length)}%"><header><time datetime="${new Date(s.start * 1000).toISOString()}" title="${date(s.start)}">${clock(s.start)}</time><small>${[wait >= 60 ? timelineSpan(wait) + " later" : "", long ? "took " + timelineSpan(long) : ""].filter(Boolean).join(", ")}</small></header><ol>${s.steps
        .map((x) => `<li class="${x.look}"><span>${esc(x.text)}${x.count > 1 ? ` <small>× ${x.count}</small>` : ""}</span>${x.took > 1 ? `<small>${timelineSpan(x.took)}</small>` : ""}</li>`)
        .join("")}</ol></li>`,
    };
  });
  items.push({ day: stops.at(-1).day, html: `<li class="moment now${busy ? " busy" : ""}"><header><strong>Now</strong><small>${busy ? "Working" : "Quiet for " + timelineSpan(Math.max(0, Math.round(Date.now() / 1000) - stops.at(-1).end))}</small></header></li>` });
  if (order === "newest") items.reverse();
  let day = "";
  const line = items.map((x) => (x.day === day ? "" : `<li class="day"><h2>${timelineDay((day = x.day))}</h2></li>`) + x.html).join(""),
    more = hidden ? `<button type="button" class="plain" data-timeline-all>Show ${hidden} earlier</button>` : "";
  return `<div class="row between timeline-head"><div class="row periods" role="group" aria-label="Order">${["oldest", "newest"].map((o) => `<button type="button" data-timeline-order="${o}" aria-pressed="${o === order}">${o === "oldest" ? "Oldest first" : "Newest first"}</button>`).join("")}</div>${more}</div><ol class="timeline ${order}">${line}</ol>`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-timeline-order],[data-timeline-all]");
  if (!b || tab !== "Activity") return;
  const to = b.dataset.timelineOrder;
  if (to) localStorage.setItem("activity-order", to);
  else timelineAll = current;
  $("#panel").innerHTML = timelineView(state.logs, current, state.busy);
  $(to ? `[data-timeline-order="${to}"]` : ".timeline-head button")?.focus();
});
