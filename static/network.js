// Perspective scene projected locally into a 2D canvas. No external scripts or assets.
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
    <canvas style="display:block;width:100%;height:clamp(300px,36vw,${agents.length > 6 ? 520 : 390}px);touch-action:pan-y;cursor:grab"
      role="img" aria-label="3D permission map. Arrows point to recipients. Use the selector below to inspect each agent."></canvas>
    <div class="row between">
      <div class="row">
        <select aria-label="Inspect agent" style="width:auto;max-width:min(245px,100%);margin:0">
          ${agents.map((b) => `<option value="${b.id}" ${b === lead ? "selected" : ""}>${esc(b.name)}${twin(b.id) ? ", slot " + b.id : ""}</option>`).join("")}
        </select>
        <button type="button" data-config>${icon("tune")} Configure</button>
      </div>
      <div class="row"><small>Glow shows status. Double ring is the overseer. Drag to rotate.</small><button type="button" data-reset>Reset view</button></div>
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
  let yaw = 0,
    pitch = 0,
    width,
    height,
    points = [],
    drag,
    routes = [],
    pulses = [];
  const still = matchMedia("(prefers-reduced-motion: reduce)");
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

  // Place nodes along an inclined orbit, alternating depth for larger fleets.
  const positions = agents.map((b, i) => {
    const angle =
      (i * 2 * pi) / agents.length +
      (agents.length === 2 ? pi + 0.28 : -pi / 2);
    const offset = agents.length === 1 ? 0 : 1;
    return {
      b,
      x: cos(angle) * offset,
      y: sin(angle) * offset,
      z: offset * (0.28 * cos(angle) + 0.22 * sin(3 * angle)),
    };
  });
  function project({ b, x, y, z }) {
    const u = x * cos(yaw) - z * sin(yaw);
    const v = x * sin(yaw) + z * cos(yaw);
    const depth = v * cos(pitch) + y * sin(pitch);
    const scale = 1 / (1 - depth * 0.17);
    return {
      b,
      scale,
      x: width / 2 + u * Math.max(40, (width - 95) * 0.38) * scale,
      y:
        height / 2 +
        (y * cos(pitch) - v * sin(pitch)) * (height - 110) * 0.36 * scale,
      r: scale * (agents.length > 6 ? 13 : 19),
    };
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
  // Opposing directions bend to opposite sides. Task delegation gets a
  // separate lane so it cannot imply a permission to initiate a direct chat.
  function curve(l) {
    const a = points.find((p) => p.b.id === l.src),
      b = points.find((p) => p.b.id === l.dst);
    const dx = b.x - a.x,
      dy = b.y - a.y;
    const len = Math.max(1, Math.hypot(dx, dy));
    const bend = Math.min(len * 0.25, 44) * (l.mode === "task" ? 2.3 : 1);
    const x = (a.x + b.x) / 2 - (dy * bend) / len,
      y = (a.y + b.y) / 2 + (dx * bend) / len;
    return {
      a,
      b,
      x,
      y,
      at(t) {
        const s = 1 - t;
        return {
          x: s * s * a.x + 2 * s * t * x + t * t * b.x,
          y: s * s * a.y + 2 * s * t * y + t * t * b.y,
        };
      },
    };
  }
  function edge(l) {
    const { a, b, x, y, at } = curve(l);
    const [, key, dash] = modes[l.mode];
    ctx.globalAlpha =
      agents.length <= 3 || [l.src, l.dst].includes(select.value) ? 0.95 : 0.22;
    ctx.strokeStyle = ctx.fillStyle = color(key);
    ctx.lineWidth = 1.6;
    ctx.setLineDash(dash);
    ctx.beginPath();
    ctx.moveTo(a.x, a.y);
    ctx.quadraticCurveTo(x, y, b.x, b.y);
    ctx.stroke();
    ctx.setLineDash([]);
    const p = at(0.61),
      q = at(0.62);
    ctx.save();
    ctx.translate(p.x, p.y);
    ctx.rotate(Math.atan2(q.y - p.y, q.x - p.x));
    ctx.beginPath();
    ctx.moveTo(6, 0);
    ctx.lineTo(-6, 5);
    ctx.lineTo(-4, 0);
    ctx.lineTo(-6, -5);
    ctx.fill();
    ctx.restore();
    ctx.globalAlpha = 1;
  }
  function signal(p, now) {
    const elapsed = (now - p.start) / 1400;
    if (elapsed < 0) return;
    const path = curve(p.route || p),
      own = color(tint(p.src)); // a message travels in its sender's color
    for (let i = 10; i >= 0; i--) {
      const t = still.matches ? 0.5 : elapsed - i * 0.009;
      if (t < 0) continue;
      const pos = path.at(p.reply && p.route ? 1 - t : t);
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
    points = positions.map(project).sort((a, b) => a.scale - b.scale);
    routes.forEach(edge);
    pulses = pulses.filter((p) => now - p.start < 1400);
    pulses.forEach((p) => signal(p, now));
    points.forEach(node);
    // Reserve the selected label first. On narrow screens omit overlapping
    // labels. Every agent remains selectable in the keyboard-friendly menu.
    points
      .slice()
      .sort((a, b) => Number(b.b === selected()) - Number(a.b === selected()))
      .forEach(drawLabel);
    if (pulses.length) requestDraw();
  }
  const hit = (e) =>
    points
      .slice()
      .reverse()
      .find(
        (p) =>
          Math.hypot(e.offsetX - p.x, e.offsetY - p.y) < p.r + 10 ||
          (Math.abs(e.offsetX - p.lx) <= p.half &&
            Math.abs(e.offsetY - p.ly) < 15),
      );
  canvas.onpointerdown = (e) => {
    if (!e.isPrimary || e.button !== 0) return;
    canvas.setPointerCapture(e.pointerId);
    drag = { x: e.clientX, y: e.clientY, yaw, pitch };
    canvas.style.cursor = "grabbing";
  };
  canvas.onpointermove = (e) => {
    if (!drag) {
      const over = hit(e);
      canvas.style.cursor = over ? "pointer" : "grab";
      canvas.title = over?.b.name || "";
      return;
    }
    if (!e.isPrimary) return;
    const dx = e.clientX - drag.x,
      dy = e.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 5) return;
    drag.moved = true;
    yaw = drag.yaw + dx * 0.009;
    pitch = Math.max(-1.3, Math.min(1.3, drag.pitch - dy * 0.009));
    requestDraw();
  };
  canvas.onpointerup = (e) => {
    if (drag && !drag.moved && hit(e)) {
      select.value = hit(e).b.id;
      inspect();
    }
    drag = null;
    canvas.style.cursor = "grab";
  };
  canvas.onpointercancel = () => {
    drag = null;
  };
  host.querySelector("[data-reset]").onclick = () => {
    yaw = pitch = 0;
    requestDraw();
  };
  const observer = new ResizeObserver(() => {
    if (host.isConnected) requestDraw();
    else observer.disconnect();
  });
  observer.observe(canvas);
  update(initial);
  return { update };
}
