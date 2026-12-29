"""V4.2 paper hypothesis: external direction/target, internal pullback sweeps.

The H4 protected external structure sets direction. D1 and H1 are context
rather than mandatory alignment. Internal M30/M15 pools (M5 pools only in expanded A audit) need a confirmed
prominent local turn and departure or a confirmed equal-extreme cluster.
No entry without a first sweep, reclaim, closed M5 shift, 2R clearance
and first retest. All decisions use completed candles only.
"""
from statistics import median
from app.advanced import structure_context,_stop
from app.structure import find_pivots
from app.selective import strong_pools,target_pool
from app.liquidity import (B, FRAMES_V4, POOL_FRAMES, MICRO_LOOKBACK,
    _memo,_key,_available_pools,_sweeps,_shift,_zone,_build,closed_history)

VERSION="liquidity-v42"
EXPANDED="liquidity-v42-a"
SOURCES=(*POOL_FRAMES,"M15")
EXPANDED_SOURCES=(*SOURCES,"M5")
INTERNAL=("M30","M15","M5")
LOOKBACK=6
SWEEP_WINDOW=24 # up to 2 hours for the first sweep/shift
PENDING_BARS=12 # up to 1 hour for a retest
AGE={"M30":12*3600,"M15":6*3600,"M5":4*3600}

def local_pools(h,frame,cache=None):
    """Known internal turning points, not every small zigzag.

    At confirmation, a strict two-sided pivot must have either a new local
    extreme over six preceding bars and >=1 median candle range of departure,
    or a confirmed near-equal extreme cluster. No retroactive promotion.
    """
    bars=h[frame];sec=FRAMES_V4[frame]
    def make():
        pivots=find_pivots(bars,2,2);out=[]
        for p in pivots[-90:]:
            if p.index<LOOKBACK:continue
            low=p.kind=="swing_low";sign=1 if low else -1;edge="low" if low else "high"
            base=bars[p.index-LOOKBACK:p.index]
            scale=median(c["high"]-c["low"] for c in base)
            if scale<=0:continue
            external=all((c[edge]-p.price)*sign>=0 for c in base)
            departure=max((c["close"]-p.price)*sign for c in bars[p.index+1:p.confirmed_index+1])
            reason=None
            if external and departure>=scale:reason="internal turn + departure"
            else:
                for q in reversed(pivots):
                    if q.confirmed_index>=p.index or q.kind!=p.kind or p.index-q.index>24:continue
                    if abs(q.price-p.price)>.2*scale:continue
                    if (p.price-q.price)*sign>0:continue # anchor the outer wick
                    if not any((c[edge]-p.price)*sign<0 for c in bars[q.index+1:p.index]):
                        reason="internal equal extremes";break
            if reason:
                out.append({"frame":frame,"price":p.price,"side":"buy" if low else "sell",
                            "at":p.time,"known_at":bars[p.confirmed_index]["time"]+sec,"index":p.confirmed_index,"strength":reason})
        return out
    return _memo(cache,("v42-local",*_key(frame,bars)),make)

def pools(h,frame,cache=None):
    if frame not in INTERNAL:return strong_pools(h,frame,cache)
    now=h["M5"][-1]["time"]+300
    return [p for p in local_pools(h,frame,cache) if now-p["known_at"]<=AGE[frame]]

def context_side(h,cache=None):
    ctx=structure_context(h,cache);st=ctx["H4"];bias=st["bias"]
    if bias not in ("bullish","bearish") or st["protected"] is None:return ctx,None,None
    side="buy" if bias=="bullish" else "sell"
    ref=h["M5"][-1]["close"]
    if (ref<=st["protected"] if side=="buy" else ref>=st["protected"]):return ctx,None,None
    return ctx,side,"countertrend" if ctx["D1"]["bias"] not in (bias,"undetermined") else "continuation"

def pullback_pool(a,ctx,side):
    """Internal levels must belong to the current intact H4 directional leg."""
    if a["frame"] not in INTERNAL:return True
    st=ctx["H4"];edge=st["protected"]
    return a["at"]>=st["protected_at"] and (a["price"]>edge if side=="buy" else a["price"]<edge)

def micro_pivots(h,cache=None):
    bars=h["M5"]
    return _memo(cache,("v42-micro",*_key("M5",bars)),lambda:find_pivots(bars,2,2))

def sweeps(h,side,ctx,cache=None,model=VERSION):
    sources=EXPANDED_SOURCES if model==EXPANDED else SOURCES
    return [s for s in _sweeps(h,side,cache,pools,sources,SWEEP_WINDOW) if pullback_pool(s["anchor"],ctx,side)]

def prospective_shift(h,s,pivots):
    bars=h["M5"];buy=s["side"]=="buy";kind="swing_high" if buy else "swing_low"
    candidates=[p for p in pivots if p.kind==kind and p.confirmed_index<s["first"] and p.index>=s["first"]-MICRO_LOOKBACK]
    if not candidates:return None
    p=candidates[-1]
    if p.price<=s["anchor"]["price"] if buy else p.price>=s["anchor"]["price"]:return None
    return p.price

