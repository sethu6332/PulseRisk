import { useEffect, useMemo, useState } from "react";
import { getMarketAlerts, getMarketCandles, getMarketOverview, getMarketScores } from "../services/api";
import MarketChart from "../components/MarketChart";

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
    <div className={`data-state data-state--${type}`}>
      <span className="data-state-icon">{type === "error" ? "!" : type === "loading" ? "…" : "—"}</span>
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

function usePolling(loader, intervalMs = 10000) {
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
  }, [loader, intervalMs]);

  return { data, error, loading };
}

const loadOverview = () => getMarketOverview("BTCUSDT");
const loadCandles = () => getMarketCandles("BTCUSDT", "1m", 180);
const loadScores = () => getMarketScores("BTCUSDT", 120);
const loadAlerts = () => getMarketAlerts("BTCUSDT", 100);

export function OverviewPage() {
  const overviewState = usePolling(loadOverview);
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
          description="Latest persisted trade, finalized candle metrics and model observation."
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
            label="LATEST TRADE PRICE"
            value={formatPrice(overview?.latest_trade_price)}
            detail={overview?.latest_trade_time ? `Last trade ${formatTime(overview.latest_trade_time)}` : "No stored trade"}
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
          <MarketChart candles={candles} symbol="BTCUSDT" />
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
          <div className="detail-item"><span>Latest trade time</span><strong>{formatTime(overview?.latest_trade_time)}</strong></div>
        </div>
      </section>
    </div>
  );
}

export function LiveSurveillancePage() {
  return (
    <div className="page-stack">
      <section className="panel">
        <SectionHeading
          eyebrow="MONITORING CONTROL"
          title="Live surveillance"
          description="Status and lifecycle controls for the Binance ingestion and anomaly-detection pipeline."
        />
        <div className="notice-card notice-card--warning">
          <span className="notice-icon">!</span>
          <div>
            <strong>Monitoring controller is not implemented yet</strong>
            <p>
              The current API exposes market, score and alert read endpoints only.
              It does not yet provide Start, Stop or monitoring-status routes.
              Opening this page does not start any background process.
            </p>
          </div>
        </div>
        <div className="control-preview">
          <div>
            <span className="metric-label">SESSION STATE</span>
            <strong className="control-state">Not controlled by API</strong>
            <small>Ingestion and detection remain separate command-line workers.</small>
          </div>
          <div className="control-actions">
            <button className="control-button" type="button" disabled>Start monitoring · planned</button>
            <button className="control-button control-button--secondary" type="button" disabled>Stop monitoring · planned</button>
          </div>
        </div>
      </section>

      <section className="panel">
        <SectionHeading
          eyebrow="PIPELINE"
          title="Surveillance components"
          description="Existing processing stages; dashboard lifecycle orchestration is a separate backend task."
        />
        <div className="pipeline-list">
          {[
            ["01", "Binance Spot WebSocket", "Receives BTCUSDT trade events.", "INGESTION"],
            ["02", "PostgreSQL + candle processor", "Persists trades and builds finalized OHLCV candles.", "STORAGE"],
            ["03", "Market feature processor", "Computes returns, volatility, volume and trade-activity features.", "FEATURES"],
            ["04", "Online Isolation Forest", "Scores new feature observations and calibrates raw scores.", "DETECTION"],
            ["05", "Alert and evidence storage", "Persists qualifying alerts with structured feature snapshots.", "INVESTIGATION"],
          ].map(([number, title, detail, tag]) => (
            <div className="pipeline-step" key={number}>
              <span className="pipeline-index">{number}</span>
              <div><strong>{title}</strong><small>{detail}</small></div>
              <span className="subtle-tag">{tag}</span>
            </div>
          ))}
        </div>
      </section>

      <section className="panel">
        <SectionHeading
          eyebrow="SESSION POLICY"
          title="Live-only session semantics"
          description="Requirements for the future controller; not yet enforced by dashboard controls."
        />
        <ul className="policy-list">
          <li>Starting a session must not backfill trades missed before that session.</li>
          <li>Previously stored history may seed the detector and calibration baseline.</li>
          <li>Only feature observations belonging to the active session may create new scores and alerts.</li>
          <li>Stopping monitoring must preserve PostgreSQL history and stop workers gracefully.</li>
        </ul>
      </section>
    </div>
  );
}

