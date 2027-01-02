import asyncio
import base64
import hmac
import json
import time
import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Query, Request, Header
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.market_data import SYMBOLS, MARKET_META, market_label, TIMEFRAMES
from app.structure import analyse_structure
from app.journal import Journal
from app.monitor import Monitor
from app.ai import AIReviewer, market_context
from app.vision import AIChartAnalyst
from app.vision_v2 import ConfirmationTracker, EXECUTION_POLICY, CANDLE_DATA_POLICY, WATCH_LIFECYCLE
from app.vision_v21 import Vision21Tracker, VERSION as VISION21_VERSION
from app.vision_performance import paper_performance, TABLES as PAPER_MODELS, EXIT_POLICIES
from app.price_map import current_map, empty_catalog
from app.signals import visible_signal, signal_watch, VERSION
from app.backtest import Backtests, MODELS, MANAGEMENTS, VISION_REPLAYS

@asynccontextmanager
async def lifespan(app):
    journal=Journal(settings.database_path)
    monitor=Monitor(journal)
    reviewer=AIReviewer(journal)
    app.state.monitor=monitor
    app.state.reviewer=reviewer
    app.state.vision=AIChartAnalyst(reviewer)
    app.state.vision2=ConfirmationTracker(app.state.vision,workspace_map)
    app.state.vision21=Vision21Tracker(app.state.vision)
    monitor.vision21_tick_observer=app.state.vision21.on_tick
    app.state.backtests=Backtests()
    if settings.monitor_enabled:
        monitor.start()
    auto=asyncio.create_task(app.state.vision.auto_loop(monitor))
    tracking=asyncio.create_task(app.state.vision.tracking_loop(monitor))
    v2_tracking=asyncio.create_task(app.state.vision2.tracking_loop(monitor))
    v2_review=asyncio.create_task(app.state.vision2.review_loop(monitor))
    v21_tracking=asyncio.create_task(app.state.vision21.loop(monitor))
    try:
        yield
    finally:
        auto.cancel()
        tracking.cancel()
        v2_tracking.cancel()
        v2_review.cancel()
        v21_tracking.cancel()
        await asyncio.gather(auto,tracking,v2_tracking,v2_review,v21_tracking,return_exceptions=True)
        await app.state.backtests.close()
        await monitor.stop()
        journal.db.close()

app=FastAPI(title="Market Shaker Price Action API",version="0.4.0",lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
                   allow_methods=["GET","POST"],allow_headers=["Content-Type","X-Analysis-Code"])

def select(symbol,frame=None):
    if symbol not in SYMBOLS or (frame and frame not in TIMEFRAMES):
        raise HTTPException(400,"Unsupported market or timeframe")

@app.get("/health")
async def health(request:Request):
    m=request.app.state.monitor
    return {"status":"ok","tick_feed":m.tick_state,"catalog":m.catalog,"worker_enabled":settings.monitor_enabled,
            "ready_markets":sum(a.get("status")!="unavailable" for a in m.analysis.values()),
            "v42_ready_markets":sum(a.get("research_v42",{}).get("watch") not in (None,"unavailable") for a in m.analysis.values()),
            "v41_ready_markets":sum(a.get("research_v41",{}).get("watch") not in (None,"unavailable") for a in m.analysis.values()),
            "v4_ready_markets":sum(a.get("research_v4",{}).get("watch") not in (None,"unavailable") for a in m.analysis.values()),
            "ai_auto_enabled":settings.ai_auto_enabled,"ai_daily_limit":settings.ai_daily_limit,"vision_chart_analysis":True,"vision_v2":True,"vision_v2_execution":EXECUTION_POLICY,"vision_v2_candle_data":CANDLE_DATA_POLICY,"vision_v2_watch_lifecycle":WATCH_LIFECYCLE,"vision_v21":VISION21_VERSION,"vision_v21_tracking":"published_watch_live_quote_v1","ai_requests_today":request.app.state.reviewer.count(),"chart_map_version":3,"signal_method":VERSION,"research_models":list(MODELS),"market_count":len(SYMBOLS)}

