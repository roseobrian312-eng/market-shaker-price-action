"""Shared causal APA research signal lifecycle for live observation and replay."""
from copy import deepcopy
import json
from app.price_map import build_catalog, make_map, FRAMES
from app.structure import closed_candles, data_issue, analyse_structure

VERSION="apa-r-v1"
MANAGEMENTS=("ladder","fixed2","fixed3","fixed4","be1")
WINDOW=299
PENDING_BARS=24

def context(history, now):
    return {f:closed_candles(history.get(f,[]), seconds, now)[-WINDOW:] for f,seconds in FRAMES.items()}

def candidate(symbol, history, now, increment, catalog=None, direction=None):
    """Freeze only a newly confirmed M15 signal, selected by reproducible rules."""
    if direction is None:
        d,h=(analyse_structure(history.get(f,[]),FRAMES[f],now)["bias"] for f in ("D1","H4"))
        direction=("buy" if d=="bullish" else "sell") if d==h and d in ("bullish","bearish") else None
    if direction not in ("buy","sell"): return None
    if any(data_issue(history.get(f,[]),seconds,now) for f,seconds in FRAMES.items()): return None
    if catalog is None:
        # Cheap causal prefilter: the latest M15 candle must break structure with displacement.
        m15=analyse_structure(history["M15"],900,now)
        last_bar=history["M15"][-1]["time"]
        direction_name="bullish" if direction=="buy" else "bearish"
        if not any(e["time"]==last_bar and e["direction"]==direction_name and e["displacement"] for e in m15["events"]):
            return None
        catalog=build_catalog(symbol,history,now,increment)
    chart=make_map(catalog,bias=direction)
    zone=chart.get(direction)
    plan=zone.get("plan") if zone else None
    last=closed_candles(history["M15"],900,now)[-1]["time"]+900
    if not plan or not plan["targets"] or plan["status"]!="trigger_observed" or plan["trigger_at"]!=last:
        return None
    return {"id":f"{VERSION}:{symbol}:{zone['id']}:{last}","symbol":symbol,"side":direction,
            "zone":deepcopy(zone),"plan":deepcopy(plan),"method":VERSION,"state":"ready","ready_at":last,
            "filled_at":None,"closed_at":None,"last_checked":last,"hits":[],"net_r":None,"close_reason":None}

def configure_management(signal,management="ladder"):
    """Choose a complete execution policy before entry, never from outcomes."""
    if not signal: return None
    if management not in MANAGEMENTS: raise ValueError("Unsupported management")
    targets=signal["plan"]["targets"]
    if management.startswith("fixed"):
        n=int(management[-1])
        if len(targets)<n: return None # do not invent a target beyond structure
        signal["plan"]["targets"]=targets[:n]
        signal["plan"]["rr"]=round(targets[n-1]["r"],2)
        signal["weights"]=[0.0]*(n-1)+[1.0]
    else:
        signal["weights"]=[1/len(targets)]*len(targets)
    signal["management"]=management
    return signal

def realized_r(signal, stop_r):
    p=signal["plan"]; k=len(signal["hits"]); n=len(p["targets"])
    weights=signal.get("weights") or [1/n]*n
    return round(sum(weights[i]*p["targets"][i]["r"] for i in range(k))+sum(weights[k:])*stop_r,6)

def advance(signal, candle):
    """Process only a completed candle AFTER confirmation. Never assume intrabar ordering."""
    if signal["state"] not in ("ready","active"): return signal
    seconds=signal.get("execution_seconds",900)
    t=candle["time"]
    if t<signal["last_checked"]: return signal
    if t!=signal["last_checked"]:
        signal.update(state="unresolved",closed_at=signal["last_checked"],close_reason="Missing execution candle; outcome unknown")
        return signal
    p=signal["plan"]; buy=signal["side"]=="buy"; entry=p["entry"]
    # BE is activated only after TP1 was recognized on an earlier complete
    # candle. We cannot assume that an intrabar target preceded an SL touch.
    at_be=signal["state"]=="active" and signal.get("management")=="be1" and bool(signal["hits"])
    stop=entry if at_be else p["stop_loss"]
    final=p["targets"][0 if signal.get("cancel_on_first_target") else -1]["price"]
    touched=candle["low"]<=entry<=candle["high"]
    stop_hit=candle["low"]<=stop if buy else candle["high"]>=stop
    invalid=candle["close"]<=p["invalidation"] if buy else candle["close"]>=p["invalidation"]
    final_hit=candle["high"]>=final if buy else candle["low"]<=final
    signal["last_checked"]=t+seconds
    def finish(state,reason,net=None):
        signal.update(state=state,close_reason=reason,closed_at=t+seconds,net_r=net)
    if signal["state"]=="ready":
        if p.get("entry_mode")=="next_open":
            # Known open of the very next candle; no retrospective entry at
            # the prior close. Recompute exact R ladder using the frozen
            # structural ceiling and actual fill, never future candle extrema.
            from app.apa import r_targets
            actual=candle["open"]
            if t!=signal["ready_at"]:finish("expired","Next-open entry window missed");return signal
            if actual<=stop if buy else actual>=stop:
                finish("invalidated","Next candle opened beyond the stop");return signal
            risk=abs(actual-stop); first=p.get("confirmation",{}).get("first_opposing_level")
            if first is None or (first-actual if buy else actual-first)<2*risk:
                finish("expired","Next open leaves insufficient room to opposing structure");return signal
            target,objective=r_targets(actual,stop,signal["side"],[p["objective"]],signal.get("price_increment"))
            if len(target)<2:
                finish("expired","Next open no longer offers a complete 2R target");return signal
            from copy import deepcopy
            replacement=deepcopy(p);replacement.update(entry=actual,targets=target,objective=objective,rr=round(target[-1]["r"],2))
            policy=signal.get("management","ladder")
            test=deepcopy(signal);test["plan"]=replacement
            if configure_management(test,policy) is None:
                finish("expired","Next open cannot meet selected target policy");return signal
            signal.update(plan=test["plan"],weights=test["weights"],management=policy,state="active",filled_at=t)
            if stop_hit:finish("loss","Stop reached on entry candle",-1.0)
            return signal
        if signal.get("execution_seconds") and (candle["open"]<=stop if buy else candle["open"]>=stop):
            finish("invalidated","Retest candle opened beyond the stop");return signal
        if not touched:
            if invalid or stop_hit: finish("invalidated","Invalidated before entry")
            elif final_hit: finish("expired","First target reached without a retest" if signal.get("cancel_on_first_target") else "Objective reached without a retest")
            elif t+seconds-signal["ready_at"]>=signal.get("pending_bars",PENDING_BARS)*seconds: finish("expired","Retest window expired" if signal.get("pending_bars") else "No retest within 6 hours")
            return signal
        signal.update(state="active",filled_at=t)
        # Stop wins competing entry-bar events; no TP credited on fill candle.
        if stop_hit: finish("loss","Stop reached on entry candle",-1.0)
        return signal
    if stop_hit:
        k=len(signal["hits"])
        net=realized_r(signal,0 if at_be else -1)
        finish("win" if net>0 else "loss" if net<0 else "breakeven",
               "Break-even stop after TP1" if at_be else ("Stop after target touch" if k else "Stop loss"),net)
        return signal
    for i,target in enumerate(p["targets"]):
        if i<len(signal["hits"]): continue
        if (candle["high"]>=target["price"] if buy else candle["low"]<=target["price"]):
            signal["hits"].append({"tp":i+1,"at":t,"price":target["price"]})
        else: break
    if len(signal["hits"])==len(p["targets"]):
        finish("win","All targets reached",realized_r(signal,0))
    return signal

