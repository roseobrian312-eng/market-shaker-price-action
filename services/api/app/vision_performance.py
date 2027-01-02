"""Auditable observed-paper ledger. No unrecorded AI decisions, fill prices or outcomes."""
import json
import math
from collections import defaultdict

TABLES={"vision2":("vision2_setups","vision2_candles"),"vision21":("vision21_setups","vision21_candles")}
EXIT_POLICIES=("ladder","fixed1","fixed2","fixed3","fixed4")

def recorded_r(d,policy="ladder",candles=None):
    p=d.get("plan") or {};n=len(p.get("targets",[]));k=min(n,max(0,d.get("hit_count",0)))
    state=d.get("stage");entry=d.get("entry_at");last=d.get("last_processed")
    if entry is None or not n or state not in ("entered","stopped","target"):return None,None,"unresolved"
    if policy=="ladder":
        if state=="entered":return None,None,"open"
        result=(k*(k+1)/2-(n-k if state=="stopped" else 0))/n
        return result,d.get("exit_observed_at") or last+300,"closed"
    target=int(policy[-1])
    if target>n:return None,None,"excluded"
    if k<target:
        return (-1,d.get("exit_observed_at") or last+300,"closed") if state=="stopped" else (None,None,"open")
    hits=d.get("hit_times",[])
    known=next((h for h in hits if h["tp"]==target),None)
    if known is not None:return float(target),known.get("observed_at") or known["at"]+300,"closed"
    # Old V2 records contain target counts but not hit times. Locate the target
    # from its original archived candles, requiring continuous history.
    if not candles:return None,None,"unresolved"
    sign=1 if d["side"]=="buy" else -1;price=p["targets"][target-1];stop=p["stop_loss"]
    expected=entry
    for c in candles:
        t=c["time"]
        if t<entry:continue
        if t!=expected or t>last:break
        if sign*((c["low"] if sign==1 else c["high"])-stop)<=0:break
        if sign*((c["high"] if sign==1 else c["low"])-price)>=0:return float(target),t+300,"closed"
        expected+=300
    return None,None,"unresolved"

def compute_account(rows,balance,risk_pct):
    """Risk is sized at entry using then-realized equity, not at outcome.
    Reserve initial risk for overlapping trades; skip if no unallocated capacity.
    Ignore margin, fees, spreads and unrealized gains/losses."""
    equity=balance;peak=balance;dd=0.;reserved=0.;active={};events=[]
    for r in rows:
        if r["outcome"] not in ("closed","open"):continue
        events.append((r["entry_at"],1,r["id"],r))
        if r["outcome"]=="closed":events.append((r["exit_at"],0,r["id"],r))
    skipped=0
    for _,kind,key,r in sorted(events,key=lambda x:x[:3]):
        if kind==1:
            risk=equity*risk_pct/100
            if equity<=0 or risk>max(0,equity-reserved)+1e-9:
                r["account_status"]="skipped";skipped+=1;continue
            reserved+=risk;active[key]=risk
            r.update(risk_usd=round(risk,2),entry_balance=round(equity,2),account_status="open")
        elif key in active:
            risk=active.pop(key);reserved-=risk
            pnl=risk*r["net_r"];before=equity;equity=max(0,equity+pnl)
            r.update(pnl=round(equity-before,2),balance_after=round(equity,2),account_status="closed")
            peak=max(peak,equity);dd=max(dd,(peak-equity)/peak*100 if peak else 0)
    return {"starting_balance":balance,"ending_balance":round(equity,2),"profit":round(equity-balance,2),
            "return_pct":round((equity-balance)/balance*100,2),"max_realized_drawdown_pct":round(dd,2),
            "reserved_open_risk":round(reserved,2),"skipped":skipped,
            "simulated_closed":sum(r.get("account_status")=="closed" for r in rows)}

def paper_performance(db,model,symbol,days,balance,risk,policy,now):
    table,archive=TABLES[model]
    start=now-days*86400 if days else 0
    query=f"SELECT payload FROM {table} WHERE json_extract(payload,'$.entry_at') IS NOT NULL"
    params=[]
    if symbol!="all":query+=" AND symbol=?";params.append(symbol)
    records=[json.loads(r[0]) for r in db.execute(query,params)]
    first=min((d["entry_at"] for d in records),default=None)
    rows=[]
    for d in records:
        if not start<=d["entry_at"]<=now:continue
        candles=None
        if policy!="ladder" and not d.get("hit_times"):
            row=db.execute(f"SELECT payload FROM {archive} WHERE event_key=?",(d["event_key"],)).fetchone()
            candles=json.loads(row[0]) if row else None
        net,end,status=recorded_r(d,policy,candles)
        p=d["plan"]
        rows.append({"id":d["event_key"],"symbol":d["symbol"],"side":d["side"],"entry_at":d["entry_at"],"exit_at":end,
                     "entry":p["entry"],"stop_loss":p["stop_loss"],"targets":len(p["targets"]),"highest_tp":d.get("hit_count",0),
                     "stage":d["stage"],"outcome":status,"net_r":round(net,6) if net is not None else None,
                     "pattern":d.get("pattern"),"qualification":d.get("qualification"),"reason":d.get("reason")})
    rows.sort(key=lambda r:(r["entry_at"],r["id"]))
    closed=[r for r in rows if r["outcome"]=="closed"]
    wins=sum(r["net_r"]>0 for r in closed);losses=sum(r["net_r"]<0 for r in closed)
    summary={"entries":len(rows),"closed":len(closed),"wins":wins,"losses":losses,"breakeven":len(closed)-wins-losses,
             "win_rate":round(100*wins/len(closed),2) if closed else None,"total_r":round(sum(r["net_r"] for r in closed),4),
             "open":sum(r["outcome"]=="open" for r in rows),"excluded":sum(r["outcome"]=="excluded" for r in rows),
             "unresolved":sum(r["outcome"]=="unresolved" for r in rows),"tp1_plus":sum(r["highest_tp"]>=1 for r in rows)}
    account=compute_account(rows,balance,risk)
    groups=defaultdict(lambda:{"wins":0,"losses":0,"breakeven":0,"net_r":0.0})
    from datetime import datetime,timezone
    for r in closed:
        month=datetime.fromtimestamp(r["exit_at"],timezone.utc).strftime("%Y-%m")
        g=groups[month];g["wins" if r["net_r"]>0 else "losses" if r["net_r"]<0 else "breakeven"]+=1;g["net_r"]+=r["net_r"]
    return {"model":model,"symbol":symbol,"start":start,"end":now,"first_recorded_entry":first,
            "exit_policy":policy,"summary":summary,"account":account,"trades":rows,
            "months":[{"month":m,**g,"net_r":round(g["net_r"],4)} for m,g in sorted(groups.items())]}