def workspace_map(monitor, reviewer, symbol, now):
    analysis=monitor.analysis.get(symbol,{})
    catalog=analysis.get("price_catalog") or empty_catalog(symbol,now)
    latest=reviewer.latest(symbol)
    return current_map(catalog,latest,monitor.history.get(symbol,{}).get("M15",[]),now,analysis.get("direction")),latest


def market_watch(analysis, quote, chart_map, signal=None):
    # A stale feed or unresolved history must never advertise an actionable watch.
    if not analysis or analysis.get("status")=="loading":
        return "loading"
    if analysis.get("status")=="unavailable" or analysis.get("issues") or not quote or quote.get("stale"):
        return "unavailable"
    tracked=signal_watch(signal)
    if tracked: return tracked
    focus=chart_map.get("focus","wait")
    if focus in ("buy","sell") and (chart_map.get(focus) or {}).get("plan",{}):
        if chart_map[focus]["plan"].get("status") in ("reaction","trigger_observed"):
            return focus+"_reaction"
    return focus if focus in ("buy","sell","both") else "wait"


def v2_market_watch(analysis,quote,signal=None,version="research_v2"):
    if not analysis or analysis.get("status")=="loading": return "loading"
    if analysis.get("status")=="unavailable" or analysis.get("issues") or not quote or quote.get("stale"): return "unavailable"
    if version in ("research_v4","research_v41","research_v42") and (analysis.get("execution_issues",{}).get("M5") or analysis.get(version,{}).get("watch") in (None,"unavailable")): return "unavailable"
    return signal_watch(signal) or analysis.get(version,{}).get("watch","wait")


@app.get("/api/markets")
async def markets(request:Request):
    m=request.app.state.monitor
    reviewer=request.app.state.reviewer
    now=int(time.time())
    rows=[]
    for s,v in SYMBOLS.items():
        a=m.analysis.get(s,{})
        quote=m.quote(s)
        chart_map,_=workspace_map(m,reviewer,s,now)
        vision=request.app.state.vision.view(m,s,now)
        vision2=request.app.state.vision2.view(m,s,now,vision)
        vision21=request.app.state.vision21.view(m,s,now)
        # Terminal reviews remain in history, not as current buy/sell watches.
        if vision.get("stage") not in ("watch","swept","ready","entered","unavailable"):vision=vision.get("latest_review") or vision
        rows.append({"key":s,"symbol":v,"name":MARKET_META.get(s,{}).get("name",market_label(s)),
                     "speed":MARKET_META.get(s,{}).get("speed","1s" if s.endswith("S") else "standard"),
                     "pip":MARKET_META.get(s,{}).get("pip"),"quote":quote,"status":a.get("status","loading"),
                     "direction":a.get("direction"),"vision_watch":"unavailable" if vision.get("stale") else vision.get("stage"),"vision_side":vision.get("side"),"vision2_watch":"unavailable" if vision2.get("stale") else "refreshing" if vision2.get("watch_refreshing") else vision2.get("stage"),"vision2_side":vision2.get("side"),"vision2_policy":vision2.get("execution_policy"),"vision21_watch":"unavailable" if vision21.get("stale") else "refreshing" if vision21.get("watch_refreshing") else vision21.get("stage"),"vision21_side":vision21.get("side"),"vision21_policy":vision21.get("execution_policy"),"watch":market_watch(a,quote,chart_map,visible_signal(m.signals.latest(s),now)),
                     "research_watch":v2_market_watch(a,quote,visible_signal(m.refined_signals.latest(s),now)),
                     "advanced_watch":v2_market_watch(a,quote,visible_signal(m.advanced_signals.latest(s),now),"research_v3"),
                     "internal_watch":v2_market_watch(a,quote,visible_signal(m.internal_signals.latest(s),now),"research_v42"),
                     "selective_watch":v2_market_watch(a,quote,visible_signal(m.selective_signals.latest(s),now),"research_v41"),
                     "liquidity_watch":v2_market_watch(a,quote,visible_signal(m.liquidity_signals.latest(s),now),"research_v4")})
    return {"markets":rows,"timeframes":list(TIMEFRAMES),"tick_feed":m.tick_state,"catalog":m.catalog}


