// Run against the local dashboard with Playwright and Chromium available.
// Uses an isolated browser profile and creates one ordinary chat thread.
const {chromium} = require("playwright");
const assert = require("node:assert/strict");
const cases = [
  ["get_feature_health", "Is all 8 features working?"],
  ["get_ingestion_health", "Is k line ingestion running?"],
  ["get_system_health", "Is everything working fine?"],
  ["get_system_health", "What is wrong with my system?"],
  ["get_ingestion_health", "Are we receiving live candles?"],
  ["get_pipeline_health", "Is my ML model running?"],
  ["get_product_guide", "What are my eight features?"],
  ["get_product_guide", "Explain how my anomaly detector works."],
  ["get_detector_health", "Why haven't I received any alerts?"],
  ["get_feature_health", "When was the last feature calculated?"],
  ["get_forecasting_health", "Is my prediction model working?"],
  ["get_direction", "What is the next 5 minute trend?"],
  ["get_candle_count", "How many candles have we collected?"],
  ["get_system_health", "Which worker is currently stopped?"],
  ["get_feature_health", "What about the other features?"],
  ["get_ingestion_health", "Is ingestion working?"],
  ["get_feature_health", "What about all eight features?"],
  ["get_feature_health", "Which one is delayed?"],
  ["get_feature_health", "Why?"],
  ["get_feature_health", "Show me its latest value."],
  ["get_feature_health", "Is feautre procesing runing?"],
  ["get_feature_health", "Show my latest volume imbalance"],
  ["get_feature_health", "Why?"],
  ["get_feature_health", "Show me its latest value."],
  ["get_ingestion_health", "Are klines still coming in?"],
  ["get_direction", "What will the trend be in fifteen minutes?"],

];

async function run() {
  const browser = await chromium.launch({headless:true});
  try {
    const page = await browser.newPage();
    const base = "http://localhost:5173";
    const newThread = page.waitForResponse(r =>
      r.url().endsWith("/assistant/conversations") && r.request().method() === "POST");
    await page.goto(base);
    const thread = await (await newThread).json();
    assert.equal(thread.baseline_mode, false);
    console.log("baseline_mode", thread.baseline_mode);
    await page.waitForSelector(".assistant-welcome");
    const messages = page.locator(".assistant-message--assistant");
    for (const [tool, question] of cases) {
      await page.fill("textarea", question);
      const index = await messages.count();
      await page.click(".assistant-send");
      const reply = messages.nth(index);
      await reply.locator("details").waitFor({state:"attached",timeout:12000});
      const content = await reply.locator(".assistant-message-content").innerText();
      const ref = "market:query:" + tool;
      assert.ok((await reply.locator("details").textContent()).includes(ref), question);
      const history = await (await page.request.get(
        base+"/api/assistant/conversations/"+thread.conversation_id+"/messages")).json();
      const last = history.messages.at(-1);
      assert.equal(last.route,"market",question);
      assert.ok(last.sources.some(s => s.source_ref === ref), question);
      assert.ok(content.trim() && last.content.includes(content.trim()),question);
      assert.doesNotMatch(content,/visibility into|wscat|check your logs|localhost|\/api\//i);
      if (question === "Show me its latest value." && content.includes("UTC")) {
        assert.ok(content.includes("volume_imbalance_1m") && !content.includes("log_return_1m"));
      }
      if (tool === "get_direction" && content.includes("most probable")) {
        assert.ok(content.includes(question.includes("fifteen")?"15 minutes":"In 5 minutes"));
      }
      if (question.includes("my eight features")) {
        for (const f of (await (await page.request.get(base+"/api/markets/BTCUSDT/features?limit=1")).json()).features) {
          assert.ok(content.includes(f.key),f.key);
        }
      }
      if (question.includes("stopped")) {
        const status = await (await page.request.get(base+"/api/system/status")).json();
        if (status.active_count === 4) assert.equal(content,"No workers are stopped.");
      }
      console.log(JSON.stringify({question,tool,content}));
    }
    const history = await (await page.request.get(base+"/api/assistant/conversations/"+thread.conversation_id+"/messages")).json();
    const last = history.messages.at(-1);
    assert.equal(last.sources[0].source_ref, "market:query:get_direction");
    console.log("Verified",cases.length,"turns and persisted evidence");
  } finally {
    await browser.close();
  }
}
run().catch(error=>{ console.error(error); process.exitCode=1; });
