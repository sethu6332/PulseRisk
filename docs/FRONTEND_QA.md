# PulseRisk frontend QA · 14 December 2026

**Follow-up — all seven findings addressed.** All 37 frontend tests passed.
Lint, the production build and whitespace checks passed. The build still
warns about the size of the lazy-loaded Plotly bundle.

| Finding | Change and verification |
| --- | --- |
| Conversation selection | Ignore stale loads and disable sending after a failed switch. Switching chats clears drafts. Minimizing preserves them. |
| Anomaly totals | Match scores to loaded candle closes. WebKit showed 3,208 points for 3,208 counted scores. Each series still loads up to 20,000 records. |
| Feature history | Clear stale window data and keep cards mounted during metric changes. All four windows and eight cards passed in preview. |
| Preview requests | Use the same-origin API proxy by default. Market reads returned HTTP 200 on port 4173. VITE_API_BASE_URL remains available. |
| Streaming | Handle split frames and CRLF. Flag responses interrupted before completion. |
| Failed reads | Suppress misleading empty states when a request fails. |
| Popup overlap | Worker controls remained reachable with chat open at 320×568, 390×844 and 1024×768. |

The WebKit checks used local market reads and simulated chat, incident and
worker actions. They did not exercise the live AI provider or change worker
state. The 30 workflow checks passed in development and preview.

The remainder records the original QA pass before fixes.

## Run summary

| Check | Result |
| --- | --- |
| Node 26.14.0, npm dependency tree | Top-level dependencies resolved |
| Frontend automated tests | 28 passed, including 14 new dashboard API tests |
| ESLint and Git whitespace checks | Passed |
| Vite production build | Passed with a 4,678.20 kB minified lazy chart chunk, 1,434.29 kB gzip |
| Python backend including API contracts | 401 passed on disposable PostgreSQL 18 after migrations |
| WebKit with live read-only market requests on port 5173 | Overview, chart rendering, eight feature selections, all four feature periods, monitoring status, anomaly timeline range controls and observation focus worked |
| WebKit simulated workflow checks | 27 passed and 3 failed out of 30 on each of development and preview builds. Additional failure and layout checks are detailed below. |
| Production preview on port 4173 | Direct market reads failed. A test-only same-origin comparison succeeded. |

The browser used a nonpersistent macOS WebKit view. Tested viewport sizes
were 1440×900, 1280×720, 1024×768, 390×844 and 320×568. These checks used
DOM dimensions, rendered text, chart traces and interaction targets.
They do not cover physical touch devices, software keyboards, Chromium,
Firefox or a full accessibility audit.

Browser tests mocked conversation history, SSE, incident lists, all POST
requests, and failure scenarios. Actual Groq responses and live trading
alerts were outside this test. The live workers were left running. The
incident list uses a GET that reconciles records in the backend, so the
browser did not call it on the live database. Backend tests used a separate
database. No temporary preview server is needed after testing.

## Findings in priority order

### 1. High — Conversation selection can disagree with displayed messages

In frontend/src/pages/AssistantPage.jsx, openConversation changes the
conversation ID before the request finishes. Delay A's history by 850 ms,
select B after 150 ms and return B first. The B header remains selected
but A's late messages replace B's transcript. Separately, load B correctly
and fail A with HTTP 503. B stays visible under A and the composer allows
sending to A. Draft text also follows a switch to another conversation.
These scenarios involved two conversations belonging to the same simulated
browser session. They do not establish a cross-user data leak.

Accept when only the last requested thread can update the screen, failed
loads cannot combine an old transcript with a new recipient, and draft
text is cleared or retained by conversation ID. Test slow responses, errors,
rapid switching and creating a new chat while a load is pending.

### 2. High — Anomaly history totals exceed plotted observations

In Anomaly Monitor choose All available history. In the browser the card
counted 8,699 scores and Plotly contained 3,208 non-null score points.
A subsequent read-only database check counted 8,700 scores, 3,208 matching
the latest 20,000 finalized candles and 5,492 older than that candle range.
There were zero unmatched scores within the range at that check. Counts
change as live observations arrive.

DashboardPages.jsx independently requests up to 20,000 candles and 20,000
scores. MarketChart.jsx maps scores only onto candle timestamps. The card,
peak and ranked list use the entire score response. Use a common interval
for all displays or load earlier candles as needed. Clearly disclose any
truncation. Test sparse scores against a longer candle history.

### 3. High — Failed window changes can relabel old feature counts

Load Features at 24h and delay the 7d response, then return HTTP 503.
The old count immediately displays the 7d label and retains it after failure.
The history table checks the response window but the feature cards do not.
In DashboardPages.jsx show counts only for the returned window or retain
the old window label with a stale-data indicator. Check pending and failed
requests as well as successful switching.

### 4. High — Market reads fail in the default production preview

Run npm run preview on localhost:4173. Overview and candles failed in
WebKit. The market client in frontend/src/services/api.js defaults to port
8000. FastAPI allows the 5173 origin but did not return an allow-origin
header for 4173. Both Vite servers returned HTTP 200 through /api.
A browser-only override using relative paths restored Features, Overview
and its 180-candle chart on preview. Prefer a single same-origin proxy
contract for market, monitoring and assistant requests unless a separate
API origin is explicitly configured. Check the intended deployment separately.

### 5. Medium — Incomplete assistant responses can look finished

Deliver an SSE token and close the stream without a complete event.
AssistantPage.jsx displays the partial text without an interruption warning.
A second fixture with CRLF event separators produced “No response returned.”
The page splits on LF-only boundaries before calling the line parser.
Normal LF streams split across network chunks, evidence rendering and
explicit error events worked. Flag premature EOF and support both delimiters.

### 6. Medium — Failed reads also show empty-state claims

Return HTTP 503 for Features or Investigation on initial load. Each view
shows an error alongside text claiming there are no records. Show the
empty result only after a successful response. For retained data, show the
last successful refresh and mark it stale. Monitoring correctly disabled
controls during an outage and recovered on the next successful poll.

### 7. Medium — Popup can cover worker controls

With the popup open, the center of every worker button was underneath
the popup after scrolling at 1024×768 and 390×844. At 1280×720 all four
were reachable after scrolling. Minimizing chat restored access at all
three sizes. Consider docking the popup or reserving room on narrower
screens. No horizontal page overflow appeared on the tested dashboard
pages after minimizing. The expanded composer remained visible when
scrolling 60 simulated messages. Desktop alignment with Investigation was
within one pixel at 1024 and 1280 widths.

## Additional working flows

- Overview polling refreshed and previous page requests stopped after navigation.
- Timeline windows 6h, 24h, 3d, 7d and all rendered ordered timestamps.
- Simulated worker controls started and stopped each of four workers,
  started all, resumed missing workers and displayed upstream warnings.
- Alert filters, acknowledgement, conflict handling, resolution and refresh worked.
- Linked and unlinked investigation states, simulated report rendering,
  incomplete-evidence warnings and a missing context response worked.
- Minimizing, expanding and restoring chat preserved the draft within one
  conversation and returned to the preceding dashboard page.

## Repeatable checks

From the frontend directory run the following commands.

```sh
npm ls --depth=0
npm test
npm run lint
npm run build
```

The new tests in frontend/tests/dashboard_api.test.js use mocked fetch.
The WebKit checks were separate exploratory runs. The 28 Node tests do
not exercise browser interaction. For a backend rerun, use an isolated
PostgreSQL instance, point the POSTGRES variables at it, run Alembic
upgrade head and then run the project pytest suite.
