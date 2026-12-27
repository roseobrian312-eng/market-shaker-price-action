import asyncio
import base64
import hmac
import json
import time
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Query, Request, Header
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.market_data import SYMBOLS, TIMEFRAMES
from app.structure import analyse_structure
from app.journal import Journal
from app.monitor import Monitor
from app.ai import AIReviewer, market_context

@asynccontextmanager
async def lifespan(app):
    journal=Journal(settings.database_path)
    monitor=Monitor(journal)
    reviewer=AIReviewer(journal)
    app.state.monitor=monitor
    app.state.reviewer=reviewer
    if settings.monitor_enabled:
        monitor.start()
    auto=asyncio.create_task(reviewer.auto_loop(monitor))
    try:
        yield
    finally:
        auto.cancel()
        await asyncio.gather(auto,return_exceptions=True)
        await monitor.stop()
        journal.db.close()

app=FastAPI(title="Market Shaker Price Action API",version="0.2.0",lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
                   allow_methods=["GET","POST"],allow_headers=["Content-Type","X-Analysis-Code"])

def select(symbol,frame=None):
    if symbol not in SYMBOLS or (frame and frame not in TIMEFRAMES):
        raise HTTPException(400,"Unsupported market or timeframe")

@app.get("/health")
async def health(request:Request):
    m=request.app.state.monitor
    return {"status":"ok","tick_feed":m.tick_state,"catalog":m.catalog,"worker_enabled":settings.monitor_enabled,
            "ready_markets":sum(a.get("status")!="unavailable" for a in m.analysis.values())}

@app.get("/api/markets")
async def markets(request:Request):
    m=request.app.state.monitor
    return {"markets":[{"key":s,"symbol":v,"quote":m.quote(s),"status":m.analysis.get(s,{}).get("status","loading"),
                        "direction":m.analysis.get(s,{}).get("direction")} for s,v in SYMBOLS.items()],
            "timeframes":list(TIMEFRAMES),"tick_feed":m.tick_state,"catalog":m.catalog}

@app.get("/api/workspace")
async def workspace(request:Request,symbol:str="V25",timeframe:str="M15"):
    select(symbol,timeframe)
    m=request.app.state.monitor
    a=m.analysis.get(symbol,{"status":"loading","reason":"Loading market history…","frames":{},"setup":None,"issues":{}})
    return {"symbol":symbol,"timeframe":timeframe,"candles":m.candles(symbol,timeframe),"quote":m.quote(symbol),
        "analysis":a,"latest_ai":request.app.state.reviewer.latest(symbol),"error":m.errors.get((symbol,timeframe)),
        "ai_configured":bool(settings.openai_api_key and settings.analysis_access_code)}

@app.get("/api/candles")
async def candles(request:Request,symbol:str="V25",timeframe:str="M15",count:int=Query(300,ge=50,le=500)):
    select(symbol,timeframe)
    m=request.app.state.monitor
    data=m.candles(symbol,timeframe)
    if not data:
        raise HTTPException(503,m.errors.get((symbol,timeframe),"History loading"))
    return {"symbol":symbol,"timeframe":timeframe,"candles":data[-count:]}

@app.get("/api/structure")
async def structure(request:Request,symbol:str="V25",timeframe:str="M15"):
    select(symbol,timeframe)
    m=request.app.state.monitor
    data=m.history[symbol].get(timeframe,[])
    if not data:
        raise HTTPException(503,"History loading")
    return {"symbol":symbol,"timeframe":timeframe,**analyse_structure(data,TIMEFRAMES[timeframe],int(time.time()))}

@app.get("/api/journal")
async def journal(request:Request):
    return {"events":request.app.state.monitor.journal.history()}

@app.post("/api/ai/review")
async def review(request:Request,x_analysis_code:str=Header(default="")):
    if not settings.analysis_access_code or not hmac.compare_digest(x_analysis_code.encode(),settings.analysis_access_code.encode()):
        raise HTTPException(403,"Valid private analysis access code required.")
    # Bound request size even without Content-Length. Accept only bounded image data URLs.
    raw=bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw)>7_000_000:
            raise HTTPException(413,"Screenshots exceed the request limit.")
    try:
        body=json.loads(raw)
        symbol=body["symbol"]
        images=body.get("images",[])
        if not isinstance(symbol,str) or not isinstance(images,list) or len(images)>5:
            raise ValueError()
        for img in images:
            prefix,encoded=img.split(",",1)
            if prefix not in ("data:image/png;base64","data:image/jpeg;base64","data:image/webp;base64"):
                raise ValueError()
            data=base64.b64decode(encoded,validate=True)
            if not data or len(data)>2_000_000:
                raise ValueError()
    except (ValueError,KeyError,TypeError,AttributeError):
        raise HTTPException(400,"Use up to five PNG, JPEG or WebP images, each under 2 MB.")
    select(symbol)
    try:
        evidence={"note":"User-provided screenshots only; timeframe labels and prices must not be assumed."} if images else market_context(request.app.state.monitor,symbol)
        return await request.app.state.reviewer.review(symbol,evidence,images)
    except ValueError as exc:
        raise HTTPException(503,str(exc)) from exc
