import { SectionHeading } from "../components/DashboardPrimitives";

function LiveSurveillancePage() {
  return (
    <div className="page-stack">
      <section className="panel">
        <SectionHeading
          eyebrow="MONITORING CONTROL"
          title="Live surveillance"
          description="Lifecycle controls for the Binance ingestion and anomaly-detection pipeline."
        />

        <div className="notice-card notice-card--warning">
          <span className="notice-icon">!</span>
          <div>
            <strong>Monitoring controller is not connected yet</strong>
            <p>
              The current backend exposes market-data and alert read endpoints.
              It does not yet expose Start, Stop or monitoring-status endpoints.
              No monitoring process is started by opening this page.
            </p>
          </div>
        </div>

        <div className="control-preview">
          <div>
            <span className="metric-label">SESSION STATE</span>
            <strong className="control-state">Not controlled by API</strong>
            <small>Ingestion and detection remain separate command-line processes.</small>
          </div>
          <div className="control-actions">
            <button className="control-button" type="button" disabled>
              Start monitoring · planned
            </button>
            <button className="control-button control-button--secondary" type="button" disabled>
              Stop monitoring · planned
            </button>
          </div>
        </div>
      </section>

      <section className="panel">
        <SectionHeading
          eyebrow="PIPELINE"
          title="Surveillance components"
          description="These are the existing processing stages; dashboard lifecycle orchestration is the next backend task."
        />
        <div className="pipeline-list">
          <div className="pipeline-step">
            <span className="pipeline-index">01</span>
            <div><strong>Binance Spot WebSocket</strong><small>Receives BTCUSDT trade events.</small></div>
            <span className="subtle-tag">INGESTION</span>
          </div>
          <div className="pipeline-step">
            <span className="pipeline-index">02</span>
            <div><strong>PostgreSQL + candle processor</strong><small>Persists trades and builds finalized OHLCV candles.</small></div>
            <span className="subtle-tag">STORAGE</span>
          </div>
          <div className="pipeline-step">
            <span className="pipeline-index">03</span>
            <div><strong>Market feature processor</strong><small>Computes rolling return, volatility, volume and trade-activity features.</small></div>
            <span className="subtle-tag">FEATURES</span>
          </div>
          <div className="pipeline-step">
            <span className="pipeline-index">04</span>
            <div><strong>Online Isolation Forest</strong><small>Scores new feature observations and calibrates raw scores.</small></div>
            <span className="subtle-tag">DETECTION</span>
          </div>
          <div className="pipeline-step">
            <span className="pipeline-index">05</span>
            <div><strong>Alert and evidence storage</strong><small>Persists qualifying alerts with structured feature snapshots.</small></div>
            <span className="subtle-tag">INVESTIGATION</span>
          </div>
        </div>
      </section>

      <section className="panel">
        <SectionHeading
          eyebrow="SESSION POLICY"
          title="Live-only start semantics"
          description="The intended controller behaviour, to be implemented and tested before enabling Start."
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

export default LiveSurveillancePage;
