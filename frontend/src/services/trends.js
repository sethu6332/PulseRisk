// Shade only observed closes. A missing minute breaks the overlay.
export function trendBands(timestamps, minutes) {
  const states = new Map(minutes.map(row => [Date.parse(row.as_of), row.regime]));
  const bands = [];
  for (const timestamp of timestamps) {
    const time = timestamp.getTime();
    const side = states.get(time);
    if (!side) continue;
    const last = bands.at(-1);
    if (last?.side === side && last.end === time - 30000) {
      last.end = time + 30000;
    } else {
      bands.push({ side, start: time - 30000, end: time + 30000 });
    }
  }
  const colors = { UPTREND: "#39c58a", DOWNTREND: "#f0787d", SIDEWAYS: "#8797ad" };
  return bands.map(({ side, start, end }) => ({
    type: "rect", layer: "below", xref: "x", yref: "y domain",
    x0: new Date(start), x1: new Date(end), y0: 0, y1: 1,
    fillcolor: colors[side], opacity: side === "SIDEWAYS" ? 0.06 : 0.16,
    line: { width: 0 },
  }));
}
