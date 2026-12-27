# Market Shaker Price Action AI

A standalone, invalidation-first market analysis platform for Deriv synthetic indices.

## Product principles
- D1 → H4 → H1 → M30 → M15 top-down workflow.
- Price action first; no indicator-led signals.
- Separate deterministic market calculations from OpenAI interpretation.
- A setup is never "confirmed" until explicit entry conditions are met.
- Every thesis has a structural invalidation condition and an immutable history.
- No order execution in the initial releases.

## Architecture
- `apps/web`: Next.js dashboard and chart workspace.
- `services/api`: FastAPI service for market data and future analysis orchestration.
- Deriv WebSocket market data is accessed server-side. Configure `DERIV_APP_ID`.
- OpenAI credentials will be server-side only and are not needed for the market-terminal milestone.

## Current milestone
Milestone 1: establish the application foundation and market terminal. The backend exposes health and candle-history endpoints. The frontend requests candles and renders a chart. Live streaming, persistent monitoring, screenshot analysis, the price-action engine and OpenAI reasoning are subsequent milestones and must be tested before being described as production-ready.

## Local development

### API
```bash
cd services/api
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS/Linux: source .venv/bin/activate
pip install -e .
copy .env.example .env  # Windows
# cp .env.example .env  # macOS/Linux
uvicorn app.main:app --reload --port 8000
```

Set `DERIV_APP_ID` in `services/api/.env`. Obtain an application ID from Deriv's developer portal.

### Web
```bash
cd apps/web
npm install
npm run dev
```

Set `NEXT_PUBLIC_API_URL=http://localhost:8000` in `apps/web/.env.local`.

## Initial supported instruments
V10, V10 1S, V25, V100, V100S. Confirm exact active-symbol identifiers against Deriv's `active_symbols` response; identifiers can vary by account/product availability.

## Safety and correctness
This is research/analysis software, not financial advice or an execution system. Market data may be delayed, unavailable or inconsistent. No setup should be treated as reliable until replay/backtesting and forward testing are complete. Never put API secrets in browser code or commit them to Git.