class SignalJournal:
    def __init__(self, db, model=VERSION):
        from app.refined import VERSION as V2
        from app.advanced import VERSION as V3
        from app.liquidity import A
        from app.selective import VERSION as V41
        from app.internal import VERSION as V42
        tables={VERSION:"apa_signals",V2:"apa_signals_v2",V3:"apa_signals_v3",A:"apa_signals_v4",V41:"apa_signals_v41",V42:"apa_signals_v42"}
        if model not in tables: raise ValueError("Unsupported signal journal")
        self.db=db;self.model=model;self.table=tables[model]
        self.db.execute(f"CREATE TABLE IF NOT EXISTS {self.table}(id TEXT PRIMARY KEY,symbol TEXT NOT NULL,ready_at INTEGER NOT NULL,payload TEXT NOT NULL)")
        self.db.commit()
    def history(self,limit=100):
        return [json.loads(r[0]) for r in self.db.execute(f"SELECT payload FROM {self.table} ORDER BY ready_at DESC LIMIT ?",(limit,))]
    def for_symbol(self,symbol,limit=100):
        return [json.loads(r[0]) for r in self.db.execute(f"SELECT payload FROM {self.table} WHERE symbol=? ORDER BY ready_at DESC LIMIT ?",(symbol,limit))]
    def latest(self,symbol):
        row=self.db.execute(f"SELECT payload FROM {self.table} WHERE symbol=? ORDER BY ready_at DESC LIMIT 1",(symbol,)).fetchone()
        return json.loads(row[0]) if row else None
    def save(self,s):
        self.db.execute(f"INSERT INTO {self.table} VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                        (s["id"],s["symbol"],s["ready_at"],json.dumps(s,allow_nan=False)))
        self.db.commit()
    def update(self,symbol,history,analysis,now,increment,catalog):
        previous=self.latest(symbol)
        if analysis["issues"]: return previous
        from app.liquidity import A, candidate_v4
        from app.selective import VERSION as V41, candidate as selective_candidate
        from app.internal import VERSION as V42, candidate as internal_candidate
        window=context(history,now)
        execution="M5" if self.model in (A,V41,V42) else "M15"
        if self.model in (A,V41,V42):
            window["M5"]=closed_candles(history.get("M5",[]),300,now)[-WINDOW:]
            if data_issue(window["M5"],300,now):return previous
        if previous and previous["state"] in ("ready","active"):
            before=json.dumps(previous)
            for c in window[execution]:
                if c["time"]>=previous["last_checked"]: advance(previous,c)
            if json.dumps(previous)!=before: self.save(previous)
            if previous["state"] in ("ready","active"): return previous
        from app.refined import candidate_v2, VERSION as V2
        from app.advanced import candidate_v3, VERSION as V3
        if self.model==V42:
            new=internal_candidate(symbol,window,now,increment)
        elif self.model==V41:
            new=selective_candidate(symbol,window,now,increment)
        elif self.model==A:
            new=candidate_v4(symbol,window,now,increment)
        else:
            fn={VERSION:candidate,V2:candidate_v2,V3:candidate_v3}[self.model]
            new=fn(symbol,window,now,increment,catalog,analysis.get("direction"))
        if new and (not previous or new["ready_at"]>previous["ready_at"]):
            self.save(new)
            return new
        return previous

def visible_signal(s,now):
    if s and (s["state"] in ("ready","active") or now-(s["closed_at"] or 0)<3600): return s
    return None

def signal_watch(s):
    if not s: return None
    if s["state"] in ("ready","active","invalidated","win","loss","breakeven","unresolved","expired"):
        return s["side"]+"_"+s["state"]
    return None
