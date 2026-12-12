import test from "node:test";
import assert from "node:assert/strict";

import {
  buildAssistantMessageViewModel,
  normalizeAssistantMessage,
  parseAssistantEvent,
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
