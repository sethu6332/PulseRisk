import test from "node:test";
import assert from "node:assert/strict";
import { trendBands } from "../src/services/trends.js";

test("overlays match candle close timestamps and break at gaps and transitions", () => {
  const times = [1, 2, 4, 5].map(m => new Date(m * 60000));
  const minutes = times.map((time, i) => ({
    as_of: time.toISOString(), regime: i === 3 ? "DOWNTREND" : "UPTREND",
  }));
  const bands = trendBands(times, minutes);
  assert.equal(bands.length, 3);
  assert.equal(bands[0].x1 - bands[0].x0, 120000);
  assert.ok(bands[0].x1 < bands[1].x0);
  assert.notEqual(bands[1].fillcolor, bands[2].fillcolor);
  assert.deepEqual(trendBands(times, []), []);
});
