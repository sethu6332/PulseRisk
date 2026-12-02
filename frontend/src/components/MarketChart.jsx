import Plot from "react-plotly.js";

function MarketChart({ candles = [], symbol = "BTCUSDT" }) {
  if (!candles.length) {
    return (
      <div className="chart-placeholder">
        <div className="chart-placeholder-icon">⌁</div>
        <h3>Market data unavailable</h3>
        <p>Waiting for the PulseRisk API connection.</p>
      </div>
    );
  }

  const timestamps = candles.map(
    (candle) => new Date(candle.open_time)
  );

  const volumeColors = candles.map((candle) =>
    candle.close >= candle.open ? "#16c784" : "#ea3943"
  );

  const chartData = [
    {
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
    },
    {
      type: "bar",
      x: timestamps,
      y: candles.map((candle) => candle.volume),
      marker: { color: volumeColors },
      name: "Volume",
      xaxis: "x2",
      yaxis: "y2",
      opacity: 0.7,
    },
  ];

  const layout = {
    autosize: true,
    height: 520,
    paper_bgcolor: "#0f1826",
    plot_bgcolor: "#0f1826",
    font: { color: "#94a3b8", family: "Inter, sans-serif" },
    margin: { l: 65, r: 25, t: 20, b: 45 },
    showlegend: false,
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
      showticklabels: false,
    },
    yaxis: {
      domain: [0.3, 1],
      title: "Price (USDT)",
      gridcolor: "#253247",
      side: "right",
    },
    yaxis2: {
      domain: [0, 0.22],
      title: "Volume",
      gridcolor: "#253247",
      side: "right",
    },
  };

  return (
    <div className="market-chart">
      <Plot
        data={chartData}
        layout={layout}
        useResizeHandler
        style={{ width: "100%", height: "520px" }}
        config={{
          responsive: true,
          displayModeBar: true,
          displaylogo: false,
        }}
      />
    </div>
  );
}

export default MarketChart;
