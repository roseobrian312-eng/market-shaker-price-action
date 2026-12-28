"""Bounded, read-only historical replay. Uses the same signal lifecycle as live."""
import asyncio
import time
from bisect import bisect_right
from app.market_data import HistoryConnection
from app.signals import VERSION, WINDOW, candidate, advance
from app.price_map import FRAMES
from app.structure import analyse_structure

async def history_for(symbol,frame,start,end,connection):
    seconds=FRAMES[frame]
    first=(start//seconds)*seconds-WINDOW*seconds
    cursor=end-1
    rows={}
    for _ in range(12):
        page=await connection.request(symbol,frame,500,end=str(cursor))
        for c in page:
            if first<=c["time"] and c["time"]+seconds<=end:
                old=rows.get(c["time"])
                if old and old!=c: raise ValueError("Conflicting historical candles")
                rows[c["time"]]=c
        oldest=page[0]["time"]
        if oldest<=first: break
        if oldest>cursor: raise ValueError("History feed did not page backward")
        cursor=oldest-1
    data=sorted(rows.values(),key=lambda c:c["time"])
    expected_last=(end//seconds)*seconds-seconds
    if not data or data[-1]["time"]!=expected_last or data[0]["time"]>(start//seconds)*seconds-50*seconds:
        raise ValueError(f"{frame} history does not cover requested dates and warm-up")
    if any(b["time"]-a["time"]!=seconds for a,b in zip(data,data[1:])):
        raise ValueError(f"{frame} history has gaps; no reliable backtest")
    return data

def replay(symbol,history,start,end,increment):
    times={f:[c["time"]+FRAMES[f] for c in history[f]] for f in FRAMES}
    results=[];active=None;bias_cache={}
    for c in history["M15"]:
        now=c["time"]+900
        if not start<now<=end: continue
        if active and active["state"] in ("ready","active"):
            advance(active,c)
            if active["state"] in ("ready","active"): continue
        context={}
        for f in FRAMES:
            idx=bisect_right(times[f],now)
            context[f]=history[f][max(0,idx-WINDOW):idx]
        biases=[]
        for f in ("D1","H4"):
            stamp=context[f][-1]["time"] if context[f] else None
            key=(f,stamp)
            if key not in bias_cache: bias_cache[key]=analyse_structure(context[f],FRAMES[f],now)["bias"]
            biases.append(bias_cache[key])
        if biases[0]!=biases[1] or biases[0] not in ("bullish","bearish"): continue
        side="buy" if biases[0]=="bullish" else "sell"
        new=candidate(symbol,context,now,increment,direction=side)
        if new:
            active=new;results.append(active)
    closed=[s for s in results if s["net_r"] is not None]
    wins=sum(s["net_r"]>0 for s in closed); losses=sum(s["net_r"]<0 for s in closed)
    return {"status":"complete","symbol":symbol,"method":VERSION,"start":start,"end":end,
            "trades":results,"candles":[c for c in history["M15"] if start-48*900<=c["time"]<end],
            "summary":{"signals":len(results),"filled":sum(s["filled_at"] is not None for s in results),
                       "closed":len(closed),"wins":wins,"losses":losses,"breakeven":len(closed)-wins-losses,
                       "win_rate":round(100*wins/len(closed),2) if closed else None,
                       "unfilled":sum(s["filled_at"] is None for s in results),
                       "open":sum(s["state"] in ("ready","active") for s in results),
                       "total_r":round(sum(s["net_r"] for s in closed),5)}}

class Backtests:
    def __init__(self):
        self.results={}
        self.task=None
        self.running=None
    def status(self,symbol,days):
        return self.results.get((symbol,days),{"status":"idle"})
    def start(self,symbol,days,increment):
        key=(symbol,days)
        old=self.status(*key)
        if old.get("status")=="complete" and time.time()-old["end"]<3600: return old
        if self.task and not self.task.done():
            return old if self.running==key else {"status":"busy","message":"Another replay is running. Try again shortly."}
        self.running=key
        self.results[key]={"status":"running","message":"Downloading historical candles…"}
        self.task=asyncio.create_task(self.run(symbol,days,increment))
        return self.results[key]
    async def run(self,symbol,days,increment):
        key=(symbol,days);end=int(time.time())//900*900;start=end-days*86400
        con=HistoryConnection()
        try:
            history={}
            for f in FRAMES:
                self.results[key]={"status":"running","message":f"Loading {f} historical candles…"}
                history[f]=await history_for(symbol,f,start,end,con)
            self.results[key]={"status":"running","message":"Replaying closed candles through the APA engine…"}
            self.results[key]=await asyncio.to_thread(replay,symbol,history,start,end,increment)
        except Exception as exc:
            self.results[key]={"status":"error","message":str(exc)[:220]}
        finally:
            await con.close()
            # Bound completed-result memory; one replay at a time.
            if len(self.results)>8:
                for k in list(self.results):
                    if k!=key:
                        del self.results[k]
                        if len(self.results)<=8: break
    async def close(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task,return_exceptions=True)
