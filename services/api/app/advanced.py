"""Independent advanced price-action research model.

Closed external structure, H1/M30 liquidity sweeps and M15 internal break.
No proprietary strategy replication, indicators, future pivots or invented levels.
"""
from decimal import Decimal, ROUND_FLOOR, ROUND_CEILING
from app.structure import find_pivots, closed_candles, data_issue
from app.price_map import FRAMES
from app.apa import target_levels, r_targets

VERSION = "price-action-v3"
SWEEP_BARS = 4
MICRO_AGE = 16
PENDING_BARS = 8

def external_structure(bars, seconds, width=4):
    """Maintain protected extremes through internal countertrend breaks.

    A confirmed external break promotes the actual intervening leg extreme.
    An opposite close beyond the protected extreme changes the external bias.
    A wick-only excursion does not. Pivots become eligible after confirmation.
    """
    if len(bars)<2*width+2:
        return {"bias":"undetermined","protected":None,"protected_at":None,"break_at":None,
                "break_level":None,"kind":None,"range_low":None,"range_high":None}
    pivots=find_pivots(bars,left=width,right=width)
    by={}
    for p in pivots: by.setdefault(p.confirmed_index,[]).append(p)
    hi=lo=None; consumed=set(); bias="undetermined"; protected=None; origin=None; level=None; break_at=None; kind=None
    for i,c in enumerate(bars):
        close=c["close"]
        direction=None; crossed=None; begin=None
        if bias=="bullish" and close<protected:
            direction="bearish";crossed=protected;begin=origin
        elif bias=="bearish" and close>protected:
            direction="bullish";crossed=protected;begin=origin
        elif bias in ("undetermined","bullish") and hi and (hi.kind,hi.time) not in consumed and close>hi.price and (bias=="undetermined" or hi.price>level):
            direction="bullish";crossed=hi.price;begin=hi.index;consumed.add((hi.kind,hi.time))
        elif bias in ("undetermined","bearish") and lo and (lo.kind,lo.time) not in consumed and close<lo.price and (bias=="undetermined" or lo.price<level):
            direction="bearish";crossed=lo.price;begin=lo.index;consumed.add((lo.kind,lo.time))
        if direction and begin is not None:
            # The leg must contain at least one complete bar after the broken
            # pivot. Include the confirmation bar's actual wick in the origin.
            indices=range(begin+1,i+1)
            if begin<i:
                idx=(min(indices,key=lambda j:bars[j]["low"]) if direction=="bullish"
                     else max(indices,key=lambda j:bars[j]["high"]))
                # A continuation cannot weaken an existing protected extreme.
                new=bars[idx]["low" if direction=="bullish" else "high"]
                if direction!=bias or (new>=protected if direction=="bullish" else new<=protected):
                    kind="CHoCH" if bias not in ("undetermined",direction) else "BOS"
                    bias=direction;protected=new;origin=idx;level=crossed;break_at=c["time"]+seconds
        # No pivot can affect the close of its own confirmation candle.
        for p in by.get(i,[]):
            if p.kind=="swing_high":hi=p
            else:lo=p
    if origin is None:
        return {"bias":"undetermined","protected":None,"protected_at":None,"break_at":None,
                "break_level":None,"kind":None,"range_low":None,"range_high":None}
    # Dealing range extends as new closed higher-frame prices form.
    range_low=protected if bias=="bullish" else min(c["low"] for c in bars[origin:])
    range_high=protected if bias=="bearish" else max(c["high"] for c in bars[origin:])
    return {"bias":bias,"protected":protected,"protected_at":bars[origin]["time"],
            "break_at":break_at,"break_level":level,"kind":kind,
            "range_low":range_low,"range_high":range_high}

def _cached(cache,key,fn):
    if cache is None:return fn()
    if key not in cache:cache[key]=fn()
    return cache[key]

def _frame_key(bars,frame,kind):
    return (kind,frame,bars[0]["time"],bars[-1]["time"])

def structure_context(history,cache=None):
    return {f:_cached(cache,_frame_key(history[f],f,"external"),lambda f=f:external_structure(history[f],FRAMES[f],3 if f=="H1" else 4))
            for f in ("D1","H4","H1")}

def _side_info(ctx):
    h4=ctx["H4"]; bias=h4["bias"]
    if bias not in ("bullish","bearish"):return None,None
    side="buy" if bias=="bullish" else "sell"
    daily=ctx["D1"]["bias"]
    # Daily is context rather than requiring three trends always align. An H4
    # counter-D1 trade requires H1 external agreement and is labeled separately.
    counter=daily not in (bias,"undetermined")
    if counter and ctx["H1"]["bias"]!=bias:return None,None
    return side,"countertrend" if counter else "continuation"

