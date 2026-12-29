# Market Shaker Price Action AI

A standalone, read-only Deriv synthetic-index research terminal using TradingView Lightweight Charts™, a persistent Python market monitor, and optional OpenAI review.

## APA-inspired v3

User selected LowKeyFX's APA and all available standard and 1-second Volatility indices.
The server discovers them from Deriv's public active-symbol catalog at startup; it does not
guess that MT5-only symbols are available from this feed. The initial verified catalog
contains 13 markets. Legacy journal and legacy direction heuristics are preserved separately.

This is our **provisional, independently implemented** interpretation, not an authenticated
copy of LowKeyFX's private rules or proof of performance. References: [creator's public overview](https://lowkeyfx.com/apa-strategy)
and a [third-party description of structural models](https://www.studocu.com/row/document/european-university-in-ankara-regional-representative/management-info-systems/lowkeyfx-apa-strategy-claude-knowledge-base-reference-guide/182851439).
The rule proxies use closed D1/H4/H1/M30 context, body and wick anchors at confirmed structures,
a second-last pre-reversal pivot, latest continuation pivot, role reversal and nearby deeper
adjacent structure. M15 closed reaction and directional displacement are separate from a
hypothetical retest. Exact early reversal/Invalidation X rules need verified instruction/examples.
The displayed plan uses the body retest boundary for a hypothetical entry, actual structural edge
(plus one verified quote increment when available) for a hypothetical SL, and one or two unbroken
opposing H1/H4/D1 levels for TP. If none exist, no plan is fabricated. Ratio is to TP1, not net
performance after execution costs. Signals aren't orders or fills. No backtest or accuracy claim.

The live monitor follows every discovered market; AI selects exact candidate IDs, not numeric prices.
Automatic AI reviews rotate by oldest review, max 18 attempts per UTC day under the existing
20-attempt shared cap (two left for manual review). Structure-derived overlays are labeled
when no current AI selection is available. Screenshot-only vision remains separate.

## Prior v0.2 features

- Live public Deriv tick subscriptions for V10, V10 1S, V25, V100 and V100S; five simultaneous timeframe histories per instrument (D1, H4, H1, M30, M15).
- The API process runs the monitor even with no browser connected. History refreshes at candle boundaries and periodically, and tick failures reconnect with backoff. Candles are fetched from Deriv; no guessed closed candles.
- Responsive chart with swing highs/lows, BOS, CHoCH, liquidity sweeps and research entry/target/invalidation lines.
- SQLite append-only setup transitions; invalidated/expired setup IDs cannot reopen. Historical triggers encountered on startup do not count as newly observed confirmations.
- Optional server-side OpenAI structured review of a numerical market snapshot or up to five uploaded chart screenshots. The model cannot change the deterministic state or execute trades. Automatic review is opt-in, only on a new developing/confirmed event, with persistent request-count limits. Manual reviews require a private access code.

## Methodology v1 (provisional)

The user specified top-down D1 → H4 → H1 → M30 → M15, strict price action, invalidation-first. The initial implementation makes additional **unapproved research assumptions**: strict 3-left/3-right causal pivots, close-only structure breaks, matching D1/H4/H1 direction, recent M30 liquidity sweep followed by a fresh M15 break with displacement (body ≥ 1.5× median prior body, ≥ 60% of range), close at/beyond the M30 extreme for invalidation, potential target from a previously confirmed H1 swing. No indicators. If data is incomplete or context conflicts, wait. Research confirmation is a timestamped observation, not a fill or a demonstrated edge. Target levels are contextual; target outcomes, spread/slippage, historical replay, and out-of-sample validation are not implemented yet. The engine does not infer a trader's judgment or guarantee correctness. A restart/outage can miss market events; recoveries are not full tick-history reconstruction.

## Run locally

Python 3.11+ and Node 22+ recommended.

```bash
cd services/api
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS/Linux: source .venv/bin/activate
pip install -e .
# Copy .env.example to .env (optional for public feed)
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a second terminal:

```bash
cd apps/web
npm ci
npm run dev
```

Open http://localhost:3000. Wait for all market histories to load. No Deriv OAuth app, ID, token or account login is needed. Inspect /health on port 8000; a healthy server process is not the same as a healthy market feed.

## OpenAI (optional)

Set these ONLY in the backend private environment (never GitHub or browser code):

- OPENAI_API_KEY: from your billed API project.
- OPENAI_MODEL: defaults to gpt-4.1-mini; choose a model supporting image inputs and structured output.
- ANALYSIS_ACCESS_CODE: choose a strong private secret for manual paid review.
- AI_AUTO_ENABLED: false by default; set true to enable automatic event review.
- AI_DAILY_LIMIT: default 20 attempts per UTC day, shared by manual and automatic reviews. Attempts count even on failures. A count cap is not a precise dollar cap; configure API project budget/alerts separately.

Manual screenshot review sends screenshots to OpenAI; do not include account credentials or personal information. Manual screenshots do not create entries or persistent trade state. Automatic reviews are saved against the original setup event. OpenAI API usage is separate from ChatGPT Plus.

## Hosting

Use an always-on Python service (e.g. a paid Render web service) with ONE worker and persistent disk. Root directory: services/api. Build command: pip install -e . ; start command: uvicorn app.main:app --host 0.0.0.0 --port $PORT . Set DATABASE_PATH to a file on the mounted persistent volume and CORS_ORIGINS to the exact HTTPS frontend origin. Do not use sleeping/free or request-only serverless hosting for 24/7 monitoring. Use an access-protected deployment if you don't want your read-only research/journal public. The manual AI endpoint independently requires its access code.

Frontend: Vercel project with root directory apps/web. Set NEXT_PUBLIC_API_URL to the backend HTTPS URL before building. A responsive web app is implemented; home-screen PWA installation and push alerts are not implemented yet. Hosting has not been provisioned by this commit.

## Tests

```bash
cd services/api
python -m unittest discover -s tests -p 'test_research.py' -v
cd ../../apps/web
npm ci
npm run lint
npm run build
```

Verify the provider's availability and data freshness from the deployed environment. Automated live checks are not a strategy backtest. No automatic order execution, credentials for trading, or claims of profitable performance.

Market data: Deriv public WebSocket. Charts: TradingView Lightweight Charts™ (https://www.tradingview.com/).


## Tracked APA setups and replay (apa-r-v1)

- The structure-derived map and the tracked signal engine use a rolling 299-closed-candle window for each of D1, H4, H1, M30, M15. AI overlays remain advisory; the reproducible default zone plus D1/H4 directional bias and a newly closed M15 displacement/retest trigger are used for tracked entries. It is an explicit APA-inspired proxy, not the verified LowKeyFX curriculum.
- A signal freezes its zone, entry, structural stop and targets at confirmation. It is **Ready** until a later completed M15 candle touches the planned retest, then **Active** (simulated fill). Pending setups expire after 24 M15 candles or if the objective is reached unfilled, and invalidation before entry is not a loss. A gap in observed candles makes the outcome unresolved. One open/pending setup per market. Tracked outcomes persist in SQLite and are visible in Setup journal.
- TP1 is 1R, TP2 is 2R, etc. Full increments stop at the nearest opposing untouched H4 objective (D1/H1 fallback), rounded conservatively to quote precision. A fractional remainder is not a target. Max 30 targets to bound unwieldy plans. An objective below 1R produces no complete plan.
- Historical replay: select one market and trailing 7/30 days, run with the private access code. History is fetched from public Deriv candles with warm-up and validated for gaps. Replay passes only closed, then-visible candles into the same signal and outcome functions. It does not reconstruct discretionary prior AI selections or future price events. Backtests are single-flight, bounded, in-memory cached for one hour; a server restart discards replay cache.
- Simulated position assumes equal size across targets, original SL remains for unclosed portions, stops win ambiguous intrabar events, targets on entry candle are not credited. Net R is the average of target R and remaining stop R. Closed net-positive / net-negative / flat outcomes count as wins / losses / break-even; unfilled, active and unresolved outcomes are separate and excluded from win rate. Account simulation applies risk to current closed equity per setup and excludes commissions, spreads, slippage, lot restrictions, margin and open P/L. These are hypothetical research results only.
- Telegram box copies an individual number or a rich/plain signal. Formatting support depends on Telegram client. Native copy buttons require a bot-sent inline keyboard; the app produces the Bot API payload but does not send anything or need a bot token.

## V2 experimental structural-retest research (2026-12-28)

The public [LowKeyFX APA overview](https://lowkeyfx.com/apa-strategy) describes
filtering real vs fake structures with two timeframes. It does not specify a
complete mechanical entry/exit recipe. V2 is a separate, **unverified research
interpretation**, not the exact LowKeyFX system. The user requested the public
methodology with unverified rules labeled. No model is promoted based on the
observed win rate.

- D1, H4 and H1 must align. Reject generic structural zones; use a specific
  invalidation, new/hidden invalidation, or break/retest anchor.
- Require directional M30 rejection of that zone using a completed candle,
  then a fresh completed M15 displacement through a confirmed swing.
- Enter only on a subsequent retest of the actual broken M15 price; stop beyond
  the full rejection extreme plus a tick; require at least 2 complete R before
  the selected opposing structure objective. Exact thresholds/anchor selection
  are our research hypotheses, not authenticated LowKeyFX rules.
- The V1 baseline remains the default display. V2 paper test has its own
  market badges, live chart, confirmations, frozen entry/SL/TPs, and SQLite
  journal. Both track in parallel. No orders are placed.
- Replay allows equal-allocation 1R target ladder, full exit at 2R/3R/4R
  where structure permits, or equal ladder with break-even after TP1 on a
  later completed candle. Compare using the same historical window; live
  journals retain ladder management. Missing bars invalidate the outcome;
  stop wins ambiguous candles and the fill candle receives no target credit.

### Initial historical diagnostic (not a performance claim)

Real Deriv OHLC data; V10, V25, V75 and V50S; two non-overlapping 30-day
windows, ending 2026-11-28 16:45 UTC and 2026-12-28 16:45 UTC.
Aggregate closed trades across the four independently simulated markets:

| Model / policy | Earlier closed | Earlier wins | Earlier net R | Recent closed | Recent wins | Recent net R |
|---|---:|---:|---:|---:|---:|---:|
| V1 ladder | 16 | 3 | -1.98 | 30 | 3 | -21.01 |
| V2 ladder | 8 | 2 | -3.00 | 14 | 1 | -10.37 |
| V2 fixed 2R | 10 | 3 | -1.00 | 14 | 2 | -8.00 |

No tested entry/exit policy was profitable in aggregate in both windows.
Samples are small and do not cover all available markets. Gross results omit
spread, fees, slippage, margin, and lot-size constraints. Realized net R
reflects the selected exit policy rather than simply touching TP1. Neither
V1 nor V2 is validated for trading. The research modes should remain paper
tracking until rule fidelity and independent validation improve.

## V3 — independent advanced price-action paper research

V3 remains available as a separate **display/research** mode. V1 and V2 remain selectable and keep their original journals and replay rules. This is an independent mechanical interpretation of advanced price action, not LowKeyFX's verified proprietary method and not a signal service proven to be profitable.

- **External structure:** closed D1 and H4 swings (4-left/4-right pivots) and H1/M30 swings (3-left/3-right); a closed break promotes the actual intervening protected high/low. A minor countertrend break or wick-only excursion does not flip the external trend. D1 supplies context, H4 determines the external direction, and a counter-D1 H4 setup needs H1 external agreement.
- **Sweep/reclaim model:** first sweep and close back through a known, unconsumed H1/M30 swing within the favorable half of the H4 protected dealing range. Within four M15 candles, require a directional close breaking a 2-left/2-right internal pivot known *before* the sweep. Enter only on a later retest of that exact internal level (expires after eight M15 bars or if TP1 trades without a retest).
- **External break/retest model:** the first M15 retest and directional rejection of a confirmed external H1/M30 broken level in the H4 direction. Do not require a second retest of the higher-frame level. Estimate entry at the confirmation close; the paper fill uses the actual next M15 open once that candle is complete. Freeze stop beyond the first rejection wick and recalculate the R ladder at the actual open; cancel if risk or structural target room no longer qualifies. No backdated live entries.
- Both routes require a directional close with body at least half the candle range, stop beyond the actual sweep/rejection extreme (one verified tick if available), and at least 2R room to the first still-untouched opposing H1/H4/D1 swing. Targets are full 1R increments up to the structural ceiling (nearest H4 objective, D1/H1 fallback). Chart displays protected levels, liquidity and actual entry markers; Telegram copy explicitly says paper research, with estimated next-open price until filled. No order execution.
- Backtest permits the third preceding 7/30-day window. Every model has its own persistent paper journal, and all five existing exit policies remain selectable. Live paper management retains the original equal allocation ladder. Replay is OHLC-only, conservative stop first and no TP credit on the entry candle. Outcomes omit costs, spreads, slippage, volume constraints and margin. Recent, preceding and third periods are evaluated independently; the oldest window can have shorter daily warm-up if historical availability is limited.
- Rule design was revised during diagnostic testing to distinguish a sweep from a confirmed breakout retest. Do not interpret any tested windows as a pristine final out-of-sample validation, or promote using a small sample. Further forward paper tracking is required.

## V4 — liquidity sweep and lower-timeframe confirmation (paper research)

Default **display** is V4-A. V1–V3 retain their own rules and journals. The
V4 variants implement the user's sweep-first workflow with provisional, fully
specified mechanics; they are not certified LowKeyFX rules or order-book data.

- D1/H4 external context and H1/M30/D1/H4 confirmed swing liquidity are
  derived from completed candles. Both sides may be watched; higher-timeframe
  bias labels continuation/countertrend rather than blocking all reversals.
  The levels are OHLC liquidity proxies, not known stop orders. An earlier
  breach consumes a level; no reuse of previously swept liquidity.
- A first wick breach of a known pool must reclaim the level on a closed M5
  candle within three M5 bars. A subsequent close back outside the pool or a
  new sweep extreme invalidates that observation. Within 12 M5 bars of the
  first breach, price must close directionally through a 2-left/2-right M5
  internal pivot already confirmed **before** the sweep (body at least half
  the candle range). The first crossing is used, never a later recross.
- V4-A: next M5 open after confirmation. V4-B: first retest of the broken
  M5 level. V4-C: three-candle M5 imbalance on confirmation; midpoint retest.
  B/C expire after six M5 bars or TP1 before fill. V4-D: first M1 touch of
  the broken M5 level within 30 minutes of M5 confirmation must reject in
  the setup direction; fill at the next M1 open. B/C/D are backtest-only
  hypotheses; live research tracks A, using the existing equal-allocation
  target ladder and independent SQLite journal.
- Stop beyond the sweep extreme (one verified quote increment when available),
  at least two complete R before the nearest still-untouched opposing
  H1/H4/D1 swing; ladder to the H4 objective, D1/H1 fallback. Freeze objective
  at confirmation; next-open fill uses actual candle open and revalidates
  risk/room. Entry outcome is only recognized after the fill candle closes,
  never backdated from an unfinished candle. No automatic order execution.
- Exact M5/M1 chart markers, M5 sweep/shift and actual simulated entry, separate
  market statuses, Telegram copy and outcome chart. M1/M5 data failures are
  independent of legacy engine health; M5 is mandatory for V4 live.
- Replay preserves the selected execution interval (M5 A/B/C, M1 D, M15 V1–V3)
  and only uses then-closed frames. Costs, slippage, spread, lot sizes and
  margin remain excluded. A stop takes priority in ambiguous OHLC candles,
  and no target credit is allowed on the entry candle. Research only.

### Fixed historical V4 diagnostic

The Backtest panel includes a separate frozen historical audit (all 13
advertised Volatility indices, ending 2026-12-28 at 19:15 UTC). The 7-day
window covers all four variants; the 30-day window covers V4-A/B/C and
V1–V3. V4-D's 30-day replay is available on demand per market, but was not
part of this audit. Data uses Deriv public OHLC, 299 closed candles of warm-up
per frame and continuity checks. The seven-day window overlaps the last
seven days of the 30-day window. Both ladder and fixed-2R policies were
chosen before the runs; no transaction costs are included. Each market is
simulated independently with one open/pending setup at any time.
See `apps/web/app/v4-audit.json` for per-market counts, gross R and summary.
Do not treat the audit as out-of-sample validation, a recommendation, or
a portfolio equity curve. No model was promoted to live trading.

### V4.1 — selective liquidity (paper research)

V4.1 is a separate, independent hypothesis; V4-A/B/C/D remain unchanged for
comparison. H4 external protected structure establishes direction; if counter to
D1, H1 must agree. A higher-frame pivot is not enough by itself. A pool qualifies
only after confirmed external prominence with departure (12-bar lookback,
1.5× median recent candle range), structural-breaking displacement, or a
confirmed near-equal high/low cluster (0.2× median range). Strength must be known
before the first sweep. For a bullish context, watch a strong unswept low and
target a strong high; reverse for a bearish context. The nearest strong
H1/H4/D1 directional target caps the 1R ladder; at least 2R is required.
M30 can supply a sweep pool but not the major target.

The M5 sweep must reclaim within three closed bars, then close through a known
pre-sweep internal structure pivot with displacement. The first retest of that
level is a conditional paper entry; expires after six M5 bars or cancels if
TP1 is touched before fill. Stop is one verified increment outside the sweep
extreme. Confirmation is amber; the actual simulated fill has a buy/sell
arrow at the fill candle. The live journal is separate from legacy versions.

Past entries displays all 26 simulated fills across the 13 markets from the
fixed 30-day OHLC audit (same end as V4-B). Historical chart snippets contain
actual completed candles, not synthetic examples, and are not live signals.
The backtest panel can replay other windows using the same engine. Audit
results exclude spreads, slippage, fees and account constraints, and the
smaller sample is not validation of profitability or LowKeyFX's exact rules.

### V4.2 — Internal liquidity (expanded paper research)

H4 protected external direction remains the anchor. D1 and H1 are contextual,
not hard alignment gates. M30/M15 internal pools must be confirmed local
extremes with meaningful departure or near-equal extremes, belong to the
current intact H4 leg, and be fresh. Only the nearest meaningful sweep watch
and nearest strong directional H1/H4/D1 target are shown. The visual
progression is watch → sweep/reclaim → closed M5 shift → retest → simulated
fill. A blocked shift or unavailable structural target is not an entry.
The sweep/shift window is up to two hours, the retest window one hour.
Minimum clearance is 2R. Stop and target lifecycle is unchanged.
V4.1 remains independently journaled. V4.2-A additionally allows M5
internal sweep pools and is available for historical comparison only;
it was materially worse in the same-window audit. V4.2 excludes those M5
pools; M5 remains the confirmation timeframe. The narrower model was
selected after observing the expanded test; reused-window results are
exploratory and do not establish a profitable edge. Both models use paper
entries only. Past entries shows up to eight most recent filled audit
samples per market (bounded for download size; total shown), selected by time
rather than results. Backtest supports the complete replay.


### AI chart analyst (independent, experimental)

The default AI chart analyst mode is separate from V1–V4.2. The backend creates six unannotated PNG candlestick charts (D1/H4/H1/M30/M15/M5) from complete Deriv data and sends those images plus numbered exact completed OHLC rows to the configured OpenAI vision-capable model. It chooses a direction or WAIT, structural liquidity, M5 confirmation, invalidation and target from any actual candle references rather than selecting from the legacy zone catalog. The backend verifies anchor types, timeframes, numerical ordering, available reward room, and live closed-M5 sweep/reclaim and confirmation. A conditional plan can be drawn before an entry exists; an amber arrow means observed M5 confirmation. A green/red paper-entry arrow is shown only on a subsequent M5 retest after analysis publication, with ambiguous same-bar target touches rejected. No execution or broker fills. This independent approach is not the verified LowKeyFX method and has no backtested win rate yet.

The existing persisted shared AI daily cap and private manual access code are retained. Automatic analysis now refreshes the independent AI analyst, round-robin (up to the existing quota, reserving two for manual requests). It is not an API call on every candle; price tracking between reviews is continuous, and reviews expire after six hours. Prior rule-engine backtests and modes remain separate.
