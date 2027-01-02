"""Bounded, read-only historical replay. Uses the same signal lifecycle as live."""
import asyncio
import time
import math
from bisect import bisect_right
from copy import deepcopy
from app.market_data import HistoryConnection
from app.signals import VERSION, WINDOW, candidate, advance, configure_management, MANAGEMENTS
from app.refined import candidate_v2, VERSION as V2
from app.advanced import candidate_v3, VERSION as V3
from app.liquidity import MODELS as V4_MODELS, frame_for, needed, candidate_closed, FRAMES_V4
from app.selective import VERSION as V41, candidate_closed as selective_closed
from app.internal import VERSION as V42, EXPANDED as V42A, candidate_closed as internal_closed
M5_MODELS=(*V4_MODELS,V41,V42,V42A)
MODELS=(VERSION,V2,V3,*M5_MODELS)
from app.vision_v21 import REPLAY as V21_REPLAY, BASELINE_REPLAY as V2_RULE_REPLAY
from app.vision_replay import run_vision_replay
VISION_REPLAYS=(V21_REPLAY,V2_RULE_REPLAY)
MODELS=(*MODELS,*VISION_REPLAYS)
from app.price_map import FRAMES
from app.structure import analyse_structure

def history_gaps(data,seconds):
    return [(a["time"],b["time"]) for a,b in zip(data,data[1:]) if b["time"]-a["time"]!=seconds]