def _pivots(history,frame,cache):
    bars=history[frame]
    return _cached(cache,_frame_key(bars,frame,"liquidity"),lambda:find_pivots(bars,3,3))

def liquidity_anchors(history,side,cache=None):
    """Known H1/M30 swing liquidity with exact M15 coverage since confirmation."""
    bars=history["M15"]; buy=side=="buy"; kind="swing_low" if buy else "swing_high"
    anchors=[]
    for frame in ("H1","M30"):
        higher=history[frame]
        for p in _pivots(history,frame,cache):
            if p.kind!=kind:continue
            known=higher[p.confirmed_index]["time"]+FRAMES[frame]
            if known<bars[0]["time"] or known>bars[-1]["time"]+900:continue
            anchors.append({"frame":frame,"at":p.time,"known_at":known,"price":p.price})
    return anchors

def _sweeps(history,side,cache=None):
    bars=history["M15"]; buy=side=="buy"; key="low" if buy else "high"; out=[]
    for a in liquidity_anchors(history,side,cache):
        p=a["price"]; after=[c for c in bars if c["time"]>=a["known_at"]]
        # First true breach only; a prior wick through the level consumed it.
        first=next((c for c in after if c[key]<p),None) if buy else next((c for c in after if c[key]>p),None)
        if not first or first["time"]<bars[-SWEEP_BARS]["time"]:continue
        if not (first["close"]>p if buy else first["close"]<p):continue
        later=[c for c in after if c["time"]>first["time"]]
        if any((c["close"]<=p or c["low"]<first["low"]) if buy else (c["close"]>=p or c["high"]>first["high"]) for c in later):continue
        out.append({"anchor":a,"bar":first,"extreme":first[key]})
    # Prefer newest observation, then H1, then closest swept level to extreme.
    return sorted(out,key=lambda s:(-s["bar"]["time"],s["anchor"]["frame"]!="H1",abs(s["anchor"]["price"]-s["extreme"]),-s["anchor"]["at"]))

def _internal_break(bars,side,sweep,micro_pivots):
    """Close through a micro swing already known at the time of sweep."""
    buy=side=="buy"; curr=bars[-1]; prior=bars[-2]
    kind="swing_high" if buy else "swing_low"
    # These are pivots of the last 32 M15 candles, not the window's indices.
    recent=bars[-32:]; t=sweep["bar"]["time"]
    options=[p for p in micro_pivots if p.kind==kind and recent[p.confirmed_index]["time"]+900<=t and p.time>=t-MICRO_AGE*900]
    if not options:return None
    p=options[-1]; level=p.price
    if not (level>sweep["anchor"]["price"] and prior["close"]<=level<curr["close"] if buy
            else level<sweep["anchor"]["price"] and prior["close"]>=level>curr["close"]):return None
    # Do not call a recross of an already-broken micro level a new trigger.
    if any((c["close"]>level if buy else c["close"]<level) for c in bars if t<=c["time"]<curr["time"]):return None
    return p

def _location_ok(ctx,side,extreme):
    h4=ctx["H4"];lo,hi=h4["range_low"],h4["range_high"]
    if lo is None or hi is None or hi<=lo:return False
    midpoint=(lo+hi)/2
    # Favor lower-half demand / upper-half supply in the current external leg.
    return extreme<=midpoint if side=="buy" else extreme>=midpoint

def _stop(extreme,buy,increment):
    if not increment or increment<=0:return extreme
    tick=Decimal(str(increment)); edge=Decimal(str(extreme))/tick
    return float((edge.to_integral_value(rounding=ROUND_FLOOR if buy else ROUND_CEILING)+(-1 if buy else 1))*tick)

def _zone(symbol,side,a,extreme,known,kind):
    return {"id":f"{VERSION}:{symbol}:{side}:{a['frame']}:{a['at']}:{known}","side":side,"frame":a["frame"],
            "lower":min(extreme,a["price"]),"upper":max(extreme,a["price"]),"level":a["price"],"at":a["at"],
            "basis_time":known,"touches":1,"kind":kind,"watch_eligible":True,"plan":None}

def _closed(history,now):
    return {f:closed_candles(history.get(f,[]),secs,now) for f,secs in FRAMES.items()}

