"""Causal, chart-derived reaction zones. AI can select IDs, never invent prices."""
import hashlib
import json
from statistics import median

from app.structure import closed_candles, find_pivots

FRAMES = {"D1":86400, "H4":14400, "H1":3600, "M30":1800, "M15":900}
WEIGHT = {"D1":0.0, "H4":0.25, "H1":0.65, "M30":1.0}
VERSION = 2
MAX_AGE = 6 * 3600

def empty_catalog(symbol, now):
    return {"version":VERSION,"symbol":symbol,"as_of":now,"reference":None,
            "candidates":[],"default":{"buy_zone_id":None,"sell_zone_id":None,"major_level_ids":[],"focus":"wait"},
            "signature":""}

def build_catalog(symbol, history, now):
    catalog=empty_catalog(symbol, now)
    closed={f:closed_candles(history.get(f,[]),secs,now) for f,secs in FRAMES.items()}
    if any(len(c)<50 for c in closed.values()):
        return catalog
    ref=closed["M15"][-1]["close"]
    unit=median([c["high"]-c["low"] for c in closed["H1"][-30:]])
    if unit<=0:
        return catalog
    zones=[]
    for frame in WEIGHT:
        candles=closed[frame]
        recent_pivots=find_pivots(candles[-100:])
        for p in find_pivots(candles)[-36:]:
            bar=candles[p.index]
            is_low=p.kind=="swing_low"
            # Use actual wick/body boundaries; no synthetic target or stop buffer.
            low,high=(p.price,min(bar["open"],bar["close"])) if is_low else (max(bar["open"],bar["close"]),p.price)
            side="buy" if is_low else "sell"
            subsequent=candles[p.confirmed_index+1:]
            # A closed break can turn former resistance into support (or vice versa).
            # This is a retest watch, not a confirmed reaction or entry.
            breached=next((i for i,c in enumerate(subsequent) if (c["close"]<p.price if is_low else c["close"]>p.price)),None)
            kind="reaction"
            if breached is not None:
                side="sell" if is_low else "buy"
                subsequent=subsequent[breached+1:]
                kind="retest"
            if (side=="buy" and (ref<low or any(c["close"]<low for c in subsequent))) or (
                side=="sell" and (ref>high or any(c["close"]>high for c in subsequent))):
                continue
            # Prefer nearby, meaningful higher-timeframe levels and bounded width.
            dist=max(low-ref,ref-high,0)
            touches=sum(1 for q in recent_pivots if q.kind==p.kind and abs(q.price-p.price)<=unit*0.25)
            zones.append({"id":f"{frame}:{side}:{p.time}","side":side,"frame":frame,
                "lower":low,"upper":high,"level":p.price,"at":p.time,
                "touches":touches,"kind":kind,"watch_eligible":(high-low)<=2.5*unit,"distance":dist,
                "score":dist/unit+WEIGHT[frame]+min((high-low)/unit,5)*0.10-min(touches,4)*0.10})
    # A small candidate set, de-duplicating overlapping/near-identical levels.
    chosen=[]
    for side in ("buy","sell"):
        candidates=sorted((z for z in zones if z["side"]==side),key=lambda z:(z["score"],-z["at"]))
        nearby=[]
        def overlaps(a,b):
            return max(a["lower"],b["lower"])<=min(a["upper"],b["upper"])+unit*0.16
        for z in candidates:
            if not z["watch_eligible"]:
                continue
            if not any(overlaps(z,old) for old in nearby):
                nearby.append(z)
            if len(nearby)>=5:
                break
        # Keep one closest major (D1/H4) level available even if farther away.
        major=next((z for z in candidates if z["frame"] in ("D1","H4")),None)
        if major and major["id"] not in {z["id"] for z in nearby}:
            nearby.append(major)
        chosen.extend(nearby)
    for z in chosen:
        z.pop("score",None)
        z.pop("distance",None)
    catalog["reference"]=ref
    catalog["candidates"]=chosen
    buys=[z for z in chosen if z["side"]=="buy" and z["watch_eligible"]]; sells=[z for z in chosen if z["side"]=="sell" and z["watch_eligible"]]
    majors=[next((z for z in chosen if z["side"]==side and z["frame"] in ("D1","H4")),None) for side in ("buy","sell")]
    buy=buys[0] if buys else None
    sell=next((z for z in sells if not buy or z["lower"]>buy["upper"]),None)
    catalog["default"]={"buy_zone_id":buy["id"] if buy else None,
        "sell_zone_id":sell["id"] if sell else None,
        "major_level_ids":[z["id"] for z in majors if z],"focus":"wait"}
    catalog["signature"]=hashlib.sha256(json.dumps(catalog["default"],sort_keys=True).encode()).hexdigest()[:16]
    return catalog

