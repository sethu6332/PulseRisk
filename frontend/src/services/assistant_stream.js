/** Pure assistant streaming and presentation helpers shared by UI and tests. */

export function parseAssistantEvent(block) {
  const lines = block.split(/\r?\n/);
  const event = lines.find((line) => line.startsWith("event:"))?.slice(6).trim();
  const data = lines
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).trim())
    .join("\n");
  if (!event || !data) return null;
  try {
    return { event, payload: JSON.parse(data) };
  } catch {
    return null;
  }
}

export function buildEvidenceViewModel(source = {}) {
  const location = source.file_path
    ? [
        source.file_path,
        source.symbol,
        source.start_line
          ? `L${source.start_line}-L${source.end_line}`
          : null,
      ].filter(Boolean).join(" · ")
    : "";
  return {
    key: source.source_ref || source.label || source.file_path || "evidence",
    label: source.label || source.source_ref || "Evidence",
    location,
    commit: source.commit_sha || "",
    citation: source.source_ref ? `[[${source.source_ref}]]` : "",
    excerpt: source.excerpt || "",
  };
}

export function buildAssistantMessageViewModel(message = {}) {
  const isAssistant = message.role === "assistant";
  const content = typeof message.content === "string" ? message.content : "";
  const localQuery = isAssistant && message.sources?.find(
    source => /^market:query:get_(?:monitoring|\w+_health|product_guide|candle_count|direction|direction_accuracy)$/.test(source.source_ref)
  )?.source_ref;
  const monitoring = Boolean(localQuery);
  const facts = message.observed_facts || [];
  return {
    isAssistant,
    roleLabel: isAssistant ? "PulseRisk Assistant" : "You",
    routeLabel: isAssistant && message.route ? `${message.route} route` : "",
    content: monitoring ? content.replace("[[" + localQuery + "]]", "").trim() : content,
    observedFacts: facts.filter(fact => !monitoring ||
      fact !== "Retrieved Market query result: get_monitoring."
    ).map((fact) => (
      typeof fact === "string"
        ? fact
        : `${fact.label || fact.text || "Fact"}: ${fact.value || ""}`
    )),
    hypotheses: (message.hypotheses || []).map((item) => (
      typeof item === "string" ? item : item.text || ""
    )),
    evidence: (message.sources || []).map(buildEvidenceViewModel),
  };
}

export function normalizeAssistantMessage(message = {}, id) {
  return {
    id,
    role: message.role === "assistant" ? "assistant" : "user",
    content: typeof message.content === "string" ? message.content : "",
    route: message.route,
    sources: Array.isArray(message.sources) ? message.sources : [],
    observed_facts: Array.isArray(message.observed_facts)
      ? message.observed_facts
      : [],
    hypotheses: Array.isArray(message.hypotheses) ? message.hypotheses : [],
    insufficient_evidence: message.insufficient_evidence,
  };
}

/** Consume complete SSE frames even when UTF-8 or CRLF spans network chunks. */
export async function readAssistantStream(body, onToken) {
  if (!body) throw new Error("Streaming response body is unavailable.");
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop();
      for (const frame of frames) {
        const parsed = parseAssistantEvent(frame);
        if (!parsed) {
          if (frame.split(/\r?\n/).every(line => !line || line.startsWith(":"))) continue;
          throw new Error("Invalid assistant stream event.");
        }
        const { event, payload } = parsed;
        if (event === "token") {
          if (typeof payload?.text !== "string") throw new Error("Invalid assistant token.");
          onToken(payload.text);
        } else if (event === "complete" && payload && typeof payload === "object") {
          return payload;
        } else if (event === "error") {
          throw new Error(payload?.message || "Assistant request failed.");
        }
      }
      if (done) throw new Error("Response interrupted before completion. Please retry.");
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
