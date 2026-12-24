import test from "node:test";
import assert from "node:assert/strict";
import { directionPercentages } from "../src/services/direction.js";

test("direction columns sum to exactly 1000 tenths, including ties", () => {
  for (const [a,b,c] of [[1/3,1/3,1/3],[.00042,.9991,.00048],[.0009,.5026,.4965],[0,1,0]]) {
    const shown = directionPercentages({DOWNTREND:a,SIDEWAYS:b,UPTREND:c});
    assert.equal(Object.values(shown).reduce((sum,s)=>sum+Math.round(parseFloat(s)*10),0),1000);
    assert.ok(Math.abs(parseFloat(shown.UPTREND) - 100*c)<0.1);
  }
  assert.throws(()=>directionPercentages({}));
});
