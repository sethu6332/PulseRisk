import assert from "node:assert/strict";
import test from "node:test";

import {
  acknowledgeMarketAlert, getMarketAlertContext, getMarketAlerts,
  getMarketCandles, getMarketFeatures, getMarketIncidents,
  getMarketOverview, getMarketScores, investigateMarketIncident,
  resolveMarketAlert, startMonitoring, stopMonitoring,
} from "../src/services/api.js";

function capture(t, reply = { rows: [] }, status = 200) {
  const requests = [];
  t.mock.method(globalThis, "fetch", async (url, options = {}) => {
    requests.push({
      url: new URL(url, "http://localhost"),
      method: options.method || "GET",
      headers: options.headers,
      body: options.body,
    });
    return new Response(JSON.stringify(reply), { status });
  });
  return requests;
}

const market = "/api/markets/BTCUSDT/";
const reads = [
  ["overview", getMarketOverview, "overview", {}],
  ["candles", getMarketCandles, "candles", { interval: "1m", limit: "180" }],
  ["timeline candles", () => getMarketCandles("BTCUSDT", "1m", 20000),
    "candles", { interval: "1m", limit: "20000" }],
  ["timeline scores", () => getMarketScores("BTCUSDT", 20000),
    "scores", { limit: "20000" }],
  ["alert list", () => getMarketAlerts("BTCUSDT", 100), "alerts", { limit: "100" }],
  ["alert context", () => getMarketAlertContext("BTCUSDT", 42),
    "alerts/42/context", { window_minutes: "30" }],
  ["incident list", getMarketIncidents, "incidents",
    { limit: "5000", max_gap_minutes: "5" }],
];

for (const [label, read, path, query] of reads) {
  test(`dashboard requests the correct ${label} data`, async t => {
    const requests = capture(t);
    assert.deepEqual(await read(), { rows: [] });
    assert.equal(requests.length, 1);
    const [{ url, method, body }] = requests;
    assert.equal(url.pathname, market + path);
    assert.deepEqual(Object.fromEntries(url.searchParams), query);
    assert.equal(method, "GET");
    assert.equal(body, undefined);
  });
}

test("each feature window preserves the selected metric", async t => {
  const calls = capture(t);
  for (const window of ["6h", "24h", "3d", "7d"]) {
    await getMarketFeatures("BTCUSDT", window, "relative_volume_1m", 200);
    const { url } = calls.at(-1);
    assert.equal(url.pathname, market + "features");
    assert.deepEqual(Object.fromEntries(url.searchParams), {
      window, feature: "relative_volume_1m", limit: "200",
    });
  }
  await getMarketFeatures();
  assert.equal(calls.at(-1).url.searchParams.has("feature"), false);
});

test("alert operations target the selected alert and use POST", async t => {
  const calls = capture(t);
  await acknowledgeMarketAlert("BTCUSDT", 56);
  await resolveMarketAlert("BTCUSDT", 57);
  assert.deepEqual(calls.map(r => [r.method, r.url.pathname]), [
    ["POST", market + "alerts/56/acknowledge"],
    ["POST", market + "alerts/57/resolve"],
  ]);
});

test("investigation sends the selected incident and preserves Unicode", async t => {
  const calls = capture(t);
  const question = "Fixture Δ · 价格";
  await investigateMarketIncident("BTCUSDT", 23, question);
  const [req] = calls;
  assert.equal(req.url.pathname, market + "incidents/23/investigate");
  assert.equal(req.method, "POST");
  assert.equal(req.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(req.body), { question });
});

test("all four individual controls preserve worker identity", async t => {
  const calls = capture(t);
  for (const worker of ["kline_ingestion", "feature_processing",
    "anomaly_detection", "live_price_ticker"]) {
    await startMonitoring(worker);
    await stopMonitoring(worker);
    assert.deepEqual(calls.splice(0).map(r => [r.method, r.url.pathname, r.url.search]), [
      ["POST", "/api/system/start", "?worker=" + worker],
      ["POST", "/api/system/stop", "?worker=" + worker],
    ]);
  }
});

test("dashboard surfaces a server conflict without resubmitting", async t => {
  const calls = capture(t, { detail: "Already active" }, 409);
  await assert.rejects(startMonitoring(), /Already active/);
  assert.equal(calls.length, 1);
});

test("non-JSON gateway errors still identify the status", async t => {
  t.mock.method(globalThis, "fetch", async () => new Response("Offline", { status: 502 }));
  await assert.rejects(getMarketOverview(), /502/);
});

test("network failure is distinguishable from an empty alert list", async t => {
  t.mock.method(globalThis, "fetch", async () => { throw new TypeError("Offline"); });
  await assert.rejects(getMarketAlerts(), /Offline/);
});

test("default market requests use the same origin as the dashboard", async t => {
  const fetch = t.mock.method(globalThis, "fetch", async () => new Response("{}"));
  await getMarketOverview();
  await getMarketCandles();
  await getMarketScores();
  await getMarketFeatures();
  for (const call of fetch.mock.calls) {
    assert.match(call.arguments[0], /^\/api\/markets\/BTCUSDT\//);
  }
});

test("failed AI report loads only the selected incident's local facts", async t => {
  const paths = [];
  t.mock.method(globalThis, "fetch", async url => {
    paths.push(url);
    return url.endsWith("/investigate")
      ? Response.json({ detail: "Groq unavailable" }, { status: 503 })
      : Response.json({ incident_id: 95, observed_facts: [], source_references: [] });
  });
  const result = await investigateMarketIncident("BTCUSDT", 95, "What happened?");
  assert.equal(result.providerError, "Groq unavailable");
  assert.equal(result.summary, undefined);
  assert.ok(paths[1].endsWith("/incidents/95/evidence"));
  await assert.rejects(investigateMarketIncident("BTCUSDT", 96, "What happened?"),
    /Groq unavailable/);
});
