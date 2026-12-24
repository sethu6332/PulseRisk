// Allocate leftover tenths to the largest remainders to display exactly 100.0%.
export function directionPercentages(probabilities) {
  const states = ["DOWNTREND", "SIDEWAYS", "UPTREND"];
  const tenths = states.map(state => probabilities[state] * 1000);
  if (!tenths.every(n => Number.isFinite(n) && n >= 0) ||
      Math.abs(tenths.reduce((a,b) => a+b,0) - 1000) > 0.00001) {
    throw new Error("Invalid probability distribution");
  }
  const units = tenths.map(Math.floor);
  const order = [0,1,2].sort((a,b) => (tenths[b]-units[b]) - (tenths[a]-units[a]));
  const left = 1000 - units.reduce((a,b) => a+b,0);
  for (const i of order.slice(0,left)) units[i]++;
  return Object.fromEntries(states.map((state,i) => [state,(units[i]/10).toFixed(1)+"%"]));
}
