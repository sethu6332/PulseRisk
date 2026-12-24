import { lazy, Suspense } from "react";

import { trendBands } from "../services/trends";
import { candleCloseMs } from "../services/timeline";

const Plot = lazy(() => import("react-plotly.js"));

function MarketChart({
  candles = [],
  scores = [],
  trends = null,
  symbol = "BTCUSDT",
  showScores = false,
  focusedTime = null,
}) {
  if (!candles.length) {
    return (
      <div className="chart-placeholder">
        <div className="chart-placeholder-icon">⌁</div>
        <h3>Market data unavailable</h3>
        <p>Waiting for the PulseRisk API connection.</p>
      </div>
    );
  }

  const timestamps = candles.map((candle) => {
    return new Date(showScores || trends ? candleCloseMs(candle) : candle.open_time);
  });

  const scoreByTime = new Map(
    scores.map((item) => [
      new Date(item.feature_time).getTime(),
      item,
    ])
  );

  const volumeColors = candles.map((candle) =>
    candle.close >= candle.open ? "#16c784" : "#ea3943"
  );

  const priceTrace = {
    type: "candlestick",
    x: timestamps,
    open: candles.map((candle) => candle.open),
    high: candles.map((candle) => candle.high),
    low: candles.map((candle) => candle.low),
    close: candles.map((candle) => candle.close),
    increasing: { line: { color: "#16c784" } },
    decreasing: { line: { color: "#ea3943" } },
    name: symbol,
    xaxis: "x",
    yaxis: "y",
  };

  const scoreTrace = {
    type: "scatter",
    mode: "lines",
    x: timestamps,
    y: timestamps.map((timestamp) =>
      scoreByTime.get(timestamp.getTime())?.score ?? null
    ),
    customdata: timestamps.map((timestamp) =>
      scoreByTime.get(timestamp.getTime())?.samples_seen ?? null
    ),
    line: { color: "#b29bff", width: 1.8 },
    name: "Raw anomaly score",
    xaxis: "x3",
    yaxis: "y3",
    connectgaps: false,
    hovertemplate:
      "%{x}<br>Raw score: %{y:.4f}<br>Samples seen: %{customdata}<extra></extra>",
  };

  const volumeTrace = {
    type: "bar",
    x: timestamps,
    y: candles.map((candle) => candle.volume),
    marker: { color: volumeColors },
    name: "Volume",
    xaxis: "x2",
    yaxis: "y2",
    opacity: 0.7,
  };

  const chartData = showScores
    ? [priceTrace, scoreTrace, volumeTrace]
    : [priceTrace, volumeTrace];

  const layout = {
    autosize: true,
    height: showScores ? 640 : 520,
    paper_bgcolor: "#0f1826",
    plot_bgcolor: "#0f1826",
    font: { color: "#94a3b8", family: "Inter, sans-serif" },
    margin: { l: 75, r: 35, t: 28, b: 45 },
    showlegend: showScores,
    legend: { orientation: "h", y: 1.08, x: 0 },
    hovermode: "x unified",
    xaxis: {
      domain: [0, 1],
      anchor: "y",
      showgrid: false,
      rangeslider: { visible: false },
    },
    xaxis2: {
      domain: [0, 1],
      anchor: "y2",
      matches: "x",
      showgrid: false,
      showticklabels: true,
    },
    yaxis: {
      domain: showScores ? [0.49, 1] : [0.3, 1],
      title: "Price (USDT)",
      gridcolor: "#253247",
      side: "right",
    },
    yaxis2: {
      domain: [0, 0.19],
      title: "Volume",
      gridcolor: "#253247",
      side: "right",
    },
  };

  if (showScores) {
    layout.xaxis3 = {
      domain: [0, 1],
      anchor: "y3",
      matches: "x",
      showgrid: false,
      showticklabels: false,
    };

    layout.yaxis3 = {
      domain: [0.25, 0.44],
      title: "Raw score",
      range: [0, 1],
      gridcolor: "#253247",
      zeroline: false,
      side: "right",
    };
  }

  if (trends) {
    layout.shapes = trendBands(timestamps, trends);
    layout.uirevision = "trend-history";
  }

  if (focusedTime) {
    const focusedTimestamp = new Date(focusedTime);

    if (!Number.isNaN(focusedTimestamp.getTime())) {
      const windowMs = 30 * 60 * 1000;

      layout.xaxis.range = [
        new Date(focusedTimestamp.getTime() - windowMs),
        new Date(focusedTimestamp.getTime() + windowMs),
      ];

      layout.shapes = [
        {
          type: "line",
          xref: "x",
          yref: "paper",
          x0: focusedTimestamp,
          x1: focusedTimestamp,
          y0: 0,
          y1: 1,
          line: {
            color: "#f59e0b",
            width: 2,
            dash: "dash",
          },
        },
      ];
    }
  }

  return (
    <div className="market-chart">
      <Suspense
        fallback={
          <div className="chart-placeholder">
            <p>Loading interactive chart...</p>
          </div>
        }
      >
        <Plot
          data={chartData}
          layout={layout}
          useResizeHandler
          style={{ width: "100%", height: layout.height + "px" }}
          config={{
            responsive: true,
            displayModeBar: true,
            displaylogo: false,
          }}
        />
      </Suspense>
    </div>
  );
}

export default MarketChart;
