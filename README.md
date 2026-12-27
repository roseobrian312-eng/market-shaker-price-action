# Market Shaker Price Action AI

A standalone, read-only Deriv synthetic-index research terminal using TradingView Lightweight Charts™, a persistent Python market monitor, and optional OpenAI review.

## What works in v0.2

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