def _break_retest_levels(h,side,cache=None):
    """A broken external H1/M30 level, known before any retest candle."""
    bias="bullish" if side=="buy" else "bearish"
    levels=[]
    for frame in ("H1","M30"):
        st=_cached(cache,_frame_key(h[frame],frame,"external"),
                   lambda f=frame:external_structure(h[f],FRAMES[f],3))
        if st["bias"]!=bias or st["break_at"] is None or st["break_at"]<h["M15"][0]["time"]:continue
        levels.append({"frame":frame,"at":st["break_at"]-FRAMES[frame],"known_at":st["break_at"],
                       "price":st["break_level"],"external_kind":st["kind"],"protected":st["protected"]})
    return levels

def _first_retest(h,side,a):
    buy=side=="buy"; p=a["price"]; bars=h["M15"]
    after=[c for c in bars if c["time"]>=a["known_at"]]
    # A level is a one-use breakout retest. A failed first test is not a new idea.
    touched=next((c for c in after if c["low"]<=p),None) if buy else next((c for c in after if c["high"]>=p),None)
    return touched

def _retest_reaction(h,side,a):
    c=_first_retest(h,side,a)
    if c is None:return None
    buy=side=="buy";p=a["price"]
    if not (c["close"]>max(p,c["open"]) if buy else c["close"]<min(p,c["open"])):return None
    return {"anchor":a,"bar":c,"extreme":c["low" if buy else "high"]}

def _build_signal(symbol,h,side,setup_type,ctx,reaction,entry,increment,kind):
    bars=h["M15"];curr=bars[-1];buy=side=="buy";extreme=reaction["extreme"]
    stop=_stop(extreme,buy,increment);risk=abs(entry-stop)
    if stop<=0 or not (stop<entry<=curr["close"] if buy else stop>entry>=curr["close"]) or (increment and risk<3*increment):return None
    levels=target_levels(h,FRAMES)
    levels=[x for x in levels if x["side"]==side and (x["price"]>curr["close"] if buy else x["price"]<curr["close"])]
    if not levels:return None
    first=min(levels,key=lambda x:abs(x["price"]-entry))
    if abs(first["price"]-entry)<2*risk:return None
    targets,objective=r_targets(entry,stop,side,levels,increment)
    if len(targets)<2:return None
    # A confirmation candle may already cover 1R, but do not chase it: the
    # order is conditional on a subsequent retest and expires as soon as TP1
    # trades without that retest. The final objective must still be untouched.
    if (curr["high"]>=targets[-1]["price"] if buy else curr["low"]<=targets[-1]["price"]):return None
    ready=curr["time"]+900;a=reaction["anchor"]
    z=_zone(symbol,side,a,extreme,reaction["bar"]["time"]+900,kind)
    rule="Retest a closed internal M15 break following a liquidity sweep" if kind=="liquidity_reclaim" else "Next M15 open after the first confirmed rejection of an external broken H1/M30 level"
    plan={"side":side,"model":kind,"source_frame":a["frame"],"entry":entry,
          "stop_loss":stop,"invalidation":extreme,"targets":targets,"rr":round(targets[-1]["r"],2),
          "objective":objective,"status":"trigger_observed","trigger_at":ready,"reaction_at":reaction["bar"]["time"]+900,
          "entry_rule":rule,"entry_mode":"next_open" if kind=="external_retest" else "retest",
          "confirmation":{"setup_type":setup_type,"anchor_frame":a["frame"],"swept_level":a["price"] if kind=="liquidity_reclaim" else None,
                           "anchor_level":a["price"],"reaction_at":reaction["bar"]["time"]+900,
                           "entry_level":entry,"entry_estimate":entry,"protected_h4":ctx["H4"]["protected"],"first_opposing_level":first["price"],
                           "h4_break_at":ctx["H4"]["break_at"]}}
    z["plan"]=plan
    return {"id":f"{VERSION}:{symbol}:{z['id']}:{ready}","symbol":symbol,"side":side,"zone":z,"plan":plan,
            "state":"ready","ready_at":ready,"filled_at":None,"closed_at":None,"last_checked":ready,"hits":[],"net_r":None,
            "close_reason":None,"method":VERSION,"pending_bars":PENDING_BARS,"cancel_on_first_target":True,"price_increment":increment}

