"""Experimental, explicit dual-scale APA interpretation, not LowKeyFX's verified curriculum.

D1/H4 determine context; H1 confirms trend, a closed M30 rejection must hold a
specific structural anchor, and the M15 close must break a confirmed swing with
displacement. Entry is a subsequent retest of that exact M15 break level.
All rules are causal, based on price alone, and prospective test hypotheses.
"""
from app.apa import target_levels,r_targets
from app.price_map import build_catalog,FRAMES
from app.structure import analyse_structure,closed_candles,data_issue
from copy import deepcopy
from decimal import Decimal,ROUND_FLOOR,ROUND_CEILING

VERSION="apa-structure-v2"
SPECIFIC_MODELS={"invalidation_point","new_invalidation","break_retest","hidden_invalidation"}
MIN_FINAL_R=2

def closed_rejection(zone,bars,now):
    buy=zone["side"]=="buy"
    # A closed M30 candle must actually interact with this anchor and close
    # directionally out of its body boundary. A wick alone isn't confirmation.
    # Only use the prior six hours, never a forming bar or pre-anchor reaction.
    for c in reversed(closed_candles(bars,1800,now)[-12:]):
        if c["time"]<zone["basis_time"]: continue
        if c["high"]<zone["lower"] or c["low"]>zone["upper"]: continue
        if (c["close"]>zone["upper"] and c["close"]>c["open"] if buy else c["close"]<zone["lower"] and c["close"]<c["open"]):
            return c
    return None

def precise_plan(zone,event,rejection,history,now,increment):
    p=zone["plan"]; buy=zone["side"]=="buy"; sign=1 if buy else -1
    entry=event["broken_level"]
    # No retest order on the wrong side of confirmation close, or inside the
    # original invalidation body. It must be the level just broken.
    if not (zone["upper"]<=entry<event["price"] if buy else zone["lower"]>=entry>event["price"]):
        return None
    reaction_time=p["reaction_at"]-900
    bars=[c for c in history["M15"] if reaction_time<=c["time"]<=event["time"]]
    if not bars: return None
    # Stop beyond the complete rejection extreme, not merely the narrow zone.
    invalid=min(zone["lower"],rejection["low"],*(c["low"] for c in bars)) if buy else max(zone["upper"],rejection["high"],*(c["high"] for c in bars))
    stop=invalid
    if increment and increment>0:
        tick=Decimal(str(increment))
        stop=float(((Decimal(str(invalid))/tick).to_integral_value(rounding=ROUND_FLOOR if buy else ROUND_CEILING)-sign)*tick)
    if stop<=0 or (entry-stop)*sign<=0: return None
    closed={f:closed_candles(history[f],seconds,now) for f,seconds in FRAMES.items()}
    objectives=[x for x in target_levels(closed,FRAMES) if x["side"]==zone["side"] and ((x["price"]>max(entry,event["price"])) if buy else (x["price"]<min(entry,event["price"])))]
    targets,objective=r_targets(entry,stop,zone["side"],objectives,increment)
    if len(targets)<MIN_FINAL_R: return None
    return {**deepcopy(p),"entry":entry,"stop_loss":stop,"invalidation":invalid,"targets":targets,
            "rr":round(targets[-1]["r"],2),"objective":objective,
            "entry_rule":"Retest the M15 broken level after closed displacement",
            "confirmation":{"h1_bias":event["direction"],"m30_rejection_at":rejection["time"]+1800,
                            "m15_break_at":event["time"]+900,"broken_level":entry,
                            "anchor_invalidation":zone["level"],"rejection_extreme":invalid}}

def candidate_v2(symbol,history,now,increment,catalog=None,direction=None):
    # A direction argument is an optimization only. Recheck all three biases
    # here so live and replay cannot use mismatched context.
    if any(data_issue(history.get(f,[]),secs,now) for f,secs in FRAMES.items()): return None
    last=closed_candles(history["M15"],900,now)[-1]["time"]+900
    event=next((e for e in analyse_structure(history["M15"],900,now)["events"] if e["time"]+900==last and e["displacement"]),None)
    if not event: return None
    biases=[analyse_structure(history[f],FRAMES[f],now)["bias"] for f in ("D1","H4","H1")]
    if not biases[0]==biases[1]==biases[2]==event["direction"] or biases[0] not in ("bullish","bearish"): return None
    side="buy" if biases[0]=="bullish" else "sell"
    if direction and side!=direction: return None
    if catalog is None: catalog=build_catalog(symbol,history,now,increment)
    for zone in catalog["candidates"]:
        p=zone.get("plan")
        if zone["side"]!=side or zone["kind"] not in SPECIFIC_MODELS or not p or p["trigger_at"]!=last or p["status"]!="trigger_observed" or not p["reaction_at"]:
            continue
        rejection=closed_rejection(zone,history["M30"],now)
        if not rejection: continue
        plan=precise_plan(zone,event,rejection,history,now,increment)
        if not plan: continue
        frozen=deepcopy(zone);frozen["plan"]=plan
        return {"id":f"{VERSION}:{symbol}:{zone['id']}:{last}","symbol":symbol,"side":side,"zone":frozen,
                "plan":plan,"state":"ready","ready_at":last,"filled_at":None,"closed_at":None,"last_checked":last,
                "hits":[],"net_r":None,"close_reason":None,"method":VERSION}
    return None


def watch_v2(analysis,catalog,history,now):
    """Explain the current pre-entry gates without advertising a confirmed entry."""
    frames=analysis.get("frames",{})
    biases=[frames.get(f,{}).get("bias") for f in ("D1","H4","H1")]
    if any(b not in ("bullish","bearish") for b in biases) or len(set(biases))!=1:
        return {"watch":"wait","zone":None,"reason":"Waiting for D1, H4 and H1 to align."}
    side="buy" if biases[0]=="bullish" else "sell"
    zones=[z for z in catalog.get("candidates",[]) if z["side"]==side and z["kind"] in SPECIFIC_MODELS and z.get("watch_eligible")]
    if not zones: return {"watch":"wait","zone":None,"reason":"No qualifying invalidation or break/retest anchor."}
    for z in zones:
        if closed_rejection(z,history.get("M30",[]),now):
            return {"watch":side+"_reaction","zone":z,"reason":"Closed M30 rejection observed. Waiting for a fresh qualifying M15 displacement and at least 2R."}
    return {"watch":side,"zone":zones[0],"reason":"Structural zone identified. Waiting for a closed M30 rejection."}
