// The map of who may message whom, drawn on a canvas. No external scripts or assets.
function drawCommunicationMap(host, initial) {
  const agents = bots.filter((b) => b.name);
  const lead = agents.find((b) => b.id === teamState.overseer);
  if (!agents.length) return null;
  const modes = {
    allow: ["Freely", "green", []],
    ask: ["You approve", "amber", [7, 5]],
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
      role="img" aria-label="Permission map. Each line joins two agents who may message each other. Use the selector to read each agent's permissions as text. The grid below changes them."></canvas>
    <div class="row between">
      <div class="row">
        <select aria-label="Inspect agent" style="width:auto;max-width:min(245px,100%);margin:0">
          ${agents.map((b) => `<option value="${b.id}" ${b === lead ? "selected" : ""}>${esc(b.name)}${twin(b.id) ? ", slot " + b.id : ""}</option>`).join("")}
        </select>
        <button type="button" data-config>${icon("tune")} Configure</button>
      </div>
      <div class="row"><small>${agents.length > 1 ? "Select an agent to light up its lines. Click a line to find its square below. " : ""}${lead ? "The double ring is the overseer." : ""}</small></div>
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
        pulses.push({
          src: m.src,
          dst: m.dst,
          start: now + i * 270,
        });
      }
      const last = fresh.at(-1);
      host.querySelector("[data-event]").textContent =
        `Latest transmission · ${last.src_name} → ${last.dst_name} · ${date(last.t)}`;
    }
    inspect();
  }

  // One line for every two agents. `to` says how each of them can be reached by the other, if at all.
  // The overseer's tasks count only where there is nothing else between the two.
  const pair = (l) => [l.src, l.dst].sort().join();
  function shown() {
    const all = new Map();
    for (const l of routes) {
      const line = all.get(pair(l)) || { a: l.src, b: l.dst, to: {} };
      if (l.mode !== "task" || !line.to[l.dst]) line.to[l.dst] = l.mode;
      all.set(pair(l), line);
    }
    for (const line of all.values())
      if (Object.values(line.to).some((m) => m !== "task")) for (const id in line.to) if (line.to[id] === "task") delete line.to[id];
    return [...all.values()];
  }
  // Where everyone stands, worked out by layout.js again when the overseer or the shape of the map change.
  let places = null,
    from = null,
    moved = 0,
    drawnFor = "";
  const MOVE = 600;
  function settle(now) {
    const key = [teamState.overseer, width, height].join();
    if (key === drawnFor) return;
    drawnFor = key;
    from = places && !motion.limited ? standing(now) : null;
    moved = now;
    places = arrange(agents.map((b) => b.id), width, height, teamState.overseer);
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
  // Straight, unless the overseer stands in the way. Then it goes around.
  function path(from, to) {
    const a = points.find((p) => p.b.id === from),
      b = points.find((p) => p.b.id === to),
      far = Math.hypot(b.x - a.x, b.y - a.y) || 1,
      c = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 },
      hub = points.find((p) => p.b === lead);
    if (hub && hub !== a && hub !== b && Math.hypot(c.x - hub.x, c.y - hub.y) < hub.r + 30) {
      const side = from < to ? 1 : -1, // the same way around, whoever sends
        room = 2 * (hub.r + 44);
      c.x += ((b.y - a.y) / far) * room * side;
      c.y -= ((b.x - a.x) / far) * room * side;
    }
    const at = (t) => ({ x: (1 - t) ** 2 * a.x + 2 * t * (1 - t) * c.x + t * t * b.x, y: (1 - t) ** 2 * a.y + 2 * t * (1 - t) * c.y + t * t * b.y });
    return { a, b, c, at, mid: at(0.5) };
  }
  // The half that ends at an agent shows how it can be reached.
  const lit = (l) => [l.a, l.b].includes(select.value);
  function half(from, to, mode, bright) {
    const { a, b, c, mid } = path(from, to),
      turn = Math.atan2(b.y - c.y, b.x - c.x),
      gap = b.r + (b.b === lead ? 13 : 9),
      tip = { x: b.x - gap * cos(turn), y: b.y - gap * sin(turn) },
      [, key, dash] = modes[mode] || [, "sub", []];
    ctx.globalAlpha = bright ? (mode ? 0.95 : 0.45) : 0.17;
    ctx.strokeStyle = ctx.fillStyle = color(bright ? key : "sub");
    ctx.lineWidth = bright ? 2 : 1;
    ctx.setLineDash(bright ? dash : []);
    ctx.beginPath();
    ctx.moveTo(mid.x, mid.y);
    const end = bright && mode ? 7 : 0;
    ctx.quadraticCurveTo((c.x + b.x) / 2, (c.y + b.y) / 2, tip.x - end * cos(turn), tip.y - end * sin(turn));
    ctx.stroke();
    ctx.setLineDash([]);
    if (end) {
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
    }
    ctx.globalAlpha = 1;
  }
  function edge(l) {
    half(l.a, l.b, l.to[l.b], lit(l));
    half(l.b, l.a, l.to[l.a], lit(l));
  }
  function signal(p, now) {
    const elapsed = (now - p.start) / 1400;
    if (elapsed < 0) return;
    const line = path(p.src, p.dst),
      own = color(tint(p.src)); // a message travels in its sender's color
    for (let i = 10; i >= 0; i--) {
      const t = motion.limited ? 0.5 : elapsed - i * 0.009;
      if (t < 0) continue;
      const pos = line.at(t);
      ctx.globalAlpha = 1 - i / 11;
      if (!i) halo(pos.x, pos.y, 19, own);
      disk(pos.x, pos.y, i ? 3 : 5, i ? own : ink);
    }
    ctx.globalAlpha = 1;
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
    shown().sort((a, b) => lit(a) - lit(b)).forEach(edge);
    pulses = pulses.filter((p) => now - p.start < 1400);
    pulses.forEach((p) => signal(p, now));
    points.forEach(node);
    // Reserve the selected label first. On narrow screens omit overlapping
    // labels. Every agent remains selectable in the keyboard-friendly menu.
    points
      .slice()
      .sort((a, b) => Number(b.b === selected()) - Number(a.b === selected()))
      .forEach(drawLabel);
    if (from || pulses.length) requestDraw();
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
  // The line under the pointer, as the direction that ends nearest to it.
  function lineAt({ x, y }) {
    let best = null,
      near = 10;
    for (const l of shown()) {
      const { at } = path(l.a, l.b);
      for (let t = 0.04; t < 1; t += 0.02) {
        const p = at(t),
          away = Math.hypot(p.x - x, p.y - y) + (lit(l) ? 0 : 3);
        if (away >= near) continue;
        const [src, dst] = (t > 0.5 ? l.to[l.b] : !l.to[l.a]) ? [l.a, l.b] : [l.b, l.a];
        near = away;
        best = { src, dst, mode: l.to[dst] };
      }
    }
    return best;
  }
  // Clicking a line leads to its square in the grid below.
  function showSquare(l) {
    if (l.mode === "task") return notice("The overseer can always hand out tasks. Choose the overseer in Settings.");
    const square = document.querySelector(`[data-grant="${l.src},${l.dst}"]`);
    if (!square) return;
    square.scrollIntoView({ block: "nearest", behavior: motion.limited ? "auto" : "smooth" });
    square.focus({ preventScroll: true });
    square.classList.add("found");
    setTimeout(() => square.classList.remove("found"), 2500);
  }
  canvas.onclick = (e) => {
    const at = place(e),
      agent = hit(at),
      line = !agent && lineAt(at);
    if (line) showSquare(line);
    if (!agent) return;
    select.value = agent.b.id;
    inspect();
  };
  canvas.onmousemove = (e) => {
    const at = place(e),
      over = hit(at)?.b,
      line = !over && lineAt(at);
    canvas.style.cursor = over || line ? "pointer" : "";
    canvas.title = line ? (line.mode === "task" ? `${known(line.src).name} can give ${known(line.dst).name} tasks` : grantWords(line.src, line.dst, line.mode)) : "";
  };
  const observer = new ResizeObserver(() => {
    if (host.isConnected) requestDraw();
    else observer.disconnect();
  });
  observer.observe(canvas);
  update(initial);
  return { update };
}
