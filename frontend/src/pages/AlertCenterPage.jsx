import { useEffect, useMemo, useState } from "react";
import { getMarketAlerts } from "../services/api";
import {
  DataMessage,
  MetricCard,
  SectionHeading,
  formatDateTime,
  formatScore,
} from "../components/DashboardPrimitives";

function AlertCenterPage() {
  const [alerts, setAlerts] = useState([]);
  const [filter, setFilter] = useState("all");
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
        setAlerts(result.alerts ?? []);
        setError("");
      } catch (requestError) {
        if (active) setError(requestError.message);
      } finally {
        if (active) setLoading(false);
        fetching = false;
      }
    }

    refresh();
    const timer = window.setInterval(refresh, 10000);

    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const counts = useMemo(() => ({
    open: alerts.filter((item) => item.status === "open").length,
    acknowledged: alerts.filter((item) => item.status === "acknowledged").length,
    resolved: alerts.filter((item) => item.status === "resolved").length,
  }), [alerts]);

  const visibleAlerts = filter === "all"
    ? alerts
    : alerts.filter((item) => item.status === filter);

  return (
    <div className="page-stack">
      <section className="panel">
        <SectionHeading
          eyebrow="ALERT OPERATIONS"
          title="Alert center"
          description="Review persisted anomaly alerts and their current lifecycle status."
          action={
            <label className="filter-control">
              <span>STATUS</span>
              <select value={filter} onChange={(event) => setFilter(event.target.value)}>
                <option value="all">All alerts</option>
                <option value="open">Open</option>
                <option value="acknowledged">Acknowledged</option>
                <option value="resolved">Resolved</option>
              </select>
            </label>
          }
        />
        {error && (
          <DataMessage kind="error" title="Could not load alerts">{error}</DataMessage>
        )}
        <div className="metric-grid metric-grid--three">
          <MetricCard label="OPEN" value={counts.open} detail="Awaiting review" accent="amber" />
          <MetricCard label="ACKNOWLEDGED" value={counts.acknowledged} detail="Under investigation" accent="cyan" />
          <MetricCard label="RESOLVED" value={counts.resolved} detail="Closed investigations" accent="blue" />
        </div>
      </section>

      <section className="panel">
        <SectionHeading
          eyebrow="PERSISTED EVENTS"
          title="Recent alerts"
          description={`${visibleAlerts.length} alert records in the selected view.`}
        />
        {loading ? (
          <DataMessage kind="loading" title="Loading alerts">
            Querying the PulseRisk alerts endpoint.
          </DataMessage>
        ) : visibleAlerts.length === 0 ? (
          <DataMessage title="No alerts in this view">
            No persisted alerts match the selected status.
          </DataMessage>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Created</th><th>Symbol</th><th>Severity</th>
                  <th>Calibrated score</th><th>Status</th>
                </tr>
              </thead>
              <tbody>
                {visibleAlerts.map((alert) => (
                  <tr key={alert.id}>
                    <td>{formatDateTime(alert.created_at)}</td>
                    <td>{alert.symbol ?? "BTCUSDT"}</td>
                    <td>
                      <span className={`severity-pill severity-pill--${alert.severity}`}>
                        {alert.severity}
                      </span>
                    </td>
                    <td className="numeric-cell">{formatScore(alert.calibrated_score)}</td>
                    <td>
                      <span className={`status-label status-label--${alert.status}`}>
                        {alert.status}
                      </span>
                    </td>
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

export default AlertCenterPage;
