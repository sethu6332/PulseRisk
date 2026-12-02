import { useEffect, useState } from "react";
import { getMarketOverview, getMarketCandles } from "./services/api";
import "./App.css";
import MarketChart from "./components/MarketChart";

function App() {
  const [activePage, setActivePage] = useState("Overview");
  const [marketOverview, setMarketOverview] = useState(null);
  const [candles, setCandles] = useState([]);
  const [apiStatus, setApiStatus] = useState("connecting");
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    let fetching = false;

    async function refreshMarketData() {
      if (fetching) return;
      fetching = true;

      try {
        const [overview, candleData] = await Promise.all([
          getMarketOverview("BTCUSDT"),
          getMarketCandles("BTCUSDT", "1m", 180),
        ]);

        if (!active) return;

        setMarketOverview(overview);
        setCandles(candleData.candles ?? []);
        setApiStatus("connected");
        setError("");
      } catch (err) {
        if (!active) return;
        setApiStatus("error");
        setError(err.message);
      } finally {
        fetching = false;
      }
    }

    refreshMarketData();
    const timer = setInterval(refreshMarketData, 10000);

    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);

  const formatPrice = (value) =>
    value == null ? "—" : `$${Number(value).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}`;

  const formatPercent = (value) =>
    value == null ? "—" : `${(Number(value) * 100).toFixed(2)}%`;

  const formatScore = (value) =>
    value == null ? "—" : Number(value).toFixed(4);

  const formatTradeTime = (value) => {
    if (!value) return "Waiting for trade data";

    return `Last trade: ${new Date(value).toLocaleTimeString()}`;
  };

  const pages = [
    "Overview",
    "Live Surveillance",
    "Anomaly Monitor",
    "Alert Center",
    "Investigation",
  ];

  return (
    <div className="app">
      <aside className="sidebar">
        <h2>PULSE<span>RISK</span></h2>
        <p className="brand-subtitle">MARKET INTELLIGENCE</p>

        <nav>
          {pages.map((page) => (
            <button
              key={page}
              className={activePage === page ? "active" : ""}
              onClick={() => setActivePage(page)}
            >
              {page}
            </button>
          ))}
        </nav>

        <div className="connection">
          <span className="status-dot" />
          {apiStatus === "connected" && "API CONNECTED"}
          {apiStatus === "connecting" && "CONNECTING TO API"}
          {apiStatus === "error" && "API OFFLINE"}
        </div>
      </aside>

      <main className="main-content">
        <header>
          <span>MARKET SURVEILLANCE / {activePage.toUpperCase()}</span>
          <span className="market-selector">BTC / USDT</span>
        </header>

        <section className="page-heading">
          <p>PULSERISK TERMINAL</p>
          <h1>{activePage}</h1>
          <span>Real-time cryptocurrency market intelligence.</span>
        </section>

        <section className="dashboard-content">
          <div className="section-heading">
            <div>
              <h2>Market Snapshot</h2>
              <p>Key market and model indicators</p>
            </div>
            <span className="market-tag">BTC / USDT</span>
          </div>

          {error && <p className="api-error">API error: {error}</p>}

          <div className="metric-grid">
            <article className="metric-card">
              <span>MARKET PRICE</span>
              <h3>{formatPrice(marketOverview?.latest_trade_price)}</h3>
              <small>
                Live trade · {formatTradeTime(marketOverview?.latest_trade_time)}
              </small>
            </article>

            <article className="metric-card">
              <span>1H RETURN</span>
              <h3>{formatPercent(marketOverview?.features?.return_1h)}</h3>
              <small>Price performance</small>
            </article>

            <article className="metric-card">
              <span>ANOMALY SCORE</span>
              <h3>{formatScore(marketOverview?.latest_score?.score)}</h3>
              <small>Isolation Forest · Raw score</small>
            </article>

            <article className="metric-card">
              <span>OPEN ALERTS</span>
              <h3>{marketOverview?.open_alert_count ?? "—"}</h3>
              <small>Active investigations</small>
            </article>
          </div>

          <section className="chart-section">
            <div className="chart-heading">
              <div>
                <h2>Price & Market Activity</h2>
                <p>BTCUSDT · 1-minute candles</p>
              </div>
              <span className="chart-tag">MARKET CHART</span>
            </div>

            <MarketChart candles={candles} symbol="BTCUSDT" />
          </section>
        </section>
      </main>
    </div>
  );
}

export default App;
