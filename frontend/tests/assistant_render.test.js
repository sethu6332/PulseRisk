import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import {
  AssistantErrorState,
  AssistantLoadingState,
  AssistantMessage,
} from "../src/components/AssistantMessage.js";

test("renders assistant role, route, observed facts and hypotheses", () => {
  const html = renderToStaticMarkup(createElement(AssistantMessage, {
    message: {
      role: "assistant",
      route: "incident",
      content: "The evidence supports a critical incident.",
      observed_facts: [{ label: "Severity", value: "critical" }],
      hypotheses: [{ text: "Possible liquidity repricing." }],
      sources: [],
    },
  }));

  assert.match(html, /assistant-message--assistant/);
  assert.match(html, /PulseRisk Assistant/);
  assert.match(html, /incident route/);
  assert.match(html, /Observed facts/);
  assert.match(html, /Severity: critical/);
  assert.match(html, /Hypotheses \(not established facts\)/);
  assert.match(html, /Possible liquidity repricing\./);
});

test("renders user conversations with user styling and no assistant-only facts", () => {
  const html = renderToStaticMarkup(createElement(AssistantMessage, {
    message: {
      role: "user",
      content: "Explain this incident.",
      observed_facts: [{ label: "Secret", value: "do not render" }],
      sources: [{ source_ref: "incident:42" }],
    },
  }));

  assert.match(html, /assistant-message--user/);
  assert.match(html, />You</);
  assert.match(html, /Explain this incident\./);
  assert.doesNotMatch(html, /Observed facts/);
  assert.doesNotMatch(html, /incident:42/);
});

test("renders resolvable evidence references and source locations", () => {
  const html = renderToStaticMarkup(createElement(AssistantMessage, {
    message: {
      role: "assistant",
      content: "This function validates the source.",
      sources: [{
        source_ref: "code:src/pulserisk/evaluation/incidents.py:validate",
        label: "Incident evidence validation",
        file_path: "src/pulserisk/evaluation/incidents.py",
        symbol: "validate_incident_integrity",
        start_line: 120,
        end_line: 180,
        commit_sha: "abc123",
        excerpt: "Checks source records against requested time scope.",
      }],
    },
  }));

  assert.match(html, /Evidence and citations \(1\)/);
  assert.match(html, /Incident evidence validation/);
  assert.match(html, /validate_incident_integrity/);
  assert.match(html, /L120-L180/);
  assert.match(html, /Git commit: abc123/);
  assert.match(html, /\[\[code:src\/pulserisk\/evaluation\/incidents\.py:validate\]\]/);
  assert.match(html, /Checks source records against requested time scope\./);
});

test("escapes evidence and answer text instead of interpreting it as markup", () => {
  const html = renderToStaticMarkup(createElement(AssistantMessage, {
    message: {
      role: "assistant",
      content: "<script>alert('x')</script>",
      sources: [{
        source_ref: "incident:1",
        label: "<img src=x onerror=alert(1)>",
      }],
    },
  }));

  assert.doesNotMatch(html, /<script>/);
  assert.doesNotMatch(html, /<img/);
  assert.match(html, /&lt;script&gt;/);
  assert.match(html, /&lt;img/);
});

test("renders accessible conversation loading and error states", () => {
  const loading = renderToStaticMarkup(createElement(AssistantLoadingState));
  const error = renderToStaticMarkup(createElement(AssistantErrorState, {
    message: "Assistant provider is unavailable.",
  }));

  assert.match(loading, /role="status"/);
  assert.match(loading, /aria-live="polite"/);
  assert.match(loading, /Loading private conversation history/);
  assert.match(error, /role="alert"/);
  assert.match(error, /Assistant provider is unavailable\./);
});

test("greetings have a clean introduction and room for question controls", () => {
  const html = renderToStaticMarkup(createElement(AssistantMessage, {
    message: { role: "assistant", route: "greeting", content: "Hi, I’m PulseRisk’s AI assistant." },
  }, createElement("button", {type: "button"}, "More")));
  assert.match(html, /PulseRisk’s AI assistant/);
  assert.match(html, /<button type="button">More/);
  assert.doesNotMatch(html, /greeting route/);
});
