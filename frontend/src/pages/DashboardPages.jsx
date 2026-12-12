import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import {
  acknowledgeMarketAlert,
  getMarketAlertContext,
  getMarketAlerts,
  getMarketCandles,
  getMarketFeatures,
  getMarketIncidents,
  getMarketOverview,
  investigateMarketIncident,
  getMarketScores,
  resolveMarketAlert,
  getMonitoringStatus,
  startMonitoring,
  stopMonitoring,
} from "../services/api";
const MarketChart = lazy(() => import("../components/MarketChart"));

function DeferredMarketChart(props) {
  return (
    <Suspense
      fallback={
        <div className="chart-placeholder" role="status" aria-live="polite">
          <p>Loading interactive chart...</p>
        </div>
      }
    >
      <MarketChart {...props} />
    </Suspense>
  );
}

function SectionHeading({ eyebrow, title, description, action }) {
  return (
    <div className="section-heading">
      <div>
        {eyebrow && <div className="section-eyebrow">{eyebrow}</div>}
        <h2>{title}</h2>
        {description && <p>{description}</p>}
      </div>
      {action && <div className="section-action">{action}</div>}
    </div>
  );
}

function MetricCard({ label, value, detail, accent = "cyan" }) {
  return (
    <article className={`metric-card metric-card--${accent}`}>
      <span className="metric-label">{label}</span>
      <strong className="metric-value">{value ?? "—"}</strong>
      {detail && <small className="metric-detail">{detail}</small>}
    </article>
  );
}

function DataState({ type = "empty", title, children }) {
  return (
    <div className={`data-message data-message--${type}`}>
      <span className="data-message-mark">{type === "error" ? "!" : type === "loading" ? "…" : "—"}</span>
      <div>
        <strong>{title}</strong>
        {children && <p>{children}</p>}
      </div>
    </div>
  );
}

