import { useEffect, useState } from "react";
import { getMarketScores } from "../services/api";
import {
  DataMessage,
  MetricCard,
  SectionHeading,
  formatDateTime,
  formatScore,
} from "../components/DashboardPrimitives";

function AnomalyMonitorPage() {
  const [scores, setScores] = useState([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    let fetching = false;

    async function refresh() {
      if (fetching) return;
      fetching = true;

      try {
        const result = await getMarketScores("BTCUSDT", 120);
        if (!active) return;
        setScores(result.scores ?? []);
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

  const latest = scores.length ? scores[scores.length - 1] : null;

  return (
    <div className="page-stack">
      <section className="panel">
        <SectionHeading
          eyebrow="MODEL OUTPUT"
          title="Anomaly monitor"
          description="Persisted raw scores from the Online Isolation Forest. Raw scores are model outputs, not manipulation probabilities."
          action={<span className="subtle-tag">ONLINE ISOLATION FOREST</span>}
        />
        {error && (
          <DataMessage kind="error" title="Could not load model scores">
            {error}
          </DataMessage>
        )}
        <div className="metric-grid metric-grid--three">
          <MetricCard
            label="LATEST RAW SCORE"
            value={formatScore(latest?.score)}
            detail={formatDateTime(latest?.feature_time)}
            accent="violet"
          />
          <MetricCard
            label="SAMPLES SEEN"
            value={latest?.samples_seen ?? "—"}
            detail="Detector observations at latest score"
            accent="cyan"
          />
          <MetricCard
            label="HISTORY LOADED"
            value={scores.length}
            detail="Most recent persisted score records"
            accent="blue"
          />
        </div>
      </section>

      <section className="panel">
        <SectionHeading
          eyebrow="SCORE HISTORY"
          title="Recent model observations"
          description="Latest stored scores returned by the PulseRisk scores endpoint."
        />
        {loading ? (
          <DataMessage kind="loading" title="Loading score history">
            Querying the local PulseRisk API.
          </DataMessage>
        ) : scores.length === 0 ? (
          <DataMessage title="No anomaly scores available">
            Scores will appear after the detection worker has processed market features.
          </DataMessage>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr><th>Feature time</th><th>Raw score</th><th>Samples seen</th></tr>
              </thead>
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

export default AnomalyMonitorPage;
