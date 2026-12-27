"""Conservative initial interpretation of the user's D1 → M15 workflow.

Rules are explicit provisional research defaults, not a claim to reproduce the trader's judgement.
"""
from app.structure import analyse_structure, closed_candles, data_issue, METHOD

FRAMES = {"D1":86400,"H4":14400,"H1":3600,"M30":1800,"M15":900}


def evaluate(symbol, history, now):
    frames, issues = {}, {}
    for frame, seconds in FRAMES.items():
        candles = history.get(frame, [])
        issue = data_issue(candles,seconds,now)
        if issue:
            issues[frame]=issue
        frames[frame] = analyse_structure(candles,seconds,now)
    result = {"symbol":symbol,"as_of":now,"method":METHOD,"frames":frames,"issues":issues,
              "setup":None,"status":"waiting","reason":"","direction":None}
    if issues:
        result.update(status="unavailable",reason="Waiting for complete, fresh history on all five timeframes.")
        return result
    daily,h4,h1 = (frames[f]["bias"] for f in ("D1","H4","H1"))
    if daily not in ("bullish","bearish") or h4 != daily:
        result["reason"]="D1 and H4 do not establish the same direction."
        return result
    side = "buy" if daily=="bullish" else "sell"
    result["direction"]=side
    if h1 != daily:
        result["reason"]="H1 has not aligned with D1/H4. Waiting for structure to align."
        return result
    # A recent M30 rejection of liquidity in the higher-timeframe direction is required.
    m30 = frames["M30"]
    sweep=next((s for s in reversed(m30["sweeps"]) if s["direction"]==daily),None)
    if not sweep or now-(sweep["time"]+1800)>6*1800:
        result["reason"]="Waiting for a recent M30 liquidity sweep and rejection."
        return result
    start=sweep["time"]+1800
    m15=closed_candles(history["M15"],900,now)
    invalid=sweep["extreme"]
    def invalidated(c):
        return c["close"]<=invalid if side=="buy" else c["close"]>=invalid
    if any(invalidated(c) for c in m15 if c["time"]>=start):
        result["reason"]="The M30 sweep thesis has already been invalidated on an M15 close."
        return result
    # Confirmation must be after the M30 rejection is fully known; not a historical entry.
    trigger=next((e for e in frames["M15"]["events"] if e["time"]>=start and e["time"]==m15[-1]["time"] and e["direction"]==daily and e["displacement"]),None)
    status="developing"
    setup={"id":f"{symbol}:{side}:{sweep['time']}","side":side,"created_from":start,
           "invalidation":invalid,"invalidation_rule":"M15 close at or beyond the sweep extreme",
           "sweep":sweep,"entry":None,"entry_time":None,"target":None}
    if trigger:
        entry=trigger["price"]
        risk=(entry-invalid) if side=="buy" else (invalid-entry)
        if risk>0:
            # Pick only a real, pre-entry opposing liquidity level; don't invent a target.
            opposing="swing_high" if side=="buy" else "swing_low"
            candidates=[p["price"] for p in frames["H1"]["pivots"]
                        if p["kind"]==opposing and p["time"]+(3+1)*3600<=trigger["time"]
                        and ((p["price"]>entry) if side=="buy" else (p["price"]<entry))]
            target=(min(candidates) if side=="buy" else max(candidates)) if candidates else None
            setup.update(entry=entry,entry_time=trigger["time"]+900,target=target,trigger=trigger)
            status="confirmed_research"
    result.update(setup=setup,status=status,reason=(
        "M15 displacement and a close beyond a confirmed swing followed the M30 sweep. Research confirmation, not a live fill."
        if status=="confirmed_research" else
        "M30 liquidity rejection supports the higher-timeframe direction. Waiting for a new M15 structural break with displacement."))
    return result
