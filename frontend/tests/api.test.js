import test from "node:test";
import assert from "node:assert/strict";

import {
  createAssistantConversation,
  getAssistantConversations,
  getMarketOverview,
  sendAssistantMessage,
  startMonitoring, stopMonitoring, getMonitoringStatus,
} from "../src/services/api.js";

const originalFetch = globalThis.fetch;

test.afterEach(() => {
  globalThis.fetch = originalFetch;
});

test("market API uses a same-origin relative URL by default", async () => {
  let capturedUrl;
  globalThis.fetch = async (url) => {
    capturedUrl = url;
    return { ok: true, json: async () => ({ symbol: "BTCUSDT" }) };
  };
  const result = await getMarketOverview("BTCUSDT");
  assert.deepEqual(result, { symbol: "BTCUSDT" });
  assert.equal(capturedUrl, "/api/markets/BTCUSDT/overview");
});

test("assistant conversation requests include browser credentials", async () => {
  let captured;
  globalThis.fetch = async (url, options) => {
    captured = { url, options };
    return { ok: true, json: async () => ({ conversations: [] }) };
  };
  const result = await getAssistantConversations();
  assert.deepEqual(result, { conversations: [] });
  assert.match(captured.url, /\/api\/assistant\/conversations$/);
  assert.equal(captured.options.credentials, "include");
});

test("conversation creation sends the title as JSON", async () => {
  let captured;
  globalThis.fetch = async (url, options) => {
    captured = { url, options };
    return { ok: true, json: async () => ({ conversation_id: "abc" }) };
  };
  const result = await createAssistantConversation("Case review");
  assert.equal(result.conversation_id, "abc");
  assert.equal(captured.options.method, "POST");
  assert.equal(captured.options.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(captured.options.body), { title: "Case review" });
});

test("assistant API failures preserve server status and detail", async () => {
  globalThis.fetch = async () => ({
    ok: false,
    status: 503,
    json: async () => ({ detail: "Persistent memory is unavailable." }),
  });
  await assert.rejects(
    getAssistantConversations(),
    (error) => error.status === 503 && error.message === "Persistent memory is unavailable."
  );
});

test("chat stream request forwards abort signal and conversation payload", async () => {
  let captured;
  const controller = new AbortController();
  globalThis.fetch = async (url, options) => {
    captured = { url, options };
    return { ok: true, body: {} };
  };
  const response = await sendAssistantMessage(
    "00000000-0000-0000-0000-000000000001",
    "Investigate BTC",
    { signal: controller.signal }
  );
  assert.ok(response.body);
  assert.equal(captured.options.signal, controller.signal);
  assert.deepEqual(JSON.parse(captured.options.body), {
    conversation_id: "00000000-0000-0000-0000-000000000001",
    message: "Investigate BTC",
  });
});

test("monitoring targets a single worker or the entire pipeline", async () => {
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push([url, options.method || "GET"]);
    return { ok: true, json: async () => ({}) };
  };
  await getMonitoringStatus();
  await startMonitoring("kline_ingestion");
  await stopMonitoring("feature_processing");
  await startMonitoring();
  await stopMonitoring();
  assert.deepEqual(calls, [
    ["/api/system/status", "GET"],
    ["/api/system/start?worker=kline_ingestion", "POST"],
    ["/api/system/stop?worker=feature_processing", "POST"],
    ["/api/system/start", "POST"],
    ["/api/system/stop", "POST"],
  ]);
});
