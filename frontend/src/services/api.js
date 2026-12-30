const API_BASE_URL = (
  import.meta.env?.VITE_API_BASE_URL || ""
).replace(/\/+$/, "");

async function request(endpoint, options = {}) {
  const response = await fetch(`${API_BASE_URL}${endpoint}`, options);

  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw Object.assign(new Error(
      payload?.detail || `API request failed: ${response.status}`
    ), { status: response.status });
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
  const path = `/api/markets/${encodeURIComponent(symbol)}/incidents/${encodeURIComponent(incidentId)}`;
  return request(`${path}/investigate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  }).catch(async error => {
    if (![502, 503].includes(error.status)) throw error;
    const facts = await request(`${path}/evidence`).catch(() => null);
    if (String(facts?.incident_id) !== String(incidentId) ||
        !Array.isArray(facts?.observed_facts) ||
        !Array.isArray(facts?.source_references)) throw error;
    return { ...facts, providerError: error.message };
  });
}

export function getApiHealth() {
  return request("/api/health/ready");
}

export function getMonitoringStatus() {
  return request("/api/system/status");
}

function monitoringAction(action, worker) {
  const query = worker ? "?" + new URLSearchParams({ worker }) : "";
  return request(`/api/system/${action}${query}`, { method: "POST" });
}

export function startMonitoring(worker) {
  return monitoringAction("start", worker);
}

export function stopMonitoring(worker) {
  return monitoringAction("stop", worker);
}

async function assistantRequest(endpoint, options = {}) {
  const response = await fetch(API_BASE_URL + endpoint, {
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

export async function clearAssistantConversations() {
  const response = await assistantRequest("/api/assistant/conversations", {
    method: "DELETE",
  });
  return response.json();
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

export function getTrend() {
  return request("/api/markets/BTCUSDT/trends/current");
}

export async function getTrendHistory() {
  const [candles, timeline, episodes, forecasts] = await Promise.all([
    getMarketCandles(),
    request("/api/markets/BTCUSDT/trends/timeline"),
    request("/api/markets/BTCUSDT/trends/episodes?limit=10"),
    request("/api/markets/BTCUSDT/trends/predictions?limit=1"),
  ]);
  return { ...candles, ...timeline, ...episodes, latest: forecasts.predictions[0] };
}

export function getDirectionForecast() {
  return request("/api/markets/BTCUSDT/trends/direction?limit=18");
}
