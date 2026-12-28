"""Shared causal APA research signal lifecycle for live observation and replay."""
from copy import deepcopy
import json
from app.price_map import build_catalog, make_map, FRAMES
from app.structure import closed_candles, data_issue, analyse_structure

VERSION="apa-r-v1"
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
            "zone":deepcopy(zone),"plan":deepcopy(plan),"state":"ready","ready_at":last,
            "filled_at":None,"closed_at":None,"last_checked":last,"hits":[],"net_r":None,"close_reason":None}

def advance(signal, candle):
    """Process only a completed candle AFTER confirmation. Never assume intrabar ordering."""
    if signal["state"] not in ("ready","active"): return signal
    t=candle["time"]
    if t<signal["last_checked"]: return signal
    if t!=signal["last_checked"]:
        signal.update(state="unresolved",closed_at=signal["last_checked"],close_reason="Missing M15 candle; outcome unknown")
        return signal
    p=signal["plan"]; buy=signal["side"]=="buy"; entry=p["entry"]; stop=p["stop_loss"]
    final=p["targets"][-1]["price"]
    touched=candle["low"]<=entry<=candle["high"]
    stop_hit=candle["low"]<=stop if buy else candle["high"]>=stop
    invalid=candle["close"]<=p["invalidation"] if buy else candle["close"]>=p["invalidation"]
    final_hit=candle["high"]>=final if buy else candle["low"]<=final
    signal["last_checked"]=t+900
    def finish(state,reason,net=None):
        signal.update(state=state,close_reason=reason,closed_at=t+900,net_r=net)
    if signal["state"]=="ready":
        if not touched:
            if invalid or stop_hit: finish("invalidated","Invalidated before entry")
            elif final_hit: finish("expired","Objective reached without a retest")
            elif t+900-signal["ready_at"]>=PENDING_BARS*900: finish("expired","No retest within 6 hours")
            return signal
        signal.update(state="active",filled_at=t)
        # Stop wins competing entry-bar events; no TP credited on fill candle.
        if stop_hit: finish("loss","Stop reached on entry candle",-1.0)
        return signal
    if stop_hit:
        n=len(p["targets"]); k=len(signal["hits"])
        net=round((sum(p["targets"][i]["r"] for i in range(k))-(n-k))/n,6)
        finish("win" if net>0 else "loss" if net<0 else "breakeven","Stop after partial exits" if k else "Stop loss",net)
        return signal
    for i,target in enumerate(p["targets"]):
        if i<len(signal["hits"]): continue
        if (candle["high"]>=target["price"] if buy else candle["low"]<=target["price"]):
            signal["hits"].append({"tp":i+1,"at":t,"price":target["price"]})
        else: break
    if len(signal["hits"])==len(p["targets"]):
        finish("win","All targets reached",round(sum(x["r"] for x in p["targets"])/len(p["targets"]),6))
    return signal

class SignalJournal:
    def __init__(self, db):
        self.db=db
        self.db.execute("CREATE TABLE IF NOT EXISTS apa_signals(id TEXT PRIMARY KEY,symbol TEXT NOT NULL,ready_at INTEGER NOT NULL,payload TEXT NOT NULL)")
        self.db.commit()
    def history(self,limit=100):
        return [json.loads(r[0]) for r in self.db.execute("SELECT payload FROM apa_signals ORDER BY ready_at DESC LIMIT ?",(limit,))]
    def latest(self,symbol):
        row=self.db.execute("SELECT payload FROM apa_signals WHERE symbol=? ORDER BY ready_at DESC LIMIT 1",(symbol,)).fetchone()
        return json.loads(row[0]) if row else None
    def save(self,s):
        self.db.execute("INSERT INTO apa_signals VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                        (s["id"],s["symbol"],s["ready_at"],json.dumps(s,allow_nan=False)))
        self.db.commit()
    def update(self,symbol,history,analysis,now,increment,catalog):
        previous=self.latest(symbol)
        if analysis["issues"]: return previous
        window=context(history,now)
        if previous and previous["state"] in ("ready","active"):
            before=json.dumps(previous)
            for c in window["M15"]:
                if c["time"]>=previous["last_checked"]: advance(previous,c)
            if json.dumps(previous)!=before: self.save(previous)
            if previous["state"] in ("ready","active"): return previous
        new=candidate(symbol,window,now,increment,catalog,analysis.get("direction"))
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
