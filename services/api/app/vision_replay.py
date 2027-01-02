"""Historical rule-only comparison. No historical OpenAI decisions are fabricated."""
from bisect import bisect_right
from app.market_data import TIMEFRAMES
from app.vision import FRAMES
from app.vision_v2 import ACTIVE, arm, advance, apply_review, watch_needs_refresh
from app.vision_v21 import (REPLAY, BASELINE_REPLAY, SCAN_SECONDS, LIVE_SCAN_SECONDS, market_plan,
    pick_plan, arm21, seed_sweep, advance21)
from app.vision_performance import recorded_r

def as_signal(d,model):
    p=d["plan"];n=len(p["targets"]);net,exit_at,status=recorded_r(d)
    state=("win" if net>0 else "loss" if net<0 else "breakeven") if net is not None else "active" if d.get("entry_at") is not None and d["stage"]=="entered" else "ready" if d["stage"]=="ready" else "unresolved" if d["stage"]=="unverified" else "invalidated" if d["stage"]=="invalidated" else "expired"
    z=d.get("projection_zone") or {"id":d["event_key"]+":pool","side":d["side"],"frame":d["liquidity"]["frame"],"level":d["liquidity"]["price"],"lower":d["liquidity"]["price"],"upper":d["liquidity"]["price"],"at":d["liquidity"]["time"],"touches":1,"kind":"sweep_watch"}
    ready=(d.get("confirmation_at") or d["published_at"])+300
    return {"id":d["event_key"],"symbol":d["symbol"],"method":model,"management":"ladder","execution_seconds":300,
            "side":d["side"],"zone":{**z,"plan":None},"state":state,"ready_at":ready,"filled_at":d.get("entry_at"),
            "closed_at":exit_at,"last_checked":d["last_processed"]+300,"net_r":net,"close_reason":d.get("reason"),"hits":d.get("hit_times",[]),
            "plan":{"side":d["side"],"model":"ai_vision","source_frame":d["liquidity"]["frame"],"entry":p["entry"],"stop_loss":p["stop_loss"],"invalidation":p["stop_loss"],
             "targets":[{"price":v,"frame":d["target"]["frame"],"at":ready,"r":i+1} for i,v in enumerate(p["targets"])],
             "rr":n,"objective":{"price":p["target"],"frame":d["target"]["frame"],"max_r":p["rr"],"capped":n>=12},
             "status":"trigger_observed","entry_mode":"next_open","entry_frame":"M5","reaction_at":None,"trigger_at":ready,
             "confirmation":{"sweep_at":d.get("sweep_at"),"swept_level":d["liquidity"]["price"]}}}

