import { useState } from "react";
import "./App.css";
import OverviewPage from "./pages/OverviewPage";
import LiveSurveillancePage from "./pages/LiveSurveillancePage";
import AnomalyMonitorPage from "./pages/AnomalyMonitorPage";
import AlertCenterPage from "./pages/AlertCenterPage";
import InvestigationPage from "./pages/InvestigationPage";

const pages = [
  {
    name: "Overview",
    mark: "OV",
    description: "Market conditions, latest observations and price action.",
    component: OverviewPage,
  },
  {
    name: "Live Surveillance",
    mark: "LS",
    description: "Pipeline stages and monitoring-session controls.",
    component: LiveSurveillancePage,
  },
  {
    name: "Anomaly Monitor",
    mark: "AM",
    description: "Review persisted model scores and recent observations.",
    component: AnomalyMonitorPage,
  },
  {
    name: "Alert Center",
    mark: "AC",
    description: "Review alerts by severity and lifecycle status.",
    component: AlertCenterPage,
  },
  {
    name: "Investigation",
    mark: "IN",
    description: "Inspect the evidence captured for each market alert.",
    component: InvestigationPage,
  },
];

function App() {
  const [activePage, setActivePage] = useState("Overview");
  const currentPage = pages.find((page) => page.name === activePage) ?? pages[0];
  const PageComponent = currentPage.component;

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-block">
          <div className="brand-symbol">P</div>
          <div>
            <h2>PULSE<span>RISK</span></h2>
            <p className="brand-subtitle">MARKET INTELLIGENCE</p>
          </div>
        </div>

        <div className="nav-caption">WORKSPACE</div>
        <nav className="sidebar-nav" aria-label="Main navigation">
          {pages.map((page) => (
            <button
              key={page.name}
              type="button"
              className={`nav-item ${activePage === page.name ? "active" : ""}`}
              onClick={() => setActivePage(page.name)}
              aria-current={activePage === page.name ? "page" : undefined}
            >
              <span className="nav-mark">{page.mark}</span>
              <span className="nav-label">{page.name}</span>
              {activePage === page.name && <span className="nav-active-mark" />}
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="environment-card">
            <span className="environment-indicator" />
            <div>
              <strong>LOCAL ENVIRONMENT</strong>
              <small>API-backed workspace</small>
            </div>
          </div>
          <div className="sidebar-version">
            <span>PULSERISK TERMINAL</span>
            <span>v0.1.0</span>
          </div>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div className="topbar-breadcrumb">
            <span>MARKET SURVEILLANCE</span>
            <span className="breadcrumb-divider">/</span>
            <strong>{activePage.toUpperCase()}</strong>
          </div>
          <div className="topbar-actions">
            <span className="market-selector">
              <span className="market-selector-dot" />
              BINANCE SPOT
            </span>
            <span className="symbol-selector">BTC / USDT</span>
          </div>
        </header>

        <div className="content-shell">
          <section className="page-heading">
            <div>
              <p className="page-eyebrow">PULSERISK TERMINAL <span>·</span> DIGITAL ASSET SURVEILLANCE</p>
              <h1>{activePage}</h1>
              <p className="page-description">{currentPage.description}</p>
            </div>
            <div className="page-context">
              <span>MARKET</span>
              <strong>BTCUSDT</strong>
              <small>SPOT · BINANCE</small>
            </div>
          </section>

          <div className="dashboard-content">
            <PageComponent />
          </div>

          <footer className="app-footer">
            <span>PulseRisk · Market intelligence and investigation</span>
            <span>Market data and model outputs are informational, not trading advice.</span>
          </footer>
        </div>
      </main>
    </div>
  );
}

export default App;
