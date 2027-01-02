// Where each agent stands on the map: the overseer in the middle, everyone else evenly around it.
// Without an overseer all of them stand in the circle. Returns shares of the width and height.
function arrange(ids, width, height, lead) {
  const head = ids.includes(lead),
    ring = ids.filter((id) => id !== lead),
    n = ring.length,
    places = {};
  if (head) places[lead] = { x: 0.5, y: 0.5 };
  // Room for names at the edge, and no farther apart than reads well on a wide page.
  const across = Math.min(Math.max(60, width / 2 - (width < 600 ? 50 : 75)), height * 1.15) / width,
    down = Math.max(60, height / 2 - 52) / height,
    first = n % 2 ? -Math.PI / 2 : -Math.PI / 2 + Math.PI / n;
  ring.forEach((id, i) => {
    const turn = n === 1 ? 0 : first + (2 * Math.PI * i) / n;
    places[id] = n === 1 && !head ? { x: 0.5, y: 0.5 } : { x: 0.5 + across * Math.cos(turn), y: 0.5 + down * Math.sin(turn) };
  });
  return places;
}