def run_vision_replay(symbol,history,start,end,pip,model,on_progress=None):
    times={f:[c["time"]+TIMEFRAMES[f] for c in history[f]] for f in FRAMES}
    segments={};gaps={}
    for f in FRAMES:
        starts=[];seg=0;missing=0;sec=TIMEFRAMES[f]
        for i,c in enumerate(history[f]):
            if i and c["time"]-history[f][i-1]["time"]!=sec:
                seg=i;missing+=max(0,(c["time"]-history[f][i-1]["time"])//sec-1)
            starts.append(seg)
        segments[f]=starts
        if missing:gaps[f]=missing
    bars=history["M5"];active=None;previous=None;consumed=set();records=[];skipped=0;processed=0;total=max(1,(end-start)//300);reported=-5
    def save(d):
        if d.get("confirmation_at") is not None or d.get("entry_at") is not None:records.append(d)
    for i,c in enumerate(bars):
        now=c["time"]+300
        if not start<now<=end:continue
        processed+=1;percent=min(100,processed*100//total)
        if on_progress and percent>=reported+5:on_progress(percent);reported=percent
        local=bars[max(segments["M5"][i],i-298):i+1]
        if active:
            if c["time"]<active["last_processed"]+300:continue
            if c["time"]!=active["last_processed"]+300:
                active.update(stage="unverified",reason="Missing execution candle; outcome unknown.")
            elif model==REPLAY:
                active=advance21(active,local,now,observed_at=now+5)
            else:
                old=active.get("hit_count",0);active=advance(active,local,now)
                if active["stage"]=="review_pending":active=apply_review(active,True,"Rule-only baseline; simulated review at close +5s.",now+5)
                hits=list(active.get("hit_times",[]))
                hits.extend({"tp":j+1,"at":c["time"],"price":active["plan"]["targets"][j]} for j in range(old,active.get("hit_count",0)))
                active["hit_times"]=hits
            if active["stage"] in ("watch","swept") and not active.get("weak_break_at") and watch_needs_refresh({**active,"stage":"watch"},local):
                active.update(stage="missed",watch_renewal=True,reason="Past watch saved; new structure required.")
            if active["stage"] in ACTIVE:continue
            save(active);previous=active;active=None
        if now%(LIVE_SCAN_SECONDS if model==REPLAY else SCAN_SECONDS):continue
        h={}
        for f in FRAMES:
            idx=bisect_right(times[f],now)
            h[f]=history[f][max(0,idx-299,segments[f][idx-1] if idx else 0):idx]
        if any(len(h[f])<50 or h[f][-1]["time"]+TIMEFRAMES[f]!=now//TIMEFRAMES[f]*TIMEFRAMES[f] for f in FRAMES):
            skipped+=1;continue
        a=market_plan(symbol,h,now,pip)
        for candidate,_ in pick_plan(symbol,a,{},c["close"],c["close"],pip,previous,local,prefer_original=model==REPLAY):
            new=seed_sweep(arm21(candidate,symbol,now+5),local,now) if model==REPLAY else arm(candidate,symbol,now+5)
            if new["event_key"] in consumed:continue
            consumed.add(new["event_key"]);active=new;break
    if active:save(active)
    results=[as_signal(d,model) for d in records]
    closed=[s for s in results if s["net_r"] is not None]
    wins=sum(s["net_r"]>0 for s in closed);losses=sum(s["net_r"]<0 for s in closed)
    cum=peak=dd=0.
    for s in closed:
        cum+=s["net_r"];peak=max(peak,cum);dd=max(dd,peak-cum)
    gw=sum(s["net_r"] for s in closed if s["net_r"]>0);gl=-sum(s["net_r"] for s in closed if s["net_r"]<0)
    # Keep only the chart context necessary to inspect every recorded trade.
    # For long histories this may still be large; data is real OHLC, never synthesized.
    intervals=[]
    for s in results:
        lo=s["ready_at"]-30*300;hi=s["last_checked"]+30*300
        intervals.append((lo,hi))
    merged=[]
    for lo,hi in sorted(intervals):
        if merged and lo<=merged[-1][1]:merged[-1][1]=max(merged[-1][1],hi)
        else:merged.append([lo,hi])
    selected=[];j=0
    for c in bars:
        while j<len(merged) and c["time"]>merged[j][1]:j+=1
        if j<len(merged) and merged[j][0]<=c["time"]<=merged[j][1]:selected.append(c)
    return {"status":"complete","symbol":symbol,"method":model,"management":"ladder","start":start,"end":end,
            "trades":results,"execution_frame":"M5","candles":selected,"rule_only":True,
            "coverage":{"expected_execution_bars":total,"available_execution_bars":processed,"missing_execution_bars":max(0,total-processed),
                        "skipped_evaluation_bars":skipped,"missing_by_frame":gaps,"unresolved":sum(s["state"]=="unresolved" for s in results)},
            "summary":{"signals":len(results),"filled":sum(s["filled_at"] is not None for s in results),"closed":len(closed),"wins":wins,"losses":losses,"breakeven":len(closed)-wins-losses,
                       "win_rate":round(100*wins/len(closed),2) if closed else None,"unfilled":sum(s["filled_at"] is None for s in results),"open":sum(s["state"] in ("ready","active") for s in results),
                       "total_r":round(cum,5),"expectancy_r":round(cum/len(closed),4) if closed else None,"max_drawdown_r":round(dd,4),"profit_factor":round(gw/gl,3) if gl else None,
                       "tp1_touched":sum(bool(s["hits"]) for s in closed),"tp2_touched":sum(len(s["hits"])>=2 for s in closed),"tp3_touched":sum(len(s["hits"])>=3 for s in closed)}}
