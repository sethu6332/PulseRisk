export const starterQuestions = [
  "Is everything working fine?",
  "What is the current BTCUSDT trend?",
  "Show the latest 5 alerts",
];

export const questionGroups = [
  ["Live monitoring", [
    "Is kline ingestion running?",
    "Are all eight features updating?",
    "Which workers are stopped?",
    "Is the price ticker live?",
    "Is the pipeline healthy?",
    "How do I start monitoring?",
  ]],
  ["Price and market data", [
    "What is the BTC price now?",
    "How many candles have we collected?",
    "Show the last 5 candles",
    "What is a kline?",
  ]],
  ["Market features", [
    "What are my eight features?",
    "When was the last feature calculated?",
    "Show the latest feature values",
    "What is relative volume?",
    "Show my latest volume imbalance",
    "What does volatility mean?",
  ]],
  ["Anomalies and incidents", [
    "Is anomaly detection running?",
    "Show the latest anomaly score",
    "Why haven’t I received any alerts?",
    "How does my anomaly detector work?",
    "Show the last 3 incidents",
  ]],
  ["Trends and forecasts", [
    "Is my prediction model working?",
    "What is the next 5 minute trend?",
    "What will the trend be in 15 minutes?",
    "How long has this trend lasted?",
    "Is the current trend weakening?",
    "What is the difference between trend continuation and direction?",
    "How accurate have recent direction forecasts been?",
    "Show the last five completed trends.",
  ]],
  ["About PulseRisk", [
    "What is PulseRisk?",
    "What models does PulseRisk use?",
    "What can you do?",
  ]],
];