async def history_for(symbol,frame,start,end,connection,allow_gaps=False):
    seconds=FRAMES_V4[frame]
    first=(start//seconds)*seconds-WINDOW*seconds
    cursor=end-1
    rows={}
    # Long M1/M5 periods need more than sixteen pages if the provider caps page size.
    max_pages=max(16,math.ceil((end-first)/seconds/1000)+3)
    for _ in range(max_pages):
        page=await connection.request(symbol,frame,5000,end=str(cursor))
        if cursor<time.time()-60*86400: await asyncio.sleep(2.3)
        for c in page:
            if first<=c["time"] and c["time"]+seconds<=end and c["time"]%seconds==0:
                old=rows.get(c["time"])
                if old and old!=c: raise ValueError("Conflicting historical candles")
                rows[c["time"]]=c
        oldest=page[0]["time"]
        if oldest<=first: break
        if oldest>cursor: break # earliest available history; validate warm-up and continuity below
        cursor=oldest-1
    data=sorted(rows.values(),key=lambda c:c["time"])
    expected_last=(end//seconds)*seconds-seconds
    if not data or data[-1]["time"]!=expected_last or data[0]["time"]>(start//seconds)*seconds-50*seconds:
        raise ValueError(f"{frame} history does not cover requested dates and warm-up")
    gaps=history_gaps(data,seconds)
    if gaps and not allow_gaps:
        raise ValueError(f"{frame} history has gaps; no reliable backtest")
    if gaps:
        # A provider page can omit a genuine candle. Try a small bounded
        # re-request; alternatively aggregate ONLY a full set of real lower-
        # timeframe candles. Any still-missing candle remains a gap.
        lower={"D1":"H4","H4":"H1","H1":"M30","M30":"M15","M15":"M5","M5":"M1"}.get(frame)
        for a,b in gaps[:8]:
            missing=(b-a)//seconds-1
            if not 1<=missing<=12:continue
            try:
                extra=await connection.request(symbol,frame,missing+2,end=str(b-1))
                for c in extra:
                    if a<c["time"]<b and c["time"]%seconds==0:rows.setdefault(c["time"],c)
                if lower and any(t not in rows for t in range(a+seconds,b,seconds)):
                    subsec=FRAMES_V4[lower]
                    extra=await connection.request(symbol,lower,missing*(seconds//subsec)+2,end=str(b-1))
                    lookup={c["time"]:c for c in extra}
                    for t in range(a+seconds,b,seconds):
                        if t in rows:continue
                        parts=[lookup.get(x) for x in range(t,t+seconds,subsec)]
                        if all(parts):
                            rows[t]={"time":t,"open":parts[0]["open"],"high":max(c["high"] for c in parts),
                                     "low":min(c["low"] for c in parts),"close":parts[-1]["close"]}
            except Exception:
                # Never fabricate a replacement if the provider cannot supply it.
                pass
        data=sorted(rows.values(),key=lambda c:c["time"])
    return data

def replay(symbol,history,start,end,increment,model=VERSION,management="ladder",candidate_cache=None,on_progress=None):
    if model not in MODELS or management not in MANAGEMENTS: raise ValueError("Unsupported experimental model")
    if model in VISION_REPLAYS:
        if management!="ladder":raise ValueError("AI rule replay supports the original equal-TP ladder.")
        return run_vision_replay(symbol,history,start,end,increment,model,on_progress)
    v4=model in M5_MODELS
    entry_model=None if v4 else {VERSION:candidate,V2:candidate_v2,V3:candidate_v3}[model]
    frames=needed(model if model not in (V41,V42,V42A) else V4_MODELS[1]) if v4 else FRAMES
    execution="M5" if model in (V41,V42,V42A) else frame_for(model); seconds=FRAMES_V4[execution]
    times={f:[c["time"]+frames[f] for c in history[f]] for f in frames}
    # Keep each candidate window within a contiguous segment. Active trades
    # are advanced by the unchanged signal lifecycle; it marks missing
    # execution candles unresolved instead of assigning an invented outcome.
    segment_starts={}
    gap_details={}
    for f in frames:
        bars=history[f];sec=frames[f];seg=0;starts=[];missing=0
        for i,c in enumerate(bars):
            if i and c["time"]-bars[i-1]["time"]!=sec:
                seg=i
                missing+=max(0,(c["time"]-bars[i-1]["time"])//sec-1)
            starts.append(seg)
        segment_starts[f]=starts
        if missing:gap_details[f]=missing
    results=[];active=None;bias_cache={};feature_cache={};gap_skipped=0
    total=max(1,(end-start)//seconds);processed=0;reported=-5
    for c in history[execution]:
        now=c["time"]+seconds
        if not start<now<=end: continue
        processed+=1
        if on_progress:
            percent=min(100,processed*100//total)
            if percent>=reported+5:
                on_progress(percent);reported=percent
        if active and active["state"] in ("ready","active"):
            advance(active,c)
            if active["state"] in ("ready","active"): continue
        context={}
        for f in frames:
            idx=bisect_right(times[f],now)
            context[f]=history[f][max(0,idx-WINDOW,segment_starts[f][idx-1] if idx else 0):idx]
        # Require minimum warm-up after a gap, and never confirm on stale
        # timeframes. Contiguous replay windows are otherwise unchanged.
        if any(f in gap_details and (len(context[f])<50 or context[f][-1]["time"]+frames[f]!=now//frames[f]*frames[f]) for f in frames):
            gap_skipped+=1
            continue
        side=None
        if model not in (V3,*M5_MODELS):
            biases=[]
            for f in ("D1","H4"):
                stamp=context[f][-1]["time"] if context[f] else None
                key=(f,stamp)
                if key not in bias_cache: bias_cache[key]=analyse_structure(context[f],FRAMES[f],now)["bias"]
                biases.append(bias_cache[key])
            if biases[0]!=biases[1] or biases[0] not in ("bullish","bearish"): continue
            side="buy" if biases[0]=="bullish" else "sell"
        key=(symbol,model,now,increment)
        if candidate_cache is not None and key in candidate_cache:
            new=deepcopy(candidate_cache[key])
        else:
            if v4:
                # Fetched history is contiguous and prevalidated. All windows
                # are sliced on candle CLOSE, so no look-ahead is possible.
                # Direct callers still need minimum warmup for each frame.
                new=(internal_closed(symbol,context,increment,feature_cache,model) if model in (V42,V42A) else selective_closed(symbol,context,increment,feature_cache) if model==V41 else candidate_closed(symbol,context,increment,model,feature_cache)) if all(len(context[f])>=50 and context[f][-1]["time"]+frames[f]==now//frames[f]*frames[f] for f in frames) else None
            else:
                new=entry_model(symbol,context,now,increment,cache=feature_cache) if model==V3 else entry_model(symbol,context,now,increment,direction=side)
            if candidate_cache is not None: candidate_cache[key]=deepcopy(new)
        if len(feature_cache)>12000: feature_cache.clear()
        if new and management!="ladder": new=configure_management(new,management)
        if new:
            active=new;results.append(active)
    closed=[s for s in results if s["net_r"] is not None]
    wins=sum(s["net_r"]>0 for s in closed); losses=sum(s["net_r"]<0 for s in closed)
    cumulative=peak=drawdown=0.0
    for s in closed:
        cumulative+=s["net_r"];peak=max(peak,cumulative);drawdown=max(drawdown,peak-cumulative)
    gross_win=sum(s["net_r"] for s in closed if s["net_r"]>0)
    gross_loss=-sum(s["net_r"] for s in closed if s["net_r"]<0)
    return {"status":"complete","symbol":symbol,"method":model,"management":management,"start":start,"end":end,
            "trades":results,"execution_frame":execution,"candles":[c for c in history[execution] if start-48*seconds<=c["time"]<end],
            "coverage":{"expected_execution_bars":total,"available_execution_bars":processed,"missing_execution_bars":max(0,total-processed),"skipped_evaluation_bars":gap_skipped,"missing_by_frame":gap_details,"unresolved":sum(s["state"]=="unresolved" for s in results)},
            "summary":{"signals":len(results),"filled":sum(s["filled_at"] is not None for s in results),
                       "closed":len(closed),"wins":wins,"losses":losses,"breakeven":len(closed)-wins-losses,
                       "win_rate":round(100*wins/len(closed),2) if closed else None,
                       "unfilled":sum(s["filled_at"] is None for s in results),
                       "open":sum(s["state"] in ("ready","active") for s in results),
                       "total_r":round(sum(s["net_r"] for s in closed),5),
                       "expectancy_r":round(cumulative/len(closed),4) if closed else None,
                       "max_drawdown_r":round(drawdown,4),"profit_factor":round(gross_win/gross_loss,3) if gross_loss else None,
                       "tp1_touched":sum(bool(s["hits"]) for s in closed),
                       "tp2_touched":sum(len(s["hits"])>=2 for s in closed),
                       "tp3_touched":sum(len(s["hits"])>=3 for s in closed)}}

class Backtests:
    def __init__(self):
        self.results={}
        self.histories={}
        self.task=None
        self.running=None
    def status(self,symbol,days,model=VERSION,management="ladder",offset=0):
        key=(symbol,days,model,management,offset)
        result=self.results.get(key,{"status":"idle"})
        snapshot=self.histories.get((symbol,days,offset))
        comparison=[]
        if snapshot:
            _,start,end,_=snapshot
            for k,r in self.results.items():
                if k[0]==symbol and k[1]==days and k[4]==offset and r.get("status")=="complete" and r["start"]==start and r["end"]==end:
                    comparison.append({"model":k[2],"management":k[3],**r["summary"]})
        return {**result,"comparison":comparison}
    def start(self,symbol,days,increment,model=VERSION,management="ladder",offset=0):
        key=(symbol,days,model,management,offset)
        old=self.status(*key)
        if old.get("status")=="complete" and time.time()-old.get("computed_at",0)<3600: return old
        if self.task and not self.task.done():
            return old if self.running==key else {"status":"busy","message":"Another replay is running. Try again shortly."}
        self.running=key
        self.results[key]={"status":"running","message":"Preparing historical candles…"}
        self.task=asyncio.create_task(self.run(symbol,days,increment,model,management,offset))
        return self.results[key]
    async def run(self,symbol,days,increment,model,management,offset):
        key=(symbol,days,model,management,offset)
        # Reuse exactly the same market window for each comparison in an hour.
        history_key=(symbol,days,offset)
        cached=self.histories.get(history_key)
        try:
            if cached and time.time()-cached[0]<3600:
                _,start,end,history=cached
            else:
                end=(int(time.time())-(60 if model in VISION_REPLAYS else 0))//900*900-offset*86400;start=end-days*86400
                history={}
            frames={**FRAMES,"M5":300} if model in VISION_REPLAYS else needed(model if model not in (V41,V42,V42A) else V4_MODELS[1]) if model in M5_MODELS else FRAMES
            missing=[f for f in frames if f not in history]
            if missing:
                con=HistoryConnection()
                try:
                    for f in missing:
                        self.results[key]={"status":"running","message":f"Loading {f} historical candles…"}
                        history[f]=await history_for(symbol,f,start,end,con,allow_gaps=True)
                finally:
                    await con.close()
            self.histories[history_key]=(time.time(),start,end,history)
            # Retain a bounded candle cache on the shared live analysis service.
            def history_rows():
                return sum(len(rows) for _,_,_,h in self.histories.values() for rows in h.values())
            while len(self.histories)>4 or (len(self.histories)>1 and history_rows()>180_000):
                victim=next(k for k in self.histories if k!=history_key)
                self.histories.pop(victim)
            self.results[key]={"status":"running","message":"Replaying closed candles…","progress":0}
            loop=asyncio.get_running_loop()
            def report(percent):
                def publish():
                    if self.results.get(key,{}).get("status")=="running":
                        self.results[key]={"status":"running","message":f"Replaying closed candles… {percent}%","progress":percent}
                loop.call_soon_threadsafe(publish)
            result=await asyncio.to_thread(replay,symbol,history,start,end,increment,model,management,on_progress=report)
            result["computed_at"]=int(time.time())
            self.results[key]=result
        except Exception as exc:
            self.results[key]={"status":"error","message":str(exc)[:220]}
        finally:
            while len(self.results)>12 or (len(self.results)>1 and sum(len(r.get("candles",[])) for r in self.results.values())>180_000):
                victim=next(k for k in self.results if k!=key)
                del self.results[victim]
    async def close(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task,return_exceptions=True)
