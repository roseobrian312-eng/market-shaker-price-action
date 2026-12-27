import time

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.market_data import MarketDataError, SYMBOLS, TIMEFRAMES, get_candles
from app.structure import analyse_structure

app = FastAPI(title="Market Shaker Price Action API", version="0.1.0")
origins = [origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET"],
    allow_headers=["*"],
)

@app.get("/health")
async def health():
    return {"status": "ok", "service": "market-shaker-price-action-api"}

@app.get("/api/markets")
async def markets():
    return {
        "markets": [{"key": key, "symbol": code} for key, code in SYMBOLS.items()],
        "timeframes": list(TIMEFRAMES),
    }

@app.get("/api/candles")
async def candles(
    symbol: str = Query("V25"),
    timeframe: str = Query("M15"),
    count: int = Query(300, ge=50, le=500),
):
    try:
        data = await get_candles(symbol, timeframe, count)
        return {"symbol": symbol, "timeframe": timeframe, "candles": data}
    except (MarketDataError, ValueError) as exc:
        raise HTTPException(status_code=503 if isinstance(exc, MarketDataError) else 400, detail=str(exc)) from exc

@app.get("/api/structure")
async def structure(
    symbol: str = Query("V25"),
    timeframe: str = Query("M15"),
    count: int = Query(300, ge=50, le=500),
):
    try:
        data = await get_candles(symbol, timeframe, count)
        result = analyse_structure(data, TIMEFRAMES[timeframe], int(time.time()))
        return {"symbol": symbol, "timeframe": timeframe, **result}
    except (MarketDataError, ValueError) as exc:
        raise HTTPException(status_code=503 if isinstance(exc, MarketDataError) else 400, detail=str(exc)) from exc