def candidate_v3(symbol,history,now,increment,catalog=None,direction=None,cache=None):
    # Legacy direction and catalog are deliberately ignored; V3 owns its thesis.
    if any(data_issue(history.get(f,[]),secs,now) for f,secs in FRAMES.items()):return None
    h=_closed(history,now);bars=h["M15"];curr=bars[-1]
    body=curr["close"]-curr["open"]; rng=curr["high"]-curr["low"]
    if not rng or abs(body)<.5*rng:return None
    preferred="buy" if body>0 else "sell"
    ctx=structure_context(h,cache);side,setup_type=_side_info(ctx)
    if side!=preferred:return None
    recent=bars[-32:];micro=find_pivots(recent,2,2)
    buy=side=="buy";kind="swing_high" if buy else "swing_low"
    micro_break=any(p.kind==kind and (bars[-2]["close"]<=p.price<curr["close"] if buy else bars[-2]["close"]>=p.price>curr["close"]) for p in micro)
    if micro_break:
        for sweep in _sweeps(h,side,cache):
            if not _location_ok(ctx,side,sweep["extreme"]):continue
            p=_internal_break(bars,side,sweep,micro)
            if not p:continue
            signal=_build_signal(symbol,h,side,setup_type,ctx,sweep,p.price,increment,"liquidity_reclaim")
            if signal:return signal
    # Independent continuation route, not a generic swing: an actual external
    # break occurred on H1/M30 and the first M15 retest rejects that same level.
    # Requiring another break here would systematically delay the entry.
    for a in _break_retest_levels(h,side,cache):
        rejection=_retest_reaction(h,side,a)
        if not rejection or rejection["bar"]["time"]!=curr["time"]:continue
        signal=_build_signal(symbol,h,side,setup_type,ctx,rejection,curr["close"],increment,"external_retest")
        if signal:return signal
    return None

def watch_v3(symbol,history,now):
    if any(data_issue(history.get(f,[]),secs,now) for f,secs in FRAMES.items()):
        return {"watch":"unavailable","zone":None,"major":[],"structure":{},"reason":"Waiting for complete data."}
    h=_closed(history,now);ctx=structure_context(h);side,setup_type=_side_info(ctx);major=[]
    for frame in ("D1","H4","H1"):
        s=ctx[frame];p=s["protected"]
        if p is None:continue
        major.append({"id":f"{VERSION}:{frame}:protected:{s['protected_at']}","frame":frame,"side":"buy" if s["bias"]=="bullish" else "sell",
                      "lower":p,"upper":p,"level":p,"at":s["protected_at"],"touches":1,"kind":"protected_swing","plan":None})
        if frame=="H4":
            x=s["range_high"] if s["bias"]=="bullish" else s["range_low"]
            if x!=p:major.append({"id":f"{VERSION}:H4:range:{s['protected_at']}","frame":"H4","side":"sell" if s["bias"]=="bullish" else "buy",
                                  "lower":x,"upper":x,"level":x,"at":s["protected_at"],"touches":1,"kind":"external_range","plan":None})
    def response(watch,zone,reason):
        return {"watch":watch,"zone":zone,"major":major,"structure":ctx,"setup_type":setup_type,"reason":reason}
    if not side:return response("wait",None,"No clear H4 protected direction, or counter-D1 setup lacks H1 alignment.")
    for sweep in _sweeps(h,side):
        if _location_ok(ctx,side,sweep["extreme"]):
            a=sweep["anchor"];z=_zone(symbol,side,a,sweep["extreme"],sweep["bar"]["time"]+900,"liquidity_reclaim")
            return response(side+"_reaction",z,"Liquidity reclaimed. Waiting for a fresh internal M15 break with at least 2R to opposing structure.")
    ref=h["M15"][-1]["close"]; buy=side=="buy";key="low" if buy else "high"
    for a in _break_retest_levels(h,side):
        if _first_retest(h,side,a) is None and (a["price"]<ref if buy else a["price"]>ref):
            return response(side,_zone(symbol,side,a,a["price"],a["known_at"],"external_retest_level"),"Waiting for first directional M15 retest of a confirmed H1/M30 break.")

    valid=[a for a in liquidity_anchors(h,side) if (a["price"]<ref if buy else a["price"]>ref) and _location_ok(ctx,side,a["price"])
           and not any((c[key]<a["price"] if buy else c[key]>a["price"]) for c in h["M15"] if c["time"]>=a["known_at"])]
    if not valid:return response("wait",None,"No fresh H1/M30 liquidity level in the favorable half of the H4 range.")
    a=min(valid,key=lambda a:(abs(ref-a["price"]),a["frame"]!="H1"))
    return response(side,_zone(symbol,side,a,a["price"],a["known_at"],"liquidity_level"),"Watching a confirmed H1/M30 swing for a sweep and reclaim.")
