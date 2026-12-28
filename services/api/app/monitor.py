"""One independently running observer per API process."""
import asyncio
import time
from app.market_data import get_candles, active_symbols, tick_stream, SYMBOLS, TIMEFRAMES
from app.strategy import evaluate
from app.price_map import build_catalog, empty_catalog

class Monitor:
    def __init__(self,journal):
        self.journal=journal
        self.history={s:{} for s in SYMBOLS}
        self.quotes={}
        self.last_fetch={}
        self.errors={}
        self.analysis={}
        self.tick_state="starting"
        self.catalog="pending"
        self.tasks=[]
        self.limit=asyncio.Semaphore(4)

    def start(self):
        self.tasks=[asyncio.create_task(self.scan_loop()),asyncio.create_task(tick_stream(self.on_tick,self.on_state))]

    async def stop(self):
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks,return_exceptions=True)

    def on_state(self,state):
        self.tick_state=state

    def on_tick(self,symbol,quote,epoch):
        old=self.quotes.get(symbol)
        if not old or epoch>=old["time"]:
            self.quotes[symbol]={"price":quote,"time":epoch}

    async def refresh(self,symbol,frame):
        try:
            async with self.limit:
                data=await get_candles(symbol,frame)
            self.history[symbol][frame]=data
            self.last_fetch[(symbol,frame)]=int(time.time())
            self.errors.pop((symbol,frame),None)
        except Exception as exc:
            self.errors[(symbol,frame)]=str(exc)[:220]

    async def scan_loop(self):
        try:
            available=await active_symbols()
            missing=[s for s,code in SYMBOLS.items() if code not in available]
            self.catalog="Available" if not missing else "Unverified symbols: "+", ".join(missing)
        except Exception:
            self.catalog="Catalog unavailable; candle requests will be retried"
        while True:
            now=int(time.time())
            jobs=[]
            for symbol in SYMBOLS:
                for frame,seconds in TIMEFRAMES.items():
                    last=self.last_fetch.get((symbol,frame),0)
                    # Refresh near each candle close, and refresh current candle periodically.
                    boundary=now//seconds*seconds
                    if not last or ((now>=boundary+5) and last<boundary+5) or now-last>=min(seconds,300):
                        jobs.append(self.refresh(symbol,frame))
            await asyncio.gather(*jobs)
            now=int(time.time())
            for symbol in SYMBOLS:
                try:
                    analysis=evaluate(symbol,self.history[symbol],now)
                    for frame in TIMEFRAMES:
                        error=self.errors.get((symbol,frame))
                        if error:
                            analysis["issues"][frame]=error
                    if analysis["issues"]:
                        analysis.update(status="unavailable",setup=None,reason="Waiting for healthy market data on all five timeframes.")
                    self.journal.update(analysis,self.history[symbol].get("M15",[]),now)
                    analysis["price_catalog"]=empty_catalog(symbol,now) if analysis["issues"] else build_catalog(symbol,self.history[symbol],now)
                    self.analysis[symbol]=analysis
                except Exception as exc:
                    self.analysis[symbol]={"symbol":symbol,"as_of":now,"status":"unavailable",
                      "reason":"Analysis failed; retrying.","issues":{"engine":type(exc).__name__},"frames":{},"setup":None}
            await asyncio.sleep(5)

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
