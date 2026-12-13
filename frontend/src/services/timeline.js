const hours = { "6h": 6, "24h": 24, "3d": 72, "7d": 168 };

export function candleCloseMs(candle) {
  return Date.parse(candle.open_time) + 60000;
}

// The two independently capped API responses can span different periods.
// Only rank observations for which the chart has a matching closed minute.
export function buildTimeline(candles, scores, range) {
  const end = candles.length ? candleCloseMs(candles.at(-1)) : NaN;
  const cutoff = range === "all" ? -Infinity : end - hours[range] * 3600000;
  const visible = candles.filter(row => candleCloseMs(row) >= cutoff);
  const closes = new Set(visible.map(candleCloseMs));
  const matched = new Map();
  for (const score of scores) {
    const time = Date.parse(score.feature_time);
    if (closes.has(time) && Number.isFinite(score.score)) matched.set(time, score);
  }
  return {
    candles: visible,
    scores: Array.from(matched.values()),
    excluded: scores.length - matched.size,
  };
}