def build(symbol,h,s,sh,increment,cache=None,model=VERSION):
    curr=h["M5"][-1];side=s["side"];entry=sh["level"]
    # Retest is a conditional limit, never an inferred historical fill.
    if entry>=curr["close"] if side=="buy" else entry<=curr["close"]:return None
    plan=_build(symbol,h,s,sh,B,increment,entry,"retest",sh["at"],cache,target_provider=target_pool)
    if not plan:return None
    plan["id"]=model+plan["id"][len(B):];plan["method"]=model
    plan["zone"]["id"]=model+plan["zone"]["id"][2:]
    plan["zone"]["strength"]=s["anchor"]["strength"]
    plan["plan"]["entry_rule"]="Intact H4 context → internal/external sweep → M5 shift → first retest"
    plan["plan"]["confirmation"].update(sweep_strength=s["anchor"]["strength"],sweep_class="internal" if s["anchor"]["frame"] in INTERNAL else "external")
    plan["pending_bars"]=PENDING_BARS
    return plan

def candidate_closed(symbol,h,increment,cache=None,model=VERSION):
    ctx,side,setup_type=context_side(h,cache)
    if not side:return None
    bars=h["M5"];ready=bars[-1]["time"]+300;buy=side=="buy"
    pivots=micro_pivots(h,cache)
    prior,curr=bars[-2:]
    if not any(p.kind==("swing_high" if buy else "swing_low") and p.index>=len(bars)-SWEEP_WINDOW-MICRO_LOOKBACK and
               (prior["close"]<=p.price<curr["close"] if buy else prior["close"]>=p.price>curr["close"]) for p in pivots):return None
    for s in sweeps(h,side,ctx,cache,model):
        sh=_shift(h,s,pivots)
        if not sh or sh["at"]!=ready:continue
        plan=build(symbol,h,s,sh,increment,cache,model)
        if plan:
            plan["plan"]["confirmation"]["setup_type"]=setup_type
            return plan
    return None

def candidate(symbol,history,now,increment):
    h=closed_history(history,now,B)
    return candidate_closed(symbol,h,increment) if h else None

def watch(symbol,history,now,increment=None):
    h=closed_history(history,now,B)
    if not h:return {"watch":"unavailable","zone":None,"major":[],"structure":{},"stage":"unavailable","reason":"Waiting for fresh closed candles."}
    cache={};ctx,side,setup_type=context_side(h,cache);ref=h["M5"][-1]["close"]
    base={"major":[],"structure":ctx,"zone":None,"setup_type":setup_type,"direction":side,"stage":"wait","daily_context":ctx["D1"]["bias"],"h1_context":ctx["H1"]["bias"]}
    if not side:return {**base,"watch":"wait","reason":"H4 has no intact confirmed direction."}
    objective=target_pool(h,side,ref,cache)
    if objective:
        a=objective[0];z=_zone(symbol,{"anchor":a,"side":side},"target_liquidity")
        z["strength"]=a["strength"];base["major"]=[z]
    pivots=micro_pivots(h,cache)
    recent=sweeps(h,side,ctx,cache)
    if recent:
        # Prefer fresh valid shift, then latest reclaimed sweep. This keeps the
        # development marking consistent with the entry engine.
        fresh=[(s,_shift(h,s,pivots)) for s in recent]
        current=next(((s,sh) for s,sh in fresh if sh and sh["at"]==now//300*300),fresh[0])
        s,sh=current
        z=_zone(symbol,s);z["strength"]=s["anchor"]["strength"]
        z["confirm_level"]=prospective_shift(h,s,pivots)
        z["sweep_class"]="internal" if s["anchor"]["frame"] in INTERNAL else "external"
        if sh:
            z["shift_at"]=sh["at"];z["confirm_level"]=sh["level"]
            plan=build(symbol,h,s,sh,increment,cache) if sh["at"]==now//300*300 else None
            reason="M5 shift closed. Waiting for first retest." if plan else "Shift observed; no new executable retest plan."
            if not plan and sh["at"]==now//300*300:
                stop=_stop(s["extreme"],side=="buy",increment);risk=abs(sh["level"]-stop)
                if not objective:reason="M5 shift observed; no fresh directional target."
                elif abs(objective[0]["price"]-sh["level"])<2*risk:reason="M5 shift observed; less than 2R to target."
            return {**base,"zone":z,"watch":side+"_reaction" if plan else "wait","stage":"shift" if plan else "blocked","reason":reason}
        return {**base,"zone":z,"watch":side+"_reaction","stage":"swept","reason":"Liquidity reclaimed. Waiting for a closed M5 shift." if z["confirm_level"] is not None else "Liquidity reclaimed. Waiting for a valid M5 structure level."}
    buy=side=="buy";edge="low" if buy else "high"
    valid=[a for a in _available_pools(h,side,now,cache,pools,SOURCES) if pullback_pool(a,ctx,side) and
           (a["price"]<ref if buy else a["price"]>ref) and not any((c[edge]<a["price"] if buy else c[edge]>a["price"]) for c in h["M5"] if c["time"]>=a["known_at"])]
    if not valid:return {**base,"watch":"wait","reason":"No fresh meaningful internal or external sweep level."}
    a=min(valid,key=lambda a:(abs(a["price"]-ref),SOURCES.index(a["frame"])))
    z=_zone(symbol,{"anchor":a,"side":side},"sweep_watch")
    z["strength"]=a["strength"];z["sweep_class"]="internal" if a["frame"] in INTERNAL else "external"
    # Even without an eligible target, retain the useful watch level, but
    # do not show a 'buy ready/sell ready' or fabricate an entry.
    return {**base,"zone":z,"watch":side if objective else "wait","stage":"watch","reason":"Watching internal pullback liquidity; no entry yet." if a["frame"] in INTERNAL and objective else "Watching strong external liquidity; no entry yet." if objective else "Sweep level mapped; no fresh directional target yet."}
