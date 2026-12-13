import assert from "node:assert/strict";
import test from "node:test";
import { buildTimeline } from "../src/services/timeline.js";

const at = minute => new Date(Date.UTC(2026, 0, 1, 0, minute)).toISOString();
const candle = minute => ({ open_time: at(minute) });
const score = minute => ({ feature_time: at(minute), score: minute / 1000 });

test("score totals and ranking inputs exclude older scores and internal gaps", () => {
  const timeline = buildTimeline(
    [candle(12), candle(14)],
    [score(1), score(13), score(14), score(15), score(16)],
    "all"
  );
  assert.deepEqual(timeline.scores, [score(13), score(15)]);
  assert.equal(timeline.excluded, 3);
});

test("relative windows end at the latest closed candle even when scores lag or lead", () => {
  const timeline = buildTimeline(
    [candle(0), candle(1), candle(361)],
    [score(1), score(2), score(362), score(800)],
    "6h"
  );
  assert.deepEqual(timeline.candles, [candle(1), candle(361)]);
  assert.deepEqual(timeline.scores, [score(2), score(362)]);
});

test("equivalent timestamps match once and zero is a valid score", () => {
  const equivalent = { feature_time: "2026-01-01T05:31:00+05:30", score: 0 };
  const timeline = buildTimeline([candle(0)], [score(1), equivalent], "all");
  assert.deepEqual(timeline.scores, [equivalent]);
});

test("missing candles and null values never inflate score counts", () => {
  assert.deepEqual(buildTimeline([], [score(3)], "all").scores, []);
  const missing = { ...score(3), score: null };
  assert.deepEqual(buildTimeline([candle(2)], [missing], "24h").scores, []);
});
