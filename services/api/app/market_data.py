import asyncio
import json
from typing import Any

import websockets

DERIV_WS = "wss://ws.derivws.com/websockets/v3"

TIMEFRAMES: dict[str, int] = {
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
}

# Deriv symbol codes for the initial requested synthetic indices.
SYMBOLS = {
    "V10": "R_10",
    "V10 1S": "1HZ10V",
    "V25": "R_25",
    "V100": "R_100",
    "V100S": "1HZ100V",
}

class MarketDataError(RuntimeError):
    pass

async def _request(payload: dict[str, Any], app_id: str) -> dict[str, Any]:
    uri = f"{DERIV_WS}?app_id={app_id}"
    try:
        async with websockets.connect(uri, open_timeout=12, close_timeout=5) as ws:
            await ws.send(json.dumps(payload))
            raw = await asyncio.wait_for(ws.recv(), timeout=20)
            response = json.loads(raw)
    except Exception as exc:
        raise MarketDataError(f"Deriv market-data connection failed: {exc}") from exc
    if response.get("error"):
        raise MarketDataError(response["error"].get("message", "Deriv returned an error"))
    return response

async def get_candles(symbol_key: str, timeframe: str, count: int, app_id: str) -> list[dict[str, float | int]]:
    if not app_id:
        raise MarketDataError("DERIV_APP_ID is not configured on the API server.")
    if symbol_key not in SYMBOLS:
        raise ValueError(f"Unsupported symbol. Choose one of: {', '.join(SYMBOLS)}")
    if timeframe not in TIMEFRAMES:
        raise ValueError(f"Unsupported timeframe. Choose one of: {', '.join(TIMEFRAMES)}")
    response = await _request({
        "ticks_history": SYMBOLS[symbol_key],
        "adjust_start_time": 1,
        "count": max(50, min(count, 500)),
        "end": "latest",
        "granularity": TIMEFRAMES[timeframe],
        "style": "candles",
    }, app_id)
    candles = response.get("candles")
    if not isinstance(candles, list):
        raise MarketDataError("Deriv did not return candle history.")
    return [
        {
            "time": int(c["epoch"]),
            "open": float(c["open"]),
            "high": float(c["high"]),
            "low": float(c["low"]),
            "close": float(c["close"]),
        }
        for c in candles
    ]
