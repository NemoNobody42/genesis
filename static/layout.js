// Where each agent stands on the map. Tries many arrangements and keeps the one in which lines
// cross least, no line runs behind another agent, and linked agents are near each other.
// The same agents and links always give the same picture. `pairs` is a list of [id, id].
function arrange(ids, pairs, width, height) {
  const n = ids.length,
    w = Math.max(160, width - 150),
    h = Math.max(120, height - 120),
    links = pairs.map(([a, b]) => [ids.indexOf(a), ids.indexOf(b)]).filter(([a, b]) => a >= 0 && b >= 0 && a !== b),
    near = Math.sqrt((w * h) / Math.max(1, n)),
    clear = Math.min(52, near * 0.4);
  let seed = 7;
  const chance = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const side = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
  const away = (p, a, b) => {
    const x = b[0] - a[0],
      y = b[1] - a[1],
      t = Math.max(0, Math.min(1, ((p[0] - a[0]) * x + (p[1] - a[1]) * y) / (x * x + y * y || 1)));
    return Math.hypot(a[0] + t * x - p[0], a[1] + t * y - p[1]);
  };
  // How bad the picture is, counting only what agent i has a part in.
  function cost(at, i) {
    let sum = 0;
    for (let j = 0; j < n; j++) {
      if (j === i) continue;
      const d = Math.max(1, Math.hypot(at[i][0] - at[j][0], at[i][1] - at[j][1]));
      sum += 40 * (near / d) ** 2 + (d < 95 ? 900 * (1 - d / 95) : 0);
    }
    for (let k = 0; k < links.length; k++) {
      const a = links[k][0],
        b = links[k][1];
      if (a !== i && b !== i) {
        sum += 1500 * Math.max(0, 1 - away(at[i], at[a], at[b]) / clear);
        continue;
      }
      const other = a === i ? b : a;
      sum += 30 * (Math.hypot(at[i][0] - at[other][0], at[i][1] - at[other][1]) / near) ** 2;
      for (let j = 0; j < n; j++) if (j !== a && j !== b) sum += 1500 * Math.max(0, 1 - away(at[j], at[a], at[b]) / clear);
      for (let m = 0; m < links.length; m++) {
        const c = links[m][0],
          d = links[m][1];
        if (m === k || c === a || c === b || d === a || d === b) continue;
        if (side(at[a], at[b], at[c]) * side(at[a], at[b], at[d]) < 0 && side(at[c], at[d], at[a]) * side(at[c], at[d], at[b]) < 0) sum += 1000;
      }
    }
    return sum;
  }
  const whole = (at) => at.reduce((sum, _, i) => sum + cost(at, i), 0);
  const ring = (middle) =>
    ids.map((_, i) => {
      if (i === middle) return [w / 2, h / 2];
      const many = middle < 0 ? n : n - 1,
        turn = (2 * Math.PI * (i - (middle >= 0 && i > middle ? 1 : 0))) / many + (n === 2 ? Math.PI : -Math.PI / 2);
      return [w / 2 + (w / 2) * Math.cos(turn), h / 2 + (h / 2) * Math.sin(turn)];
    });
  const ties = ids.map((_, i) => links.filter((l) => l.includes(i)).length),
    hub = ties.indexOf(Math.max(...ties));
  let best = ring(-1),
    least = whole(best);
  for (const start of n > 2 ? [ring(-1), ring(hub), ring(-1)] : []) {
    const at = start.map((p) => [...p]),
      steps = Math.min(2800, 500 * n);
    for (let s = 0; s < steps; s++) {
      const left = 1 - s / steps,
        i = Math.floor(chance() * n),
        old = at[i],
        before = cost(at, i);
      // Now and then two agents trade places. That undoes knots that small steps cannot.
      const j = chance() < 0.15 * left ? Math.floor(chance() * n) : i;
      if (j !== i) {
        const sum = before + cost(at, j);
        [at[i], at[j]] = [at[j], at[i]];
        if (cost(at, i) + cost(at, j) > sum) [at[i], at[j]] = [at[j], at[i]];
        continue;
      }
      const reach = 0.03 + 0.5 * left * left;
      at[i] = [Math.max(0, Math.min(w, old[0] + (chance() - 0.5) * w * reach)), Math.max(0, Math.min(h, old[1] + (chance() - 0.5) * h * reach))];
      const worse = cost(at, i) - before;
      if (worse > 0 && chance() > Math.exp(-worse / (1 + 300 * left * left))) at[i] = old;
    }
    const sum = whole(at);
    if (sum < least) [best, least] = [at, sum];
  }
  // Use the whole map, whatever shape came out.
  const spread = (k, size) => {
    const all = best.map((p) => p[k]),
      low = Math.min(...all),
      span = Math.max(...all) - low;
    return (v) => (span < size * 0.15 ? size / 2 + v - low - span / 2 : ((v - low) / span) * size);
  };
  const across = spread(0, w),
    down = spread(1, h),
    places = {};
  best.forEach((p, i) => (places[ids[i]] = { x: (across(p[0]) + (width - w) / 2) / width, y: (down(p[1]) + (height - h) / 2) / height }));
  return places;
}
