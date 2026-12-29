"""V4 sweep-first experimental model. All information is closed-candle causal.

Four fixed hypotheses, not LowKeyFX certified rules or measured order-book liquidity.
A: M5 close through pre-sweep internal pivot, next open.
B: same confirmation, broken-level retest.
C: same confirmation + three-candle imbalance, midpoint retest.
D: same M5 confirmation then first M1 rejection of the broken level, next M1 open.
"""
from app.structure import find_pivots,data_issue,closed_candles
from app.advanced import structure_context,_stop
from app.apa import target_levels,r_targets
from app.price_map import FRAMES

A="liquidity-v4-a"; B="liquidity-v4-b"; C="liquidity-v4-c"; D="liquidity-v4-d"
MODELS=(A,B,C,D)
FRAMES_V4={**FRAMES,"M5":300,"M1":60}
POOL_FRAMES=("D1","H4","H1","M30")
SWEEP_WINDOW=12 # 60 minutes to confirm
RECLAIM_BARS=3
RETEST_BARS=6 # 30 minutes
MICRO_LOOKBACK=24

def _memo(cache,key,make):
    if cache is None:return make()
    if key not in cache:cache[key]=make()
    return cache[key]

def _key(f,bars):return (f,bars[0]["time"],bars[-1]["time"])

def frame_for(model):return "M1" if model==D else "M5" if model in MODELS else "M15"

def needed(model):return {f:FRAMES_V4[f] for f in (*FRAMES,"M5",*(("M1",) if model==D else ()))}

