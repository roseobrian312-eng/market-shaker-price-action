"""Read-only public Deriv market data; no login or trading permissions."""
import asyncio
import json
import math
import re
from typing import Any
import websockets

DERIV_WS = "wss://api.derivws.com/trading/v1/options/ws/public"
TIMEFRAMES = {"D1":86400,"H4":14400,"H1":3600,"M30":1800,"M15":900,"M5":300,"M1":60}
# Verified seed from the public Deriv active_symbols response. Discover additions at startup.
SYMBOLS = {"V10":"R_10","V10 1S":"1HZ10V","V15S":"1HZ15V","V25":"R_25","V25S":"1HZ25V",
           "V30S":"1HZ30V","V50":"R_50","V50S":"1HZ50V","V75":"R_75","V75S":"1HZ75V",
           "V90S":"1HZ90V","V100":"R_100","V100S":"1HZ100V"}
MARKET_META = {}
def market_label(key):
    match=re.fullmatch(r"V(\d+)\s*(?:1?S)?",key)
    return "Volatility "+match.group(1)+(" (1s)" if key.endswith("S") else "") if match else key

def volatility_catalog(rows):
    found={}
    for x in rows:
        if not isinstance(x,dict) or x.get("market")!="synthetic_index" or x.get("is_trading_suspended"):
            continue
        name=x.get("underlying_symbol_name",x.get("display_name",""))
        code=x.get("underlying_symbol",x.get("symbol"))
        m=re.fullmatch(r"Volatility\s+(\d+)(?:\s*\(1s\))?\s+Index",name or "",re.I)
        if not m or not isinstance(code,str) or not code:
            continue
        n=int(m.group(1)); fast="(1s)" in name.lower()
        key="V10 1S" if n==10 and fast else f"V{n}"+("S" if fast else "")
        try:
            pip=float(x.get("pip_size") or 0)
            if not math.isfinite(pip) or pip<=0: pip=None
        except (ValueError,TypeError): pip=None
        found[key]={"code":code,"name":name.removesuffix(" Index"),"speed":"1s" if fast else "standard","number":n,"pip":pip}
    return dict(sorted(found.items(),key=lambda row:(row[1]["number"],row[1]["speed"]=="1s")))

async def discover_volatility():
    response=await _request({"active_symbols":"brief"})
    rows=response.get("active_symbols")
    if not isinstance(rows,list): raise MarketDataError("No active symbols returned")
    found=volatility_catalog(rows)
    if not found: raise MarketDataError("No standard or one-second Volatility indices returned")
    return found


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

class HistoryConnection:
    """One reusable, sequential request channel. Avoid websocket handshake floods."""
    def __init__(self):
        self.ws=None
        self.sequence=0
        self.retry_at=0.0

    async def close(self):
        if self.ws is not None:
            ws,self.ws=self.ws,None
            try: await ws.close()
            except Exception: pass

    async def request(self,symbol,frame,count=300,end="latest"):
        try:
            pause=self.retry_at-asyncio.get_running_loop().time()
            if pause>0: await asyncio.sleep(pause)
            if self.ws is None:
                self.ws=await websockets.connect(DERIV_WS,open_timeout=12,close_timeout=3)
            self.sequence+=1
            seq=self.sequence
            await self.ws.send(json.dumps({"ticks_history":SYMBOLS[symbol],"count":count,"end":end,
                                          "granularity":TIMEFRAMES[frame],"style":"candles","req_id":seq}))
            async with asyncio.timeout(20):
                while True:
                    r=json.loads(await self.ws.recv())
                    if r.get("req_id")!=seq:
                        continue
                    if r.get("error"):
                        raise MarketDataError(r["error"].get("message","Deriv history error"))
                    return normalize_candles(r.get("candles"))
        except asyncio.CancelledError:
            await self.close()
            raise
        except Exception as exc:
            await self.close()
            self.retry_at=asyncio.get_running_loop().time()+3
            if isinstance(exc,MarketDataError): raise
            raise MarketDataError(f"Deriv history connection unavailable: {type(exc).__name__}") from exc
        finally:
            # Pace history requests on each channel, even if responses return immediately.
            await asyncio.sleep(.18)


class HistoryPool:
    def __init__(self,size=2):
        self.connections=[HistoryConnection() for _ in range(size)]
        self.available=asyncio.Queue()
        for connection in self.connections: self.available.put_nowait(connection)

    async def get(self,symbol,frame):
        connection=await self.available.get()
        try: return await connection.request(symbol,frame)
        finally: self.available.put_nowait(connection)

    async def close(self):
        await asyncio.gather(*(c.close() for c in self.connections),return_exceptions=True)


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
                        if msg.get("req_id") in range(1,len(reverse)+1):
                            continue
                        raise MarketDataError("Tick connection failed")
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

