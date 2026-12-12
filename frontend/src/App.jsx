import { useState } from "react";
import {
  AlertCenterPage,
  AnomalyMonitorPage,
  FeaturesPage,
  InvestigationPage,
  LiveSurveillancePage,
  OverviewPage,
} from "./pages/DashboardPages";
import "./App.css";
import { AssistantPage } from "./pages/AssistantPage";

const navigation = [
  {
    id: "assistant",
    label: "AI Assistant",
    description: "Unified project and market intelligence",
    icon: "✳",
    component: AssistantPage,
  },
  {
    id: "overview",
    label: "Overview",
    description: "Market snapshot and price action",
    icon: "◈",
    component: OverviewPage,
  },
  {
    id: "features",
    label: "Features",
    description: "Feature triggers and market evidence",
    icon: "⌗",
    component: FeaturesPage,
  },
  {
    id: "surveillance",
    label: "Live Surveillance",
    description: "Monitoring lifecycle and pipeline",
    icon: "◎",
    component: LiveSurveillancePage,
  },
  {
    id: "anomalies",
    label: "Anomaly Monitor",
    description: "Model observations and score history",
    icon: "⌁",
    component: AnomalyMonitorPage,
  },
  {
    id: "alerts",
    label: "Alert Center",
    description: "Severity and alert lifecycle",
    icon: "≋",
    component: AlertCenterPage,
  },
  {
    id: "investigation",
    label: "Investigation",
    description: "Evidence and case review",
    icon: "▤",
    component: InvestigationPage,
  },
];

function App() {
  const [activePage, setActivePage] = useState("overview");
  const environmentLabel =
    import.meta.env?.MODE === "production"
      ? "Production deployment"
      : "Local development";
  const currentPage = navigation.find((page) => page.id === activePage) ?? navigation[0];
  const PageComponent = currentPage.component;

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-block">
          <div className="brand-mark">P</div>
          <div>
            <div className="brand-name">PULSE<span>RISK</span></div>
            <div className="brand-subtitle">MARKET INTELLIGENCE</div>
          </div>
        </div>

        <div className="nav-section-label">WORKSPACE</div>
        <nav className="sidebar-nav" aria-label="Main navigation">
          {navigation.map((page, index) => (
            <button
              key={page.id}
              type="button"
              className={`nav-item ${activePage === page.id ? "nav-item--active" : ""}`}
              onClick={() => setActivePage(page.id)}
              aria-current={activePage === page.id ? "page" : undefined}
            >
              <span className="nav-index">{String(index + 1).padStart(2, "0")}</span>
              <span className="nav-icon" aria-hidden="true">{page.icon}</span>
              <span className="nav-copy">
                <strong>{page.label}</strong>
                <small>{page.description}</small>
              </span>
              {activePage === page.id && <span className="nav-active-mark" />}
            </button>
          ))}
        </nav>

        <div className="sidebar-spacer" />

        <div className="sidebar-system-card">
          <span className="system-card-label">SYSTEM MODE</span>
          <div className="system-card-status">
            <span className="status-dot status-dot--idle" />
            <strong>{environmentLabel}</strong>
          </div>
          <small>Monitoring is controlled separately from this dashboard.</small>
        </div>

        <div className="sidebar-footer">
          <span className="footer-indicator" />
          <span>PULSERISK TERMINAL</span>
          <span className="footer-version">v0.1.0</span>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumb">
            <span>MARKET SURVEILLANCE</span>
            <span className="breadcrumb-separator">/</span>
            <strong>{currentPage.label.toUpperCase()}</strong>
          </div>
          <div className="topbar-right">
            <span className="exchange-tag"><span className="exchange-dot" /> BINANCE SPOT</span>
            <span className="market-selector">BTC <span>/</span> USDT</span>
          </div>
        </header>

        <div className="content-wrap">
          <section className="page-heading">
            <div>
              <div className="page-eyebrow">PULSERISK TERMINAL <span>·</span> MARKET INTELLIGENCE</div>
              <h1>{currentPage.label}</h1>
              <p>{currentPage.description}</p>
            </div>
            <div className="page-heading-meta">
              <span className="meta-label">ACTIVE MARKET</span>
              <strong>BTCUSDT</strong>
              <small>Binance Spot</small>
            </div>
          </section>

          <PageComponent />

          <footer className="content-footer">
            <span>PulseRisk · AI-powered market surveillance</span>
            <span>Market alerts are signals for human investigation, not proof of causation.</span>
          </footer>
        </div>
      </main>
    </div>
  );
}

export default App;
