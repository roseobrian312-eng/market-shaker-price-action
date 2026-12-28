"""V4.1: directional, selective liquidity + causal M5 retest paper entries.

Independent interpretation of the user's sweep-first workflow. OHLC liquidity
is inferred, not a measured order book. Rules fixed before comparative replay.
"""
from statistics import median
from app.advanced import structure_context, _side_info
from app.structure import find_pivots
from app.price_map import FRAMES
from app.liquidity import (B, POOL_FRAMES, SWEEP_WINDOW, MICRO_LOOKBACK,
    _memo, _key, _available_pools, _sweeps, _shift, _zone, _build, closed_history)

VERSION="liquidity-v41"
EXTERNAL_LOOKBACK=12
PROOF_WINDOW=12

def strong_pools(h,frame,cache=None):
    """Strength must be established before a sweep, not after observing it.

    A confirmed pivot qualifies via one of: external prominence + departure,
    a displacement close through the preceding opposite pivot, or a confirmed
    equal-high/low cluster. A simple swing marker alone never qualifies.
    """
    bars=h[frame];sec=FRAMES[frame];width=3 if frame!="M30" else 2
    def make():
        pivots=find_pivots(bars,width,width);out=[]
        for p in pivots[-90:]:
            if p.index<EXTERNAL_LOOKBACK:continue
            low=p.kind=="swing_low";sign=1 if low else -1;edge="low" if low else "high"
            scale=median(c["high"]-c["low"] for c in bars[p.index-EXTERNAL_LOOKBACK:p.index])
            if scale<=0:continue
            prior=bars[p.index-EXTERNAL_LOOKBACK:p.index]
            proofs=[]
            external=all((c[edge]-p.price)*sign>=0 for c in prior)
            departure=max((c["close"]-p.price)*sign for c in bars[p.index+1:p.confirmed_index+1])
            if external and departure>=1.5*scale:
                proofs.append((p.confirmed_index,"external prominence"))
            equals=[q for q in pivots if q.kind==p.kind and q.confirmed_index<p.index and p.index-q.index<=36 and abs(q.price-p.price)<=.2*scale]
            if equals:
                q=equals[-1]
                # Use the outer actual wick as the pool; neither member can
                # have been materially exceeded between the two confirmed pivots.
                outer=min(p.price,q.price) if low else max(p.price,q.price)
                if p.price==outer and not any((c[edge]-outer)*sign<0 for c in bars[q.index+1:p.index]):
                    proofs.append((p.confirmed_index,"equal extremes"))
            opposites=[q for q in pivots if q.kind!=p.kind and q.confirmed_index<p.index]
            if opposites:
                q=opposites[-1]
                # The opposing pivot must not have already been broken before
                # this leg. Promotion occurs at the first displacement break.
                if (q.price-p.price)*sign>0 and not any((c["close"]-q.price)*sign>0 for c in bars[q.confirmed_index+1:p.index]):
                    for i in range(p.index+1,min(len(bars),p.confirmed_index+PROOF_WINDOW+1)):
                        c=bars[i]
                        if (c[edge]-p.price)*sign<0:break
                        if (c["close"]-q.price)*sign>0:
                            if (c["close"]-c["open"])*sign>=.5*(c["high"]-c["low"]) and c["high"]-c["low"]>=scale:
                                proofs.append((max(i,p.confirmed_index),"structure-breaking displacement"))
                            break
            if not proofs:continue
            i,reason=min(proofs)
            if any((c[edge]-p.price)*sign<0 for c in bars[p.index+1:i+1]):continue
            out.append({"frame":frame,"at":p.time,"known_at":bars[i]["time"]+sec,"price":p.price,"side":"buy" if low else "sell","index":i,"strength":reason})
        return out
    return _memo(cache,("v41-pools",*_key(frame,bars)),make)

def untouched(h,side,now,cache=None):
    low=side=="buy";edge="low" if low else "high"
    return [a for a in _available_pools(h,side,now,cache,strong_pools)
            if not any((c[edge]<a["price"] if low else c[edge]>a["price"])
                       for c in h["M5"] if c["time"]>=a["known_at"])]

