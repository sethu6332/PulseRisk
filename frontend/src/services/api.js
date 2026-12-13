const API_BASE_URL =
  import.meta.env?.VITE_API_BASE_URL ||
  ("http://" + (globalThis.window?.location?.hostname || "127.0.0.1") + ":8000");

async function request(endpoint, options = {}) {
  const response = await fetch(`${API_BASE_URL}${endpoint}`, options);

  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(
      payload?.detail || `API request failed: ${response.status}`
    );
  }

  return response.json();
}

export function getMarketOverview(symbol = "BTCUSDT") {
  return request(
    `/api/markets/${encodeURIComponent(symbol)}/overview`
  );
}

export function getMarketCandles(
  symbol = "BTCUSDT",
  interval = "1m",
  limit = 180
) {
  const params = new URLSearchParams({
    interval,
    limit: String(limit),
  });

  return request(
    `/api/markets/${encodeURIComponent(symbol)}/candles?${params}`
  );
}

export function getMarketFeatures(
  symbol = "BTCUSDT",
  window = "24h",
  feature,
  limit = 200
) {
  const params = new URLSearchParams({
    window,
    limit: String(limit),
  });

  if (feature) {
    params.set("feature", feature);
  }

  return request(
    `/api/markets/${encodeURIComponent(symbol)}/features?${params}`
  );
}

export function getMarketScores(symbol = "BTCUSDT", limit = 120) {
  const params = new URLSearchParams({
    limit: String(limit),
  });

  return request(
    `/api/markets/${encodeURIComponent(symbol)}/scores?${params}`
  );
}

export function getMarketAlerts(symbol = "BTCUSDT", limit = 30) {
  const params = new URLSearchParams({
    limit: String(limit),
  });

  return request(
    `/api/markets/${encodeURIComponent(symbol)}/alerts?${params}`
  );
}


export function acknowledgeMarketAlert(symbol = "BTCUSDT", alertId) {
  return request(
    `/api/markets/${encodeURIComponent(symbol)}/alerts/${encodeURIComponent(alertId)}/acknowledge`,
    { method: "POST" }
  );
}

export function resolveMarketAlert(symbol = "BTCUSDT", alertId) {
  return request(
    `/api/markets/${encodeURIComponent(symbol)}/alerts/${encodeURIComponent(alertId)}/resolve`,
    { method: "POST" }
  );
}

export function getMarketAlertContext(
  symbol = "BTCUSDT",
  alertId,
  windowMinutes = 30
) {
  const params = new URLSearchParams({
    window_minutes: String(windowMinutes),
  });

  return request(
    `/api/markets/${encodeURIComponent(symbol)}/alerts/${encodeURIComponent(alertId)}/context?${params}`
  );
}

export function getMarketIncidents(
  symbol = "BTCUSDT",
  limit = 5000,
  maxGapMinutes = 5
) {
  const params = new URLSearchParams({
    limit: String(limit),
    max_gap_minutes: String(maxGapMinutes),
  });

  return request(
    `/api/markets/${encodeURIComponent(symbol)}/incidents?${params}`
  );
}

export function investigateMarketIncident(
  symbol = "BTCUSDT",
  incidentId,
  question
) {
  return request(
    `/api/markets/${encodeURIComponent(symbol)}/incidents/${encodeURIComponent(incidentId)}/investigate`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    }
  );
}

export function getMonitoringStatus() {
  return request("/api/system/status");
}

export function startMonitoring() {
  return request("/api/system/start", { method: "POST" });
}

export function stopMonitoring() {
  return request("/api/system/stop", { method: "POST" });
}


// Assistant traffic uses the Vite /api proxy so the private session cookie
// stays on the frontend origin and is forwarded to FastAPI with every request.

async function assistantRequest(endpoint, options = {}) {
  const response = await fetch(endpoint, {
    ...options,
    credentials: "include",
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...options.headers,
    },
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    const error = new Error(payload?.detail || "Assistant request failed: " + response.status);
    error.status = response.status;
    throw error;
  }
  return response;
}

export async function getAssistantConversations() {
  const response = await assistantRequest("/api/assistant/conversations");
  return response.json();
}

export async function createAssistantConversation(title = "New chat") {
  const response = await assistantRequest("/api/assistant/conversations", {
    method: "POST",
    body: JSON.stringify({ title }),
  });
  return response.json();
}

export async function getAssistantMessages(conversationId) {
  const response = await assistantRequest(
    "/api/assistant/conversations/" + encodeURIComponent(conversationId) + "/messages"
  );
  return response.json();
}

export function sendAssistantMessage(conversationId, message, options = {}) {
  return assistantRequest("/api/assistant/chat", {
    method: "POST",
    body: JSON.stringify({ conversation_id: conversationId, message }),
    signal: options.signal,
  });
}
