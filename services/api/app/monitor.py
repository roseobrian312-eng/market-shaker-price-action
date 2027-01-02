"""One independently running observer per API process."""
import asyncio
import time
from app.market_data import HistoryPool, discover_volatility, tick_stream, SYMBOLS, MARKET_META, TIMEFRAMES
from app.strategy import evaluate
from app.price_map import build_catalog, empty_catalog
from app.signals import SignalJournal, context
from app.refined import VERSION as V2, watch_v2
from app.advanced import VERSION as V3, watch_v3
from app.liquidity import A as V4, watch_v4
from app.selective import VERSION as V41, watch as watch_v41
from app.internal import VERSION as V42, watch as watch_v42
from app.structure import closed_candles, data_issue, analyse_structure

# A cached forming candle does not become final merely because wall time
# crossed its end. Require a request started after the boundary's settling
# window and a subsequent bucket in the actual Deriv history response.
FINALIZATION_GRACE=5

def finalized_watermark(rows,seconds,request_started):
    if not rows:return None
    elapsed_boundary=(request_started-FINALIZATION_GRACE)//seconds*seconds
    next_bucket=rows[-1]["time"]
    return min(elapsed_boundary,next_bucket)-seconds

class Monitor:
    def __init__(self,journal):
        self.journal=journal
        self.signals=SignalJournal(journal.db)
        self.refined_signals=SignalJournal(journal.db,V2)
        self.advanced_signals=SignalJournal(journal.db,V3)
        self.liquidity_signals=SignalJournal(journal.db,V4)
        self.v4_stamps={}
        self.v41_stamps={}
        self.selective_signals=SignalJournal(journal.db,V41)
        self.internal_signals=SignalJournal(journal.db,V42)
        self.v42_stamps={}
        self.history={s:{} for s in SYMBOLS}
        self.quotes={}
        self.last_fetch={}
        self.finalized_through={}
        self.errors={}
        self.analysis={}
        self.tick_state="starting"
        self.catalog="pending"
        self.tasks=[]
        self.pool=HistoryPool(2)
        self.catalog_ready=asyncio.Event()
        self.last_attempt={}
        self.vision21_tick_observer=None

    def start(self):
        self.tasks=[asyncio.create_task(self.scan_loop()),asyncio.create_task(self.watch_ticks())]

    async def watch_ticks(self):
        await self.catalog_ready.wait()
        await tick_stream(self.on_tick,self.on_state)

    async def stop(self):
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks,return_exceptions=True)
        await self.pool.close()

    def on_state(self,state):
        self.tick_state=state

    def on_tick(self,symbol,quote,epoch):
        old=self.quotes.get(symbol)
        if not old or epoch>=old["time"]:
            self.quotes[symbol]={"price":quote,"time":epoch}
            if self.vision21_tick_observer:
                try:self.vision21_tick_observer(symbol,quote,epoch,int(time.time()))
                except Exception:
                    import logging
                    logging.getLogger("uvicorn.error").exception("V2.1 live quote observer failed for %s",symbol)

    async def refresh(self,symbol,frame):
        started=int(time.time())
        self.last_attempt[(symbol,frame)]=started
        try:
            data=await self.pool.get(symbol,frame)
            self.history[symbol][frame]=data
            self.finalized_through[(symbol,frame)]=finalized_watermark(data,TIMEFRAMES[frame],started)
            self.last_fetch[(symbol,frame)]=int(time.time())
            self.errors.pop((symbol,frame),None)
        except Exception as exc:
            self.errors[(symbol,frame)]=str(exc)[:220]

    async def scan_loop(self):
        try:
            found=await discover_volatility()
            # Only request symbols actually advertised by the data feed.
            SYMBOLS.clear(); SYMBOLS.update({k:v["code"] for k,v in found.items()})
            MARKET_META.clear(); MARKET_META.update(found)
            self.history={s:{} for s in SYMBOLS}
            self.catalog=f"Available · {len(SYMBOLS)} volatility indices"
        except Exception:
            self.catalog="Catalog unavailable; using previously verified volatility indices"
        finally:
            self.catalog_ready.set()
        while True:
            now=int(time.time())
            jobs=[]
            for symbol in SYMBOLS:
                for frame,seconds in TIMEFRAMES.items():
                    last=self.last_fetch.get((symbol,frame),0)
                    verified=self.finalized_through.get((symbol,frame))
                    # Refresh near each candle close, and refresh current candle periodically.
                    boundary=now//seconds*seconds
                    if now-self.last_attempt.get((symbol,frame),0)>=25 and (not last or ((now>=boundary+FINALIZATION_GRACE) and (verified is None or verified<boundary-seconds)) or now-last>=min(seconds,300)):
                        jobs.append(self.refresh(symbol,frame))
            await asyncio.gather(*jobs)
            now=int(time.time())
            for symbol in SYMBOLS:
                try:
                    window=context(self.history[symbol],now)
                    analysis=evaluate(symbol,window,now)
                    for frame in TIMEFRAMES:
                        error=self.errors.get((symbol,frame))
                        if error and frame in analysis["issues"]:
                            analysis["issues"][frame]=error
                    if analysis["issues"]:
                        analysis.update(status="unavailable",setup=None,reason="Waiting for healthy market data on all five timeframes.")
                    self.journal.update(analysis,self.history[symbol].get("M15",[]),now)
                    analysis["price_catalog"]=empty_catalog(symbol,now) if analysis["issues"] else build_catalog(symbol,window,now,MARKET_META.get(symbol,{}).get("pip"))
                    self.signals.update(symbol,window,analysis,now,MARKET_META.get(symbol,{}).get("pip"),analysis["price_catalog"])
                    self.refined_signals.update(symbol,window,analysis,now,MARKET_META.get(symbol,{}).get("pip"),analysis["price_catalog"])
                    analysis["research_v2"]=watch_v2(analysis,analysis["price_catalog"],window,now) if not analysis["issues"] else {"watch":"unavailable","zone":None,"reason":"Waiting for complete data."}
                    self.advanced_signals.update(symbol,window,analysis,now,MARKET_META.get(symbol,{}).get("pip"),analysis["price_catalog"])
                    analysis["research_v3"]=watch_v3(symbol,window,now) if not analysis["issues"] else {"watch":"unavailable","zone":None,"major":[],"structure":{},"reason":"Waiting for complete data."}
                    # Lower execution frames are independent; an M1 history failure
                    # cannot disable M5 V4 or any legacy model.
                    execution_issues={}
                    for frame,sec in (("M5",300),("M1",60)):
                        raw=self.history[symbol].get(frame,[])
                        issue=data_issue(raw,sec,now)
                        if not issue:
                            completed=closed_candles(raw,sec,now)
                            if not completed or completed[-1]["time"]+sec!=now//sec*sec:
                                issue="Latest completed candle is loading"
                        if issue:execution_issues[frame]=self.errors.get((symbol,frame),issue)
                        analysis["frames"][frame]=analyse_structure(raw,sec,now,left=2,right=2)
                    analysis["execution_issues"]=execution_issues
                    if not analysis["issues"] and "M5" not in execution_issues:
                        full={**window,"M5":closed_candles(self.history[symbol]["M5"],300,now)[-299:]}
                        stamp=tuple((f,b[-1]["time"]) for f,b in full.items() if b)
                        if self.v4_stamps.get(symbol)!=stamp:
                            try:
                                self.liquidity_signals.update(symbol,full,analysis,now,MARKET_META.get(symbol,{}).get("pip"),None)
                                analysis["research_v4"]=watch_v4(symbol,full,now)
                                self.v4_stamps[symbol]=stamp
                            except Exception:
                                analysis["research_v4"]={"watch":"unavailable","zone":None,"major":[],"structure":{},"reason":"V4 engine unavailable; retrying."}
                        else:
                            analysis["research_v4"]=self.analysis.get(symbol,{}).get("research_v4") or watch_v4(symbol,full,now)
                    else:
                        self.v4_stamps.pop(symbol,None)
                        analysis["research_v4"]={"watch":"unavailable","zone":None,"major":[],"structure":{},"reason":"Waiting for fresh M5 and higher-timeframe data."}
                    if not analysis["issues"] and "M5" not in execution_issues:
                        if self.v41_stamps.get(symbol)!=stamp:
                            try:
                                self.selective_signals.update(symbol,full,analysis,now,MARKET_META.get(symbol,{}).get("pip"),None)
                                analysis["research_v41"]=watch_v41(symbol,full,now)
                                self.v41_stamps[symbol]=stamp
                            except Exception:
                                analysis["research_v41"]={"watch":"unavailable","zone":None,"major":[],"structure":{},"reason":"Selective engine unavailable; retrying."}
                        else:
                            analysis["research_v41"]=self.analysis.get(symbol,{}).get("research_v41") or watch_v41(symbol,full,now)
                    else:
                        self.v41_stamps.pop(symbol,None)
                        analysis["research_v41"]={"watch":"unavailable","zone":None,"major":[],"structure":{},"reason":"Waiting for fresh M5 and higher-timeframe data."}
                    if not analysis["issues"] and "M5" not in execution_issues:
                        if self.v42_stamps.get(symbol)!=stamp:
                            try:
                                self.internal_signals.update(symbol,full,analysis,now,MARKET_META.get(symbol,{}).get("pip"),None)
                                analysis["research_v42"]=watch_v42(symbol,full,now,MARKET_META.get(symbol,{}).get("pip"))
                                self.v42_stamps[symbol]=stamp
                            except Exception:
                                analysis["research_v42"]={"watch":"unavailable","zone":None,"major":[],"structure":{},"reason":"Internal liquidity engine unavailable; retrying."}
                        else:
                            analysis["research_v42"]=self.analysis.get(symbol,{}).get("research_v42") or watch_v42(symbol,full,now,MARKET_META.get(symbol,{}).get("pip"))
                    else:
                        self.v42_stamps.pop(symbol,None)
                        analysis["research_v42"]={"watch":"unavailable","zone":None,"major":[],"structure":{},"reason":"Waiting for fresh M5 and higher-timeframe data."}
                    self.analysis[symbol]=analysis
                except Exception as exc:
                    self.analysis[symbol]={"symbol":symbol,"as_of":now,"status":"unavailable",
                      "reason":"Analysis failed; retrying.","issues":{"engine":type(exc).__name__},"frames":{},"setup":None}
            await asyncio.sleep(5)

    def finalized_candles(self,symbol,frame):
        through=self.finalized_through.get((symbol,frame))
        return [c for c in self.history.get(symbol,{}).get(frame,[]) if through is not None and c["time"]<=through]

    def quote(self,symbol):
        q=self.quotes.get(symbol)
        if not q:
            return None
        return {**q,"stale":self.tick_state!="connected" or int(time.time())-q["time"]>20}

    def candles(self,symbol,frame):
        data=[dict(c) for c in self.history[symbol].get(frame,[])]
        q=self.quote(symbol)
        # Merge only ticks in the already-known forming bucket. Never fabricate missing candles.
        if data and q and not q["stale"]:
            seconds=TIMEFRAMES[frame]
            c=data[-1]
            if c["time"]<=q["time"]<c["time"]+seconds and c["time"]+seconds>int(time.time()):
                c["high"]=max(c["high"],q["price"])
                c["low"]=min(c["low"],q["price"])
                c["close"]=q["price"]
        return data

