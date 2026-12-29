"use client";
import type {ChartMap, PricePlan, Zone} from "./price-map";
type Side="buy"|"sell"|"wait";
type Anchor={frame:string;time:number;known_at:number;price:number};
export type Vision={side:Side;stage:string;reason?:string;biases?:Record<string,string>;snapshot_at?:number;published_at?:number;model?:string;liquidity?:Anchor;confirmation?:Anchor;invalidation?:Anchor;target?:Anchor;sweep_at?:number|null;confirmation_at?:number|null;entry_at?:number|null;hit_count?:number;plan?:{entry:number;stop_loss:number;targets:number[];target:number;rr:number}|null};
export function visionLabel(stage?:string,side?:Side){
  const direction=side==="buy"?"Buy":side==="sell"?"Sell":"";
  return ({pending:"Awaiting AI",analyzing:"Analyzing",watch:direction+" watch",swept:direction+" · confirming",ready:direction+" · ready for retest",entered:direction+" paper entry",stopped:"Paper stop",target:"Targets reached",expired:"Review expired",missed:"Missed · historical setup",invalidated:"Invalidated",unavailable:"Data unavailable",wait:"Wait"} as Record<string,string>)[stage||"pending"]||"Wait";
}
export function visionMarkup(v:Vision|undefined,symbol:string,reference:number|null):{map:ChartMap,plan:PricePlan|null}{
  const empty:ChartMap={version:4,symbol,as_of:v?.snapshot_at||0,reference,source:"ai",review_at:v?.published_at||null,focus:"wait",buy:null,sell:null,major:[],signature:"vision:"+String(v?.published_at||0)};
  if(!v?.plan||!v.liquidity||!v.target||!v.confirmation||v.side==="wait"||!["watch","swept","ready","entered","stopped","target","missed"].includes(v.stage))return {map:empty,plan:null};
  const side=v.side;const p=v.plan;
  const zone:Zone={id:empty.signature+":pool",side,frame:v.liquidity.frame,level:v.liquidity.price,lower:v.liquidity.price,upper:v.liquidity.price,at:v.liquidity.time,touches:1,kind:"sweep_watch",strength:"AI-selected liquidity",confirm_level:v.confirmation.price};
  const objective:Zone={id:empty.signature+":target",side,frame:v.target.frame,level:v.target.price,lower:v.target.price,upper:v.target.price,at:v.target.time,touches:1,kind:"target_liquidity"};
  const plan:PricePlan={side,model:"ai_vision",source_frame:v.liquidity.frame,entry:p.entry,stop_loss:p.stop_loss,invalidation:p.stop_loss,targets:p.targets.map((price,i)=>({price,frame:"M5",at:v.snapshot_at||0,r:i+1})),rr:p.targets.length,objective:{price:p.target,frame:v.target.frame,max_r:p.rr,capped:p.targets.length>=12},status:v.confirmation_at?"trigger_observed":v.sweep_at?"reaction":"watch",trigger_at:v.confirmation_at!=null?v.confirmation_at+300:null,reaction_at:v.sweep_at!=null?v.sweep_at+300:null,entry_mode:"retest",entry_frame:"M5"};
  // Plot the independent model's marks, not the baseline engine's map.
  return {map:{...empty,focus:v.stage==="missed"?"wait":side,buy:side==="buy"?zone:null,sell:side==="sell"?zone:null,major:[objective]},plan};
}
const fmt=(n:number|undefined)=>n==null?"—":n.toLocaleString("en-US",{maximumFractionDigits:8});
export function VisionPanel({vision,healthy,market,code,setCode,analyze,busy,error,configured,used,limit,auto,showM5}:{vision?:Vision;healthy:boolean;market:string;code:string;setCode:(s:string)=>void;analyze:()=>void;busy:boolean;error:string;configured:boolean;used?:number;limit?:number;auto?:boolean;showM5:()=>void}){
  const v=vision;const active=healthy&&v&&["watch","swept","ready","entered","target","stopped","missed"].includes(v.stage),p=active?v.plan:null;
  const progression=v?.stage==="missed"?2:["watch","swept","ready","entered"].indexOf(v?.stage||"");
  const direction=v?.side||"wait";
  const quotaReached=limit!=null&&used!=null&&used>=limit;
  const autoPaused=Boolean(auto&&limit!=null&&used!=null&&used>=Math.max(0,limit-2));
  const text=[market+" "+direction.toUpperCase()+" · AI research ("+visionLabel(v?.stage,direction)+")",p?"Potential entry: "+fmt(p.entry):"",p?"SL: "+fmt(p.stop_loss):"",...((p?.targets||[]).map((price,i)=>"TP"+(i+1)+" ("+(i+1)+"R): "+fmt(price)))].filter(Boolean).join("\n");
  const [copy,setCopy]=useCopy();
  return <div className="thesis map-thesis vision-thesis">
    <div className="thesis-head"><span className="status-pill green">OPENAI CHART ANALYST</span><span className="muted">{auto?"AUTO SCAN":"MANUAL"}</span></div>
    <h2 className={!healthy||v?.stage==="missed"||v?.stage==="expired"||v?.stage==="invalidated"?"muted":direction==="buy"?"green":direction==="sell"?"red":"muted"}>{!healthy?"Waiting for live data":visionLabel(v?.stage,direction)}</h2>
    {healthy&&v?.reason&&<small>{v.reason}</small>}
    {active&&<><div className="setup-progress" aria-label="AI setup progress">{["Watch","Sweep","Confirm","Entry"].map((label,i)=><span key={label} className={i<progression?"done":i===progression?"current":""}>{label}</span>)}</div>
      {v.liquidity&&<div className="major-list"><div><span>{v.liquidity.frame} liquidity</span><b>{fmt(v.liquidity.price)}</b></div><div><span>M5 {direction==="buy"?"close above":"close below"}</span><b>{fmt(v.confirmation?.price)}</b></div><div><span>{v.target?.frame} target liquidity</span><b>{fmt(v.target?.price)}</b></div></div>}
      {p&&<div className={"trade-plan "+direction}><div className="plan-title"><b>{direction.toUpperCase()} · {v.stage==="missed"?"Historical confirmation":v.entry_at!=null?"Paper entry":"Conditional retest"}</b><button className="entry-candle-link" onClick={showM5}>M5 chart ↗</button></div><div className="plan-levels"><div><span>{v.stage==="missed"?"Historical retest level":v.entry_at!=null?"Paper entry":"Entry after confirmation"}</span><b className="entry-color">{fmt(p.entry)}</b></div><div><span>Stop loss</span><b className="red">{fmt(p.stop_loss)}</b></div>{p.targets.map((price,i)=><div key={i}><span>TP{i+1} · {i+1}R {i<(v.hit_count||0)?"✓":""}</span><b className="green">{fmt(price)}</b></div>)}</div>
      {["ready","entered"].includes(v.stage)&&<button className="refresh" onClick={()=>{navigator.clipboard.writeText(text).then(()=>setCopy("Copied")).catch(()=>setCopy("Could not copy"));}}>{copy||"Copy paper setup"}</button>}</div>}
    </>}
    {v?.published_at&&<small className="muted">AI reviewed {new Date(v.published_at*1000).toLocaleString()} · {v.model}</small>}
    <label className="vision-code">Private analysis code<input type="password" value={code} onChange={e=>setCode(e.target.value)} autoComplete="off" placeholder="Access code"/></label>
    <button className="refresh map-analyze" disabled={busy||!configured||!code||quotaReached} onClick={analyze}>{busy?"AI reading six charts…":"Analyze "+market}</button>
    {error&&<small className="red" role="alert">{error}</small>}
    {quotaReached?<small className="amber" role="status">Daily AI request limit reached. New reviews reset at midnight UTC; saved reviews and M5 monitoring remain available.</small>:autoPaused?<small className="amber">Automatic reviews paused to reserve the remaining requests for manual analysis.</small>:!configured?<small className="muted">AI analysis is not configured or the server is loading.</small>:null}
    {limit!=null&&<small className="muted">{used??0}/{limit} AI requests today (UTC). M5 watches update between reviews.</small>}
    <small className="muted">AI independently reads charts. Closed candles validate the proposed setup. Paper research only; no proven edge.</small>
  </div>;
}
import {useState} from "react";
function useCopy(){return useState("");}
