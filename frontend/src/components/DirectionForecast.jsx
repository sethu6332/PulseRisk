import { directionPercentages } from "../services/direction";

const states = ["UPTREND", "DOWNTREND", "SIDEWAYS"];
const titles = { UPTREND: "Uptrend", DOWNTREND: "Downtrend", SIDEWAYS: "Sideways" };
const stamp = value => new Date(value).toLocaleString();

function Score({ live, replay }) {
  const item = live.count ? live : replay;
  if (!item.count) return <span>{item.minutes} min · Awaiting outcomes</span>;
  return <span>{item.minutes} min · <b>{(100 * item.correct / item.count).toFixed(1)}%</b>
    {" "}({item.correct}/{item.count} {live.count ? "live" : "replay"})
    {item.changes > 0 && <small>Correct on changes · {item.correct_changes}/{item.changes}</small>}
  </span>;
}

function Outcome({ item }) {
  return <span>
    {titles[item.predicted]} → <b className={item.actual}>{titles[item.actual] ?? "Pending"}</b>
  </span>;
}

export function DirectionForecast({ state }) {
  const { data, loading, error } = state;
  const forecast = data?.forecast;
  const horizons = forecast?.horizons.map(h => ({...h, display: directionPercentages(h.probabilities)}));
  const message = error || (loading ? "Loading direction forecasts…" :
    data?.status === "stale" ? "Feed is stale. Current forecasts are hidden." :
    data?.status === "unavailable" ? "Waiting for a forecast at the latest close." :
    "Waiting for finalized candles and a confirmed market state.");
  return <section className="panel direction-panel" aria-label="Market Direction Forecast">
    <div className="section-heading">
      <div>
        <div className="section-eyebrow">BTCUSDT · FUTURE STATE</div>
        <h2>Market Direction Forecast</h2>
        <p>These probabilities describe the state at each future close, even when the market is sideways.
          Continuation above requires the same trend to hold without interruption.</p>
      </div>
      {forecast && <span className="subtle-tag">{forecast.replay ? "REPLAY" : "FORECAST"} · {stamp(forecast.as_of)}</span>}
    </div>
    {forecast ? <table className="direction-table">
      <thead><tr><th>Market state</th>{horizons.map(h =>
        <th key={h.minutes}>{h.minutes} minutes</th>)}</tr></thead>
      <tbody>{states.map(side => <tr key={side}>
        <th scope="row" className={side}>{titles[side]}</th>
        {horizons.map(h => <td key={h.minutes}>
          <div className="direction-prob"><div className="direction-track" aria-hidden="true">
            <i className={side} style={{width:h.display[side]}} />
          </div><span>{h.display[side]}</span></div>
        </td>)}
      </tr>)}</tbody>
      <tfoot><tr><th>Most probable</th>{horizons.map(h =>
        <td key={h.minutes} className={h.predicted}>{titles[h.predicted]}</td>)}</tr></tfoot>
    </table> : <p className="direction-note" role="status">{message}</p>}
    {data && <div className="direction-scores">
      <strong>Recent accuracy<small>Up to 100 settled forecasts per horizon</small></strong>
      {data.live.map((live,i) => <Score key={live.minutes} live={live} replay={data.replay[i]} />)}
    </div>}
    {data?.history.length > 0 && <details className="direction-history">
      <summary>Forecasts and actual outcomes</summary>
      <p>Forecast → observed state at the target close. Live and replay scores are kept separate.</p>
      <div className="table-wrap"><table className="data-table">
        <thead><tr><th>Forecast time · local</th><th>Source</th><th>5 minutes</th><th>15 minutes</th></tr></thead>
        <tbody>{data.history.map(row => <tr key={row.as_of}>
          <td>{stamp(row.as_of)}</td><td>{row.replay ? "Replay" : "Live"}</td>
          {row.horizons.map(h => <td key={h.minutes}><Outcome item={h} /></td>)}
        </tr>)}</tbody>
      </table></div>
    </details>}
  </section>;
}