def closed_history(history,now,model=A):
    frames=needed(model)
    if any(data_issue(history.get(f,[]),sec,now) for f,sec in frames.items()):return None
    result={f:closed_candles(history[f],sec,now) for f,sec in frames.items()}
    # Do not announce a fresh signal from a candle that should already have
    # been superseded by a completed candle. The live feed may still be loading.
    if any(result[f][-1]["time"]+sec!=now//sec*sec for f,sec in frames.items()):return None
    return result

def _pools(h,frame,cache):
    bars=h[frame];sec=FRAMES[frame];width=3 if frame in ("D1","H4","H1") else 2
    def make():
        pivots=find_pivots(bars,width,width)
        result=[]
        for p in pivots[-90:]:
            buy=p.kind=="swing_low";key="low" if buy else "high";known=bars[p.confirmed_index]["time"]+sec
            # A prior higher-frame wick consumes the level. Do not use candles
            # that close inside the M5 sweep-search horizon for this test.
            result.append({"frame":frame,"at":p.time,"known_at":known,"price":p.price,"side":"buy" if buy else "sell","index":p.confirmed_index})
        return result
    return _memo(cache,("v4-pools",*_key(frame,bars)),make)

def _available_pools(h,side,cutoff,cache=None,pool_provider=None,pool_frames=POOL_FRAMES):
    """Pools known before cutoff, never breached before the recent M5 search.

    Use the source frame from anchor confirmation until M5 coverage begins.
    An overlapping earlier HTF candle that breached the pool is conservatively
    discarded because its intrabar order is unknowable.
    """
    bars=h["M5"];start=bars[0]["time"];buy=side=="buy";key="low" if buy else "high"
    def breached(c,p):return c[key]<p if buy else c[key]>p
    out=[]
    for f in pool_frames:
        high=h[f];sec=FRAMES_V4[f]
        for a in (pool_provider or _pools)(h,f,cache):
            if a["side"]!=side or a["known_at"]>cutoff:continue
            p=a["price"]
            if a["known_at"]<start:
                # Require full coverage between anchor and search. Frame itself
                # has the pivot and all subsequent bars in the same window.
                if any(breached(c,p) for c in high[a["index"]+1:] if c["time"]<start and c["time"]+sec<=cutoff):continue
                # If the source candle overlapping M5 start is not completed
                # prior to cutoff, the missing part cannot be verified.
                if not any(c["time"]<=start<c["time"]+sec for c in high):continue
            # The caller checks the actual first M5 breach after known_at.
            out.append(a)
    return out

def _sweeps(h,side,cache=None,pool_provider=None,pool_frames=POOL_FRAMES,sweep_window=SWEEP_WINDOW):
    bars=h["M5"];buy=side=="buy";key="low" if buy else "high"
    first_recent=bars[-sweep_window]["time"]; now=bars[-1]["time"]+300
    out=[]
    for a in _available_pools(h,side,now-300,cache,pool_provider,pool_frames):
        level=a["price"]
        # Fast rejection before scanning the whole window.
        recent=bars[-sweep_window:]
        if not any(c[key]<level if buy else c[key]>level for c in recent):continue
        first=next((i for i,c in enumerate(bars) if c["time"]>=a["known_at"] and (c[key]<level if buy else c[key]>level)),None)
        if first is None or bars[first]["time"]<first_recent:continue
        reclaim=next((i for i in range(first,min(len(bars),first+RECLAIM_BARS)) if (bars[i]["close"]>level if buy else bars[i]["close"]<level)),None)
        if reclaim is None:continue
        extreme=(min if buy else max)(c[key] for c in bars[first:reclaim+1])
        # Once reclaimed, a close back outside or a new sweep extreme invalidates
        # this particular idea. No second entry from the same swept pool.
        after=bars[reclaim+1:]
        if any((c["close"]<=level or c[key]<extreme) if buy else (c["close"]>=level or c[key]>extreme) for c in after):continue
        out.append({"anchor":a,"side":side,"first":first,"reclaim":reclaim,"extreme":extreme,"at":bars[first]["time"],"reclaim_at":bars[reclaim]["time"]+300})
    return sorted(out,key=lambda s:(-s["at"],pool_frames.index(s["anchor"]["frame"]),abs(s["anchor"]["price"]-s["extreme"])))

def _shift(h,sweep,pivots):
    bars=h["M5"];buy=sweep["side"]=="buy";kind="swing_high" if buy else "swing_low"
    known=[p for p in pivots if p.kind==kind and p.confirmed_index<sweep["first"] and p.index>=sweep["first"]-MICRO_LOOKBACK]
    if not known:return None
    p=known[-1];level=p.price
    if (level<=sweep["anchor"]["price"] if buy else level>=sweep["anchor"]["price"]):return None
    # Must be the first close through a pre-sweep, still-unbroken internal pivot.
    if any((c["close"]>level if buy else c["close"]<level) for c in bars[p.confirmed_index+1:sweep["reclaim"]]):return None
    for i in range(sweep["reclaim"],len(bars)):
        c=bars[i]
        if (c["close"]>level if buy else c["close"]<level):
            # A directional close, body >= half the candle, not a wick.
            if c["high"]<=c["low"] or (c["close"]-c["open"])*(1 if buy else -1)<.5*(c["high"]-c["low"]):return None
            return {"index":i,"bar":c,"at":c["time"]+300,"level":level,"pivot_at":p.time}
    return None

def _zone(symbol,s,kind="liquidity_reclaim"):
    a=s["anchor"];p=a["price"];extreme=s.get("extreme",p);at=s.get("reclaim_at",a["known_at"])
    return {"id":f"v4:{symbol}:{s['side']}:{a['frame']}:{a['at']}:{at}","side":s["side"],"frame":a["frame"],"lower":min(p,extreme),"upper":max(p,extreme),"level":p,"at":a["at"],"basis_time":at,"sweep_at":s.get("at"),"touches":1,"kind":kind,"plan":None}

def _opposing(h,side,ref,cache):
    key=("v4-targets",*(_key(f,h[f]) for f in ("H1","H4","D1")))
    levels=_memo(cache,key,lambda:target_levels(h,FRAMES))
    buy=side=="buy"
    # Higher-frame pivots must also be untouched by newer completed M5 candles.
    # A forming higher candle has not yet reported those excursions.
    out=[]
    for x in levels:
        if x["side"]!=side or (x["price"]<=ref if buy else x["price"]>=ref):continue
        if any((c["high"]>=x["price"] if buy else c["low"]<=x["price"]) for c in h["M5"] if c["time"]>=x["known_at"]):continue
        out.append(x)
    return out

def _build(symbol,h,s,shift,model,increment,entry,entry_mode,ready,cache,target_provider=None):
    side=s["side"];buy=side=="buy";stop=_stop(s["extreme"],buy,increment);risk=abs(entry-stop)
    frame=frame_for(model);secs=FRAMES_V4[frame];curr=h[frame][-1]
    if stop<=0 or risk<=0 or (stop>=entry if buy else stop<=entry) or (increment and risk<3*increment):return None
    levels=(target_provider or _opposing)(h,side,max(entry,curr["close"]) if buy else min(entry,curr["close"]),cache)
    if not levels:return None
    first=min(levels,key=lambda x:abs(x["price"]-entry))
    if abs(first["price"]-entry)<2*risk:return None
    targets,objective=r_targets(entry,stop,side,levels,increment)
    if len(targets)<2:return None
    if (curr["high"]>=targets[-1]["price"] if buy else curr["low"]<=targets[-1]["price"]):return None
    ctx=structure_context(h,cache);a=s["anchor"];z=_zone(symbol,s)
    direction="bullish" if buy else "bearish"
    setup_type="continuation" if ctx["H4"]["bias"]==direction else "countertrend" if ctx["H4"]["bias"]!="undetermined" else "neutral"
    rule={A:"M5 closed internal structure shift; next M5 open",B:"First retest of broken M5 internal pivot",C:"M5 shift with three-candle imbalance; midpoint retest",D:"M5 shift then first M1 retest rejection; next M1 open"}[model]
    plan={"side":side,"model":"liquidity_reclaim","source_frame":a["frame"],"entry":entry,"stop_loss":stop,"invalidation":s["extreme"],"targets":targets,"rr":round(targets[-1]["r"],2),"objective":objective,"status":"trigger_observed","trigger_at":ready,"reaction_at":s["reclaim_at"],"entry_rule":rule,"entry_mode":entry_mode,"entry_frame":frame,
          "confirmation":{"setup_type":setup_type,"anchor_frame":a["frame"],"swept_level":a["price"],"anchor_level":a["price"],"sweep_at":s["at"],"reaction_at":s["reclaim_at"],"m5_shift_at":shift["at"],"m5_shift_level":shift["level"],"entry_level":entry,"entry_estimate":entry,"protected_h4":ctx["H4"]["protected"],"first_opposing_level":first["price"]}}
    # FVG as a visible price interval, not a claim of resting orders.
    if model==C:plan["confirmation"]["fvg"]=shift["fvg"]
    z["plan"]=plan
    return {"id":f"{model}:{symbol}:{a['frame']}:{a['at']}:{s['at']}:{ready}","symbol":symbol,"side":side,"zone":z,"plan":plan,"state":"ready","ready_at":ready,"filled_at":None,"closed_at":None,"last_checked":ready,"hits":[],"net_r":None,"close_reason":None,"method":model,"execution_seconds":secs,"pending_bars":RETEST_BARS,"cancel_on_first_target":True,"price_increment":increment}

def _m5_shifts(h,cache=None):
    bars=h["M5"]
    key=("v4-shifts",*(_key(f,h[f]) for f in (*POOL_FRAMES,"M5")))
    def make():
        # A fresh close-through requires a prior confirmed micro pivot.
        pivots=find_pivots(bars,2,2)
        out=[]
        for side in ("buy","sell"):
            buy=side=="buy"
            # At least one recent close cross of an internal pivot must exist.
            recent=bars[-7:]
            if not any(p.kind==("swing_high" if buy else "swing_low") and p.index>=len(bars)-SWEEP_WINDOW-MICRO_LOOKBACK and
                       any((a["close"]<=p.price<b["close"] if buy else a["close"]>=p.price>b["close"]) for a,b in zip(recent,recent[1:])) for p in pivots):continue
            for s in _sweeps(h,side,cache):
                sh=_shift(h,s,pivots)
                if sh:out.append((s,sh))
        return sorted(out,key=lambda pair:(-pair[1]["at"],-pair[0]["at"],POOL_FRAMES.index(pair[0]["anchor"]["frame"])))
    return _memo(cache,key,make)

def candidate_v4(symbol,history,now,increment,model=A,cache=None):
    if model not in MODELS:raise ValueError("Unknown V4 variant")
    h=closed_history(history,now,model)
    if h is None:return None
    return candidate_closed(symbol,h,increment,model,cache)

def candidate_closed(symbol,h,increment,model=A,cache=None):
    frame=frame_for(model);secs=FRAMES_V4[frame];curr=h[frame][-1];ready=curr["time"]+secs
    for s,shift in _m5_shifts(h,cache):
        buy=s["side"]=="buy"
        if model==D:
            if not 0<=ready-shift["at"]<=RETEST_BARS*300:continue
            level=shift["level"];after=[c for c in h["M1"] if c["time"]>=shift["at"]]
            touched=next((c for c in after if c["low"]<=level),None) if buy else next((c for c in after if c["high"]>=level),None)
            if not touched or touched["time"]!=curr["time"]:continue
            if (touched["close"]<=max(level,touched["open"]) if buy else touched["close"]>=min(level,touched["open"])):continue
            if any(c["low"]<=s["extreme"] if buy else c["high"]>=s["extreme"] for c in after):continue
            entry=curr["close"];mode="next_open"
        else:
            if shift["at"]!=ready:continue
            if model==A:entry=curr["close"];mode="next_open"
            elif model==B:entry=shift["level"];mode="retest"
            else:
                i=shift["index"]
                if i<2:continue
                old=h["M5"][i-2]
                lo,hi=(old["high"],curr["low"]) if buy else (curr["high"],old["low"])
                if hi<=lo:continue
                shift={**shift,"fvg":{"lower":lo,"upper":hi}};entry=(lo+hi)/2;mode="retest"
        # Retest limit must not be marketable at confirmation.
        if mode=="retest" and (entry>=curr["close"] if buy else entry<=curr["close"]):continue
        plan=_build(symbol,h,s,shift,model,increment,entry,mode,ready,cache)
        if plan:return plan
    return None

def watch_v4(symbol,history,now):
    h=closed_history(history,now)
    if h is None:return {"watch":"unavailable","zone":None,"major":[],"structure":{},"reason":"Waiting for complete M5 and higher-timeframe candles."}
    ctx=structure_context(h);major=[];ref=h["M5"][-1]["close"]
    for side in ("buy","sell"):
        buy=side=="buy";k="low" if buy else "high";pools=_available_pools(h,side,now)
        valid=[a for a in pools if (a["price"]<ref if buy else a["price"]>ref) and not any((c[k]<a["price"] if buy else c[k]>a["price"]) for c in h["M5"] if c["time"]>=a["known_at"])]
        # Nearest untouched liquidity on either side. More distant pools remain
        # research candidates; show only the nearest per side/frame for clarity.
        for f in POOL_FRAMES:
            options=[a for a in valid if a["frame"]==f]
            if options:
                a=min(options,key=lambda a:abs(ref-a["price"]))
                major.append(_zone(symbol,{"anchor":a,"side":side},"liquidity_level"))
    sweeps=sorted([s for side in ("buy","sell") for s in _sweeps(h,side)],key=lambda s:-s["at"])
    base={"major":major,"structure":ctx,"zone":None}
    if sweeps:
        s=sweeps[0]
        shifts=_m5_shifts(h)
        if any(s["at"]==x["at"] and s["side"]==x["side"] for x,_ in shifts):
            return {**base,"watch":"wait","zone":_zone(symbol,s),"reason":"Sweep and M5 shift observed. No eligible new entry; wait for fresh liquidity."}
        return {**base,"watch":s["side"]+"_reaction","zone":_zone(symbol,s),"reason":"Liquidity swept and reclaimed. Waiting for a fresh closed M5 shift and sufficient room to opposing liquidity."}
    if major:
        z=min(major,key=lambda z:abs(z["level"]-ref))
        return {**base,"watch":z["side"],"zone":z,"reason":"Watching untouched higher-timeframe liquidity. No entry without a sweep and M5 confirmation."}
    return {**base,"watch":"wait","reason":"No fresh eligible liquidity pool."}
