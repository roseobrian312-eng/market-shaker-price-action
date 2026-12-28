"""LowKeyFX-inspired APA research rules, not the creator's certified curriculum.

A body/wick anchor is derived from a confirmed break and earlier confirmed swings.
All levels use OHLC evidence; entry is a hypothetical retest, never a fill.
"""
from app.structure import find_pivots, analyse_structure


def structural_anchors(candles, seconds, now):
    """Identify causal reversal and continuation anchors before a closed BOS."""
    pivots=find_pivots(candles)
    by_anchor={}
    structure=analyse_structure(candles,seconds,now)
    for e in structure["events"]:
        bullish=e["direction"]=="bullish"
        side="buy" if bullish else "sell"
        kind="swing_low" if bullish else "swing_high"
        # Only pivots confirmed *before* the break are knowable at the break.
        preceding=[p for p in pivots if p.kind==kind and candles[p.confirmed_index]["time"]+seconds<=e["time"]]
        if not preceding: continue
        # Public descriptions emphasize the second-last structure at a reversal;
        # continuation uses the latest structure. This is our explicit proxy.
        if e["kind"]=="CHoCH" and len(preceding)>=2:
            p=preceding[-2]; model="invalidation_point"
        elif e["kind"]=="BOS":
            p=preceding[-1]; model="new_invalidation"
        else:
            continue
        by_anchor[(p.time,side)]={"kind":model,"basis_time":e["time"]+seconds,"break_level":e["broken_level"]}
    return by_anchor


def target_levels(closed, frames):
    """Historically visible, still-unbroken opposing swing/liquidity levels."""
    out=[]
    for f in ("H1","H4","D1"):
        bars=closed[f]
        for p in find_pivots(bars)[-50:]:
            higher=p.kind=="swing_high"
            later=bars[p.confirmed_index+1:]
            if any((c["high"]>=p.price if higher else c["low"]<=p.price) for c in later):
                continue
            out.append({"price":p.price,"frame":f,"side":"buy" if higher else "sell","at":p.time,
                        "known_at":bars[p.confirmed_index]["time"]+frames[f]})
    return out


def r_targets(entry, stop, side, candidates, increment=None):
    from decimal import Decimal, ROUND_FLOOR, ROUND_CEILING
    risk=abs(Decimal(str(entry))-Decimal(str(stop)))
    if risk<=0: return [],None
    sign=1 if side=="buy" else -1
    def distance(t): return (Decimal(str(t["price"]))-Decimal(str(entry)))*sign
    valid=[t for t in candidates if distance(t)>0]
    objective=next((min([t for t in valid if t["frame"]==frame],key=distance)
                    for frame in ("H4","D1","H1") if any(t["frame"]==frame for t in valid)),None)
    if objective is None: return [],None
    full=int((distance(objective)/risk).to_integral_value(rounding=ROUND_FLOOR))
    targets=[]
    for r in range(1,min(full,30)+1):
        price=Decimal(str(entry))+sign*r*risk
        if increment and increment>0:
            tick=Decimal(str(increment))
            price=(price/tick).to_integral_value(rounding=ROUND_FLOOR if sign==1 else ROUND_CEILING)*tick
        if price<=0 or (price-Decimal(str(entry)))*sign<=0: continue
        targets.append({"price":float(price),"frame":objective["frame"],"at":objective["at"],
                        "r":round(float((price-Decimal(str(entry)))*sign/risk),6)})
    return targets,{**objective,"max_r":round(float(distance(objective)/risk),2),"capped":full>30}


def plan_for(zone, targets, closed, m15_structure, now, ref, increment=None):
    side=zone["side"]; buy=side=="buy"
    entry=zone["upper"] if buy else zone["lower"]
    invalid=zone["lower"] if buy else zone["upper"]
    stop=invalid
    if increment and increment>0:
        # One verified quote increment beyond the structural extreme, rounded
        # outward. This is not a spread/slippage or guaranteed execution buffer.
        from decimal import Decimal, ROUND_FLOOR, ROUND_CEILING
        tick=Decimal(str(increment)); edge=Decimal(str(invalid))/tick
        stop=float((edge.to_integral_value(rounding=ROUND_FLOOR if buy else ROUND_CEILING)+(-1 if buy else 1))*tick)
    risk=abs(entry-stop)
    if risk<=0 or stop<=0: return None
    # Next opposing untouched structural liquidity; must be beyond the current quote
    # reference too, so an already-passed target isn't presented as fresh.
    candidates=[x for x in targets if x["side"]==side and
                (x["price"]>max(entry,ref) if buy else x["price"]<min(entry,ref))]
    # Use the nearest still-unbroken H4 objective, falling back to D1/H1.
    # Each TP is a full 1R increment no farther than that structural ceiling.
    selected, objective = r_targets(entry, stop, side, candidates, increment)
    if not selected: return None
    # A reaction must occur after the structural level became knowable and be recent.
    bars=closed["M15"]
    after=[c for c in bars[-24:] if c["time"]>=zone.get("basis_time",zone["at"])]
    direction="bullish" if buy else "bearish"
    reaction=None; trigger=None
    for c in after:
        if (c["close"]<=invalid if buy else c["close"]>=invalid):
            reaction=None; trigger=None
            continue
        if c["high"]>=zone["lower"] and c["low"]<=zone["upper"] and (
            c["close"]>entry and c["close"]>c["open"] if buy else c["close"]<entry and c["close"]<c["open"]):
            reaction=c; trigger=None
        if reaction and c["time"]>=reaction["time"]:
            e=next((e for e in m15_structure["events"] if e["time"]==c["time"] and e["direction"]==direction and e["displacement"]),None)
            if e: trigger=e
    if trigger:
        # Don't advertise a completed historical target or stopped idea as a live trigger.
        following=[c for c in after if c["time"]>trigger["time"]]
        if any(c["low"]<=stop or c["high"]>=selected[-1]["price"] if buy else
               c["high"]>=stop or c["low"]<=selected[-1]["price"] for c in following):
            trigger=None; reaction=None
    status="trigger_observed" if trigger else "reaction" if reaction else "watch"
    return {"side":side,"model":zone["kind"],"source_frame":zone["frame"],"entry":entry,
            "stop_loss":stop,"invalidation":invalid,"targets":selected,
            "rr":round(abs(selected[-1]["price"]-entry)/risk,2),"objective":objective,"status":status,
            "trigger_at":trigger["time"]+900 if trigger else None,
            "reaction_at":reaction["time"]+900 if reaction else None}