export function AnomalyMonitorPage() {
  const { data, error, loading } = usePolling(loadScores);
  const scores = data?.scores ?? [];
  const latest = scores.at(-1);

  return (
    <div className="page-stack">
      <section className="panel">
        <SectionHeading
          eyebrow="MODEL OUTPUT"
          title="Anomaly monitor"
          description="Persisted raw Isolation Forest scores. These are model scores, not probabilities of manipulation."
          action={<span className="subtle-tag">ONLINE ISOLATION FOREST</span>}
        />
        {error && <DataState type="error" title="Could not load model scores">{error}</DataState>}
        <div className="metric-grid metric-grid--three">
          <MetricCard label="LATEST RAW SCORE" value={formatScore(latest?.score)} detail={formatDateTime(latest?.feature_time)} accent="violet" />
          <MetricCard label="SAMPLES SEEN" value={latest?.samples_seen ?? "—"} detail="At latest stored observation" accent="cyan" />
          <MetricCard label="HISTORY LOADED" value={scores.length} detail="Most recent persisted score records" accent="blue" />
        </div>
      </section>
      <section className="panel">
        <SectionHeading eyebrow="SCORE HISTORY" title="Recent model observations" description="Most recent records returned by the existing scores endpoint." />
        {loading ? (
          <DataState type="loading" title="Loading score history">Querying the local PulseRisk API.</DataState>
        ) : scores.length === 0 ? (
          <DataState title="No anomaly scores available">Scores appear after the detection worker processes market features.</DataState>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead><tr><th>Feature time</th><th>Raw score</th><th>Samples seen</th></tr></thead>
              <tbody>
                {[...scores].reverse().map((item) => (
                  <tr key={item.feature_time}>
                    <td>{formatDateTime(item.feature_time)}</td>
                    <td className="numeric-cell">{formatScore(item.score)}</td>
                    <td className="numeric-cell">{item.samples_seen}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export function AlertCenterPage() {
  const { data, error, loading } = usePolling(loadAlerts);
  const alerts = data?.alerts ?? [];
  const [filter, setFilter] = useState("all");

  const counts = useMemo(() => ({
    open: alerts.filter((item) => item.status === "open").length,
    acknowledged: alerts.filter((item) => item.status === "acknowledged").length,
    resolved: alerts.filter((item) => item.status === "resolved").length,
  }), [alerts]);

  const visibleAlerts = filter === "all"
    ? alerts
    : alerts.filter((item) => item.status === filter);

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
          description="Review persisted anomaly alerts and their lifecycle status."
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
        <SectionHeading eyebrow="PERSISTED EVENTS" title="Recent alerts" description={`${visibleAlerts.length} records in the selected view.`} />
        {loading ? (
          <DataState type="loading" title="Loading alerts">Querying the PulseRisk alerts endpoint.</DataState>
        ) : visibleAlerts.length === 0 ? (
          <DataState title="No alerts in this view">No persisted alerts match the selected status.</DataState>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead><tr><th>Created</th><th>Symbol</th><th>Severity</th><th>Calibrated score</th><th>Status</th></tr></thead>
              <tbody>
                {visibleAlerts.map((alert) => (
                  <tr key={alert.id}>
                    <td>{formatDateTime(alert.created_at)}</td>
                    <td>BTCUSDT</td>
                    <td><span className={`severity-pill severity-pill--${alert.severity}`}>{alert.severity}</span></td>
                    <td className="numeric-cell">{formatScore(alert.calibrated_score)}</td>
                    <td><span className={`status-label status-label--${alert.status}`}>{alert.status}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export function InvestigationPage() {
  const { data, error, loading } = usePolling(loadAlerts, 15000);
  const alerts = data?.alerts ?? [];
  const [selectedId, setSelectedId] = useState("");

  useEffect(() => {
    setSelectedId((current) => (
      alerts.some((alert) => String(alert.id) === current)
        ? current
        : alerts[0] ? String(alerts[0].id) : ""
    ));
  }, [alerts]);

  const selected = alerts.find((alert) => String(alert.id) === selectedId);
  const evidence = selected?.evidence ?? {};
  const featureSnapshot = evidence.features ?? {};

  return (
    <div className="page-stack">
      <section className="panel">
        <SectionHeading
          eyebrow="CASE REVIEW"
          title="Investigation workspace"
          description="Inspect stored evidence associated with an alert. LLM-generated explanations are not connected yet."
          action={
            <label className="filter-control">
              <span>SELECT ALERT</span>
              <select value={selectedId} onChange={(event) => setSelectedId(event.target.value)} disabled={!alerts.length}>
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
    </div>
  );
}