def target_pool(h,side,ref,cache=None):
    # A buy targets strong highs (buy-side liquidity); a sell targets lows.
    # M30 may supply the sweep but cannot become the major directional target.
    opposing="sell" if side=="buy" else "buy";now=h["M5"][-1]["time"]+300
    options=[a for a in untouched(h,opposing,now,cache) if a["frame"]!="M30"
             and (a["price"]>ref if side=="buy" else a["price"]<ref)]
    if not options:return []
    a=min(options,key=lambda a:(abs(a["price"]-ref),POOL_FRAMES.index(a["frame"])))
    return [{**a,"side":side}] # exactly one meaningful target, matching chart and ladder

def shifts(h,side,cache=None):
    bars=h["M5"];pivots=find_pivots(bars,2,2)
    buy=side=="buy";recent=bars[-7:]
    if not any(p.kind==("swing_high" if buy else "swing_low") and p.index>=len(bars)-SWEEP_WINDOW-MICRO_LOOKBACK and
               any((a["close"]<=p.price<b["close"] if buy else a["close"]>=p.price>b["close"]) for a,b in zip(recent,recent[1:])) for p in pivots):
        return []
    out=[]
    for s in _sweeps(h,side,cache,strong_pools):
        sh=_shift(h,s,pivots)
        if sh:out.append((s,sh))
    return sorted(out,key=lambda pair:(-pair[1]["at"],-pair[0]["at"],POOL_FRAMES.index(pair[0]["anchor"]["frame"])))

def candidate_closed(symbol,h,increment,cache=None):
    ctx=structure_context(h,cache);side,setup_type=_side_info(ctx)
    if not side:return None
    curr=h["M5"][-1];ready=curr["time"]+300
    for s,sh in shifts(h,side,cache):
        if sh["at"]!=ready:continue
        entry=sh["level"]
        if entry>=curr["close"] if side=="buy" else entry<=curr["close"]:continue
        plan=_build(symbol,h,s,sh,B,increment,entry,"retest",ready,cache,target_provider=target_pool)
        if plan:
            plan["id"]=VERSION+plan["id"][len(B):];plan["method"]=VERSION
            plan["zone"]["id"]=VERSION+plan["zone"]["id"][2:]
            plan["zone"]["strength"]=s["anchor"]["strength"]
            plan["plan"]["entry_rule"]="Strong directional liquidity sweep → closed M5 shift → first M5 retest"
            plan["plan"]["confirmation"].update(setup_type=setup_type,sweep_strength=s["anchor"]["strength"])
            return plan
    return None

def candidate(symbol,history,now,increment):
    h=closed_history(history,now,B)
    return candidate_closed(symbol,h,increment) if h else None

def watch(symbol,history,now):
    h=closed_history(history,now,B)
    if not h:return {"watch":"unavailable","zone":None,"major":[],"structure":{},"reason":"Waiting for complete M5 and higher-timeframe candles."}
    ctx=structure_context(h);side,setup_type=_side_info(ctx);ref=h["M5"][-1]["close"]
    base={"major":[],"structure":ctx,"zone":None,"setup_type":setup_type,"direction":side}
    if not side:return {**base,"watch":"wait","reason":"No reliable H4 direction / required H1 agreement."}
    cache={};objective=target_pool(h,side,ref,cache)
    if objective:
        a=objective[0];z=_zone(symbol,{"anchor":a,"side":side},"target_liquidity")
        z["strength"]=a["strength"];base["major"]=[z]
    sweeps=_sweeps(h,side,cache,strong_pools)
    if sweeps:
        s=sweeps[0];z=_zone(symbol,s);z["strength"]=s["anchor"]["strength"]
        confirmed=any(s["at"]==x["at"] for x,_ in shifts(h,side,cache))
        return {**base,"zone":z,"watch":"wait" if confirmed else side+"_reaction",
                "reason":"M5 shift observed; waiting for a new eligible setup." if confirmed else "Strong liquidity swept and reclaimed. Waiting for M5 structure shift."}
    valid=[a for a in untouched(h,side,now,cache) if (a["price"]<ref if side=="buy" else a["price"]>ref)]
    if not valid or not objective:return {**base,"watch":"wait","reason":"No fresh strong sweep pool and directional target together."}
    a=min(valid,key=lambda a:(abs(a["price"]-ref),POOL_FRAMES.index(a["frame"])))
    z=_zone(symbol,{"anchor":a,"side":side},"sweep_watch");z["strength"]=a["strength"]
    return {**base,"watch":side,"zone":z,"reason":"Watch only: wait for the marked strong level to be swept and reclaimed, then an M5 shift and retest."}
