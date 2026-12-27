"""Read-only public Deriv market data; no login or trading permissions."""
import asyncio
import json
import math
from typing import Any
import websockets

DERIV_WS = "wss://api.derivws.com/trading/v1/options/ws/public"
TIMEFRAMES = {"D1":86400,"H4":14400,"H1":3600,"M30":1800,"M15":900}
SYMBOLS = {"V10":"R_10","V10 1S":"1HZ10V","V25":"R_25","V100":"R_100","V100S":"1HZ100V"}

class MarketDataError(RuntimeError):
    pass

async def _request(payload: dict[str,Any]):
    try:
        async with websockets.connect(DERIV_WS,open_timeout=12,close_timeout=3) as ws:
            await ws.send(json.dumps({**payload,"req_id":1}))
            async with asyncio.timeout(20):
                while True:
                    response=json.loads(await ws.recv())
                    if response.get("error"):
                        raise MarketDataError(response["error"].get("message","Deriv returned an error"))
                    if response.get("req_id")==1 or response.get("msg_type") in ("candles","active_symbols"):
                        return response
    except MarketDataError:
        raise
    except Exception as exc:
        raise MarketDataError(f"Deriv public feed unavailable: {type(exc).__name__}") from exc

def normalize_candles(candles):
    if not isinstance(candles,list) or not candles:
        raise MarketDataError("No candle history returned")
    result={}
    try:
        for raw in candles:
            c={"time":int(raw["epoch"]),**{k:float(raw[k]) for k in ("open","high","low","close")}}
            if not all(math.isfinite(c[k]) and c[k]>0 for k in ("open","high","low","close")) or not c["low"]<=min(c["open"],c["close"])<=max(c["open"],c["close"])<=c["high"]:
                raise ValueError("Invalid OHLC")
            if c["time"] in result and result[c["time"]]!=c:
                raise ValueError("Conflicting duplicate candle")
            result[c["time"]]=c
    except (KeyError,ValueError,TypeError,OverflowError) as exc:
        raise MarketDataError("Malformed candle history") from exc
    return sorted(result.values(),key=lambda c:c["time"])

async def get_candles(symbol_key, timeframe, count=300):
    if symbol_key not in SYMBOLS or timeframe not in TIMEFRAMES:
        raise ValueError("Unsupported symbol or timeframe")
    response=await _request({"ticks_history":SYMBOLS[symbol_key],"count":max(50,min(count,500)),
                             "end":"latest","granularity":TIMEFRAMES[timeframe],"style":"candles"})
    return normalize_candles(response.get("candles"))

async def active_symbols():
    response=await _request({"active_symbols":"brief"})
    symbols=response.get("active_symbols")
    if not isinstance(symbols,list):
        raise MarketDataError("No active symbols returned")
    return {x.get("underlying_symbol",x.get("symbol")) for x in symbols}

async def tick_stream(on_tick,on_state):
    """Reconnect indefinitely. A separate tick feed does not qualify a closed candle."""
    reverse={v:k for k,v in SYMBOLS.items()}
    delay=1
    while True:
        try:
            async with websockets.connect(DERIV_WS,open_timeout=12,close_timeout=3) as ws:
                on_state("connecting")
                for i,code in enumerate(reverse,1):
                    await ws.send(json.dumps({"ticks":code,"subscribe":1,"req_id":i}))
                while True:
                    raw=await asyncio.wait_for(ws.recv(),timeout=35)
                    msg=json.loads(raw)
                    if msg.get("error"):
                        raise MarketDataError(msg["error"].get("message","Tick subscription failed"))
                    t=msg.get("tick")
                    if isinstance(t,dict):
                        symbol=reverse.get(t.get("symbol") or t.get("underlying_symbol") or msg.get("echo_req",{}).get("ticks"))
                        q,epoch=float(t["quote"]),int(t["epoch"])
                        if symbol and math.isfinite(q) and q>0:
                            on_tick(symbol,q,epoch)
                            on_state("connected")
                            delay=1
        except asyncio.CancelledError:
            raise
        except Exception:
            on_state("reconnecting")
            await asyncio.sleep(delay)
            delay=min(delay*2,60)