@app.get("/api/workspace")
async def workspace(request:Request,symbol:str="V25",timeframe:str="M15"):
    select(symbol,timeframe)
    m=request.app.state.monitor
    a=m.analysis.get(symbol,{"status":"loading","reason":"Loading market history…","frames":{},"setup":None,"issues":{}})
    result_map,latest=workspace_map(m,request.app.state.reviewer,symbol,int(time.time()))
    analytic={k:v for k,v in a.items() if k!="price_catalog"}
    now=int(time.time())
    vision=request.app.state.vision.view(m,symbol,now)
    vision2=request.app.state.vision2.view(m,symbol,now,vision)
    vision21=request.app.state.vision21.view(m,symbol,now)
    return {"symbol":symbol,"timeframe":timeframe,"candles":m.candles(symbol,timeframe),"quote":m.quote(symbol),
        "analysis":analytic,"internal_signal":visible_signal(m.internal_signals.latest(symbol),int(time.time())),"internal_history":m.internal_signals.for_symbol(symbol),"selective_signal":visible_signal(m.selective_signals.latest(symbol),int(time.time())),"selective_history":m.selective_signals.for_symbol(symbol),"liquidity_signal":visible_signal(m.liquidity_signals.latest(symbol),int(time.time())),"advanced_signal":visible_signal(m.advanced_signals.latest(symbol),int(time.time())),"research_signal":visible_signal(m.refined_signals.latest(symbol),int(time.time())),"signal":visible_signal(m.signals.latest(symbol),int(time.time())),"price_map":result_map,"latest_ai":latest,"error":m.errors.get((symbol,timeframe)) if timeframe in a.get("issues",{}) or timeframe in a.get("execution_issues",{}) else None,
        "price_increment":MARKET_META.get(symbol,{}).get("pip"),"vision":vision,"vision2":vision2,"vision21":vision21,"ai_requests_today":request.app.state.reviewer.count(),"ai_daily_limit":settings.ai_daily_limit,"ai_auto_enabled":settings.ai_auto_enabled,
        "ai_configured":bool(settings.openai_api_key and settings.analysis_access_code)}

@app.get("/api/ai/history")
async def ai_history(request:Request,symbol:str,event_key:str):
    select(symbol)
    rows=(request.app.state.vision21.historical_candles(symbol,event_key) if event_key.startswith("vision21:") else request.app.state.vision2.historical_candles(symbol,event_key) if event_key.startswith("vision2:") else request.app.state.vision.historical_candles(request.app.state.monitor,symbol,event_key,int(time.time())))
    if rows is None:raise HTTPException(404,"Saved AI review not found.")
    return {"symbol":symbol,"event_key":event_key,"candles":rows}

@app.get("/api/ai/setup")
async def ai_setup(request:Request,symbol:str,event_key:str):
    import json
    select(symbol)
    table="vision21_setups" if event_key.startswith("vision21:") else "vision2_setups" if event_key.startswith("vision2:") else None
    if not table:raise HTTPException(404,"Saved paper setup not found.")
    row=request.app.state.vision.db.execute(f"SELECT payload FROM {table} WHERE symbol=? AND event_key=?",(symbol,event_key)).fetchone()
    if not row:raise HTTPException(404,"Saved paper setup not found.")
    return json.loads(row[0])

@app.get("/api/ai/performance")
async def ai_performance(request:Request,model:str="vision2",symbol:str="all",days:int=0,
                         balance:float=Query(200,gt=0,le=100000000),risk:float=Query(5,ge=0,le=100),
                         exit_policy:str="ladder"):
    import math
    if model not in PAPER_MODELS or exit_policy not in EXIT_POLICIES or days not in (0,7,30,60,90,180,365):
        raise HTTPException(400,"Unsupported paper journal selection.")
    if not math.isfinite(balance) or not math.isfinite(risk):raise HTTPException(400,"Invalid account values.")
    if symbol!="all":select(symbol)
    return paper_performance(request.app.state.vision.db,model,symbol,days,balance,risk,exit_policy,int(time.time()))

