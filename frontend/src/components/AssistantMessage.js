/** Renderable assistant conversation, evidence and status components. */

import { createElement as h } from "react";
import { buildAssistantMessageViewModel } from "../services/assistant_stream.js";

function EvidenceList({ sources = [] }) {
  if (!sources.length) return null;
  return h(
    "details",
    { className: "assistant-evidence" },
    h("summary", null, `Evidence and citations (${sources.length})`),
    h(
      "div",
      { className: "assistant-evidence-list" },
      ...sources.map((source) => h(
        "article",
        { className: "assistant-evidence-item", key: source.key },
        h("strong", null, source.label),
        source.location ? h("code", null, source.location) : null,
        source.commit ? h("small", null, `Git commit: ${source.commit}`) : null,
        source.citation ? h("code", null, source.citation) : null,
        source.excerpt ? h("p", null, source.excerpt) : null,
      )),
    ),
  );
}

export function AssistantMessage({ message, children }) {
  const view = buildAssistantMessageViewModel(message);
  const assistant = view.isAssistant;
  return h(
    "article",
    {
      className: `assistant-message ${assistant
        ? "assistant-message--assistant"
        : "assistant-message--user"}`,
    },
    h("div", { className: "assistant-message-label" }, view.roleLabel),
    view.routeLabel && message.route !== "greeting"
      ? h(
          "div",
          { className: "assistant-message-meta" },
          h("span", { className: "assistant-route-tag" }, view.routeLabel),
        )
      : null,
    h("div", { className: "assistant-message-content" }, view.content),
    children,
    assistant && view.observedFacts.length
      ? h(
          "div",
          { className: "assistant-fact-block" },
          h("strong", null, "Observed facts"),
          ...view.observedFacts.map((fact, index) =>
            h("div", { key: index }, fact)
          ),
        )
      : null,
    assistant && view.hypotheses.length
      ? h(
          "div",
          { className: "assistant-hypothesis-block" },
          h("strong", null, "Hypotheses (not established facts)"),
          ...view.hypotheses.map((item, index) =>
            h("div", { key: index }, item)
          ),
        )
      : null,
    assistant ? h(EvidenceList, { sources: view.evidence }) : null,
  );
}

export function AssistantLoadingState({
  message = "Loading private conversation history…",
}) {
  return h(
    "div",
    {
      className: "assistant-welcome",
      role: "status",
      "aria-live": "polite",
    },
    h("p", null, message),
  );
}

export function AssistantErrorState({ message }) {
  return h(
    "div",
    { className: "assistant-status", role: "alert" },
    message,
  );
}
