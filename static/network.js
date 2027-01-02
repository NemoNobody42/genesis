// The map of who may message whom, drawn on a canvas. No external scripts or assets.
function drawCommunicationMap(host, initial) {
  const agents = bots.filter((b) => b.name);
  const lead = agents.find((b) => b.id === teamState.overseer);
  if (!agents.length) return null;
  const modes = {
    allow: ["Send freely", "green", []],
    ask: ["Ask first", "amber", [7, 5]],
    task: ["Overseer task", "accent", [2, 5]],
  };
  host.innerHTML = `<div class="box" style="margin-bottom:20px">
    <div class="row between">
      <h2 style="margin:0">Agent network</h2>
      <div class="row">
        ${Object.entries(modes)
          .filter(([mode]) => mode !== "task" || lead)
          .map(
            ([, [label, color, dash]]) =>
              `<small style="display:flex;align-items:center;gap:6px"><span style="width:20px;border-top:3px ${dash.length ? (dash[0] === 2 ? "dotted" : "dashed") : "solid"} var(--${color})"></span>${label}</small>`,
          )
          .join("")}
      </div>
    </div>
    <canvas style="display:block;width:100%;height:clamp(300px,36vw,${agents.length > 6 ? 520 : 390}px);touch-action:pan-y"
      role="img" aria-label="Permission map. Arrows point to recipients. An arrow at each end means both ways. Drag from one agent to another to allow messages, or use the form below. Use the selector to inspect each agent."></canvas>
    <div class="row between">
      <div class="row">
        <select aria-label="Inspect agent" style="width:auto;max-width:min(245px,100%);margin:0">
          ${agents.map((b) => `<option value="${b.id}" ${b === lead ? "selected" : ""}>${esc(b.name)}${twin(b.id) ? ", slot " + b.id : ""}</option>`).join("")}
        </select>
        <button type="button" data-config>${icon("tune")} Configure</button>
      </div>
      <div class="row"><small>${agents.length > 1 ? "Drag from one agent to another to let it send messages. Click a line to change it. " : ""}Double ring is the overseer, who can give every agent tasks.</small></div>
    </div>
    <p data-routes style="overflow-wrap:anywhere;margin-bottom:0"></p>
    <small data-event aria-live="polite"></small>
  </div>`;
  const canvas = host.querySelector("canvas");
  const ctx = canvas.getContext("2d");
  const select = host.querySelector("select");
  const styles = getComputedStyle(host);
  const color = (name) => styles.getPropertyValue("--" + name).trim();
  const fade = (c, percent) => `color-mix(in srgb, ${c} ${percent}%, transparent)`;
  const ink = color("ink"),
    panel = color("panel"),
    accent = color("accent"),
    sub = color("sub");
  const pi = Math.PI,
    cos = Math.cos,
    sin = Math.sin;
  let width,
    height,
    points = [],
    drag,
    routes = [],
    pulses = [];
  const selected = () => agents.find((b) => b.id === select.value);
  function inspect() {
    const agent = selected();
    host.querySelector("[data-config]").dataset.act =
      "agentsettings:" + agent.id;
    const descriptions = Object.entries(modes)
      .map(([mode, [label]]) => {
        const names = routes
          .filter((l) => l.src === agent.id && l.mode === mode)
          .map((l) => known(l.dst).name);
        return names.length ? label + " → " + names.join(", ") : "";
      })
      .filter(Boolean);
    host.querySelector("[data-routes]").textContent = [
      agent.name + (agent === lead ? " (overseer)" : ""),
      ...(descriptions.length ? descriptions : ["No outgoing permissions"]),
    ].join("  ·  ");
    requestDraw();
  }
  select.onchange = inspect;

  // Prime the map without replaying historical traffic. A waiting request has
  // not been sent. Count it once when the worker receives it or replies.
  let previous = new Map(initial.messages.map((m) => [m.id, m.state]));
  function update(next) {
    if (!host.isConnected) return;
    routes = next.links.filter((l) => known(l.src) && known(l.dst));
    if (lead)
      for (const b of agents) {
        if (b !== lead) routes.push({ src: lead.id, dst: b.id, mode: "task" });
      }
    const sent = (state) => state === "working" || state === "delivered";
    const fresh = next.messages.filter(
      (m) =>
        sent(m.state) &&
        !sent(previous.get(m.id)) &&
        known(m.src) &&
        known(m.dst),
    );
    previous = new Map(next.messages.map((m) => [m.id, m.state]));
    if (fresh.length) {
      const now = performance.now();
      for (const [i, m] of fresh.slice(-20).entries()) {
        const task = m.kind === "task" || m.kind === "result";
        const reply = m.kind === "reply" || m.kind === "result";
        const route = routes.find(
          (l) =>
            l.src === (reply ? m.dst : m.src) &&
            l.dst === (reply ? m.src : m.dst) &&
            (l.mode === "task") === task,
        );
        pulses.push({
          src: m.src,
          dst: m.dst,
          route,
          reply,
          start: now + i * 270,
        });
      }
      const last = fresh.at(-1);
      host.querySelector("[data-event]").textContent =
        `Latest transmission · ${last.src_name} → ${last.dst_name} · ${date(last.t)}`;
    }
    inspect();
  }

  // Each pair of agents shares one line. Tasks get their own only where there is no other.
  const pair = (l) => [l.src, l.dst].sort().join();
  const shown = () => {
    const direct = new Set(routes.filter((l) => l.mode !== "task").map(pair));
    return routes.filter((l) => l.mode !== "task" || !direct.has(pair(l)));
  };
  // Where everyone stands, worked out by layout.js again when the links or the shape of the map change.
  let places = null,
    from = null,
    moved = 0,
    drawnFor = "";
  const MOVE = 600;
  function settle(now) {
    const pairs = [...new Set(shown().map(pair))].sort(),
      key = pairs.join(" ") + "|" + Math.round((width / height) * 3);
    if (key === drawnFor) return;
    drawnFor = key;
    from = places && !motion.limited ? standing(now) : null;
    moved = now;
    places = arrange(agents.map((b) => b.id), pairs.map((p) => p.split(",")), width, height);
  }
  function standing(now) {
    const t = from ? Math.min(1, Math.max(0, (now - moved) / MOVE)) : 1,
      ease = t * t * (3 - 2 * t);
    if (t === 1) from = null;
    return Object.fromEntries(
      Object.entries(places).map(([id, p]) => [id, from ? { x: from[id].x + (p.x - from[id].x) * ease, y: from[id].y + (p.y - from[id].y) * ease } : p]),
    );
  }
  function disk(x, y, r, fill) {
    ctx.beginPath();
    ctx.arc(x, y, r, 0, 2 * pi);
    ctx.fillStyle = fill;
    ctx.fill();
  }
  function halo(x, y, r, fill) {
    const light = ctx.createRadialGradient(x, y, 0, x, y, r);
    light.addColorStop(0, fill);
    light.addColorStop(1, fade(fill, 0));
    disk(x, y, r, light);
  }
  function node(p) {
    const active = p.b === selected(),
      own = color(tint(p.b.id)),
      now = glow(known(p.b.id) || p.b);
    const { x, y, r } = p;
    // The glow is the status. A paused agent has none.
    if (now !== "off") {
      ctx.globalAlpha = now === "on" ? 0.4 : 0.75;
      halo(x, y, r * (now === "busy" ? 3.6 : 3), color(now === "ask" ? "amber" : "green"));
    }
    ctx.globalAlpha = 1;
    ctx.beginPath();
    ctx.arc(x, y, r + 5, 0, 2 * pi);
    ctx.lineWidth = active ? 2 : 1;
    ctx.strokeStyle = active ? ink : fade(own, 47);
    ctx.stroke();
    if (p.b === lead) {
      ctx.beginPath();
      ctx.arc(x, y, r + 9, 0, 2 * pi);
      ctx.stroke();
    }
    const sphere = ctx.createRadialGradient(
      x - r * 0.4,
      y - r * 0.45,
      0,
      x,
      y,
      r,
    );
    sphere.addColorStop(0, "#ffffff");
    sphere.addColorStop(0.3, own);
    sphere.addColorStop(1, panel);
    disk(x, y, r, sphere);
  }
  function drawLabel(p) {
    const { x, y, r } = p;
    ctx.font = "600 12.5px Sora, system-ui";
    ctx.textAlign = "center";
    const max = Math.min(width * 0.43, 180);
    let label = p.b.name;
    while (label.length > 1 && ctx.measureText(label).width > max - 15)
      label = label.slice(0, -1);
    if (label !== p.b.name) label += "…";
    const half = ctx.measureText(label).width / 2 + 8;
    const lx = Math.max(half, Math.min(width - half, x));
    const options = [y + r + 23, y - r - 15];
    if (y < height / 2 - 36) options.reverse();
    const ly = options.find(
      (cy) =>
        cy >= 15 &&
        cy <= height - 8 &&
        !points.some(
          (q) =>
            (p !== q &&
              Math.abs(q.y - cy) < q.r + 18 &&
              Math.abs(q.x - lx) < q.r + half + 5) ||
            (Math.abs(q.ly - cy) < 24 &&
              Math.abs(q.lx - lx) < q.half + half + 3),
        ),
    );
    if (!ly && p.b !== selected()) return;
    p.lx = lx;
    p.ly = ly || options[0];
    p.half = half;
    ctx.fillStyle = panel;
    ctx.beginPath();
    ctx.roundRect(p.lx - half, p.ly - 15, half * 2, 22, 7);
    ctx.fill();
    ctx.fillStyle = ink;
    ctx.fillText(label, p.lx, p.ly + 1);
  }
  // One straight line for a pair. Each direction owns the half that ends in its arrow.
  function path(l) {
    const a = points.find((p) => p.b.id === l.src),
      b = points.find((p) => p.b.id === l.dst);
    return { a, b, at: (t) => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t }) };
  }
  const answered = (l, lines) => lines.some((o) => o.src === l.dst && o.dst === l.src);
  function edge(l, _, lines) {
    const { a, b, at } = path(l);
    const [, key, dash] = modes[l.mode];
    const start = at(answered(l, lines) ? 0.5 : 0),
      turn = Math.atan2(b.y - a.y, b.x - a.x);
    const tip = { x: b.x - (b.r + (b.b === lead ? 13 : 9)) * cos(turn), y: b.y - (b.r + (b.b === lead ? 13 : 9)) * sin(turn) };
    ctx.globalAlpha =
      agents.length <= 3 || [l.src, l.dst].includes(select.value) ? 0.95 : 0.35;
    ctx.strokeStyle = ctx.fillStyle = color(key);
    ctx.lineWidth = 1.8;
    ctx.setLineDash(dash);
    ctx.beginPath();
    ctx.moveTo(start.x, start.y);
    ctx.lineTo(tip.x - 6 * cos(turn), tip.y - 6 * sin(turn));
    if (l.mode !== "task" && isNew(l)) {
      // Fades out, with a slow pulse where motion is welcome.
      const age = (performance.now() - newLinks.get(l.src + "," + l.dst)) / GLOW,
        beat = motion.limited ? 1 : 0.7 + 0.3 * cos(age * 14 * pi);
      ctx.globalAlpha = 1;
      ctx.save();
      ctx.setLineDash([]);
      for (const [size, strength] of [[13, 16], [7, 30]]) {
        ctx.lineWidth = size;
        ctx.strokeStyle = fade(color(key), strength * beat * Math.min(1, (1 - age) * 3));
        ctx.stroke();
      }
      ctx.restore();
    }
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.save();
    ctx.translate(tip.x, tip.y);
    ctx.rotate(turn);
    ctx.beginPath();
    ctx.moveTo(1, 0);
    ctx.lineTo(-11, 5.5);
    ctx.lineTo(-8, 0);
    ctx.lineTo(-11, -5.5);
    ctx.fill();
    ctx.restore();
    ctx.globalAlpha = 1;
  }
  function signal(p, now) {
    const elapsed = (now - p.start) / 1400;
    if (elapsed < 0) return;
    const line = path(p.route || p),
      own = color(tint(p.src)); // a message travels in its sender's color
    for (let i = 10; i >= 0; i--) {
      const t = motion.limited ? 0.5 : elapsed - i * 0.009;
      if (t < 0) continue;
      const pos = line.at(p.reply && p.route ? 1 - t : t);
      ctx.globalAlpha = 1 - i / 11;
      if (!i) halo(pos.x, pos.y, 19, own);
      disk(pos.x, pos.y, i ? 3 : 5, i ? own : ink);
    }
    ctx.globalAlpha = 1;
  }
  // The connection being drawn: dashed and amber, because a new one asks first.
  function pull() {
    const a = points.find((p) => p.b === drag.from),
      b = points.find((p) => p.b === drag.to) || drag.at;
    const turn = Math.atan2(b.y - a.y, b.x - a.x),
      back = b.r ? b.r + 7 : 0,
      x = b.x - back * cos(turn),
      y = b.y - back * sin(turn);
    ctx.strokeStyle = ctx.fillStyle = color("amber");
    ctx.lineWidth = 2;
    ctx.setLineDash(modes.ask[2]);
    ctx.beginPath();
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(x, y);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.save();
    ctx.translate(x, y);
    ctx.rotate(turn);
    ctx.beginPath();
    ctx.moveTo(3, 0);
    ctx.lineTo(-11, 6);
    ctx.lineTo(-11, -6);
    ctx.fill();
    ctx.restore();
    if (b.r) {
      ctx.beginPath();
      ctx.arc(b.x, b.y, b.r + 7, 0, 2 * pi);
      ctx.stroke();
    }
  }
  let frame;
  function requestDraw() {
    if (!frame) frame = requestAnimationFrame(draw);
  }
  function draw(now) {
    frame = null;
    if (!host.isConnected) return;
    width = canvas.clientWidth;
    height = canvas.clientHeight;
    if (!width || !height) return;
    const ratio = Math.min(2, devicePixelRatio);
    if (
      canvas.width !== Math.round(width * ratio) ||
      canvas.height !== Math.round(height * ratio)
    ) {
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
    }
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.globalAlpha = 0.12;
    halo(width / 2, height / 2, Math.max(width, height) * 0.55, accent);
    ctx.globalAlpha = 0.22;
    for (let x = (width / 2) % 23; x < width; x += 23)
      for (let y = (height / 2) % 23; y < height; y += 23) disk(x, y, 0.8, sub);
    ctx.globalAlpha = 1;
    settle(now);
    const spots = standing(now);
    points = agents.map((b) => ({ b, x: spots[b.id].x * width, y: spots[b.id].y * height, r: agents.length > 6 ? 13 : 19 }));
    shown().forEach(edge);
    pulses = pulses.filter((p) => now - p.start < 1400);
    pulses.forEach((p) => signal(p, now));
    if (drag?.at) pull();
    points.forEach(node);
    // Reserve the selected label first. On narrow screens omit overlapping
    // labels. Every agent remains selectable in the keyboard-friendly menu.
    points
      .slice()
      .sort((a, b) => Number(b.b === selected()) - Number(a.b === selected()))
      .forEach(drawLabel);
    if (from || pulses.length || routes.some((l) => l.mode !== "task" && isNew(l))) requestDraw();
  }
  // Where the pointer is on the map, whatever size the page is drawn at.
  const place = (e) => {
    const box = canvas.getBoundingClientRect();
    return { x: ((e.clientX - box.left) * width) / box.width, y: ((e.clientY - box.top) * height) / box.height };
  };
  const hit = ({ x, y }) =>
    points
      .slice()
      .reverse()
      .find(
        (p) =>
          Math.hypot(x - p.x, y - p.y) < p.r + 10 ||
          (Math.abs(x - p.lx) <= p.half && Math.abs(y - p.ly) < 15),
      );
  // The line under the pointer, if it is close enough to mean one.
  function lineAt({ x, y }) {
    let best = null,
      near = 10;
    const lines = shown();
    for (const l of lines) {
      const { at } = path(l);
      for (let t = answered(l, lines) ? 0.5 : 0.04; t < 1; t += 0.02) {
        const p = at(t),
          away = Math.hypot(p.x - x, p.y - y);
        if (away < near) [near, best] = [away, l];
      }
    }
    return best;
  }
  // Clicking a line leads to its row in the list below.
  function showRow(l) {
    if (l.mode === "task") return notice("The overseer can always hand out tasks. Choose the overseer in Settings.");
    newLinks.set(l.src + "," + l.dst, performance.now());
    requestDraw();
    const field = document.querySelector(`#links [data-link="${l.src},${l.dst}"]`),
      row = field?.closest(".link");
    if (!row) return;
    row.classList.remove("new");
    void row.offsetWidth; // starts the glow again
    row.classList.add("new");
    row.scrollIntoView({ block: "nearest", behavior: motion.limited ? "auto" : "smooth" });
    field.focus({ preventScroll: true });
  }
  // Drag from one agent to another to let the first message the second.
  async function connect(from, to) {
    if (routes.some((l) => l.src === from.id && l.dst === to.id && l.mode !== "task"))
      return notice(`${from.name} can already message ${to.name}. Change how under Who can talk.`);
    try {
      showBook(await api("comms", { action: "link", from: from.id, to: to.id, mode: "ask" }));
      notice(`${from.name} can now message ${to.name}, and asks you each time. Change that under Who can talk.`);
    } catch (err) {
      notice(err.message);
    }
  }
  canvas.onmousedown = (e) => e.preventDefault(); // keeps the focus where a click puts it
  canvas.onpointerdown = (e) => {
    if (!e.isPrimary || e.button !== 0) return;
    const from = hit(place(e));
    if (!from) {
      const line = lineAt(place(e));
      if (line) showRow(line);
      return;
    }
    canvas.setPointerCapture(e.pointerId);
    drag = { from: from.b, start: place(e) };
    select.value = from.b.id;
    inspect();
  };
  canvas.onpointermove = (e) => {
    if (!e.isPrimary) return;
    const at = place(e),
      over = hit(at)?.b,
      line = !drag && !over && lineAt(at);
    canvas.style.cursor = drag ? "crosshair" : over || line ? "pointer" : "";
    canvas.title = line ? "Click to find this permission below" : drag || !over ? "" : `${over.name}. Drag to another agent to let it send messages there.`;
    if (!drag) return;
    if (!drag.at && Math.hypot(at.x - drag.start.x, at.y - drag.start.y) < 5) return;
    drag.at = at;
    drag.to = over && over !== drag.from ? over : null;
    requestDraw();
  };
  canvas.onpointerup = () => {
    const done = drag;
    drag = null;
    canvas.style.cursor = "";
    requestDraw();
    if (done?.at && done.to) connect(done.from, done.to);
  };
  canvas.onpointercancel = () => {
    drag = null;
    requestDraw();
  };
  // On a touch screen a drag that starts on an agent draws a line. Anywhere else it scrolls the page.
  canvas.addEventListener("touchstart", (e) => hit(place(e.touches[0])) && e.preventDefault(), { passive: false });
  const observer = new ResizeObserver(() => {
    if (host.isConnected) requestDraw();
    else observer.disconnect();
  });
  observer.observe(canvas);
  update(initial);
  return { update };
}