@app.post("/api/ai/v21/prequalify")
async def prequalify_v21(request:Request,symbol:str="V25",x_analysis_code:str=Header(default="")):
    select(symbol)
    if not settings.analysis_access_code or not hmac.compare_digest(x_analysis_code.encode(),settings.analysis_access_code.encode()):
        raise HTTPException(403,"Valid private analysis access code required.")
    try:return await request.app.state.vision21.prequalify(request.app.state.monitor,symbol)
    except ValueError as exc:raise HTTPException(409,str(exc)) from exc


@app.post("/api/backtest")
async def start_backtest(request:Request,symbol:str="V25",days:int=7,model:str=VERSION,management:str="ladder",offset:int=0,x_analysis_code:str=Header(default="")):
    select(symbol)
    if days not in ((7,30,60,90,180,365) if model in VISION_REPLAYS else (7,30,60,90)) or offset not in ((0,days,2*days) if days in (7,30) else (0,)): raise HTTPException(400,"Choose 7–90 days, or up to 365 days for the AI rule replays.")
    if model in VISION_REPLAYS and management!="ladder":raise HTTPException(400,"AI rule replay uses the original equal-TP ladder.")
    if model not in MODELS or management not in MANAGEMENTS: raise HTTPException(400,"Unsupported research model or exit policy")
    if settings.analysis_access_code and not hmac.compare_digest(x_analysis_code.encode(),settings.analysis_access_code.encode()):
        raise HTTPException(403,"Valid private analysis access code required.")
    return request.app.state.backtests.start(symbol,days,MARKET_META.get(symbol,{}).get("pip"),model,management,offset)

@app.get("/api/backtest")
async def get_backtest(request:Request,symbol:str="V25",days:int=7,model:str=VERSION,management:str="ladder",offset:int=0):
    select(symbol)
    if days not in ((7,30,60,90,180,365) if model in VISION_REPLAYS else (7,30,60,90)) or offset not in ((0,days,2*days) if days in (7,30) else (0,)): raise HTTPException(400,"Choose 7–90 days, or up to 365 days for the AI rule replays.")
    if model in VISION_REPLAYS and management!="ladder":raise HTTPException(400,"AI rule replay uses the original equal-TP ladder.")
    if model not in MODELS or management not in MANAGEMENTS: raise HTTPException(400,"Unsupported research model or exit policy")
    return request.app.state.backtests.status(symbol,days,model,management,offset)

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
    return {"events":request.app.state.monitor.journal.history(),"signals":request.app.state.monitor.signals.history(),"research_signals":request.app.state.monitor.refined_signals.history(),"advanced_signals":request.app.state.monitor.advanced_signals.history(),"internal_signals":request.app.state.monitor.internal_signals.history(),"selective_signals":request.app.state.monitor.selective_signals.history(),"liquidity_signals":request.app.state.monitor.liquidity_signals.history()}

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




@app.post("/api/ai/chart")
async def chart_analysis(request:Request,symbol:str="V25",x_analysis_code:str=Header(default="")):
    select(symbol)
    if not settings.analysis_access_code or not hmac.compare_digest(x_analysis_code.encode(),settings.analysis_access_code.encode()):
        raise HTTPException(403,"Valid private analysis access code required.")
    analyst=request.app.state.vision
    monitor=request.app.state.monitor
    if analyst.reviewer.lock.locked():
        raise HTTPException(409,"AI is analyzing a chart now; wait a moment and try again.")
    try:
        await analyst.analyze(monitor,symbol,"vision-manual:"+uuid.uuid4().hex)
        return analyst.view(monitor,symbol,int(time.time()))
    except ValueError as exc:
        raise HTTPException(503,str(exc)) from exc
