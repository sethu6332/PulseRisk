import { useEffect, useState } from "react";
import { getMarketAlerts } from "../services/api";
import {
  DataMessage,
  SectionHeading,
  formatDateTime,
  formatScore,
} from "../components/DashboardPrimitives";

function InvestigationPage() {
  const [alerts, setAlerts] = useState([]);
  const [selectedId, setSelectedId] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    let fetching = false;

    async function refresh() {
      if (fetching) return;
      fetching = true;

      try {
        const result = await getMarketAlerts("BTCUSDT", 100);
        if (!active) return;
        const items = result.alerts ?? [];
        setAlerts(items);
        setSelectedId((current) => (
          items.some((item) => String(item.id) === current)
            ? current
            : items[0] ? String(items[0].id) : ""
        ));
        setError("");
      } catch (requestError) {
        if (active) setError(requestError.message);
      } finally {
        if (active) setLoading(false);
        fetching = false;
      }
    }

    refresh();
    const timer = window.setInterval(refresh, 15000);

    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const selected = alerts.find((item) => String(item.id) === selectedId);
  const evidence = selected?.evidence ?? {};
  const features = evidence.features ?? {};

  return (
    <div className="page-stack">
      <section className="panel">
        <SectionHeading
          eyebrow="CASE REVIEW"
          title="Investigation workspace"
          description="Inspect the stored evidence snapshot attached to an alert. LLM-generated explanations are not connected yet."
          action={
            <label className="filter-control">
              <span>SELECT ALERT</span>
              <select
                value={selectedId}
                onChange={(event) => setSelectedId(event.target.value)}
                disabled={alerts.length === 0}
              >
                {alerts.length === 0 && <option value="">No alerts</option>}
                {alerts.map((alert) => (
                  <option key={alert.id} value={String(alert.id)}>
                    #{alert.id} · {alert.severity} · {formatDateTime(alert.feature_time)}
                  </option>
                ))}
              </select>
            </label>
          }
        />
        {error && (
          <DataMessage kind="error" title="Could not load investigations">{error}</DataMessage>
        )}
        {loading ? (
          <DataMessage kind="loading" title="Loading investigation records">
            Querying stored alert evidence.
          </DataMessage>
        ) : !selected ? (
          <DataMessage title="No investigation records yet">
            When the detection engine creates a qualifying alert, its stored evidence will be available here.
          </DataMessage>
        ) : (
          <>
            <div className="case-summary">
              <div><span>ALERT ID</span><strong>#{selected.id}</strong></div>
              <div>
                <span>SEVERITY</span>
                <strong>
                  <span className={`severity-pill severity-pill--${selected.severity}`}>
                    {selected.severity}
                  </span>
                </strong>
              </div>
              <div><span>STATUS</span><strong>{selected.status}</strong></div>
              <div><span>FEATURE TIME</span><strong>{formatDateTime(selected.feature_time)}</strong></div>
            </div>

            <div className="metric-grid metric-grid--three">
              <article className="metric-card">
                <span className="metric-label">RAW MODEL SCORE</span>
                <strong className="metric-value">{formatScore(evidence.raw_score)}</strong>
                <small className="metric-detail">Online Isolation Forest</small>
              </article>
              <article className="metric-card">
                <span className="metric-label">CALIBRATED SCORE</span>
                <strong className="metric-value">
                  {formatScore(selected.calibrated_score ?? evidence.calibrated_score)}
                </strong>
                <small className="metric-detail">Conformal calibration output</small>
              </article>
              <article className="metric-card">
                <span className="metric-label">SAMPLES SEEN</span>
                <strong className="metric-value">{evidence.samples_seen ?? "—"}</strong>
                <small className="metric-detail">At alert generation</small>
              </article>
            </div>

            <div className="detail-grid investigation-features">
              {Object.entries(features).map(([name, value]) => (
                <div className="detail-item" key={name}>
                  <span>{name.replaceAll("_", " ")}</span>
                  <strong>
                    {typeof value === "number" ? value.toFixed(6) : String(value)}
                  </strong>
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

export default InvestigationPage;