function formatPrice(value) {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  return `$${Number(value).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function formatPercent(value) {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  return `${(Number(value) * 100).toFixed(2)}%`;
}

function formatScore(value) {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  return Number(value).toFixed(4);
}

function formatDateTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

function formatTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleTimeString();
}

function usePolling(loader, intervalMs = 10000, refreshKey = 0) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    let running = false;

    async function refresh() {
      if (running) return;
      running = true;

      try {
        const result = await loader();
        if (!active) return;
        setData(result);
        setError("");
      } catch (requestError) {
        if (active) setError(requestError.message || "Request failed");
      } finally {
        if (active) setLoading(false);
        running = false;
      }
    }

    refresh();
    const timer = window.setInterval(refresh, intervalMs);

    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [loader, intervalMs, refreshKey]);

  return { data, error, loading };
}

const loadOverview = () => getMarketOverview("BTCUSDT");
const loadCandles = () => getMarketCandles("BTCUSDT", "1m", 180);
const loadTimelineCandles = () => getMarketCandles("BTCUSDT", "1m", 20000);
const loadTimelineScores = () => getMarketScores("BTCUSDT", 20000);
const loadAlerts = () => getMarketAlerts("BTCUSDT", 100);
const loadIncidents = () => getMarketIncidents("BTCUSDT", 5000, 5);
const EMPTY_ALERTS = [];

const HISTORY_RANGE_MS = {
  "6h": 6 * 60 * 60 * 1000,
  "24h": 24 * 60 * 60 * 1000,
  "3d": 3 * 24 * 60 * 60 * 1000,
  "7d": 7 * 24 * 60 * 60 * 1000,
};

export function OverviewPage() {
  const overviewState = usePolling(loadOverview, 2000);
  const candleState = usePolling(loadCandles);
  const overview = overviewState.data;
  const candles = candleState.data?.candles ?? [];
  const connectionError = overviewState.error || candleState.error;

  return (
    <div className="page-stack">
      <section className="panel">
        <SectionHeading
          eyebrow="MARKET SNAPSHOT"
          title="BTC / USDT"
          description="Live Binance ticker price, finalized candle metrics and model observation."
          action={
            <span className={`status-pill ${connectionError ? "status-pill--error" : overview ? "status-pill--connected" : "status-pill--loading"}`}>
              <span className="status-dot" />
              {connectionError ? "API UNAVAILABLE" : overview ? "API CONNECTED" : "CONNECTING"}
            </span>
          }
        />

        {connectionError && (
          <DataState type="error" title="Market API request failed">{connectionError}</DataState>
        )}

        <div className="metric-grid">
          <MetricCard
            label="LIVE BTC PRICE"
            value={formatPrice(overview?.latest_trade_price)}
            detail={
              overview?.latest_trade_time
                ? `${overview.latest_price_source === "binance_ticker" ? "Live Binance ticker" : overview.latest_price_source === "kline" ? "Latest Kline" : "Last stored trade"} · ${formatTime(overview.latest_trade_time)}`
                : "Waiting for market price"
            }
            accent="cyan"
          />
          <MetricCard
            label="1H PRICE RETURN"
            value={formatPercent(overview?.features?.return_1h)}
            detail="Calculated from finalized 1-minute candles"
            accent="blue"
          />
          <MetricCard
            label="RAW ANOMALY SCORE"
            value={formatScore(overview?.latest_score?.score)}
            detail="Online Isolation Forest · raw score"
            accent="violet"
          />
          <MetricCard
            label="OPEN ALERTS"
            value={overview?.open_alert_count ?? "—"}
            detail="Alerts with open status"
            accent="amber"
          />
        </div>
      </section>

      <section className="panel chart-panel">
        <SectionHeading
          eyebrow="PRICE ACTION"
          title="Market structure"
          description="BTCUSDT · 1-minute finalized candles · latest 180 records"
          action={<span className="subtle-tag">BINANCE SPOT</span>}
        />
        {candleState.loading && candles.length === 0 ? (
          <DataState type="loading" title="Loading candle history">Querying the local market API.</DataState>
        ) : candles.length === 0 ? (
          <DataState title="No candle data available">Start the local API and ensure finalized BTCUSDT candles exist in PostgreSQL.</DataState>
        ) : (
          <DeferredMarketChart candles={candles} symbol="BTCUSDT" />
        )}
      </section>

      <section className="panel">
        <SectionHeading
          eyebrow="LATEST OBSERVATION"
          title="Model context"
          description="Timestamps and detector metadata for the most recent stored records."
        />
        <div className="detail-grid">
          <div className="detail-item"><span>Feature timestamp</span><strong>{formatTime(overview?.features?.feature_time)}</strong></div>
          <div className="detail-item"><span>Score timestamp</span><strong>{formatTime(overview?.latest_score?.feature_time)}</strong></div>
          <div className="detail-item"><span>Detector samples seen</span><strong>{overview?.latest_score?.samples_seen ?? "—"}</strong></div>
          <div className="detail-item"><span>Live price timestamp</span><strong>{formatTime(overview?.latest_trade_time)}</strong></div>
        </div>
      </section>
    </div>
  );
}

function formatFeatureValue(value, unit) {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  const numeric = Number(value);

  if (unit === "signed_percent") {
    const sign = numeric > 0 ? "+" : "";
    return `${sign}${(numeric * 100).toFixed(3)}%`;
  }
  if (unit === "percent") {
    return `${(numeric * 100).toFixed(3)}%`;
  }
  if (unit === "ratio") {
    return `${(numeric * 100).toFixed(1)}%`;
  }
  if (unit === "multiple") {
    return `${numeric.toFixed(2)}×`;
  }
  return numeric.toFixed(4);
}

export function FeaturesPage() {
  const [range, setRange] = useState("24h");
  const [selectedFeature, setSelectedFeature] = useState("log_return_1m");
  const loader = useMemo(
    () => () => getMarketFeatures("BTCUSDT", range, selectedFeature, 200),
    [range, selectedFeature]
  );
  const state = usePolling(loader, 60000);
  const data = state.data;
  const features = data?.features ?? [];
  const selected = features.find((item) => item.key === selectedFeature);
  const historyReady = data?.selected_feature === selectedFeature && data?.window === range;
  const history = historyReady ? (data?.history ?? []) : [];
  const windowLabel = range === "24h" ? "24 hours" : range;

  return (
    <div className="page-stack">
      <section className="panel">
        <SectionHeading
          eyebrow="FEATURE SURVEILLANCE"
          title="Eight market features"
          description="Latest persisted feature readings, starter trigger rules and occurrence counts."
          action={
            <label className="timeline-range-control">
              <span>HISTORY WINDOW</span>
              <select value={range} onChange={(event) => setRange(event.target.value)}>
                <option value="6h">Last 6 hours</option>
                <option value="24h">Last 24 hours</option>
                <option value="3d">Last 3 days</option>
                <option value="7d">Last 7 days</option>
              </select>
            </label>
          }
        />

        {state.error && (
          <DataState type="error" title="Feature data request failed">
            {state.error}
          </DataState>
        )}
        {state.loading && features.length === 0 ? (
          <DataState type="loading" title="Loading feature history">
            Reading persisted feature vectors and matching 1-minute candles.
          </DataState>
        ) : features.length === 0 ? (
          <DataState title="No persisted feature records">
            Start the detection worker. It computes a feature vector after each new finalized minute.
          </DataState>
        ) : (
          <div className="feature-grid">
            {features.map((item) => (
              <button
                key={item.key}
                type="button"
                className={`feature-card ${selectedFeature === item.key ? "feature-card--selected" : ""}`}
                onClick={() => setSelectedFeature(item.key)}
                aria-pressed={selectedFeature === item.key}
              >
                <span className="feature-card-heading">
                  <strong>{item.label}</strong>
                  <span
                    className={`feature-state ${item.latest_triggered ? "feature-state--triggered" : ""}`}
                  >
                    {item.latest_value == null
                      ? "NO DATA"
                      : item.latest_triggered
                        ? "TRIGGERED"
                        : "NORMAL"}
                  </span>
                </span>
                <span className="feature-card-value">
                  {formatFeatureValue(item.latest_value, item.unit)}
                </span>
                <span className="feature-card-description">{item.description}</span>
                <span className="feature-card-threshold">
                  Threshold <strong>{item.threshold_label}</strong>
                </span>
                <span className="feature-card-counts">
                  <span><strong>{item.triggered_today}</strong> today (UTC)</span>
                  <span><strong>{item.triggered_in_window}</strong> in {windowLabel}</span>
                </span>
                <span className="feature-card-timestamp">
                  {item.latest_feature_time
                    ? `Latest · ${formatTime(item.latest_feature_time)}`
                    : "No feature timestamp"}
                </span>
              </button>
            ))}
          </div>
        )}
        <p className="feature-note">
          Starter thresholds are editable in <code>src/pulserisk/features/thresholds.py</code>.
          Trigger counts are calculated from persisted feature rows; no separate event table is required.
        </p>
      </section>

      <section className="panel">
        <SectionHeading
          eyebrow="TRIGGER EVIDENCE"
          title={selected?.label ?? "Feature history"}
          description={
            selected
              ? `${selected.description} Occurrences are linked to the matching finalized 1-minute candle.`
              : "Select a feature card to inspect its timestamped trigger history."
          }
          action={<span className="subtle-tag">{windowLabel.toUpperCase()} · UTC COUNTS</span>}
        />

        {!selected ? (
          <DataState title="Feature unavailable">
            No feature summary is available yet for this market.
          </DataState>
        ) : !historyReady ? (
          <DataState type="loading" title="Loading selected feature history">
            Fetching triggered minutes and their corresponding BTC prices.
          </DataState>
        ) : history.length === 0 ? (
          <DataState title="No triggers in this window">
            This feature has not crossed its starter threshold during the selected time window.
          </DataState>
        ) : (
          <>
            <div className="feature-history-summary">
              <div>
                <span>TRIGGERS IN WINDOW</span>
                <strong>{data.history_count}</strong>
              </div>
              <div>
                <span>THRESHOLD</span>
                <strong>{selected.threshold_label}</strong>
              </div>
              <div>
                <span>SHOWING</span>
                <strong>{history.length} most recent</strong>
              </div>
            </div>
            <div className="table-wrap">
              <table className="data-table feature-history-table">
                <thead>
                  <tr>
                    <th>Feature time</th>
                    <th>BTC close</th>
                    <th>1m high / low</th>
                    <th className="numeric-cell">Feature value</th>
                  </tr>
                </thead>
                <tbody>
                  {history.map((item) => (
                    <tr key={item.feature_time}>
                      <td>{formatDateTime(item.feature_time)}</td>
                      <td>{formatPrice(item.price)}</td>
                      <td>{formatPrice(item.high)} / {formatPrice(item.low)}</td>
                      <td className="numeric-cell">
                        {formatFeatureValue(item.feature_value, selected.unit)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {data.history_truncated && (
              <p className="table-note">
                Showing the latest {history.length} of {data.history_count} trigger records.
              </p>
            )}
          </>
        )}
      </section>
    </div>
  );
}

export function LiveSurveillancePage() {
  const [monitoring, setMonitoring] = useState(null);
  const [statusError, setStatusError] = useState("");
  const [actionError, setActionError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    let loading = false;

    async function refresh() {
      if (loading) return;
      loading = true;
      try {
        const next = await getMonitoringStatus();
        if (active) {
          setMonitoring(next);
          setStatusError("");
        }
      } catch (error) {
        if (active) setStatusError(error.message || "Could not load monitoring status.");
      } finally {
        loading = false;
      }
    }

    refresh();
    const timer = window.setInterval(refresh, 2000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const runAction = async (action) => {
    setBusy(true);
    setActionError("");
    try {
      const next = action === "start"
        ? await startMonitoring()
        : await stopMonitoring();
      setMonitoring(next);
    } catch (error) {
      setActionError(error.message || "Monitoring action failed.");
    } finally {
      setBusy(false);
    }
  };

  const state = monitoring?.state ?? "loading";
  const isActive = ["starting", "running", "stopping"].includes(state);
  const workers = monitoring?.workers ?? {};
  const workerLabels = [
    ["kline_ingestion", "Binance Kline ingestion", "WebSocket candles and reconnect-only gap recovery."],
    ["feature_processing", "Market feature processing", "Builds features only after the active-session candle boundary."],
    ["anomaly_detection", "Anomaly detection and alerts", "Seeds from pre-session history and scores active-session features only."],
  ];

  return (
    <div className="page-stack">
      <section className="panel">
        <SectionHeading
          eyebrow="MONITORING CONTROL"
          title="Live surveillance"
          description="Start and stop the market-data, feature and anomaly-detection workers owned by this API process."
          action={
            <span className={`status-pill ${state === "running" ? "status-pill--connected" : state === "failed" ? "status-pill--error" : "status-pill--loading"}`}>
              <span className="status-dot" />
              {state.replaceAll("_", " ").toUpperCase()}
            </span>
          }
        />

        {(statusError || actionError || monitoring?.last_error) && (
          <DataState type="error" title="Monitoring status">
            {actionError || statusError || monitoring?.last_error}
          </DataState>
        )}

        <div className="control-preview">
          <div>
            <span className="metric-label">SESSION STATE</span>
            <strong className="control-state">{state === "loading" ? "Loading status…" : state.toUpperCase()}</strong>
            <small>
              {monitoring?.session_started_at
                ? `Session started ${formatDateTime(monitoring.session_started_at)}`
                : "Monitoring does not start automatically when the API launches."}
            </small>
          </div>
          <div className="control-actions">
            <button
              className="control-button"
              type="button"
              onClick={() => runAction("start")}
              disabled={busy || isActive || state === "loading"}
            >
              {busy && state !== "running" ? "Working…" : "Start monitoring"}
            </button>
            <button
              className="control-button control-button--secondary"
              type="button"
              onClick={() => runAction("stop")}
              disabled={busy || (!isActive && state !== "failed")}
            >
              Stop monitoring
            </button>
          </div>
        </div>

        {monitoring?.first_live_candle_open_time && (
          <div className="detail-grid monitoring-session-details">
            <div className="detail-item">
              <span>FIRST ELIGIBLE CANDLE</span>
              <strong>{formatDateTime(monitoring.first_live_candle_open_time)}</strong>
            </div>
            <div className="detail-item">
              <span>FIRST ELIGIBLE FEATURE</span>
              <strong>{formatDateTime(monitoring.first_live_feature_time)}</strong>
            </div>
            <div className="detail-item">
              <span>SESSION ID</span>
              <strong>{monitoring.session_id?.slice(0, 12) ?? "—"}</strong>
            </div>
          </div>
        )}
      </section>

      <section className="panel">
        <SectionHeading
          eyebrow="WORKER HEALTH"
          title="Managed pipeline"
          description="Each worker reports its own state, heartbeat and most recent error."
        />
        <div className="monitoring-worker-list">
          {workerLabels.map(([key, title, detail]) => {
            const worker = workers[key] ?? {};
            const workerState = worker.status ?? "stopped";
            return (
              <article className="monitoring-worker" key={key}>
                <div className="monitoring-worker-main">
                  <span className={`monitoring-worker-dot monitoring-worker-dot--${workerState}`} />
                  <div>
                    <strong>{title}</strong>
                    <small>{detail}</small>
                  </div>
                </div>
                <div className="monitoring-worker-meta">
                  <span className={`subtle-tag monitoring-state--${workerState}`}>{workerState.toUpperCase()}</span>
                  <small>Heartbeat: {formatDateTime(worker.last_heartbeat)}</small>
                  {worker.last_error && <small className="monitoring-worker-error">{worker.last_error}</small>}
                </div>
              </article>
            );
          })}
        </div>
      </section>

      <section className="panel">
        <SectionHeading
          eyebrow="SESSION POLICY"
          title="Safe monitoring boundaries"
          description="A new Start action establishes a fresh live-data boundary."
        />
        <ul className="policy-list">
          <li>Starting a session does not backfill downtime from a previously stopped session.</li>
          <li>Historical features and scores may seed detector and calibrator baselines, but are never emitted as new live scores.</li>
          <li>Only features derived from candles beginning after the active-session boundary may generate scores and alerts.</li>
          <li>REST recovery is limited to gaps detected after a WebSocket reconnect within the same active session.</li>
          <li>Stopping monitoring cancels all workers; FastAPI shutdown also stops them and releases database and WebSocket resources.</li>
        </ul>
      </section>
    </div>
  );
}

export function AnomalyMonitorPage() {
  const candleState = usePolling(loadTimelineCandles, 60000);
  const scoreState = usePolling(loadTimelineScores, 60000);
  const [range, setRange] = useState("24h");
  const [focusedObservationTime, setFocusedObservationTime] = useState(null);

  const timeline = useMemo(() => {
    const allCandles = candleState.data?.candles ?? [];
    const allScores = scoreState.data?.scores ?? [];
    const lastCandle = allCandles.at(-1);
    const lastScore = allScores.at(-1);
    const candleEnd = lastCandle
      ? new Date(lastCandle.open_time).getTime() + 60000
      : Number.NaN;
    const scoreEnd = lastScore
      ? new Date(lastScore.feature_time).getTime()
      : Number.NaN;
    const availableEnds = [candleEnd, scoreEnd].filter(Number.isFinite);
    const endTime = availableEnds.length ? Math.max(...availableEnds) : Number.NaN;
    const cutoff = range === "all" || !Number.isFinite(endTime)
      ? Number.NEGATIVE_INFINITY
      : endTime - HISTORY_RANGE_MS[range];

    return {
      endTime,
      candles: allCandles.filter(
        (item) => new Date(item.open_time).getTime() + 60000 >= cutoff
      ),
      scores: allScores.filter(
        (item) => new Date(item.feature_time).getTime() >= cutoff
      ),
    };
  }, [candleState.data, scoreState.data, range]);

  const latest = timeline.scores.at(-1);
  const peak = timeline.scores.reduce(
    (best, item) => (!best || item.score > best.score ? item : best),
    null
  );
  const topObservations = [...timeline.scores]
    .sort((a, b) => b.score - a.score)
    .slice(0, 10);
  const historyError = candleState.error || scoreState.error;
  const isLoading = (
    (candleState.loading && !candleState.data)
    || (scoreState.loading && !scoreState.data)
  );

  const rangeControl = (
    <label className="timeline-range-control">
      <span>TIME WINDOW</span>
      <select
        value={range}
        onChange={(event) => {
          setRange(event.target.value);
          setFocusedObservationTime(null);
        }}
      >
        <option value="6h">Last 6 hours</option>
        <option value="24h">Last 24 hours</option>
        <option value="3d">Last 3 days</option>
        <option value="7d">Last 7 days</option>
        <option value="all">All available history</option>
      </select>
    </label>
  );

  return (
    <div className="page-stack">
      <section className="panel">
        <SectionHeading
          eyebrow="HISTORICAL SURVEILLANCE"
          title="Anomaly timeline"
          description="Explore stored BTCUSDT price action, trading volume and model observations together."
          action={rangeControl}
        />
        {historyError && (
          <DataState type="error" title="Could not load historical market data">
            {historyError}
          </DataState>
        )}
        <div className="metric-grid metric-grid--three">
          <MetricCard
            label="LATEST RAW SCORE"
            value={formatScore(latest?.score)}
            detail={latest ? formatDateTime(latest.feature_time) : "No scored observation in this window"}
            accent="violet"
          />
          <MetricCard
            label="PEAK RAW SCORE"
            value={formatScore(peak?.score)}
            detail={peak ? formatDateTime(peak.feature_time) : "No scored observation in this window"}
            accent="amber"
          />
          <MetricCard
            label="SCORED OBSERVATIONS"
            value={timeline.scores.length.toLocaleString()}
            detail={`${timeline.candles.length.toLocaleString()} finalized candles in view`}
            accent="cyan"
          />
        </div>
      </section>

      <section className="panel chart-panel">
        <SectionHeading
          eyebrow="MARKET + MODEL"
          title="Price, volume and anomaly score"
          description="Candles are plotted at close time to align with the feature timestamp used for scoring."
          action={<span className="subtle-tag">BINANCE SPOT · BTCUSDT</span>}
        />
        {isLoading ? (
          <DataState type="loading" title="Loading historical timeline">
            Retrieving stored candles and model scores.
          </DataState>
        ) : timeline.candles.length === 0 ? (
          <DataState title="No historical candles available">
            The API returned no finalized BTCUSDT candles for this window.
          </DataState>
        ) : (
          <DeferredMarketChart
            candles={timeline.candles}
            scores={timeline.scores}
            symbol="BTCUSDT"
            showScores
            focusedTime={focusedObservationTime}
          />
        )}
        <p className="timeline-note">
          Time windows are anchored to the latest stored market observation, not your computer clock.
          Raw model scores are not calibrated probabilities. This page displays persisted database scores,
          not the separate offline replay CSV.
        </p>
      </section>

      <section className="panel">
        <SectionHeading
          eyebrow="OBSERVATION REVIEW"
          title="Highest-scoring observations"
          description="The ten largest raw scores in the selected time window, ordered by score."
        />
        {scoreState.loading && !scoreState.data ? (
          <DataState type="loading" title="Loading model observations">
            Querying persisted score history.
          </DataState>
        ) : topObservations.length === 0 ? (
          <DataState title="No model scores in this window">
            Historical candles are available, but no persisted model scores match the selected time window.
          </DataState>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr><th>Feature time</th><th>Raw score</th><th>Samples seen</th></tr>
              </thead>
              <tbody>
                {topObservations.map((item) => (
                  <tr key={item.feature_time}>
                    <td>
                      <button
                        type="button"
                        onClick={() => setFocusedObservationTime(item.feature_time)}
                      >
                        {formatDateTime(item.feature_time)}
                      </button>
                    </td>
                    <td className="numeric-cell">{formatScore(item.score)}</td>
                    <td className="numeric-cell">{item.samples_seen.toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {focusedObservationTime && (
          <p className="timeline-note">
            Selected observation: {formatDateTime(focusedObservationTime)}
          </p>
        )}
      </section>
    </div>
  );
}
export function AlertCenterPage() {
  const [refreshKey, setRefreshKey] = useState(0);
  const [actionState, setActionState] = useState({
    alertId: null,
    action: null,
    error: "",
  });
  const { data, error, loading } = usePolling(loadAlerts, 10000, refreshKey);
  const incidentState = usePolling(loadIncidents, 30000);
  const alerts = data?.alerts ?? EMPTY_ALERTS;
  const incidents = incidentState.data?.incidents ?? [];
  const [filter, setFilter] = useState("all");

  const counts = useMemo(() => ({
    open: alerts.filter((item) => item.status === "open").length,
    acknowledged: alerts.filter((item) => item.status === "acknowledged").length,
    resolved: alerts.filter((item) => item.status === "resolved").length,
  }), [alerts]);

  const visibleAlerts = filter === "all"
    ? alerts
    : alerts.filter((item) => item.status === filter);

  async function handleAlertAction(alert, action) {
    setActionState({ alertId: alert.id, action, error: "" });

    try {
      if (action === "acknowledge") {
        await acknowledgeMarketAlert("BTCUSDT", alert.id);
      } else {
        await resolveMarketAlert("BTCUSDT", alert.id);
      }

      setRefreshKey((value) => value + 1);
    } catch (requestError) {
      setActionState({
        alertId: alert.id,
        action,
        error: requestError.message || "Alert update failed.",
      });
    } finally {
      setActionState((current) => (
        current.alertId === alert.id
          ? { alertId: null, action: null, error: current.error }
          : current
      ));
    }
  }

  const filterControl = (
    <label className="filter-control">
      <span>STATUS</span>
      <select value={filter} onChange={(event) => setFilter(event.target.value)}>
        <option value="all">All alerts</option>
        <option value="open">Open</option>
        <option value="acknowledged">Acknowledged</option>
        <option value="resolved">Resolved</option>
      </select>
    </label>
  );

  return (
    <div className="page-stack">
      <section className="panel">
        <SectionHeading
          eyebrow="ALERT OPERATIONS"
          title="Alert center"
          description="Review persisted anomaly alerts and manage their acknowledgement and resolution."
          action={filterControl}
        />
        {error && <DataState type="error" title="Could not load alerts">{error}</DataState>}
        <div className="metric-grid metric-grid--three">
          <MetricCard label="OPEN" value={counts.open} detail="Awaiting review" accent="amber" />
          <MetricCard label="ACKNOWLEDGED" value={counts.acknowledged} detail="Under investigation" accent="cyan" />
          <MetricCard label="RESOLVED" value={counts.resolved} detail="Closed investigations" accent="blue" />
        </div>
      </section>
      <section className="panel">
        <SectionHeading
          eyebrow="INCIDENT INTELLIGENCE"
          title="Grouped market episodes"
          description={`Related alerts are grouped when consecutive observations are no more than ${incidentState.data?.max_gap_minutes ?? 5} minutes apart.`}
        />

        {incidentState.error && (
          <DataState type="error" title="Could not load grouped incidents">
            {incidentState.error}
          </DataState>
        )}

        <div className="metric-grid metric-grid--three">
          <MetricCard
            label="GROUPED EPISODES"
            value={incidentState.data?.incident_count ?? "—"}
            detail="Distinct time-based groups"
            accent="violet"
          />
          <MetricCard
            label="ALERTS INCLUDED"
            value={incidentState.data?.alert_count ?? "—"}
            detail="Persisted alerts examined"
            accent="cyan"
          />
          <MetricCard
            label="GROUPING GAP"
            value={incidentState.data ? `${incidentState.data.max_gap_minutes} min` : "—"}
            detail="Maximum gap between consecutive alerts"
            accent="amber"
          />
        </div>

        {incidentState.loading && !incidentState.data ? (
          <DataState type="loading" title="Grouping persisted alerts">
            Reading existing PostgreSQL alert records.
          </DataState>
        ) : !incidentState.data ? (
          <DataState type="error" title="Incident data unavailable">
            Check the backend API and its database connection.
          </DataState>
        ) : incidents.length === 0 ? (
          <DataState title="No incident episodes yet">
            The API found {incidentState.data.alert_count} persisted alerts, but none currently form an episode.
            This page does not generate alerts or start monitoring workers.
          </DataState>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Start</th>
                  <th>End</th>
                  <th>Symbol</th>
                  <th>Severity</th>
                  <th>Alerts</th>
                  <th>Peak score</th>
                  <th>Peak alert ID</th>
                </tr>
              </thead>
              <tbody>
                {incidents.map((incident) => (
                  <tr
                    key={`${incident.symbol}-${incident.start_time}-${incident.peak_alert_id}`}
                  >
                    <td>{formatDateTime(incident.start_time)}</td>
                    <td>{formatDateTime(incident.end_time)}</td>
                    <td>{incident.symbol}</td>
                    <td>
                      <span className={`severity-pill severity-pill--${incident.severity}`}>
                        {incident.severity}
                      </span>
                    </td>
                    <td className="numeric-cell">{incident.alert_count}</td>
                    <td className="numeric-cell">{formatScore(incident.peak_calibrated_score)}</td>
                    <td className="numeric-cell">#{incident.peak_alert_id}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {incidentState.data?.truncated && (
          <p className="timeline-note">
            The response reached the 5,000-alert limit. Older alerts may not be included.
          </p>
        )}
      </section>

      <section className="panel">
        <SectionHeading
          eyebrow="PERSISTED EVENTS"
          title="Recent alerts"
          description={`${visibleAlerts.length} records in the selected view.`}
        />
        {actionState.error && (
          <DataState type="error" title="Could not update alert">
            {actionState.error}
          </DataState>
        )}
        {loading ? (
          <DataState type="loading" title="Loading alerts">Querying the PulseRisk alerts endpoint.</DataState>
        ) : !data ? (
          <DataState type="error" title="Alert data unavailable">
            Check the backend API and its database connection.
          </DataState>
        ) : visibleAlerts.length === 0 ? (
          <DataState title="No alerts in this view">No persisted alerts match the selected status.</DataState>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Created</th>
                  <th>Symbol</th>
                  <th>Severity</th>
                  <th>Calibrated score</th>
                  <th>Status</th>
                  <th>Acknowledged</th>
                  <th>Resolved</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {visibleAlerts.map((alert) => {
                  const busy = actionState.alertId === alert.id;
                  return (
                    <tr key={alert.id}>
                      <td>{formatDateTime(alert.created_at)}</td>
                      <td>{alert.symbol || "BTCUSDT"}</td>
                      <td><span className={`severity-pill severity-pill--${alert.severity}`}>{alert.severity}</span></td>
                      <td className="numeric-cell">{formatScore(alert.calibrated_score)}</td>
                      <td><span className={`status-label status-label--${alert.status}`}>{alert.status}</span></td>
                      <td>{alert.acknowledged_at ? formatDateTime(alert.acknowledged_at) : "—"}</td>
                      <td>{alert.resolved_at ? formatDateTime(alert.resolved_at) : "—"}</td>
                      <td>
                        <div className="alert-action-group">
                          {alert.status === "open" && (
                            <button
                              className="alert-action-button"
                              type="button"
                              disabled={actionState.alertId !== null}
                              onClick={() => handleAlertAction(alert, "acknowledge")}
                            >
                              {busy && actionState.action === "acknowledge" ? "Saving…" : "Acknowledge"}
                            </button>
                          )}
                          {alert.status !== "resolved" && (
                            <button
                              className="alert-action-button alert-action-button--resolve"
                              type="button"
                              disabled={actionState.alertId !== null}
                              onClick={() => handleAlertAction(alert, "resolve")}
                            >
                              {busy && actionState.action === "resolve" ? "Saving…" : "Resolve"}
                            </button>
                          )}
                          {alert.status === "resolved" && (
                            <span className="table-note">No actions</span>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
function InvestigationSourceDetails({ sourceRefs, sourceReferences }) {
  const sources = sourceRefs
    .map((sourceRef) => sourceReferences.find((source) => source.source_ref === sourceRef))
    .filter(Boolean);

  if (!sources.length) return null;

  return (
    <details className="investigation-source-details">
      <summary>Source references ({sources.length})</summary>
      <div className="investigation-source-list">
        {sources.map((source) => (
          <article className="investigation-source" key={source.source_ref}>
            <strong>{source.label}</strong>
            <code>{source.source_ref}</code>
            <small>
              {source.timestamp ? formatDateTime(source.timestamp) : source.source_type}
              {source.similarity_score != null
                ? ` · similarity ${Number(source.similarity_score).toFixed(3)}`
                : ""}
            </small>
            <p>{source.excerpt}</p>
          </article>
        ))}
      </div>
    </details>
  );
}

export function InvestigationPage() {
  const { data, error, loading } = usePolling(loadAlerts, 15000);
  const alerts = data?.alerts ?? [];
  const [selectedId, setSelectedId] = useState("");
  const [investigationQuestion, setInvestigationQuestion] = useState(
    "What happened during this incident, and how does it compare with previous incidents?"
  );
  const [investigationState, setInvestigationState] = useState(null);

  const activeSelectedId = alerts.some((alert) => String(alert.id) === selectedId)
    ? selectedId
    : alerts[0] ? String(alerts[0].id) : "";
  const selected = alerts.find((alert) => String(alert.id) === activeSelectedId);
  const evidence = selected?.evidence ?? {};
  const featureSnapshot = evidence.features ?? {};
  const incidentId = selected?.incident_id;
  const currentInvestigation =
    investigationState?.incidentId === incidentId ? investigationState : null;

  async function handleInvestigate() {
    if (!incidentId || !investigationQuestion.trim()) return;
    setInvestigationState({
      incidentId,
      loading: true,
      data: null,
      error: "",
    });
    try {
      const result = await investigateMarketIncident(
        "BTCUSDT",
        incidentId,
        investigationQuestion.trim()
      );
      setInvestigationState({
        incidentId,
        loading: false,
        data: result,
        error: "",
      });
    } catch (requestError) {
      setInvestigationState({
        incidentId,
        loading: false,
        data: null,
        error: requestError.message || "Investigation request failed",
      });
    }
  }

  const [contextState, setContextState] = useState(null);

  useEffect(() => {
    if (!activeSelectedId) return undefined;

    let cancelled = false;

    getMarketAlertContext("BTCUSDT", activeSelectedId, 30)
      .then((result) => {
        if (!cancelled) {
          setContextState({
            alertId: activeSelectedId,
            data: result,
            error: "",
          });
        }
      })
      .catch((requestError) => {
        if (!cancelled) {
          setContextState({
            alertId: activeSelectedId,
            data: null,
            error: requestError.message || "Request failed",
          });
        }
      });

    return () => {
      cancelled = true;
    };
  }, [activeSelectedId]);

  const currentContextState =
    contextState?.alertId === activeSelectedId ? contextState : null;

  const context = currentContextState?.data ?? null;
  const contextError = currentContextState?.error ?? "";
  const contextLoading = Boolean(activeSelectedId) && currentContextState === null;

  return (
    <div className="page-stack">
      <section className="panel">
        <SectionHeading
          eyebrow="CASE REVIEW"
          title="Investigation workspace"
          description="Review persisted alert evidence and run a source-grounded AI investigation for its linked incident."
          action={
            <label className="filter-control">
              <span>SELECT ALERT</span>
              <select value={activeSelectedId} onChange={(event) => setSelectedId(event.target.value)} disabled={!alerts.length}>
                {!alerts.length && <option value="">No alerts</option>}
                {alerts.map((alert) => (
                  <option key={alert.id} value={String(alert.id)}>
                    #{alert.id} · {alert.severity} · {formatDateTime(alert.feature_time)}
                  </option>
                ))}
              </select>
            </label>
          }
        />
        {error && <DataState type="error" title="Could not load investigations">{error}</DataState>}
        {loading ? (
          <DataState type="loading" title="Loading investigation records">Querying stored alert evidence.</DataState>
        ) : !selected ? (
          <DataState title="No investigation records yet">When the detection engine creates a qualifying alert, its evidence snapshot will appear here.</DataState>
        ) : (
          <>
            <div className="case-summary">
              <div><span>ALERT ID</span><strong>#{selected.id}</strong></div>
              <div><span>INCIDENT ID</span><strong>{selected.incident_id ? `#${selected.incident_id}` : "Not linked"}</strong></div>
              <div><span>SEVERITY</span><strong><span className={`severity-pill severity-pill--${selected.severity}`}>{selected.severity}</span></strong></div>
              <div><span>STATUS</span><strong>{selected.status}</strong></div>
              <div><span>FEATURE TIME</span><strong>{formatDateTime(selected.feature_time)}</strong></div>
            </div>
            <div className="metric-grid metric-grid--three">
              <MetricCard label="RAW MODEL SCORE" value={formatScore(evidence.raw_score)} detail="Online Isolation Forest" accent="violet" />
              <MetricCard label="CALIBRATED SCORE" value={formatScore(selected.calibrated_score ?? evidence.calibrated_score)} detail="Conformal calibration output" accent="cyan" />
              <MetricCard label="SAMPLES SEEN" value={evidence.samples_seen ?? "—"} detail="At alert generation" accent="blue" />
            </div>
            <div className="detail-grid investigation-features">
              {Object.entries(featureSnapshot).map(([name, value]) => (
                <div className="detail-item" key={name}>
                  <span>{name.replaceAll("_", " ")}</span>
                  <strong>{typeof value === "number" ? value.toFixed(6) : String(value)}</strong>
                </div>
              ))}
            </div>
            <details className="evidence-details">
              <summary>View complete evidence JSON</summary>
              <pre>{JSON.stringify(evidence, null, 2)}</pre>
            </details>
          </>
        )}
      </section>
      {selected && (
        <section className="panel investigation-analyst-panel">
          <SectionHeading
            eyebrow="LLM INVESTIGATION ANALYST"
            title="Incident explanation"
            description="A read-only LangGraph workflow assembles PostgreSQL evidence and similar prior incidents before requesting an explanation."
            action={<span className="subtle-tag">EVIDENCE-GROUNDED</span>}
          />
          <label className="investigation-question-label" htmlFor="investigation-question">
            INVESTIGATION QUESTION
          </label>
          <textarea
            id="investigation-question"
            className="investigation-question-input"
            rows={3}
            maxLength={1200}
            value={investigationQuestion}
            onChange={(event) => setInvestigationQuestion(event.target.value)}
            placeholder="Ask what happened, which features stood out, and how earlier incidents compare..."
            disabled={!incidentId || Boolean(currentInvestigation?.loading)}
          />
          <div className="investigation-action-row">
            <span className="investigation-help">
              {incidentId
                ? `Analysing incident #${incidentId}; numerical facts remain sourced from PostgreSQL.`
                : "This alert is not linked to a persisted incident yet."}
            </span>
            <button
              type="button"
              className="alert-action-button investigation-run-button"
              onClick={handleInvestigate}
              disabled={!incidentId || !investigationQuestion.trim() || Boolean(currentInvestigation?.loading)}
            >
              {currentInvestigation?.loading ? "INVESTIGATING..." : "INVESTIGATE"}
            </button>
          </div>

          {currentInvestigation?.loading && (
            <DataState type="loading" title="Building an evidence-grounded report">
              Retrieving database records, comparing earlier incidents, and validating citations.
            </DataState>
          )}
          {currentInvestigation?.error && (
            <DataState type="error" title="Investigation failed">
              {currentInvestigation.error}
            </DataState>
          )}
          {currentInvestigation?.data && (
            <div className="investigation-report">
              {currentInvestigation.data.insufficient_evidence && (
                <div className="investigation-evidence-warning">
                  Evidence is incomplete. Review the missing-evidence notes before relying on the interpretation.
                </div>
              )}
              <section className="investigation-report-section">
                <h3>Analyst summary</h3>
                <p>{currentInvestigation.data.summary.text}</p>
                <InvestigationSourceDetails
                  sourceRefs={currentInvestigation.data.summary.source_refs}
                  sourceReferences={currentInvestigation.data.source_references}
                />
              </section>

              <section className="investigation-report-section">
                <h3>Observed facts <span>POSTGRESQL RECORDS</span></h3>
                {currentInvestigation.data.observed_facts.length === 0 ? (
                  <p className="investigation-empty-note">No observed facts could be assembled from the selected records.</p>
                ) : (
                  <div className="investigation-fact-list">
                    {currentInvestigation.data.observed_facts.map((fact, index) => (
                      <article className="investigation-fact" key={`${fact.category}-${fact.label}-${index}`}>
                        <div>
                          <small>{fact.category.replaceAll("_", " ")}</small>
                          <strong>{fact.label}</strong>
                        </div>
                        <p>{fact.value}</p>
                        <InvestigationSourceDetails
                          sourceRefs={fact.source_refs}
                          sourceReferences={currentInvestigation.data.source_references}
                        />
                      </article>
                    ))}
                  </div>
                )}
              </section>

              <section className="investigation-report-section">
                <h3>Historical comparisons <span>PRIOR INCIDENTS / APPROVED RESEARCH</span></h3>
                {currentInvestigation.data.historical_comparisons.length === 0 ? (
                  <p className="investigation-empty-note">No supported historical comparison was returned.</p>
                ) : currentInvestigation.data.historical_comparisons.map((item, index) => (
                  <article className="investigation-statement" key={index}>
                    <p>{item.text}</p>
                    <InvestigationSourceDetails
                      sourceRefs={item.source_refs}
                      sourceReferences={currentInvestigation.data.source_references}
                    />
                  </article>
                ))}
              </section>

              <section className="investigation-report-section">
                <h3>Hypotheses <span>INTERPRETATION, NOT OBSERVED FACT</span></h3>
                {currentInvestigation.data.hypotheses.length === 0 ? (
                  <p className="investigation-empty-note">No hypothesis was considered sufficiently supported.</p>
                ) : currentInvestigation.data.hypotheses.map((item, index) => (
                  <article className="investigation-statement investigation-statement--hypothesis" key={index}>
                    <p>{item.text}</p>
                    <InvestigationSourceDetails
                      sourceRefs={item.source_refs}
                      sourceReferences={currentInvestigation.data.source_references}
                    />
                  </article>
                ))}
              </section>

              <section className="investigation-report-section">
                <h3>Limitations</h3>
                {currentInvestigation.data.missing_evidence.map((item, index) => (
                  <p className="investigation-missing-note" key={index}>{item}</p>
                ))}
                {currentInvestigation.data.limitations.map((item, index) => (
                  <article className="investigation-statement" key={`limitation-${index}`}>
                    <p>{item.text}</p>
                    <InvestigationSourceDetails
                      sourceRefs={item.source_refs}
                      sourceReferences={currentInvestigation.data.source_references}
                    />
                  </article>
                ))}
              </section>

              <details className="investigation-all-sources">
                <summary>All supporting source references ({currentInvestigation.data.source_references.length})</summary>
                {currentInvestigation.data.source_references.map((source) => (
                  <article className="investigation-source" key={source.source_ref}>
                    <strong>{source.label}</strong>
                    <code>{source.source_ref}</code>
                    <small>{source.timestamp ? formatDateTime(source.timestamp) : source.source_type}</small>
                    <p>{source.excerpt}</p>
                  </article>
                ))}
              </details>
              <div className="investigation-generated-at">
                Report generated {formatDateTime(currentInvestigation.data.generated_at)} · no production records were modified.
              </div>
            </div>
          )}
        </section>
      )}
      {selected && (
        <section className="panel chart-panel">
          <SectionHeading
            eyebrow="MARKET EVIDENCE"
            title="Price action around alert"
            description="Finalized candles, volume and persisted model scores surrounding this alert."
            action={<span className="subtle-tag">BTCUSDT · ±30 MIN</span>}
          />

          {contextLoading ? (
            <DataState type="loading" title="Loading market evidence">
              Retrieving historical candles and model observations.
            </DataState>
          ) : contextError ? (
            <DataState type="error" title="Could not load market evidence">
              {contextError}
            </DataState>
          ) : !context ? (
            <DataState title="Market evidence unavailable">
              No context response is available for this alert.
            </DataState>
          ) : context.candles.length === 0 ? (
            <DataState title="No finalized candles in this window">
              No stored candles were found around this alert timestamp.
            </DataState>
          ) : (
            <DeferredMarketChart
              candles={context.candles}
              scores={context.scores}
              symbol={context.symbol}
              showScores
              focusedTime={selected.feature_time}
            />
          )}

          {context && (
            <>
              <div className="detail-grid investigation-features">
                <div className="detail-item">
                  <span>FINALIZED CANDLES</span>
                  <strong>{context.candles.length}</strong>
                </div>
                <div className="detail-item">
                  <span>MODEL OBSERVATIONS</span>
                  <strong>{context.scores.length}</strong>
                </div>
                <div className="detail-item">
                  <span>MODEL</span>
                  <strong>{context.linked_model_score?.model_name ?? "—"}</strong>
                </div>
                <div className="detail-item">
                  <span>MODEL VERSION</span>
                  <strong>{context.linked_model_score?.model_version ?? "—"}</strong>
                </div>
              </div>

              <SectionHeading
                eyebrow="LINKED MODEL FEATURES"
                title="Feature snapshot"
                description="Values stored with the model score linked to this alert."
              />

              <div className="detail-grid investigation-features">
                {Object.entries(
                  context.linked_model_score?.feature_snapshot ?? {}
                ).map(([name, value]) => (
                  <div className="detail-item" key={name}>
                    <span>{name.replaceAll("_", " ")}</span>
                    <strong>
                      {typeof value === "number" ? value.toFixed(6) : String(value)}
                    </strong>
                  </div>
                ))}
              </div>
            </>
          )}
        </section>
      )}

    </div>
  );
}