def validate_selection(catalog, selection):
    if not isinstance(selection,dict) or set(selection)!={"buy_zone_id","sell_zone_id","major_level_ids","focus"}:
        raise ValueError("Invalid zone selection.")
    candidates={z["id"]:z for z in catalog.get("candidates",[])}
    for field,side in (("buy_zone_id","buy"),("sell_zone_id","sell")):
        ident=selection[field]
        if ident is not None and (not isinstance(ident,str) or ident not in candidates or candidates[ident]["side"]!=side or not candidates[ident]["watch_eligible"]):
            raise ValueError("Unknown or wrong-direction zone.")
    if selection["buy_zone_id"] and selection["sell_zone_id"]:
        if candidates[selection["buy_zone_id"]]["upper"]>=candidates[selection["sell_zone_id"]]["lower"]:
            raise ValueError("Overlapping watch zones.")
    majors=selection["major_level_ids"]
    if not isinstance(majors,list) or len(majors)>2 or any(not isinstance(x,str) or x not in candidates or candidates[x]["frame"] not in ("D1","H4") for x in majors):
        raise ValueError("Unknown major level.")
    if len(set(majors))!=len(majors) or len({candidates[x]["side"] for x in majors})!=len(majors):
        raise ValueError("Duplicate major level.")
    focus=selection["focus"]
    if focus not in ("buy","sell","both","wait"):
        raise ValueError("Unknown focus.")
    if (focus in ("buy","both") and not selection["buy_zone_id"]) or (focus in ("sell","both") and not selection["sell_zone_id"]):
        raise ValueError("Focus has no selected zone.")
    return selection

def make_map(catalog, selection=None, review_at=None, bias=None):
    selection=validate_selection(catalog,selection if selection is not None else catalog["default"])
    choices={z["id"]:z for z in catalog["candidates"]}
    buy=choices.get(selection["buy_zone_id"])
    sell=choices.get(selection["sell_zone_id"])
    # "Focus" is an analysis preference, not a validated entry.
    focus=selection["focus"] if review_at is not None else (bias if bias in ("buy","sell") and (buy if bias=="buy" else sell) else "wait")
    if bias not in ("buy","sell") or focus not in (bias,"both"):
        focus="wait"
    return {"version":VERSION,"symbol":catalog["symbol"],"as_of":catalog["as_of"],"reference":catalog["reference"],
        "source":"ai" if review_at is not None else "structure","review_at":review_at,"focus":focus,
        "buy":buy,"sell":sell,"major":[choices[x] for x in selection["major_level_ids"]],
        "signature":catalog["signature"]}

def current_map(catalog, review, m15, now, bias=None):
    if review and review.get("mode")=="market_data_review" and review.get("symbol")==catalog["symbol"] and review.get("selection"):
        reviewed=review.get("snapshot_at",0)
        if 0<=now-reviewed<=MAX_AGE:
            try:
                selection=validate_selection(catalog,review["selection"])
                fresh=make_map(catalog,selection,review["at"],bias)
                # A closed M15 invalidation retires the selected watch zone, even if it reappears later.
                after=[c for c in closed_candles(m15,900,now) if c["time"]+900>reviewed]
                for key in ("buy","sell"):
                    z=fresh[key]
                    if z and any(c["close"]<z["lower"] if key=="buy" else c["close"]>z["upper"] for c in after):
                        raise ValueError("Selected zone invalidated.")
                return fresh
            except (ValueError,KeyError,TypeError):
                pass
    return make_map(catalog,bias=bias)
