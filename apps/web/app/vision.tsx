"use client";
import type {ChartMap, PricePlan, Zone} from "./price-map";
export type Side="buy"|"sell"|"wait";
type Anchor={frame:string;time:number;known_at:number;price:number};
export type Vision={version?:string;forward_tracking_policy?:string;tracking_policy?:string;publication_candle_at?:number;published_quote?:number;published_quote_at?:number;published_close?:number;entry_observed_at?:number;entry_candle_at?:number;entry_source?:string;watch_plan?:{entry:number;stop_loss:number;targets:number[];target:number;rr:number};scan_reason?:string;qualification?:string;pattern?:string;quality?:Record<string,number>;prequalification_reason?:string;m1_context?:string;execution_policy?:string;tracking_from?:number;watch_refreshing?:boolean;origin?:string;projection_zone?:Zone;approved_at?:number|null;review_status?:string;gap?:boolean;v2_stats?:{watches:number;shifts:number;approved:number;entries:number;targets:number;stops:number;tp1_plus:number};side:Side;stage:string;reason?:string;biases?:Record<string,string>;snapshot_at?:number;published_at?:number;model?:string;liquidity?:Anchor;confirmation?:Anchor;invalidation?:Anchor;target?:Anchor;major_support?:Anchor;major_resistance?:Anchor;event_key?:string;stale?:boolean;history?:Vision[];latest_review?:Vision;sweep_at?:number|null;confirmation_at?:number|null;entry_at?:number|null;hit_count?:number;plan?:{entry:number;stop_loss:number;targets:number[];target:number;rr:number}|null};
export function visionLabel(stage?:string,side?:Side,policy?:string){
  const direction=side==="buy"?"Buy":side==="sell"?"Sell":"";
  return ({pending:"Awaiting AI",analyzing:"Analyzing",refreshing:"Scanning · saved map",watch:direction+" watch",swept:direction+" · confirming",review_pending:direction+" · AI confirmation",review_failed:"AI review unavailable",rejected:"AI rejected",unverified:"Outcome unverified",ready:direction+(policy==="m5_break_next_open"?" · confirmed":" · ready for retest"),entered:direction+" paper entry",stopped:"Paper stop",target:"Targets reached",expired:"Review expired",missed:"Missed · historical setup",invalidated:"Invalidated",unavailable:"Data unavailable",wait:"Wait"} as Record<string,string>)[stage||"pending"]||"Wait";
}
export const liveStages=["watch","swept","review_pending","ready","entered"];
export type VisionMarkup={map:ChartMap,plan:PricePlan|null,projection?:boolean;contextOnly?:boolean};
type Pivot={kind:string;price:number;time:number};
type Context={zone?:Zone|null;major?:Zone[];direction?:"buy"|"sell"|null;structure?:Partial<Record<string,{bias:string;protected:number|null;protected_at:number|null;range_low:number|null;range_high:number|null}>>};
export function visionMarkup(v:Vision|undefined,symbol:string,reference:number|null,options?:{strictForward?:boolean;base?:ChartMap;context?:Context;historical?:boolean;frames?:Partial<Record<string,{pivots:Pivot[]}>>;pip?:number|null}):VisionMarkup{
  const empty:ChartMap={version:4,symbol,as_of:v?.snapshot_at||0,reference,source:"ai",review_at:v?.published_at||null,focus:"wait",buy:null,sell:null,major:[],signature:"vision:"+String(v?.published_at||0)};
  const registered=Boolean(v?.event_key?.startsWith("vision21:")&&v.published_at&&v.plan&&v.liquidity&&v.target&&v.confirmation&&v.side!=="wait");
  if(options?.strictForward&&(!registered||(!options.historical&&!liveStages.includes(v?.stage||"")))){
    // The old fallback used a retrospective pivot to calculate a trade box.
    // For V2.1, context is allowed but ONLY a published server record can
    // produce a watch/entry arrow or position/TP/SL overlay.
    const ctx=options.context,levels:Zone[]=[];
    if(ctx?.zone)levels.push({...ctx.zone,id:ctx.zone.id+":context",kind:"context_level",plan:null,sweep_at:undefined,shift_at:undefined,confirm_level:undefined});
    for(const z of ctx?.major||[])if(z.kind==="target_liquidity")levels.push({...z,plan:null,sweep_at:undefined,shift_at:undefined,confirm_level:undefined});
    if(!levels.length){
      const h4=ctx?.structure?.H4;
      for(const [side,price] of [["buy",h4?.range_low],["sell",h4?.range_high]] as const)if(price!=null&&Number.isFinite(price))levels.push({id:empty.signature+":"+side,side,frame:"H4",level:price,lower:price,upper:price,at:h4?.protected_at||0,touches:1,kind:"context_level"});
      if(!levels.length&&options.base)for(const side of ["buy","sell"] as const){
        const z=options.base.major.filter(z=>z.side===side&&["H1","H4"].includes(z.frame)).sort((a,b)=>Math.abs(a.level-(reference??a.level))-Math.abs(b.level-(reference??b.level)))[0];
        if(z)levels.push({...z,kind:"context_level",plan:null,sweep_at:undefined,shift_at:undefined,confirm_level:undefined});
      }
    }
    return {map:{...empty,source:"structure",major:levels,signature:"V21-context:"+symbol},plan:null,contextOnly:true};
  }
  if(!v?.plan||!v.liquidity||!v.target||!v.confirmation||v.side==="wait"||(!options?.historical&&!liveStages.includes(v.stage)&&v.stage!=="unavailable"&&v.origin!=="structure_v2")){
    const review=v?.latest_review||v;
    const aiContext:Zone[]=[];
    for(const [side,a] of [["buy",review?.major_support],["sell",review?.major_resistance]] as const){
      if(a)aiContext.push({id:empty.signature+":context:"+side,side,frame:a.frame,level:a.price,lower:a.price,upper:a.price,at:a.time,touches:1,kind:"context_level"});
    }
    if(options?.historical)return {map:{...empty,major:aiContext},plan:null};
    const base=options?.base,context=options?.context,zone=context?.zone;
    const direction=context?.direction;
    // A deterministic planning overlay is not an OpenAI setup or a paper fill.
    // Reuse only the directional strong zone and a matching existing price plan.
    const candidate=zone&&direction&&zone.side===direction?base?.[direction]?.plan:null;
    const p=candidate&&zone&&base&&Math.abs((base[candidate.side]?.level??Infinity)-zone.level)<=Math.max(Math.abs(zone.level)*1e-9,1e-8)?candidate:null;
    let position:PricePlan|null=p&&p.targets.length?{...p,model:"structure_projection",targets:p.targets.slice(0,12),rr:Math.min(p.rr,12),status:"watch",trigger_at:null,reaction_at:null,watch_anchor_at:options?.frames?.M5?.pivots.find(v=>v.price===p.entry&&v.kind===(p.side==="buy"?"swing_high":"swing_low"))?.time}:null;
    // A prospective M5 trigger and invalidation can be marked before the sweep,
    // using only actual confirmed swing prices. This does NOT validate an entry.
    if(zone&&direction&&zone.side===direction&&options?.frames){
      const sign=direction==="buy"?1:-1;
      const pool=zone.level,kind=sign===1?"swing_high":"swing_low",opposite=sign===1?"swing_low":"swing_high";
      const m5=options.frames.M5?.pivots||[];
      const moves=m5.slice(1).map((v,i)=>Math.abs(v.price-m5[i].price)).filter(n=>n>0).sort((a,b)=>a-b);
      const pad=options.pip&&options.pip>0?options.pip:Math.max(Math.abs(pool)*1e-7,1e-8);
      const minRisk=Math.max(pad*2,(moves[Math.floor(moves.length/2)]||0)*.25);
      const entry=m5.filter(v=>v.kind===kind&&sign*(v.price-pool)>0).sort((a,b)=>Math.abs(a.price-pool)-Math.abs(b.price-pool))[0];
      const stops=["M5","M15","M30","H1","H4"].flatMap(f=>(options.frames?.[f]?.pivots||[]).filter(v=>v.kind===opposite&&sign*(pool-v.price)>0)).sort((a,b)=>Math.abs(a.price-pool)-Math.abs(b.price-pool));
      const h4=context.structure?.H4;
      const objectives=(context.major||[]).filter(z=>z.kind==="target_liquidity").map(z=>({price:z.level,frame:z.frame,at:z.at}));
      const boundary=sign===1?h4?.range_high:h4?.range_low;
      if(boundary!=null)objectives.push({price:boundary,frame:"H4",at:h4?.protected_at||0});
      if(entry){
        const stop=stops.find(v=>Math.abs(entry.price-(v.price-sign*pad))>=minRisk);
        const objective=objectives.filter(o=>sign*(o.price-entry.price)>0&&(reference==null||sign*(o.price-reference)>0)).sort((a,b)=>Math.abs(a.price-entry.price)-Math.abs(b.price-entry.price))[0];
        if(stop&&objective){
          const sl=stop.price-sign*pad,risk=Math.abs(entry.price-sl),rr=sign*(objective.price-entry.price)/risk,count=Math.min(12,Math.floor(rr+1e-9));
          if(count>=1)position={side:direction,model:"structure_projection",source_frame:zone.frame,entry:entry.price,stop_loss:sl,invalidation:stop.price,targets:Array.from({length:count},(_,i)=>({price:entry.price+sign*risk*(i+1),frame:objective.frame,at:objective.at,r:i+1})),rr:count,objective:{price:objective.price,frame:objective.frame,max_r:rr,capped:rr>12},status:"watch",trigger_at:null,reaction_at:null,entry_frame:"M5",entry_mode:"retest",watch_anchor_at:entry.time};
        }
      }
    }
    if(aiContext.length&&!position)return {map:{...empty,major:aiContext},plan:null};
    const levels:Zone[]=(context?.major||[]).filter(z=>z.kind==="target_liquidity").slice(0,1);
    if(position?.objective){const o=position.objective;levels.splice(0,levels.length,{id:empty.signature+":projection-target",side:position.side,frame:o.frame,level:o.price,lower:o.price,upper:o.price,at:0,touches:1,kind:"target_liquidity"});}
    if(!zone&&!levels.length){
      const h4=context?.structure?.H4;
      for(const [side,price] of [["buy",h4?.range_low],["sell",h4?.range_high]] as const){
        if(price!=null&&Number.isFinite(price))levels.push({id:empty.signature+":range:"+side,side,frame:"H4",level:price,lower:price,upper:price,at:h4?.protected_at||0,touches:1,kind:"context_level"});
      }
      if(!levels.length&&base){
        for(const side of ["buy","sell"] as const){
          const z=base.major.filter(z=>z.side===side&&["H1","H4"].includes(z.frame)).sort((a,b)=>Math.abs(a.level-(reference??a.level))-Math.abs(b.level-(reference??b.level)))[0];
          if(z)levels.push({...z,kind:"context_level"});
        }
      }
    }
    return {map:{...empty,source:"structure",as_of:base?.as_of||0,signature:"projection:"+symbol+":"+String(zone?.id||base?.as_of||0),buy:zone?.side==="buy"?zone:null,sell:zone?.side==="sell"?zone:null,major:levels},plan:position,projection:true};
  }
  const side=v.side;const p=v.plan;
  const zone:Zone=v.projection_zone?{...v.projection_zone,sweep_at:undefined,shift_at:undefined,plan:null}:{id:empty.signature+":pool",side,frame:v.liquidity.frame,level:v.liquidity.price,lower:v.liquidity.price,upper:v.liquidity.price,at:v.liquidity.time,touches:1,kind:"sweep_watch",strength:"AI-selected liquidity",confirm_level:v.confirmation.price};
  const objective:Zone={id:empty.signature+":target",side,frame:v.target.frame,level:v.target.price,lower:v.target.price,upper:v.target.price,at:v.target.time,touches:1,kind:"target_liquidity"};
  const plan:PricePlan={side,model:"ai_vision",source_frame:v.liquidity.frame,entry:p.entry,stop_loss:p.stop_loss,invalidation:p.stop_loss,targets:p.targets.map((price,i)=>({price,frame:"M5",at:v.snapshot_at||0,r:i+1})),rr:p.targets.length,objective:{price:p.target,frame:v.target.frame,max_r:p.rr,capped:p.targets.length>=12},status:v.confirmation_at?"trigger_observed":v.sweep_at?"reaction":"watch",trigger_at:v.confirmation_at!=null?v.confirmation_at+300:null,reaction_at:v.sweep_at!=null?v.sweep_at+300:null,entry_mode:v.execution_policy==="m5_break_next_open"?"next_open":"retest",entry_frame:"M5",watch_anchor_at:options?.strictForward?Math.floor((v.published_at||0)/300)*300:v.confirmation.time,position_from:options?.strictForward?Math.floor((v.entry_at??v.published_at??0)/300)*300:undefined};
  // Plot the independent model's marks, not the baseline engine's map.
  return {map:{...empty,source:v.qualification==="structure"||v.origin==="structure_v2"&&!v.approved_at?"structure":"ai",focus:options?.historical||!liveStages.includes(v.stage)?"wait":side,buy:side==="buy"?zone:null,sell:side==="sell"?zone:null,major:[objective]},plan};
}
export type VisionMark={at:number;side:"buy"|"sell";kind:"watch"|"sweep"|"confirm"|"entry"|"structure_shift";label:string;price?:number};
export function visionMarks(v:Vision|undefined,plan:PricePlan|null,zone:Zone|null|undefined,history:Vision[],historical=false,strictForward=false):VisionMark[]{
  const marks:VisionMark[]=[];
  const seen=new Set<string>();
  const add=(at:number|null|undefined,side:Side,kind:VisionMark["kind"],label:string,price?:number)=>{
    if(at==null||side==="wait")return;
    const key=[at,side,kind].join(":");
    if(seen.has(key))return;
    seen.add(key);marks.push({at,side,kind,label,price});
  };
  const record=(r:Vision,past:boolean)=>{
    if(r.side==="wait")return;
    const dir=r.side.toUpperCase();
    const simple=r.execution_policy==="m5_break_next_open";
    if(strictForward){
      if(!r.event_key?.startsWith("vision21:")||!r.published_at||!r.plan)return;
      // Historical entries can remain visible, but past watches are only
      // drawn when selected, never as a new blue live signal.
      if(!past||historical)add(Math.floor(r.published_at/300)*300,r.side,"watch",(historical?"SAVED ":"")+dir+" WATCH PUBLISHED",r.confirmation?.price);
      if(r.sweep_at!=null&&r.sweep_at>=r.published_at&&(!past||historical||r.entry_at!=null))add(r.sweep_at,r.side,"sweep",past?"PAST SWEEP":"LIQUIDITY SWEEP");
      if(r.confirmation_at!=null&&r.approved_at!=null&&r.confirmation_at>=r.published_at&&(r.confirmation_at+300)<=r.approved_at&&(!past||historical||r.entry_at!=null))add(r.confirmation_at,r.side,"confirm",(past?"PAST ":"")+dir+" CONFIRMED · "+(r.pattern||"M5").toUpperCase());
      if(r.entry_at!=null&&r.entry_at>=r.published_at&&((r.approved_at!=null&&r.entry_at>=r.approved_at)||(r.stage==="unverified"&&r.entry_source==="live_deriv_quote")))add(r.entry_candle_at??Math.floor(r.entry_at/300)*300,r.side,"entry",(past?"PAST ":"")+dir+" PAPER ENTRY"+(r.hit_count?" · TP"+r.hit_count:"")+(r.stage==="stopped"?" · SL":r.stage==="unverified"?" · UNVERIFIED":""),r.plan.entry);
      return;
    }
    if((historical&&r.origin==="structure_v2")||(simple&&!past))add(r.confirmation?.time,r.side,"watch",dir+" WATCH LEVEL",r.confirmation?.price);
    add(r.sweep_at,r.side,"sweep",past?"PAST SWEEP":"LIQUIDITY SWEEP");
    const missed=r.stage==="missed",invalid=r.stage==="invalidated"||r.stage==="expired";
    add(r.confirmation_at,r.side,"confirm",r.pattern&&r.confirmation_at?dir+" CONFIRMED · "+r.pattern.replaceAll("_"," ").toUpperCase():simple?(r.approved_at?dir+" CONFIRMED · M5 BREAK":r.stage==="review_pending"?"M5 BREAK · AI REVIEW":"M5 BREAK · NOT APPROVED"):r.origin==="structure_v2"&&!r.approved_at?(r.stage==="review_pending"?"M5 SHIFT · AI REVIEW":"M5 SHIFT · NOT APPROVED"):missed?"M5 CONFIRMED · MISSED":invalid?"M5 CONFIRMED · INVALIDATED":past?"PAST M5 CONFIRMATION":dir+" READY · RETEST");
    add(r.entry_at,r.side,"entry",(past?"PAST ":"")+dir+" PAPER ENTRY"+(r.hit_count?" · TP"+r.hit_count:"")+(r.stage==="stopped"?" · SL":""),r.plan?.entry);
  };
  if(v&&v.plan&&(!plan||plan.model==="ai_vision"))record(v,historical||(strictForward&&!liveStages.includes(v.stage)));
  if(!historical){
    if(!strictForward&&zone&&plan?.model!=="ai_vision"){
      add(zone.sweep_at,zone.side,"sweep","STRUCTURE SWEEP");
      if(zone.shift_at!=null)add(zone.shift_at-300,zone.side,"structure_shift","M5 SHIFT · STRUCTURE");
    }
    if(!strictForward&&plan?.watch_anchor_at!=null&&((plan.model==="ai_vision"&&v&&["watch","swept","review_pending"].includes(v.stage))||(plan.model==="structure_projection"&&zone?.shift_at==null)))
      add(plan.watch_anchor_at,plan.side,"watch",plan.side.toUpperCase()+" WATCH LEVEL",plan.entry);
    for(const r of history)if(r.event_key!==v?.event_key)record(r,true);
  }
  return marks;
}

