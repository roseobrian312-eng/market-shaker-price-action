"""Independent V2.1 research observer. V2's code, tables and event keys are untouched."""
import asyncio
import copy
import json
import logging
import math
import time
from statistics import median
from types import SimpleNamespace

import httpx

from app.config import settings
from app.market_data import MARKET_META, SYMBOLS, TIMEFRAMES
from app.structure import data_issue, find_pivots
from app.internal import watch as structure_watch
from app.vision import FRAMES, TTL, capture, chart_image
from app.vision_v2 import (ACTIVE, EXECUTION_POLICY, advance as advance_v2, arm,
    ai_candidate, prospective_candidate, projection, renew_saved_geometry, watch_needs_refresh)

VERSION="vision-price-action-v21"
REPLAY="vision-v21-replay"
BASELINE_REPLAY="vision-v2-rule-replay"
LOOKBACK=20
SWEEP_AGE=12*300
SCAN_SECONDS=900
LIVE_SCAN_SECONDS=300
LIVE_POLICY="published_watch_live_quote_v1"
QUOTE_WINDOW=30
logger=logging.getLogger("uvicorn.error")

def market_plan(symbol,h,now,pip):
    """The same causal rule-based watch planner in live and historical replay."""
    if any(len(h.get(f,[]))<50 or h[f][-1]["time"]+TIMEFRAMES[f]!=now//TIMEFRAMES[f]*TIMEFRAMES[f] for f in FRAMES):
        return None
    ctx=structure_watch(symbol,h,now,pip)
    side=ctx.get("direction")
    if side not in ("buy","sell"):return None
    frames={}
    for f in FRAMES:
        pivots=find_pivots(h[f],2,2)
        frames[f]={"bias":ctx.get("structure",{}).get(f,{}).get("bias","unclear"),
                   "pivots":[p.as_dict() for p in pivots[-30:]]}
    a={"research_v42":ctx,"frames":frames}
    return a

def arm21(candidate,symbol,now,qualification="structure",quote=None,last_close=None):
    d=arm(candidate,symbol,now)
    d.update(event_key=d["event_key"].replace("vision2:","vision21:",1),
             version=VERSION,model="AI V2.1 · dual confirmation",
             qualification=qualification,prequalified_at=now if qualification=="ai_plan" else None,
             review_status="prequalified" if qualification=="ai_plan" else "structure",
             reason="Watching for a strong M5 break or a liquidity sweep + M5 structure break.",
             pattern=None,hit_times=[])
    if quote is not None:
        d.update(tracking_policy=LIVE_POLICY,watch_plan=copy.deepcopy(d["plan"]),
                 published_quote=quote["price"],published_quote_at=quote["time"],
                 published_close=last_close,publication_candle_at=now//300*300)
    return d

def candle_quality(prior,bar,sign):
    bodies=[abs(c["close"]-c["open"]) for c in prior[-LOOKBACK:]]
    baseline=median(bodies) if len(bodies)>=LOOKBACK else 0
    span=bar["high"]-bar["low"]
    body=sign*(bar["close"]-bar["open"])
    ratio=body/span if span>0 else 0
    close_location=(bar["close"]-bar["low"])/span if sign==1 and span>0 else (bar["high"]-bar["close"])/span if span>0 else 0
    displacement=body/baseline if baseline>0 else 0
    return {"body_ratio":round(ratio,4),"displacement":round(displacement,4),
            "close_location":round(close_location,4),"strong":bool(baseline>0 and displacement>=1.2 and ratio>=.55 and close_location>=.67),
            "directional":bool(body>0 and close_location>=.6)}

def _sweep(bar,level,sign):
    return sign*((bar["low"] if sign==1 else bar["high"])-level)<0 and sign*(bar["close"]-level)>0

def _final_evidence(rows,at):
    return [dict(c) for c in rows if at-LOOKBACK*300<=c["time"]<=at]

def reconcile21(d,rows,now):
    """Never preserve a claimed confirmation if its final evidence changes."""
    if d.get("confirmation_at") is None:return d
    by_time={c["time"]:c for c in rows}
    evidence=d.get("confirmation_evidence",[])
    if any(c["time"] in by_time and by_time[c["time"]]!=c for c in evidence):
        copy={**d,"data_correction":{"at":now,"original":{k:d.get(k) for k in ("stage","confirmation_at","entry_at","hit_count","plan","pattern")}}}
        copy.update(stage="unverified",confirmation_at=None,approved_at=None,
                    reason="Finalized candle evidence changed; previous confirmation withdrawn.")
        if d.get("tracking_policy")!=LIVE_POLICY or d.get("entry_at") is None:
            copy.update(entry_at=None,hit_count=0,hit_times=[])
        return copy
    return d

def enter_live_quote(state,price,epoch,received_at):
    """A confirmed watch can only fill on a real quote received AFTER approval.
    Never read a past candle open to manufacture a forward fill."""
    d=state.copy()
    if d.get("tracking_policy")!=LIVE_POLICY or d["stage"]!="ready":return d
    approved=d.get("approved_at")
    if approved is None or epoch<=approved or received_at<approved or epoch>received_at+2 or received_at-epoch>10 or epoch//300!=received_at//300:return d
    if received_at>approved+QUOTE_WINDOW:
        d.update(stage="missed",reason="No fresh quote arrived in the confirmation window; no paper entry.");return d
    p=d["plan"];sign=1 if d["side"]=="buy" else -1
    risk=sign*(price-p["stop_loss"]);rr=sign*(p["target"]-price)/risk if risk>0 else -1
    if risk<=0 or sign*(price-d["confirmation"]["price"])<0 or rr<1 or sign*(price-p["targets"][0])>=0:
        d.update(stage="missed",reason="Live quote no longer supports the frozen watch (failed break, invalidation, target room or TP1 already passed); no entry.");return d
    count=min(12,math.floor(rr+1e-9))
    d.update(stage="entered",entry_at=epoch,entry_observed_at=received_at,entry_candle_at=epoch//300*300,
             entry_source="live_deriv_quote",first_bar_hits=[],first_bar_stop_at=None,
             plan={**p,"entry":price,"rr":rr,"targets":[price+sign*risk*i for i in range(1,count+1)]},
             reason="Confirmed M5 pattern; paper entry recorded at a new live Deriv quote.")
    return d

def observe_first_bar_tick(state,price,epoch):
    """Only real ticks occurring after the entry may establish first-bar hits."""
    d=state.copy()
    if d.get("tracking_policy")!=LIVE_POLICY or d["stage"]!="entered" or d.get("entry_at") is None:return d
    if epoch<=d["entry_at"] or epoch//300*300!=d.get("entry_candle_at"):return d
    if d.get("first_bar_stop_at") is not None or len(d.get("first_bar_hits",[]))==len(d["plan"]["targets"]):return d
    sign=1 if d["side"]=="buy" else -1;p=d["plan"]
    if sign*(price-p["stop_loss"])<=0:
        d["first_bar_stop_at"]=epoch
    else:
        hits=list(d.get("first_bar_hits",[]))
        for i,target in enumerate(p["targets"]):
            if i>=len(hits) and sign*(price-target)>=0:hits.append({"tp":i+1,"at":epoch//300*300,"observed_at":epoch,"price":target})
        d["first_bar_hits"]=hits
    return d

def settle_first_bar(state,c):
    """If the whole candle crossed a level not observed AFTER entry, the
    ordering is uncertain. Exclude the outcome rather than invent a win/loss."""
    d=state.copy();p=d["plan"];sign=1 if d["side"]=="buy" else -1
    seen=d.get("first_bar_hits",[]);stop=d.get("first_bar_stop_at")
    full_stop=sign*((c["low"] if sign==1 else c["high"])-p["stop_loss"])<=0
    full_hits=sum(sign*((c["high"] if sign==1 else c["low"])-v)>=0 for v in p["targets"])
    d["last_processed"]=c["time"]
    d.update(hit_count=len(seen),hit_times=seen)
    # All targets were actually observed before any observed stop; an
    # unobserved stop in the full candle may have occurred before entry.
    # If it cannot be placed, do not report a realized outcome.
    ambiguous=(full_stop and stop is None and len(seen)<len(p["targets"])) or (full_hits>len(seen) and stop is None)
    if d.get("first_bar_tick_gap") and (full_stop or full_hits):ambiguous=True
    if ambiguous:
        d.update(stage="unverified",reason="Entry was observed live, but the partial entry candle touched a level without verifiable post-entry tick evidence.");return d
    if stop is not None:
        d.update(stage="stopped",exit_observed_at=stop,reason="Live post-entry tick reached paper stop.")
    elif len(seen)==len(p["targets"]):
        d.update(stage="target",exit_observed_at=seen[-1]["observed_at"],reason="All paper targets reached on observed post-entry ticks.")
    return d

def advance21(state,rows,now,observed_at=None):
    """Independent M5 patterns. Only completed bars, with first forward eligible open.
    Both routes are alternatives; M1 and AI provenance never secretly gate a break."""
    d=state.copy()
    if d["stage"] not in ACTIVE:return d
    live=d.get("tracking_policy")==LIVE_POLICY
    if live and d["stage"]=="ready" and now>d.get("approved_at",now)+QUOTE_WINDOW:
        d.update(stage="missed",reason="Live quote confirmation window elapsed; no paper fill.");return d
    # V2's next-open/stop-first lifecycle is reused as a pure function only.
    # It receives a private V2.1 record; it never touches V2 persistence.
    expected=d["last_processed"]+300
    bars=[c for c in rows if expected<=c["time"] and c["time"]+300<=now]
    if expected+300<=now and (not bars or bars[0]["time"]!=expected or bars[-1]["time"]+300!=now//300*300 or
                              any(b["time"]-a["time"]!=300 for a,b in zip(bars,bars[1:]))):
        d["gap"]=True
        if rows and rows[0]["time"]>expected:d.update(stage="unverified",reason="Missing finalized M5 history; outcome unknown.")
        return d
    d.pop("gap",None)
    index={c["time"]:i for i,c in enumerate(rows)}
    sign=1 if d["side"]=="buy" else -1
    for c in bars:
        t=c["time"];p=d["plan"];level=d["confirmation"]["price"];pool=d["liquidity"]["price"]
        if live and d["stage"]=="ready":
            # No retrospective candle-open fill is allowed in live mode.
            d["last_processed"]=t
            if t+300>d.get("approved_at",now)+QUOTE_WINDOW:
                d.update(stage="missed",reason="Confirmation elapsed without a live quote; no paper fill.");return d
            continue
        if live and d["stage"]=="entered":
            entry_candle=d.get("entry_candle_at")
            if t<entry_candle:
                d["last_processed"]=t;continue
            if t==entry_candle:
                d=settle_first_bar(d,c)
                if d["stage"] not in ACTIVE:return d
                continue
        if d["stage"] in ("ready","entered"):
            old=d.get("hit_count",0)
            # A single bar ensures per-target hit timestamps and causal fill bookkeeping.
            updated=advance_v2(d,rows[max(0,index[t]-LOOKBACK):index[t]+1],t+300)
            hits=list(d.get("hit_times",[]))
            hits.extend({"tp":i+1,"at":t,"price":updated["plan"]["targets"][i]} for i in range(old,updated.get("hit_count",0)))
            updated["hit_times"]=hits
            if updated["stage"]=="entered":
                updated["reason"]="V2.1 M5 "+str(d.get("pattern") or "confirmation")+"; forward paper entry."
            d=updated
            if d["stage"] not in ACTIVE:return d
            continue
        if t>=d["published_at"]+TTL:
            d.update(stage="expired",reason="Watch window elapsed.");return d
        d["last_processed"]=t
        if sign*((c["low"] if sign==1 else c["high"])-p["stop_loss"])<=0:
            d.update(stage="invalidated",reason="Structural invalidation hit before entry.");return d
        if sign*((c["high"] if sign==1 else c["low"])-p["target"])>=0:
            d.update(stage="missed",reason="Objective reached before entry.");return d
        i=index[t];prior=rows[i-LOOKBACK:i] if i>=LOOKBACK else []
        before=rows[i-1] if i else None
        if not before or before["time"]!=t-300:continue
        if d.get("sweep_at") is not None and t-d["sweep_at"]>SWEEP_AGE:
            d.update(sweep_at=None,stage="watch")
        if t>=d["liquidity"].get("known_at",0) and _sweep(c,pool,sign):
            d.update(sweep_at=t,stage="swept",reason="Meaningful liquidity swept and reclaimed; watching for M5 break.")
        cross=sign*(before["close"]-level)<=0 and sign*(c["close"]-level)>0
        q=candle_quality(prior,c,sign)
        weak=d.get("weak_break_at")
        follow=weak is not None and 0<t-weak<=600 and sign*(before["close"]-level)>0 and sign*(c["close"]-before["close"])>0 and q["strong"]
        if weak is not None and (t-weak>600 or sign*(c["close"]-level)<=0):
            d.pop("weak_break_at",None);d.pop("weak_break_bar",None)
        swept=d.get("sweep_at")
        pattern=None
        if cross and swept is not None and 0<t-swept<=SWEEP_AGE and q["directional"]:pattern="sweep reversal"
        elif cross and q["strong"]:pattern="strong breakout"
        elif follow:pattern="breakout follow-through"
        if pattern:
            evidence=_final_evidence(rows,t)
            if swept is not None and pattern=="sweep reversal":
                evidence.extend(dict(x) for x in rows if x["time"]==swept and x["time"]<t-LOOKBACK*300)
            confirmed=max(t+300, observed_at if observed_at is not None else now)
            if live and t+300!=now//300*300:
                # A backlog can reveal a historical break but cannot create a
                # live confirmed setup after the move.
                d.update(stage="missed",missed_pattern=pattern,missed_break_at=t,
                         reason="M5 break occurred before live confirmation could be observed; no retroactive entry.")
                return d
            d.update(stage="ready",confirmation_at=t,approved_at=confirmed,previous_close=before["close"],break_close=c["close"],
                     pattern=pattern,quality=q,confirmation_evidence=evidence,
                     review_status="rules_confirmed",reason="M5 "+pattern+(" confirmed; waiting for a new live quote." if live else " confirmed; waiting for next eligible open."))
            continue
        if cross:
            d.update(weak_break_at=t,weak_break_bar=dict(c),quality=q,reason="Weak M5 break; waiting for strong follow-through or a fresh structural break.")
    if d["stage"] in ("watch","swept") and now>=d["published_at"]+TTL:d.update(stage="expired",reason="Watch window elapsed.")
    return d

def pick_plan(symbol,analysis,v1,quote,close,pip,previous=None,rows=(),prefer_original=False):
    ai=ai_candidate(v1)
    if prospective_candidate(ai,quote,close):
        yield ai,"ai_plan"
    if analysis:
        side=analysis["research_v42"].get("direction")
        ref=max(quote,close) if side=="buy" else min(quote,close)
        # Keep the familiar geometry whenever it is genuinely still ahead.
        if prefer_original:
            original=projection(analysis,{},ref,pip,prospective=False)
            if prospective_candidate(original,quote,close):yield original,"structure"
        candidate=projection(analysis,{},ref,pip,prospective=True)
        if prospective_candidate(candidate,quote,close):yield candidate,"structure"
        renewed=renew_saved_geometry(previous,analysis,rows,quote,close)
        if renewed:yield renewed,"structure"

def seed_sweep(d,rows,now):
    """Existing finalized sweep may provide context, never a retroactive entry."""
    sign=1 if d["side"]=="buy" else -1
    for c in reversed(rows):
        if c["time"]+300>now:continue
        if now-c["time"]>SWEEP_AGE or c["time"]<d["liquidity"].get("known_at",0):break
        if _sweep(c,d["liquidity"]["price"],sign):
            d.update(sweep_at=c["time"],stage="swept",reason="Recent finalized liquidity sweep; awaiting a new M5 structure break.")
            break
    return d

class Vision21Tracker:
    def __init__(self,analyst):
        self.analyst=analyst;self.reviewer=analyst.reviewer;self.db=analyst.db;self.last_scan={};self.active={};self.last_tick={};self.scan_reasons={}
        self.db.execute("CREATE TABLE IF NOT EXISTS vision21_setups(event_key TEXT PRIMARY KEY,symbol TEXT NOT NULL,at INTEGER NOT NULL,payload TEXT NOT NULL)")
        self.db.execute("CREATE INDEX IF NOT EXISTS vision21_symbol_at ON vision21_setups(symbol,at)")
        self.db.execute("CREATE TABLE IF NOT EXISTS vision21_candles(event_key TEXT PRIMARY KEY,payload TEXT NOT NULL)")
        self.db.commit()
        # Retain old journal history. Upgrade only still-unconfirmed watches;
        # a pre-upgrade confirmation may never be used to create a new fill.
        for row in self.db.execute("SELECT payload FROM vision21_setups WHERE json_extract(payload,'$.stage') IN ('watch','swept','ready','entered')").fetchall():
            d=json.loads(row[0])
            if d.get("tracking_policy")!=LIVE_POLICY and d["stage"] in ("watch","swept"):
                d.update(tracking_policy=LIVE_POLICY,watch_plan=copy.deepcopy(d["plan"]),
                         publication_candle_at=d["published_at"]//300*300)
                self.save(d)
            elif d.get("tracking_policy")!=LIVE_POLICY and d["stage"]=="ready":
                d.update(stage="missed",reason="Previous confirmation preserved; no retroactive fill after tracking upgrade.");self.save(d)
            elif d.get("tracking_policy")==LIVE_POLICY and d["stage"]=="entered":
                # A restart breaks continuous observation of the first partial bar.
                if d.get("last_processed",0)<d.get("entry_candle_at",0):
                    d["first_bar_tick_gap"]=True;self.save(d)
                else:self.active[d["symbol"]]=d
            else:self.active[d["symbol"]]=d
    def records(self,symbol,limit=60):
        return [json.loads(r[0]) for r in self.db.execute("SELECT payload FROM vision21_setups WHERE symbol=? ORDER BY at DESC,rowid DESC LIMIT ?",(symbol,limit))]
    def save(self,d):
        # Publication evidence and original plan are immutable across updates.
        old=self.db.execute("SELECT payload FROM vision21_setups WHERE event_key=?",(d["event_key"],)).fetchone()
        if old:
            previous=json.loads(old[0])
            for field in ("published_at","published_quote","published_quote_at","published_close","publication_candle_at","watch_plan","confirmation"):
                if field in previous and previous[field]!=d.get(field):
                    raise ValueError("Attempt to change locked watch evidence: "+field)
        self.db.execute("INSERT INTO vision21_setups VALUES(?,?,?,?) ON CONFLICT(event_key) DO UPDATE SET payload=excluded.payload",
                        (d["event_key"],d["symbol"],d["published_at"],json.dumps(d,allow_nan=False)));self.db.commit()
        if d["stage"] in ACTIVE:self.active[d["symbol"]]=d
        elif self.active.get(d["symbol"],{}).get("event_key")==d["event_key"]:self.active.pop(d["symbol"],None)
    def on_tick(self,s,price,epoch,received_at):
        d=self.active.get(s)
        if not d or d.get("tracking_policy")!=LIVE_POLICY:return
        if d["stage"]=="ready":
            new=enter_live_quote(d,price,epoch,received_at)
            if new!=d:
                self.save(new)
                if new["stage"]=="entered":self.last_tick[s]=epoch
            return
        if d["stage"]!="entered" or epoch//300*300!=d.get("entry_candle_at"):return
        previous=self.last_tick.get(s)
        new=observe_first_bar_tick(d,price,epoch)
        if previous is not None and epoch-previous>(1 if MARKET_META.get(s,{}).get("speed")=="1s" else 2):
            new["first_bar_tick_gap"]=True
        self.last_tick[s]=epoch
        if new!=d:self.save(new)
    def fresh(self,m,s,now):
        q=m.quote(s);bars=m.finalized_candles(s,"M5")
        return bool(q and not q.get("stale") and m.tick_state=="connected" and not data_issue(bars,300,now) and bars[-1]["time"]+300==now//300*300)
    def archive(self,d,rows):
        row=self.db.execute("SELECT payload FROM vision21_candles WHERE event_key=?",(d["event_key"],)).fetchone()
        existing=json.loads(row[0]) if row else []
        merged={c["time"]:c for c in existing}
        start=min(d["published_at"]//300*300-100*300,d["confirmation"]["time"]-10*300)
        end=max(d["published_at"]//300*300-300,d["last_processed"])
        for c in rows:
            if start<=c["time"]<=end:merged[c["time"]]=dict(c)
        values=sorted(merged.values(),key=lambda c:c["time"])
        if len(values)>800:values=values[:300]+values[-500:]
        if values!=existing:
            self.db.execute("INSERT OR REPLACE INTO vision21_candles VALUES(?,?)",(d["event_key"],json.dumps(values,allow_nan=False)));self.db.commit()
    def historical_candles(self,symbol,key):
        row=self.db.execute("SELECT c.payload FROM vision21_candles c JOIN vision21_setups s USING(event_key) WHERE s.symbol=? AND s.event_key=?",(symbol,key)).fetchone()
        return json.loads(row[0]) if row else None
    def update(self,m,s,now):
        if not self.fresh(m,s,now):return
        rows=m.finalized_candles(s,"M5")
        records=self.records(s)
        for i,old in enumerate(records):
            d=reconcile21(old,rows,now)
            if d!=old:self.save(d);self.archive(d,rows);records[i]=d
        active=next((d for d in records if d["stage"] in ACTIVE),None)
        previous=records[0] if records else None
        if active:
            if active.get("tracking_policy")==LIVE_POLICY and active["stage"]=="entered" and active.get("last_processed",0)<active.get("entry_candle_at",0)<=rows[-1]["time"]:
                # Detect a missing tail of the first candle as well as
                # gaps between its observed ticks.
                last=self.last_tick.get(s)
                if last is None or last<active["entry_candle_at"]+295:
                    active={**active,"first_bar_tick_gap":True}
                    self.save(active)
            d=advance21(active,rows,now)
            # A weak-break follow-through gets its two-bar window before renewal.
            if d["stage"] in ("watch","swept") and not d.get("weak_break_at") and watch_needs_refresh({**d,"stage":"watch"},rows):
                d.update(stage="missed",watch_renewal=True,reason="Past watch saved; scanning for fresh structure.")
            if d!=active:self.save(d)
            self.archive(d,rows)
            if d["stage"] in ACTIVE:return
            previous=d
        # Planning uses finalized higher frames once per completed M5 candle.
        stamp=(rows[-1]["time"]+300)//LIVE_SCAN_SECONDS
        if self.last_scan.get(s)==stamp:return
        h={f:m.finalized_candles(s,f)[-299:] for f in FRAMES}
        if any(len(h[f])<50 or h[f][-1]["time"]+TIMEFRAMES[f]!=now//TIMEFRAMES[f]*TIMEFRAMES[f] for f in FRAMES):return
        self.last_scan[s]=stamp
        pip=MARKET_META.get(s,{}).get("pip");quote=m.quote(s);q=quote["price"]
        # Read the existing independent AI analysis; no new automatic API spend.
        v1=self.analyst.view(m,s,now)
        a=market_plan(s,h,now,pip)
        for candidate,qualification in pick_plan(s,a,v1,q,rows[-1]["close"],pip,previous,rows,prefer_original=True):
            published=int(time.time())
            observed_quote=m.quote(s)
            if not observed_quote or observed_quote.get("stale") or published- observed_quote["time"]>10 or not prospective_candidate(candidate,observed_quote["price"],rows[-1]["close"]):continue
            if published//300!=now//300:self.last_scan.pop(s,None);return
            d=seed_sweep(arm21(candidate,s,published,qualification,quote=observed_quote,last_close=rows[-1]["close"]),rows,published)
            if self.db.execute("SELECT 1 FROM vision21_setups WHERE event_key=?",(d["event_key"],)).fetchone():continue
            self.save(d);self.archive(d,rows);self.scan_reasons[s]="";break
        else:self.scan_reasons[s]="No unbroken prospective M5 watch with intact invalidation and at least 1R target room. Context only."
    def view(self,m,s,now):
        records=self.records(s);active=next((d for d in records if d["stage"] in ACTIVE),None)
        current=active or (records[0] if records else {"side":"wait","stage":"wait","reason":self.scan_reasons.get(s) or "Scanning finalized structure for a prospective M5 watch."})
        fresh=self.fresh(m,s,now)
        stats=self.db.execute("""SELECT count(*),sum(json_extract(payload,'$.confirmation_at') IS NOT NULL),
          sum(json_extract(payload,'$.approved_at') IS NOT NULL),sum(json_extract(payload,'$.entry_at') IS NOT NULL),
          sum(json_extract(payload,'$.stage')='target'),sum(json_extract(payload,'$.stage')='stopped'),
          sum(json_extract(payload,'$.hit_count')>0) FROM vision21_setups WHERE symbol=?""",(s,)).fetchone()
        return {**current,"version":VERSION,"stale":not fresh or bool(current.get("gap")),
                "watch_refreshing":not active and bool(records),"forward_tracking_policy":LIVE_POLICY,"scan_reason":self.scan_reasons.get(s),"history":records,"latest_review":current,
                "m1_context":m.analysis.get(s,{}).get("frames",{}).get("M1",{}).get("bias"),
                "v2_stats":dict(zip(("watches","shifts","approved","entries","targets","stops","tp1_plus"),(x or 0 for x in stats)))}
    async def loop(self,m):
        while True:
            for s in SYMBOLS:
                try:self.update(m,s,int(time.time()))
                except Exception:logger.exception("V2.1 tracking failed for %s",s)
            await asyncio.sleep(5)
    async def prequalify(self,m,s):
        """Explicit, optional independent AI check of a current V2.1 watch.
        Never uses the V2 review queue; reserve its daily event allowance."""
        if not settings.openai_api_key:raise ValueError("OpenAI is not configured.")
        if self.reviewer.lock.locked():raise ValueError("AI is busy. Try again shortly.")
        async with self.reviewer.lock:
            now=int(time.time());d=next((r for r in self.records(s) if r["stage"] in ("watch","swept") and not r.get("weak_break_at")),None)
            if not d or not self.fresh(m,s,now):raise ValueError("No fresh unbroken V2.1 watch to prequalify.")
            if d.get("qualification") in ("ai_plan","ai_review"):return self.view(m,s,now)
            if self.reviewer.count()>=max(0,settings.ai_daily_limit-26):raise ValueError("Reserved API budget for the original models; rule tracking continues.")
            key=d["event_key"]+":prequal"
            if self.db.execute("SELECT 1 FROM ai_log WHERE event_key=?",(key,)).fetchone():raise ValueError("This watch was already reviewed.")
            fm=SimpleNamespace(quote=m.quote,tick_state=m.tick_state,history={s:{f:m.finalized_candles(s,f) for f in FRAMES}})
            snap=capture(fm,s,now)
            content=[{"type":"input_text","text":json.dumps({"plan":{k:d[k] for k in ("side","liquidity","confirmation","target","plan")},"completed_frames":snap["frames"]},separators=(",",":"))}]
            for f in FRAMES:content.append({"type":"input_image","image_url":chart_image(s,f,snap["frames"][f]),"detail":"high"})
            schema={"type":"object","properties":{"approved":{"type":"boolean"},"reason":{"type":"string"}},"required":["approved","reason"],"additionalProperties":False}
            payload={"model":settings.openai_model,"store":False,"instructions":"Prequalify this prospective structural watch from the completed charts. Judge directional structure, meaningful level, structural invalidation and target room. Require neither a sweep nor a retest; the software later validates either strong break or sweep and M5 break. No price changes, no asserted fill or future outcome. Short reason and boolean.","input":[{"role":"user","content":content}],"max_output_tokens":1000,"text":{"format":{"type":"json_schema","name":"v21_prequalify","strict":True,"schema":schema}}}
            if settings.openai_model.startswith("gpt-6"):payload["reasoning"]={"effort":"low"}
            self.db.execute("INSERT INTO ai_log(at,event_key) VALUES (?,?)",(now,key));self.db.commit()
            try:
                async with httpx.AsyncClient(timeout=100) as client:
                    response=await client.post("https://api.openai.com/v1/responses",json=payload,headers={"Authorization":f"Bearer {settings.openai_api_key}"})
                response.raise_for_status();data=response.json()
                if data.get("status")!="completed":raise ValueError()
                answer=json.loads(next(c["text"] for item in data["output"] if item.get("type")=="message" for c in item["content"] if c["type"]=="output_text"))
                if type(answer["approved"]) is not bool or not isinstance(answer["reason"],str):raise ValueError()
            except Exception:raise ValueError("AI prequalification did not complete. Rule tracking is unchanged.") from None
            now=int(time.time());self.update(m,s,now)
            row=self.db.execute("SELECT payload FROM vision21_setups WHERE event_key=?",(d["event_key"],)).fetchone()
            latest=json.loads(row[0]) if row else None
            if latest and latest["stage"] in ("watch","swept") and not latest.get("weak_break_at") and self.fresh(m,s,now):
                if answer["approved"]:
                    latest.update(qualification="ai_review",prequalified_at=now,prequalification_reason=answer["reason"][:180])
                else:latest.update(stage="rejected",review_status="rejected",reason="AI prequalification rejected: "+answer["reason"][:140])
                self.save(latest)
            return self.view(m,s,now)
