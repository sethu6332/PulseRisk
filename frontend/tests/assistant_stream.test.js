import test from "node:test";
import assert from "node:assert/strict";

import {
  buildAssistantMessageViewModel,
  normalizeAssistantMessage,
  parseAssistantEvent,
  readAssistantStream,
} from "../src/services/assistant_stream.js";

test("parses streaming token and completion events", () => {
  assert.deepEqual(parseAssistantEvent(
    'event: token\ndata: {"text":"hello"}'
  ), { event: "token", payload: { text: "hello" } });
  assert.deepEqual(parseAssistantEvent(
    'event: complete\ndata: {"route":"project","sources":[]}'
  ), { event: "complete", payload: { route: "project", sources: [] } });
});

test("ignores malformed or incomplete server-sent events", () => {
  assert.equal(parseAssistantEvent("data: {}"), null);
  assert.equal(parseAssistantEvent("event: token\ndata: {invalid"), null);
});

test("assistant message projection retains facts, hypotheses and evidence refs", () => {
  const view = buildAssistantMessageViewModel({
    role: "assistant",
    route: "incident",
    content: "The evidence supports a critical incident.",
    observed_facts: [{ label: "Severity", value: "critical" }],
    hypotheses: [{ text: "Possible liquidity repricing." }],
    sources: [{
      source_ref: "incident:42",
      file_path: "src/pulserisk/detection/incidents.py",
      symbol: "group_alerts_into_incidents",
      start_line: 20,
      end_line: 80,
      commit_sha: "abc123",
      excerpt: "Incident grouping implementation.",
    }],
  });
  assert.equal(view.roleLabel, "PulseRisk Assistant");
  assert.equal(view.routeLabel, "incident route");
  assert.deepEqual(view.observedFacts, ["Severity: critical"]);
  assert.deepEqual(view.hypotheses, ["Possible liquidity repricing."]);
  assert.equal(view.evidence[0].citation, "[[incident:42]]");
  assert.equal(
    view.evidence[0].location,
    "src/pulserisk/detection/incidents.py · group_alerts_into_incidents · L20-L80"
  );
});

test("normalizes persisted user messages without inventing assistant metadata", () => {
  const message = normalizeAssistantMessage(
    { role: "user", content: "Explain the incident." },
    "message-1"
  );
  assert.equal(message.id, "message-1");
  assert.equal(message.role, "user");
  assert.deepEqual(message.sources, []);
  assert.deepEqual(message.observed_facts, []);
});

function stream(text) {
  // Split every byte to exercise line delimiters and multibyte Unicode.
  return new ReadableStream({
    start(controller) {
      for (const byte of new TextEncoder().encode(text)) {
        controller.enqueue(Uint8Array.of(byte));
      }
      controller.close();
    },
  });
}

for (const newline of ["\n", "\r\n"]) {
  test("stream completes across byte boundaries with " + JSON.stringify(newline), async () => {
    const input = [
      ": heartbeat", "",
      "event: token", 'data: {"text":"Δ 📈"}', "",
      "event: complete", 'data: {"route":"market"}', "", "",
    ].join(newline);
    const tokens = [];
    const metadata = await readAssistantStream(stream(input), token => tokens.push(token));
    assert.deepEqual(tokens, ["Δ 📈"]);
    assert.equal(metadata.route, "market");
  });
}

test("closed streams without completion reject even after delivering tokens", async () => {
  const tokens = [];
  await assert.rejects(
    readAssistantStream(stream('event: token\ndata: {"text":"partial"}\n\n'), t => tokens.push(t)),
    /interrupted/
  );
  assert.deepEqual(tokens, ["partial"]);
});

test("explicit errors and malformed tokens never count as completion", async () => {
  await assert.rejects(
    readAssistantStream(stream('event: error\ndata: {"message":"Unavailable"}\n\n'), assert.fail),
    /Unavailable/
  );
  await assert.rejects(
    readAssistantStream(stream('event: token\ndata: {bad}\n\n'), assert.fail),
    /Invalid/
  );
});

test("short worker answers keep the query reference in the evidence panel", () => {
  const citation = "[[market:query:get_monitoring]]";
  const message = {
    role: "assistant",
    content: `Kline ingestion is running. ${citation}`,
    sources: [{ source_ref: "market:query:get_monitoring" }],
    observed_facts: ["Retrieved Market query result: get_monitoring."],
  };
  const view = buildAssistantMessageViewModel(message);
  assert.equal(view.content, "Kline ingestion is running.");
  assert.deepEqual(view.observedFacts, []);
  assert.equal(view.evidence[0].citation, citation);
  assert.equal(buildAssistantMessageViewModel({...message, role: "user"}).content, message.content);
});