const fmt=(n:number|undefined)=>n==null?"—":n.toLocaleString("en-US",{maximumFractionDigits:8});
export function VisionPanel({vision,healthy,market,code,setCode,analyze,busy,error,configured,used,limit,auto,showM5,markup,historical=false,v2=false,v21=false}:{vision?:Vision;v2?:boolean;v21?:boolean;healthy:boolean;market:string;code:string;setCode:(s:string)=>void;analyze:()=>void;busy:boolean;error:string;configured:boolean;used?:number;limit?:number;auto?:boolean;showM5:()=>void;markup?:VisionMarkup;historical?:boolean}){
  const v=vision;const active=Boolean(v&&markup?.plan&&!markup.projection&&!markup.contextOnly),p=active?v?.plan:null;
  const simple=v?.execution_policy==="m5_break_next_open";
  const progression=simple?({watch:0,swept:1,review_pending:1,ready:2,entered:3,stopped:3,target:3} as Record<string,number>)[v?.stage||""]??-1:v?.stage==="review_pending"||v?.stage==="missed"?2:["watch","swept","ready","entered"].indexOf(v?.stage||"");
  const direction=v?.side||"wait";
  const contextZone=markup?.projection?(markup.map.buy||markup.map.sell):null;
  const contextSide=contextZone?.side||markup?.plan?.side;
  const contextTitle=contextSide?(contextSide==="buy"?"Buy":"Sell")+(contextZone?.shift_at!=null?" · M5 shift observed":contextZone?.sweep_at!=null?" · sweep observed":" · structure watch"):"Waiting · structure map";
  const quotaReached=limit!=null&&used!=null&&used>=limit;
  const autoPaused=Boolean(auto&&limit!=null&&used!=null&&used>=Math.max(0,limit-2));
  const text=[market+" "+direction.toUpperCase()+" · AI research ("+visionLabel(v?.stage,direction,v?.execution_policy)+")",p?(v?.entry_at!=null?"Paper entry: ":simple?"Watch level: ":"Potential entry: ")+fmt(p.entry):"",p?"SL: "+fmt(p.stop_loss):"",...((p?.targets||[]).map((price,i)=>"TP"+(i+1)+" ("+(i+1)+"R): "+fmt(price)))].filter(Boolean).join("\n");
  const [copy,setCopy]=useCopy();
  return <div className="thesis map-thesis vision-thesis">
    <div className="thesis-head"><span className="status-pill green">{v21?"AI V2.1 · DUAL CONFIRMATION":v2?"AI V2 · M5 CONFIRMATION":"OPENAI CHART ANALYST"}</span><span className="muted">{auto?"AUTO SCAN":"MANUAL"}</span></div>
    <h2 className={(v21&&markup?.contextOnly)||!healthy||v?.stage==="missed"||v?.stage==="expired"||v?.stage==="invalidated"?"muted":direction==="buy"?"green":direction==="sell"?"red":"muted"}>{historical?"Saved · "+visionLabel(v?.stage,direction,v?.execution_policy):!healthy?"Saved levels · feed delayed":v21&&markup?.contextOnly?"No live watch · structural context":v2&&v?.watch_refreshing?"Scanning for a fresh setup":markup?.projection?contextTitle:visionLabel(v?.stage,direction,v?.execution_policy)}</h2>
    {v21&&markup?.contextOnly?<small>{v?.scan_reason||"Scanning confirmed M5 structure. No prospective watch is registered yet."}</small>:v?.reason&&<small>{v.reason}</small>}
    {!v21&&v?.origin==="structure_v2"&&<small className={v?.approved_at?"green":"amber"}>{v.approved_at?"AI approved the original watch · "+new Date(v.approved_at*1000).toLocaleString():v.stage==="review_pending"?(v.review_status==="budget"?(simple?"M5 break":"M5 shift")+" saved · review budget reached":(simple?"M5 break":"M5 shift")+" saved · AI review pending"):liveStages.includes(v.stage)?"Server-tracked V1 watch · awaiting confirmation":"Saved V2 plan · no new entry"}</small>}
    {v21&&v&&active&&<><small className="amber">{v.qualification==="ai_plan"?"AI-selected watch":v.qualification==="ai_review"?"AI-prequalified watch":v.qualification==="structure"?"Structure-qualified watch · no AI review":"Independent structure scan"}{v.pattern?" · "+v.pattern.replaceAll("_"," "):""}</small>{v.m1_context&&<small className="muted">M1 context: {v.m1_context} (not required)</small>}{v.prequalification_reason&&<small>{v.prequalification_reason}</small>}</>}
    {historical&&<small className="amber">Historical review · not a live entry.</small>}
    {v21&&markup?.contextOnly&&<><small className="amber">Context only · no projected position, entry or TP ladder until the server publishes a fresh watch.</small>{markup.map.major.map(z=><div key={z.id} className="major-list"><div><span>{z.frame} {z.kind==="target_liquidity"?"objective":z.side==="buy"?"support":"resistance"}</span><b>{fmt(z.level)}</b></div></div>)}</>}
    {v21&&active&&v?.published_at&&<div className="major-list"><div><span>Watch published</span><b>{new Date(v.published_at*1000).toLocaleString()}</b></div>{v.published_quote!=null&&<div><span>Price at publication</span><b>{fmt(v.published_quote)}</b></div>}{v.entry_at!=null&&v.watch_plan&&<div><span>Original locked watch</span><b>{fmt(v.watch_plan.entry)}</b></div>}{v.confirmation_at!=null&&v.approved_at!=null&&<div><span>Confirmation observed</span><b>{new Date(v.approved_at*1000).toLocaleString()}</b></div>}{v.entry_at!=null&&<div><span>{v.entry_source==="live_deriv_quote"?"Live paper quote":"Paper entry"} recorded</span><b>{new Date((v.entry_observed_at??v.entry_at)*1000).toLocaleString()}</b></div>}</div>}
    {!healthy&&!historical&&<small className="amber">Marks remain visible. Closed-candle updates resume when data is complete.</small>}
    {markup?.projection&&<><small className="amber">Structure watch only · not an AI-confirmed setup.</small>{[markup.map.buy,markup.map.sell,...markup.map.major].filter((z):z is Zone=>!!z).map(z=><div key={z.id} className="major-list"><div><span>{z.frame} {z.kind==="sweep_watch"?"sweep watch":z.kind==="target_liquidity"?"objective":z.side==="buy"?"support":"resistance"}</span><b>{fmt(z.level)}</b></div></div>)}{markup.plan&&<div className={"trade-plan "+markup.plan.side}><div className="plan-title"><b>{markup.plan.side.toUpperCase()} · Watch only</b><button className="entry-candle-link" onClick={showM5}>M5 chart ↗</button></div><div className="plan-levels"><div><span>M5 watch level</span><b>{fmt(markup.plan.entry)}</b></div><div><span>Invalidation</span><b>{fmt(markup.plan.stop_loss)}</b></div>{markup.plan.targets.map((t,i)=><div key={i}><span>TP{i+1} · {i+1}R</span><b>{fmt(t.price)}</b></div>)}</div><small>Blue watch arrow identifies the reference candle, not a fill. Actual confirmation and entry arrows appear only when the existing conditions are met.</small></div>}</>}
    {!markup?.projection&&!markup?.contextOnly&&!active&&markup?.map.major.map(z=><div key={z.id} className="major-list"><div><span>AI {z.frame} {z.side==="buy"?"support":"resistance"}</span><b>{fmt(z.level)}</b></div></div>)}
    {active&&v&&<>{!historical&&["watch","swept"].includes(v.stage)&&<small className="muted">{v21?"Blue arrow = when the server published this watch, before its confirmation.":"Blue arrow = the candle defining the entry watch level, not a fill."}</small>}<div className="setup-progress" aria-label="AI setup progress">{(v21?["Watch","M5 pattern","Confirmed","Entry"]:simple?["Watch","M5 break","AI confirm","Entry"]:["Watch","Sweep","Confirm","Entry"]).map((label,i)=><span key={label} className={i<progression?"done":i===progression?"current":""}>{label}</span>)}</div>
      {v.liquidity&&<div className="major-list"><div><span>{v.liquidity.frame} liquidity{simple?" (context)":""}</span><b>{fmt(v.liquidity.price)}</b></div><div><span>M5 {direction==="buy"?"close above":"close below"}</span><b>{fmt(v.confirmation?.price)}</b></div><div><span>{v.target?.frame} target liquidity</span><b>{fmt(v.target?.price)}</b></div></div>}
      {p&&<div className={"trade-plan "+direction}><div className="plan-title"><b>{direction.toUpperCase()} · {historical||!liveStages.includes(v.stage)?"Saved plan":v.entry_at!=null?"Paper entry":simple?(v.stage==="ready"?(v21?"Confirmed · awaiting live quote":"Confirmed · next M5 open"):"Conditional M5 break"):"Conditional retest"}</b><button className="entry-candle-link" onClick={showM5}>M5 chart ↗</button></div><div className="plan-levels"><div><span>{v.entry_at!=null?"Paper entry":simple?"M5 watch level":historical||!liveStages.includes(v.stage)?"Saved retest level":"Entry after confirmation"}</span><b className="entry-color">{fmt(p.entry)}</b></div><div><span>Stop loss</span><b className="red">{fmt(p.stop_loss)}</b></div>{p.targets.map((price,i)=><div key={i}><span>TP{i+1} · {i+1}R {i<(v.hit_count||0)?"✓":""}</span><b className="green">{fmt(price)}</b></div>)}</div>
      {healthy&&!historical&&!v.stale&&(simple?v.stage==="entered":["ready","entered"].includes(v.stage))&&<button className="refresh" onClick={()=>{navigator.clipboard.writeText(text).then(()=>setCopy("Copied")).catch(()=>setCopy("Could not copy"));}}>{copy||"Copy paper setup"}</button>}</div>}
    </>}
    {v?.published_at&&(!v21||active)&&<small className="muted">{v.origin==="structure_v2"?"Watch saved":"AI reviewed"} {new Date(v.published_at*1000).toLocaleString()} · {v.model}</small>}
    <label className="vision-code">Private analysis code<input type="password" value={code} onChange={e=>setCode(e.target.value)} autoComplete="off" placeholder="Access code"/></label>
    <button className="refresh map-analyze" disabled={busy||!configured||!code||quotaReached||(v21&&(historical||!v||!["watch","swept"].includes(v.stage)||v.qualification==="ai_plan"||v.qualification==="ai_review"))} onClick={analyze}>{busy?"AI reading six charts…":(v21?"Prequalify watch · ":v2?"Refresh V1 analysis · ":"Analyze ")+market}</button>
    {error&&<small className="red" role="alert">{error}</small>}
    {quotaReached?<small className="amber" role="status">Daily AI request limit reached. New reviews reset at midnight UTC; saved reviews and M5 monitoring remain available.</small>:autoPaused?<small className="amber">Automatic reviews paused to reserve the remaining requests for manual analysis.</small>:!configured?<small className="muted">AI analysis is not configured or the server is loading.</small>:null}
    {limit!=null&&<small className="muted">{used??0}/{limit} AI requests today (UTC). M5 watches update between reviews.</small>}
    <small className="muted">{v21?"Strong M5 close across the frozen level OR sweep/reclaim plus M5 reversal. A weak break needs follow-through. Paper entry uses a new live quote after confirmation, never a past candle open. Original watch levels stay saved. No required retest or additional AI request.":v2?"V1 geometry stays fixed. V2 refreshes missed watches and tracks M5 break → AI approval → next eligible M5 open. No mandatory sweep or retest.":"Independent AI reviews and closed-candle paper tracking. Structure projections are separate; no proven edge."}</small>
  </div>;
}
import {useState} from "react";
function useCopy(){return useState("");}
