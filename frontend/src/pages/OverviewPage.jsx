import { useEffect, useState } from "react";
import { getMarketCandles, getMarketOverview } from "../services/api";
import MarketChart from "../components/MarketChart";
import {
  DataMessage,
  MetricCard,
  SectionHeading,
  formatPercent,
  formatPrice,
  formatScore,
  formatTime,
} from "../components/DashboardPrimitives";

const SYMBOL = "BTCUSDT";

function OverviewPage() {
  const [overview, setOverview] = useState(null);
  const [candles, setCandles] = useState([]);
  const [connection, setConnection] = useState("loading");
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    let fetching = false;

    async function refresh() {
      if (fetching) return;
      fetching = true;

      try {
        const [market, candleData] = await Promise.all([
          getMarketOverview(SYMBOL),
          getMarketCandles(SYMBOL, "1m", 180),
        ]);

        if (!active) return;
        setOverview(market);
        setCandles(candleData.candles ?? []);
        setConnection("connected");
        setError("");
      } catch (requestError) {
        if (!active) return;
        setConnection("error");
        setError(requestError.message);
      } finally {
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

  const latestTradeTime = overview?.latest_trade_time;

  return (
    <div className="page-stack">
      <section className="panel">
        <SectionHeading
          eyebrow="MARKET SNAPSHOT"
          title="BTC / USDT"
          description="Live trade data, finalized candles and the latest stored model observation."
          action={
            <span className={`status-pill status-pill--${connection}`}>
              <span className="status-dot" />
              {connection === "connected"
                ? "API CONNECTED"
                : connection === "error"
                  ? "API UNAVAILABLE"
                  : "CONNECTING"}
            </span>
          }
        />

        {error && (
          <DataMessage kind="error" title="Market API request failed">
            {error}
          </DataMessage>
        )}

        <div className="metric-grid">
          <MetricCard
            label="LATEST TRADE PRICE"
            value={formatPrice(overview?.latest_trade_price)}
            detail={latestTradeTime ? `Last trade at ${formatTime(latestTradeTime)}` : "No stored trade"}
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
        {connection === "error" && candles.length === 0 ? (
          <DataMessage title="Chart data unavailable">
            Start the local API to load the stored candle history.
          </DataMessage>
        ) : (
          <MarketChart candles={candles} symbol={SYMBOL} />
        )}
      </section>

      <section className="panel">
        <SectionHeading
          eyebrow="LATEST OBSERVATION"
          title="Model context"
          description="The most recent feature and scoring timestamps currently stored."
        />
        <div className="detail-grid">
          <div className="detail-item">
            <span>Feature timestamp</span>
            <strong>{formatTime(overview?.features?.feature_time)}</strong>
          </div>
          <div className="detail-item">
            <span>Score timestamp</span>
            <strong>{formatTime(overview?.latest_score?.feature_time)}</strong>
          </div>
          <div className="detail-item">
            <span>Detector samples seen</span>
            <strong>{overview?.latest_score?.samples_seen ?? "—"}</strong>
          </div>
          <div className="detail-item">
            <span>Latest trade time</span>
            <strong>{formatTime(latestTradeTime)}</strong>
          </div>
        </div>
      </section>
    </div>
  );
}

export default OverviewPage;
