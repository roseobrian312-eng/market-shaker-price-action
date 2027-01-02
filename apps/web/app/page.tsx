"use client";

import { useEffect, useRef, useState } from "react";
import { VisionPanel, visionLabel, visionMarkup, visionMarks, liveStages, type Vision } from "./vision";
import { entryArrow, watchLabel } from "./entry-marker";
import { SignalBox } from "./signal-box";
import { BacktestPanel, ReplayChart } from "./backtest";
import { signalStatus, type Signal } from "./signals";
import { ZonePrimitive, zoneRange, zoneColor, modelName, type PricePlan, type ChartMap, type Zone } from "./price-map";
import { createChart, createSeriesMarkers, CandlestickSeries, ColorType, LineStyle, type AutoscaleInfoProvider, type ISeriesApi, type ISeriesMarkersPluginApi, type Time, type IPriceLine, type SeriesMarker, type UTCTimestamp } from "lightweight-charts";

const API = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/,"");
const FRAMES = ["D1", "H4", "H1", "M30", "M15", "M5", "M1"] as const;
type Frame=typeof FRAMES[number];
const marketName=(key:string)=>"Volatility "+key.match(/\d+/)?.[0]+(key.endsWith("S")?" (1s)":"");
const ROLES=["Macro context","Major structure","Directional bias","Setup zone","Liquidity approach","Entry confirmation","Precision chart"];
type Candle={time:number;open:number;high:number;low:number;close:number};
type Pivot={kind:string;time:number;price:number};
type Break={kind:string;direction:string;time:number;price:number;broken_level:number;displacement:boolean};
type Sweep={kind:string;direction:string;time:number;level:number;extreme:number};
type Structure={bias:string;pivots:Pivot[];events:Break[];sweeps:Sweep[];last_closed_time:number|null};
type Setup={id:string;side:string;invalidation:number;invalidation_rule:string;entry:number|null;target:number|null;entry_time:number|null};
type External={bias:string;protected:number|null;protected_at:number|null;break_at:number|null;break_level:number|null;kind:string|null;range_low:number|null;range_high:number|null};
type ResearchWatch={stage?:"wait"|"watch"|"swept"|"shift"|"blocked"|"unavailable";direction?:"buy"|"sell"|null;watch:string;zone:Zone|null;reason:string;major?:Zone[];structure?:Partial<Record<Frame,External>>;setup_type?:string|null};
type Analysis={as_of?:number;status:string;direction?:string;reason:string;frames:Partial<Record<Frame,Structure>>;setup:Setup|null;issues:Record<string,string>;research_v2?:ResearchWatch;research_v3?:ResearchWatch;research_v4?:ResearchWatch;research_v41?:ResearchWatch;research_v42?:ResearchWatch;execution_issues?:Record<string,string>};
type Quote={price:number;time:number;stale:boolean};
type Review={symbol:string;at:number;mode:string;model:string;review?:Record<string,string>;price_map?:ChartMap;event_key:string|null};
type Workspace={symbol:string;timeframe:Frame;candles:Candle[];quote:Quote|null;analysis:Analysis;latest_ai:Review|null;error:string|null;ai_configured:boolean;vision?:Vision;vision2?:Vision;vision21?:Vision;ai_requests_today?:number;ai_daily_limit?:number;price_map?:ChartMap;signal?:Signal|null;research_signal?:Signal|null;advanced_signal?:Signal|null;liquidity_signal?:Signal|null;selective_signal?:Signal|null;selective_history?:Signal[];internal_signal?:Signal|null;internal_history?:Signal[];ai_auto_enabled?:boolean;price_increment?:number|null};
type Market={key:string;symbol:string;name?:string;speed?:"standard"|"1s";pip?:number|null;quote:Quote|null;status:string;direction?:string;watch?:string;research_watch?:string;advanced_watch?:string;liquidity_watch?:string;selective_watch?:string;internal_watch?:string;vision21_watch?:string;vision21_side?:"buy"|"sell"|"wait";vision21_policy?:string;vision2_watch?:string;vision2_side?:"buy"|"sell"|"wait";vision2_policy?:string;vision_policy?:string;vision_watch?:string;vision_side?:"buy"|"sell"|"wait"};
type HistoricalSample={signal:Signal;candles:Candle[]};
type HistoricalSet={model?:string;symbol:string;start:number;end:number;count:number;samples:HistoricalSample[]};
type JournalEvent={seq:number;symbol:string;status:string;at:number;setup:Setup};

const fmt=(n:number|null|undefined)=>n==null?"—":n.toLocaleString("en-US",{maximumFractionDigits:6});
const clock=(epoch:number|undefined)=>epoch?new Date(epoch*1000).toLocaleString():"—";
function statusText(s:string){return ({confirmed_research:"Research confirmed",developing:"Developing",waiting:"Wait",unavailable:"Data unavailable",loading:"Loading",invalidated:"Invalidated",expired:"Expired"} as Record<string,string>)[s]||s;}
function tone(s:string){if(s.endsWith("_reaction"))return "amber";if(s.startsWith("buy_"))return s.endsWith("loss")?"red":"green";if(s.startsWith("sell_"))return s.endsWith("win")?"green":"red";return ["bullish","buy","confirmed_research"].includes(s)?"green":["bearish","sell","invalidated","unavailable"].includes(s)?"red":s==="developing"?"amber":"muted";}
function Chart({data,frame,markersOn,mapOn,healthy,plan,fitPlan,signal,history=[],vision,visionHistory=[],historicalVision=false,strictForward=false}:{data:Workspace;frame:Frame;markersOn:boolean;mapOn:boolean;healthy:boolean;plan:PricePlan|null;fitPlan:boolean;signal:Signal|null;history?:Signal[];vision?:Vision;visionHistory?:Vision[];historicalVision?:boolean;strictForward?:boolean}){
  const host=useRef<HTMLDivElement>(null);
  const series=useRef<ISeriesApi<"Candlestick">|null>(null);
  const markerApi=useRef<ISeriesMarkersPluginApi<Time>|null>(null);
  const lines=useRef<IPriceLine[]>([]);
  const zonePrimitive=useRef<ZonePrimitive|null>(null);
  const chartKey=useRef("");
  const chartRef=useRef<ReturnType<typeof createChart>|null>(null);
  useEffect(()=>{
    if(!host.current)return;
    const chart=createChart(host.current,{
      autoSize:true,layout:{background:{type:ColorType.Solid,color:"#101820"},textColor:"#9aaaba",fontFamily:"system-ui",attributionLogo:true},
      grid:{vertLines:{color:"#202a35"},horzLines:{color:"#202a35"}},
      rightPriceScale:{borderColor:"#2b3945"},timeScale:{borderColor:"#2b3945",timeVisible:true,secondsVisible:false,rightOffset:12},
      crosshair:{vertLine:{color:"#536574"},horzLine:{color:"#536574"}},
    });
    const s=chart.addSeries(CandlestickSeries,{upColor:"#2fbe97",downColor:"#ee747e",borderVisible:false,wickUpColor:"#2fbe97",wickDownColor:"#ee747e",priceFormat:{type:"price",precision:4,minMove:.0001}});
    series.current=s;chartRef.current=chart;markerApi.current=createSeriesMarkers(s,[]);
    zonePrimitive.current=new ZonePrimitive(s,chart);s.attachPrimitive(zonePrimitive.current);
    return()=>{chart.remove();series.current=null;chartRef.current=null;markerApi.current=null;zonePrimitive.current=null;lines.current=[];chartKey.current="";};
  },[]);
  useEffect(()=>{
    const s=series.current,c=chartRef.current;if(!s||!c)return;
    const key=data.symbol+"/"+frame+"/"+(vision?.event_key||"current");
    const candles=data.candles.map(x=>({...x,time:x.time as UTCTimestamp}));
    s.setData(candles);
    if(chartKey.current!==key&&candles.length){c.timeScale().fitContent();c.timeScale().scrollToRealTime();chartKey.current=key;}
    const structure=data.analysis.frames[frame];
    const times=new Set(data.candles.map(x=>x.time));
    const marks:SeriesMarker<UTCTimestamp>[]=[];
    if(markersOn&&structure){
      for(const p of structure.pivots.slice(-16))if(times.has(p.time))marks.push({time:p.time as UTCTimestamp,position:p.kind==="swing_high"?"aboveBar":"belowBar",shape:"circle",color:"#8799ab",text:p.kind==="swing_high"?"SH":"SL",size:.65});
      for(const e of structure.events.slice(-12))if(times.has(e.time))marks.push({time:e.time as UTCTimestamp,position:e.direction==="bullish"?"belowBar":"aboveBar",shape:e.direction==="bullish"?"arrowUp":"arrowDown",color:e.direction==="bullish"?"#2fbe97":"#ee747e",text:e.kind});
      for(const e of structure.sweeps.slice(-8))if(times.has(e.time))marks.push({time:e.time as UTCTimestamp,position:e.kind==="buy_side"?"aboveBar":"belowBar",shape:"square",color:"#e3b56f",text:"Sweep",size:.75});
    }
    for(const l of lines.current)s.removePriceLine(l);lines.current=[];
    const map=data.price_map;
    const valid=mapOn&&map?.symbol===data.symbol&&(Boolean(vision)||healthy&&!Object.keys(data.analysis.issues).length);
    const zones=valid?[map.buy,map.sell].filter((z):z is Zone=>z!==null&&(!signal||z.side!==signal.side)):[];
    if(valid&&signal)zones.push(signal.zone);
    const activePlan=valid?plan:null;
    // Entry arrows are independent of the optional raw SH/SL/BOS markers.
    if(valid&&!vision)for(const z of zones){
      const sec=frame==="M5"?300:frame==="M1"?60:900;
      const event=z.sweep_at!=null?(frame==="M5"?z.sweep_at:null):frame==="M15"&&z.basis_time?z.basis_time-sec:null;
      if((z.kind==="liquidity_reclaim"||z.kind==="external_retest")&&event!=null&&times.has(event))marks.push({time:event as UTCTimestamp,position:z.side==="buy"?"belowBar":"aboveBar",shape:"square",color:"#edb865",text:z.kind==="external_retest"?"BREAK RETEST":z.sweep_class==="internal"?"INTERNAL SWEEP":"SWEEP",size:1});
      if(z.sweep_at!=null&&frame==="M5"&&z.basis_time!=null&&z.basis_time-300!==z.sweep_at&&times.has(z.basis_time-300))marks.push({time:(z.basis_time-300) as UTCTimestamp,position:z.side==="buy"?"belowBar":"aboveBar",shape:"circle",color:"#edb865",text:"RECLAIM",size:1});
      if(!activePlan&&frame==="M5"&&z.shift_at!=null&&times.has(z.shift_at-300))marks.push({time:(z.shift_at-300) as UTCTimestamp,position:z.side==="buy"?"aboveBar":"belowBar",shape:"square",color:"#edb865",text:"M5 SHIFT · WAIT",size:1.1});
    }
    const entryMark=vision?null:entryArrow(activePlan,signal?signal.side:undefined,frame,times,data.analysis.as_of);
    if(vision&&valid&&frame==="M5"){
      for(const mark of visionMarks(vision,activePlan,zones[0],visionHistory,historicalVision,strictForward)){
        if(!times.has(mark.at))continue;
        const buy=mark.side==="buy",entry=mark.kind==="entry";
        const shape=mark.kind==="sweep"?"circle":buy?"arrowUp":"arrowDown";
        const color=entry?(buy?"#35c69a":"#f07a84"):mark.kind==="watch"?"#61bceb":"#edb865";
        const common={time:mark.at as UTCTimestamp,shape,color,text:mark.label,size:entry?1.7:mark.kind==="watch"?1.5:1.4} as const;
        // Use actual chosen entry prices on the source candle, rather than an
        // arrow loosely placed above or below the entire candle.
        if(mark.price!=null&&Number.isFinite(mark.price))marks.push({...common,position:buy?"atPriceBottom":"atPriceTop",price:mark.price});
        else marks.push({...common,position:buy?"belowBar":"aboveBar"});
      }
    }
    const execSeconds=signal?.execution_seconds||900;
    if(signal&&activePlan&&frame===(activePlan.entry_frame||"M15")&&signal.filled_at!==null&&times.has(signal.filled_at)){
      const isBuy=signal.side==="buy";
      marks.push({time:signal.filled_at as UTCTimestamp,position:isBuy?"belowBar":"aboveBar",shape:isBuy?"arrowUp":"arrowDown",color:isBuy?"#35c69a":"#f07a84",text:isBuy?"BUY ENTRY":"SELL ENTRY",size:1.6});
      if(signal.closed_at&&times.has(signal.closed_at-execSeconds))marks.push({time:(signal.closed_at-execSeconds) as UTCTimestamp,position:isBuy?"belowBar":"aboveBar",shape:"square",color:signal.state==="loss"?"#f07a84":"#35c69a",text:signalStatus(signal),size:1.1});
      for(const hit of signal.hits)if(times.has(hit.at))marks.push({time:hit.at as UTCTimestamp,position:isBuy?"aboveBar":"belowBar",shape:"circle",color:"#35c69a",text:"TP"+hit.tp+" ✓",size:.9});
    }
    if(entryMark)marks.push({...entryMark,color:signal?.plan.entry_mode==="retest"?"#edb865":entryMark.color,text:signal?signal.side.toUpperCase()+(signal.state==="ready"?" READY · RETEST":" CONFIRMATION"):entryMark.text,time:entryMark.time as UTCTimestamp});
    // Retain actual journal entry candles after the live badge expires.
    if(mapOn&&frame==="M5")for(const old of history){
      if(old.id===signal?.id||old.filled_at==null||!times.has(old.filled_at))continue;
      const buy=old.side==="buy";
      marks.push({time:old.filled_at as UTCTimestamp,position:buy?"belowBar":"aboveBar",shape:buy?"arrowUp":"arrowDown",color:buy?"#35c69a":"#f07a84",text:(buy?"BUY ENTRY":"SELL ENTRY")+" · "+signalStatus(old)+(old.hits.length?" · TP"+old.hits.length:""),size:1.3});
    }
    markerApi.current?.setMarkers(marks.sort((a,b)=>a.time-b.time));
    zonePrimitive.current?.setZones(zones,activePlan);
    const step=data.price_increment;
    const precision=step&&step>0?Math.min(8,Math.max(0,Math.ceil(-Math.log10(step)-1e-7))):4;
    s.applyOptions({priceFormat:{type:"price",precision,minMove:step&&step>0?step:0.0001},
      autoscaleInfoProvider:((original)=>{
        const base=original(); if(!base?.priceRange||!valid||!fitPlan)return base;
        const values=activePlan?[activePlan.entry,activePlan.stop_loss,...activePlan.targets.map(t=>t.price)]:[];
        values.push(...map.major.filter(z=>z.kind==="target_liquidity"||z.kind==="context_level").map(z=>z.level),...zones.filter(z=>z.kind==="sweep_watch").map(z=>z.level),...zones.flatMap(z=>z.confirm_level!=null?[z.confirm_level]:[]));
        if(!values.length)return base;
        return {...base,priceRange:{minValue:Math.min(base.priceRange.minValue,...values),maxValue:Math.max(base.priceRange.maxValue,...values)}};
      }) as AutoscaleInfoProvider});
    if(valid){
      const shown=new Set(zones.map(z=>z.id));
      const planPrices=activePlan?[activePlan.entry,activePlan.stop_loss,...activePlan.targets.map(t=>t.price)]:[];
      const samePrice=(price:number)=>planPrices.some(p=>Math.abs(price-p)<=Math.max(step||0.0001, Math.abs(price)*1e-9));
      for(const z of map.major)if(!shown.has(z.id)&&!samePrice(z.level)){
        lines.current.push(s.createPriceLine({price:z.level,color:"#a79ad5",lineWidth:1,lineStyle:LineStyle.Dashed,axisLabelVisible:true,title:z.frame+" "+(z.kind==="protected_swing"?(z.side==="buy"?"PROTECTED LOW":"PROTECTED HIGH"):z.kind==="external_range"?"EXTERNAL RANGE":z.kind==="target_liquidity"?"TARGET LIQ":z.kind==="liquidity_level"?(z.side==="buy"?"SELL-SIDE LIQ":"BUY-SIDE LIQ"):z.side==="buy"?"SUPPORT":"RESISTANCE")}));
      }
      for(const z of zones){
        if(activePlan?.side===z.side&&z.kind!=="sweep_watch")continue;
        const price=z.side==="buy"?z.lower:z.upper;
        if(z.sweep_class&&z.sweep_at!=null){
          if(!samePrice(z.level))lines.current.push(s.createPriceLine({price:z.level,color:"#edb865",lineWidth:1,lineStyle:LineStyle.Dotted,axisLabelVisible:true,title:z.frame+" SWEPT LIQ"}));
          if(frame==="M5"&&z.confirm_level!=null&&!samePrice(z.confirm_level))lines.current.push(s.createPriceLine({price:z.confirm_level,color:"#edb865",lineWidth:1,lineStyle:LineStyle.Dashed,axisLabelVisible:true,title:z.shift_at?"M5 SHIFT · WAIT":z.side==="buy"?"M5 CONFIRM ABOVE":"M5 CONFIRM BELOW"}));
        }
        if(samePrice(price))continue;
        lines.current.push(s.createPriceLine({price,color:z.kind==="sweep_watch"?"#edb865":zoneColor(z.side),lineWidth:1,lineStyle:LineStyle.Dotted,axisLabelVisible:true,title:z.kind==="external_retest_level"?z.frame+" BREAK LEVEL":z.kind==="sweep_watch"?z.frame+(vision?.execution_policy==="m5_break_next_open"?" LIQUIDITY":z.sweep_class==="internal"?" INTERNAL SWEEP":" SWEEP WATCH"):z.kind==="liquidity_level"?z.frame+" LIQUIDITY":(z.side==="buy"?"BUY":"SELL")+" INVALIDATION"}));
      }
      if(activePlan){
        if(activePlan.confirmation?.m5_shift_level!=null){lines.current.push(s.createPriceLine({price:activePlan.confirmation.m5_shift_level,color:"#edb865",lineWidth:1,lineStyle:LineStyle.Dotted,axisLabelVisible:true,title:"M5 SHIFT"}));}
        const side=activePlan.side.toUpperCase();
        for(const [name,price,color,style] of [
          [side+(activePlan.model==="structure_projection"?" WATCH LEVEL":(signal?.filled_at!=null||vision?.entry_at!=null)?" PAPER ENTRY":vision&&!liveStages.includes(vision.stage)?" SAVED PLAN":vision&&["watch","swept","review_pending"].includes(vision.stage)?" WATCH LEVEL":activePlan.entry_mode==="next_open"?(vision?.execution_policy==="m5_break_next_open"?" WATCH LEVEL · CONFIRMED":" EST. NEXT OPEN"):" ENTRY (RETEST)"),activePlan.entry,"#61bceb",LineStyle.Solid],
          [side+" SL",activePlan.stop_loss,"#ed7480",LineStyle.Solid],
          ...activePlan.targets.map((t,i)=>["TP"+(i+1)+" · "+(i+1)+"R"+((signal?.hits.some(h=>h.tp===i+1)||(vision?.hit_count??0)>i)?" ✓":""),t.price,"#39cfa0",LineStyle.Dashed] as const)
        ] as const){
          if(price!=null)lines.current.push(s.createPriceLine({price,color,lineWidth:1,lineStyle:style,axisLabelVisible:true,title:name}));
        }
      }
    }
  },[data,frame,markersOn,mapOn,healthy,plan,fitPlan,signal,history,vision,visionHistory,historicalVision,strictForward]);
  return <div className="chart" ref={host}/>;
}
async function getJSON(path:string,signal?:AbortSignal){
  const r=await fetch(API+path,{signal,cache:"no-store"});
  if(!r.ok)throw new Error("API unavailable ("+r.status+")");
  return r.json();
}
export default function Home(){
  const [market,setMarket]=useState("V25"),[frame,setFrame]=useState<Frame>("M5");
  const [data,setData]=useState<Workspace|null>(null),[markets,setMarkets]=useState<Market[]>([]);
  const [liveSignals,setLiveSignals]=useState<Signal[]>([]),[researchSignals,setResearchSignals]=useState<Signal[]>([]),[advancedSignals,setAdvancedSignals]=useState<Signal[]>([]),[liquiditySignals,setLiquiditySignals]=useState<Signal[]>([]),[selectiveSignals,setSelectiveSignals]=useState<Signal[]>([]),[internalSignals,setInternalSignals]=useState<Signal[]>([]);
  const [liveModel,setLiveModel]=useState<"vision21"|"vision2"|"vision"|"v1"|"v2"|"v3"|"v4"|"v41"|"v42">("vision2");
  const isVision21=liveModel==="vision21";
  const isVision2=liveModel==="vision2"||isVision21;
  const isVision=liveModel==="vision"||isVision2;
  const isV42=liveModel==="v42",isV41=liveModel==="v41",isSelective=isV41||isV42,isV4=isSelective||liveModel==="v4",isV3=liveModel==="v3",isStructure=isV3||isV4,isResearch=liveModel!=="v1"&&!isVision;
  const [journal,setJournal]=useState<JournalEvent[]>([]),[error,setError]=useState("");
  const [tickState,setTickState]=useState("connecting"),[catalog,setCatalog]=useState("");
  const [markersOn,setMarkersOn]=useState(false),[mapOn,setMapOn]=useState(true),[tab,setTab]=useState<"analysis"|"journal"|"ai"|"backtest">("analysis");
  const [code,setCode]=useState(""),[images,setImages]=useState<File[]>([]),[review,setReview]=useState<Review|null>(null),[reviewError,setReviewError]=useState(""),[busy,setBusy]=useState(false);
  const [refresh,setRefresh]=useState(0);
  const [marketFilter,setMarketFilter]=useState<"all"|"standard"|"1s">("all");
  const [planSide,setPlanSide]=useState<"auto"|"buy"|"sell">("auto");
  const [fitPlan,setFitPlan]=useState(true);
  const [visionId,setVisionId]=useState("");
  const [visionReplay,setVisionReplay]=useState<{symbol:string;event_key:string;candles:Candle[]}|null>(null);
  const [archivedVision,setArchivedVision]=useState<Vision|null>(null);
  const [visionReplayError,setVisionReplayError]=useState("");
  useEffect(()=>{
    if(!visionId)return;
    const ctl=new AbortController();setVisionReplay(null);setArchivedVision(null);setVisionReplayError("");
    if(visionId.startsWith("vision2:")||visionId.startsWith("vision21:"))getJSON("/api/ai/setup?symbol="+encodeURIComponent(market)+"&event_key="+encodeURIComponent(visionId),ctl.signal).then(d=>{if(!ctl.signal.aborted)setArchivedVision(d)}).catch(()=>{});
    getJSON("/api/ai/history?symbol="+encodeURIComponent(market)+"&event_key="+encodeURIComponent(visionId),ctl.signal).then(d=>{if(!ctl.signal.aborted)setVisionReplay(d)}).catch(()=>{if(!ctl.signal.aborted)setVisionReplayError("Archived candles unavailable; showing saved levels on current candles.")});
    return()=>ctl.abort();
  },[market,visionId]);
  function selectVision(id:string){setVisionId(id);setMapOn(true);if(id)setFrame("M5");}
  
  const [pastMode,setPastMode]=useState(false),[pastData,setPastData]=useState<HistoricalSet|null>(null),[pastError,setPastError]=useState(""),[pastId,setPastId]=useState("");
  useEffect(()=>{
    const ctl=new AbortController();setPastData(null);setPastError("");setPastId("");
    if(!isSelective)return()=>ctl.abort();
    fetch((isV42?"/v42-history/":"/v41-history/")+encodeURIComponent(market)+".json",{signal:ctl.signal}).then(r=>{if(!r.ok)throw new Error("Historical samples unavailable.");return r.json()}).then((d:HistoricalSet)=>{if(!ctl.signal.aborted){setPastData(d);setPastId(d.samples[0]?.signal.id||"")}}).catch(e=>{if(!ctl.signal.aborted)setPastError(e.message)});
    return()=>ctl.abort();
  },[market,isV42,isSelective]);
  const pastSample=pastData?.symbol===market&&(!isV42||pastData.model==="liquidity-v42")?(pastData.samples.find(s=>s.signal.id===pastId)||pastData.samples[0]):undefined;
  function chooseMarket(key:string){setVisionId("");setMarket(key);setPlanSide("auto");setReview(null);setReviewError("");}

  useEffect(()=>{
    const ctl=new AbortController();let timer:ReturnType<typeof setTimeout>;
    async function poll(){try{const d=await getJSON("/api/workspace?symbol="+encodeURIComponent(market)+"&timeframe="+frame,ctl.signal);if(!ctl.signal.aborted){setData(d);setError("");}}
      catch(e){if(!ctl.signal.aborted)setError(e instanceof Error?e.message:"Connection failed");}
      finally{if(!ctl.signal.aborted)timer=setTimeout(poll,2000);}}
    setError("");void poll();
    return()=>{ctl.abort();clearTimeout(timer);};
  },[market,frame,refresh]);
  useEffect(()=>{
    const ctl=new AbortController();let timer:ReturnType<typeof setTimeout>;
    async function poll(){try{const [m,j]=await Promise.all([getJSON("/api/markets",ctl.signal),getJSON("/api/journal",ctl.signal)]);if(!ctl.signal.aborted){setMarkets(m.markets);setTickState(m.tick_feed);setCatalog(m.catalog);setJournal(j.events);setLiveSignals(j.signals||[]);setResearchSignals(j.research_signals||[]);setAdvancedSignals(j.advanced_signals||[]);setLiquiditySignals(j.liquidity_signals||[]);setSelectiveSignals(j.selective_signals||[]);setInternalSignals(j.internal_signals||[]);}}catch{if(!ctl.signal.aborted)setTickState("offline");}
      finally{if(!ctl.signal.aborted)timer=setTimeout(poll,5000);}}
    void poll();return()=>{ctl.abort();clearTimeout(timer);};
  },[]);
  const current=data?.symbol===market&&data.timeframe===frame?data:null;
  const a=current?.analysis;
  const quote=current?.quote;
  const baseMap=current?.price_map;
  const research=isV42?a?.research_v42:isV41?a?.research_v41:isV4?a?.research_v4:isV3?a?.research_v3:a?.research_v2;
  const researchZone=research?.zone;
  let map:ChartMap|undefined=isResearch&&baseMap?{...baseMap,source:"structure",review_at:null,major:isStructure?research?.major||[]:baseMap.major,focus:researchZone?.side||"wait",buy:researchZone?.side==="buy"?{...researchZone,plan:null}:null,sell:researchZone?.side==="sell"?{...researchZone,plan:null}:null}:baseMap;
  const connected=Boolean(tickState==="connected"&&!error&&quote&&!quote.stale);
  const healthy=connected&&(!isVision2||!(isVision21?current?.vision21?.stale:current?.vision2?.stale))&&!!a&&!Object.keys(a.issues).length&&(!isVision||!a.execution_issues?.M5)&&(!isV4||(!!research&&research.watch!=="unavailable"&&!a.execution_issues?.M5));
  const marketReview=review?.symbol===market?review:null;
  const savedVision=isVision21?current?.vision21:isVision2?(current?.vision2||current?.vision):current?.vision;
  const recentVisionHistory=(savedVision?.history||[]).filter(v=>v.plan&&v.event_key);
  const visionHistory=archivedVision?.event_key===visionId&&!recentVisionHistory.some(v=>v.event_key===visionId)?[archivedVision,...recentVisionHistory]:recentVisionHistory;
  const historical=Boolean(visionId&&visionHistory.some(v=>v.event_key===visionId));
  const vision=historical?visionHistory.find(v=>v.event_key===visionId):savedVision?.plan&&(liveStages.includes(savedVision.stage)||savedVision.stage==="unavailable"||savedVision.origin==="structure_v2")?savedVision:savedVision?.latest_review||savedVision;
  const visionMap=visionMarkup(vision,market,quote?.price??null,{strictForward:isVision21,base:baseMap,context:a?.research_v42,historical,frames:a?.frames,pip:current?.price_increment});
  const replaying=historical&&frame==="M5";
  const replayReady=replaying&&visionReplay?.symbol===market&&visionReplay.event_key===visionId&&visionReplay.candles.length>0;
  const visionCandles=replayReady?visionReplay!.candles:current?.candles;
  const visionChartNotice=frame!=="M5"?"Switch to M5 to see the exact watch and paper-entry candles.":historical?(replayReady?"Saved M5 chart · historical paper setup":visionReplayError||"Saved setup levels · original candles may be outside available history."):!healthy?"Feed delayed · saved levels retained":isVision21&&visionMap.contextOnly?"Structural context only · waiting for a server-published prospective watch":visionMap.projection?"Structure watch · blue = watch reference; amber = observed M5 event; green/red = paper entry":visionMap.plan?(vision?.origin==="structure_v2"?(isVision21?"V2.1 saved watch · ":"V2 saved watch · "):"AI-selected levels · ")+visionLabel(vision?.stage,vision?.side,vision?.execution_policy):"AI context levels · no confirmed entry";
  const historyPicker=<div className="history-toolbar"><label>AI setup view <select aria-label="Select saved AI setup" value={historical?visionId:""} onChange={e=>selectVision(e.target.value)}><option value="">{isVision21?"Current published watch / context":"Current watch / planning map"}</option>{visionHistory.map(v=><option key={v.event_key} value={v.event_key}>{clock(v.published_at)} · {v.side.toUpperCase()} · {visionLabel(v.stage,v.side,v.execution_policy)}{v.hit_count?" · TP"+v.hit_count:""}</option>)}</select></label></div>;
  if(isVision)map=visionMap.map;
  const buy=map?.buy?.plan??null,sell=map?.sell?.plan??null;
  const nearest=buy&&sell&&map?.reference!=null?(Math.abs(buy.entry-map.reference)<=Math.abs(sell.entry-map.reference)?buy:sell):buy||sell;
  const tracked=healthy&&!isVision?(isV42?current?.internal_signal??null:isV41?current?.selective_signal??null:isV4?current?.liquidity_signal??null:isV3?current?.advanced_signal??null:isResearch?current?.research_signal??null:current?.signal??null):null;
  const shownSignal=tracked&&(planSide==="auto"||planSide===tracked.side)?tracked:null;
  const plan=isVision?visionMap.plan:!healthy?null:shownSignal?shownSignal.plan:isResearch?null:planSide==="buy"?buy:planSide==="sell"?sell:map?.focus==="buy"?buy||sell:map?.focus==="sell"?sell||buy:nearest;
  if(isSelective&&map&&shownSignal&&plan){
    const obj=plan.objective;
    map={...map,buy:shownSignal.side==="buy"?shownSignal.zone:null,sell:shownSignal.side==="sell"?shownSignal.zone:null,major:obj?[{id:shownSignal.id+":target",side:shownSignal.side,frame:obj.frame,level:obj.price,lower:obj.price,upper:obj.price,at:shownSignal.ready_at,touches:1,kind:"target_liquidity"}]:[]};
  }
  const entryFrame=plan?.entry_frame||(isV4||isVision?"M5":"M15");
  const entrySeconds=entryFrame==="M1"?60:entryFrame==="M5"?300:900;
  const focused=!!plan&&(map?.focus===plan.side||map?.focus==="both");
  const setupStage=tracked?(tracked.filled_at!=null?4:tracked.state==="ready"?3:2):research?.stage==="shift"||research?.stage==="blocked"?2:research?.stage==="swept"?1:research?.stage==="watch"?0:-1;
  const planStatus=shownSignal?signalStatus(shownSignal)+(shownSignal.hits.length?" · "+shownSignal.hits.length+" TP reached":""):plan?.status==="trigger_observed"&&focused?"M15 trigger observed · advisory":plan?.status==="reaction"||plan?.status==="trigger_observed"?"Reaction observed · wait":"Waiting for M15 retest";
  const displayMarkets=markets.map(m=>isVision21?{...m,vision_watch:m.vision21_watch||"wait",vision_side:m.vision21_side||"wait",vision_policy:m.vision21_policy}:isVision2?{...m,vision_watch:m.vision2_watch||m.vision_watch,vision_side:m.vision2_side||m.vision_side,vision_policy:m.vision2_policy}:m);
  const reviewedMarkets=[...displayMarkets].sort((x,y)=>{
    const rank=["entered","ready","review_pending","swept","watch","missed","target","stopped","wait","expired","invalidated"];
    return (rank.indexOf(x.vision_watch||"")+rank.length)%rank.length-(rank.indexOf(y.vision_watch||"")+rank.length)%rank.length;
  });
  const visibleMarkets=displayMarkets.filter(m=>marketFilter==="all"||(m.speed||(m.key.endsWith("S")?"1s":"standard"))===marketFilter);
  const selectedName=markets.find(m=>m.key===market)?.name||marketName(market);

  async function analyzeVision(){
    if(!code)return;
    setBusy(true);setReviewError("");
    const requested=market;
    try{
      const r=await fetch(API+(isVision21?"/api/ai/v21/prequalify?symbol=":"/api/ai/chart?symbol=")+encodeURIComponent(requested),{method:"POST",headers:{"X-Analysis-Code":code}});
      const result=await r.json();if(!r.ok)throw new Error(result.detail||"AI chart analysis failed.");
      setData(d=>d?.symbol===requested?{...d,...(isVision21?{vision21:result}:{vision:result})}:d);setVisionId("");setMapOn(true);
    }catch(e){setReviewError(e instanceof Error?e.message:"AI chart analysis failed.");}
    finally{setBusy(false);}
  }
  async function analyze(useScreenshots=false){
    setBusy(true);setReviewError("");setReview(null);
    try{
      if(!code)throw new Error("Enter your private analysis access code.");
      const selected=useScreenshots?images:[];
      if(useScreenshots&&!selected.length)throw new Error("Choose screenshots first.");
      if(selected.length>5||selected.some(f=>f.size>2_000_000))throw new Error("Use up to five images, under 2 MB each.");
      const encoded=await Promise.all(selected.map(f=>new Promise<string>((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result));reader.onerror=()=>reject(new Error("Unable to read image"));reader.readAsDataURL(f);})));
      const r=await fetch(API+"/api/ai/review",{method:"POST",headers:{"Content-Type":"application/json","X-Analysis-Code":code},body:JSON.stringify({symbol:market,images:encoded})});
      const result=await r.json();if(!r.ok)throw new Error(result.detail||"AI review failed");setReview(result);if(result.mode==="market_data_review")setMapOn(true);
    }catch(e){setReviewError(e instanceof Error?e.message:"Review failed");}finally{setBusy(false);}
  }
  return <main className="shell">
    <header className="topbar"><div className="brand"><div className="mark">M<span>↗</span></div><div>MARKET SHAKER<small>PRICE ACTION AI</small></div></div><div className="header-status"><span className={"dot "+(connected?"green":"amber")}/>{connected?"DERIV LIVE":tickState==="offline"?"API OFFLINE":"FEED "+tickState.toUpperCase()}<span className="header-separator"/> <span className="desktop-only">RESEARCH TERMINAL</span></div></header>
    <div className="content">
      <div className="title-row"><div><h1>Market intelligence</h1><p className="sub">Volatility indices · experimental APA structure & invalidation</p></div><button className="refresh" onClick={()=>setRefresh(x=>x+1)}>↻ Reconnect view</button></div>
      <div className="model-toolbar"><div className="plan-switch">{(["vision21","vision2","vision","v42","v41","v4","v3","v2","v1"] as const).map(v=><button key={v} className={liveModel===v?"selected":""} onClick={()=>{setLiveModel(v);setVisionId("");setFrame(v==="vision21"||v==="vision2"||v==="vision"||v==="v42"||v==="v41"||v==="v4"?"M5":"M15");setPastMode(false);setPlanSide("auto")}}>{v==="vision21"?"AI V2.1 · dual confirmation":v==="vision2"?"AI V2 · M5 confirmation":v==="vision"?"AI V1 · original":v==="v42"?"V4.2 internal liquidity":v==="v41"?"V4.1 selective liquidity":v==="v4"?"V4 liquidity sweep":v==="v3"?"V3 advanced price action":v==="v2"?"V2 paper test":"V1 baseline"}</button>)}</div><small>{isVision21?"Separate V2.1 · strong M5 break OR sweep + reversal":isVision2?"Saved V1 watches · M5 break → AI confirmation":isVision?"OpenAI reads six charts · M5 validates entry":isV42?"Expanded paper test · M30/M15 pullbacks → M5 retest":isV41?"Paper research · strong directional liquidity → M5 retest":isV4?"Paper research · mandatory sweep → M5 confirmation":isV3?"Paper research · protected structure, retests & sweeps":isResearch?"Experimental · stricter filters, not validated":"Original benchmark · not validated"}</small></div>
      <div className="market-picker"><div className="market-filters">{(["all","standard","1s"] as const).map(x=><button key={x} className={marketFilter===x?"selected":""} onClick={()=>setMarketFilter(x)}>{x==="all"?"All markets":x==="standard"?"Standard":"1-second"}</button>)}<small>{markets.length} markets</small></div><select aria-label="Select volatility market" value={market} onChange={e=>chooseMarket(e.target.value)}>{!markets.some(m=>m.key===market)&&<option value={market}>{selectedName}</option>}{markets.map(m=><option key={m.key} value={m.key}>{m.name||marketName(m.key)}</option>)}</select></div>
      <div className="market-grid">{visibleMarkets.map(m=>{const key=m.key;const watch=isVision?m.vision_side||"wait":isV42?m.internal_watch:isV41?m.selective_watch:isV4?m.liquidity_watch:isV3?m.advanced_watch:isResearch?m.research_watch:m.watch;return <button key={key} className={"market "+(market===key?"active":"")} onClick={()=>chooseMarket(key)}><div className="market-title"><strong>{key}</strong><span className={"dot "+(m?.quote&&!m.quote.stale?"green":"muted")}/></div><b>{fmt(m?.quote?.price)}</b><div className="market-status"><span className={m.quote&&!m.quote.stale&&tickState==="connected"?"green":"muted"}>{m.quote?(m.quote.stale||tickState!=="connected"?"Stale":"Live"):"Loading"}</span><span className={"market-watch "+(tickState!=="connected"?"muted":tone(watch||"wait"))}>{tickState!=="connected"?"Wait":isVision?visionLabel(m.vision_watch,m.vision_side,m.vision_policy):isV4&&watch?.endsWith("_reaction")?(watch.startsWith("buy")?"Buy sweep · confirming":"Sell sweep · confirming"):watchLabel(watch)}</span></div></button>;})}</div>
      <div className="workspace-grid">
        <section className="chart-panel">
          <div className="panel-head"><div><strong>{selectedName}</strong><div className="chart-price">{fmt(quote?.price)} <span className={connected?"green":"muted"}>{connected?"Live quote":"Not live"}</span></div></div><div className="time-toolbar">{FRAMES.map(f=><button className={frame===f&&!pastMode?"selected":""} key={f} onClick={()=>{setFrame(f);setPastMode(false)}}>{f}</button>)}</div></div>
          {isVision&&historyPicker}
          {isSelective&&<div className="history-toolbar"><div className="plan-switch"><button className={!pastMode?"selected":""} onClick={()=>setPastMode(false)}>Live chart</button><button className={pastMode?"selected":""} onClick={()=>{setPastMode(true);setFrame("M5")}}>Past entries {pastData?"("+pastData.samples.length+(pastData.count>pastData.samples.length?"/"+pastData.count:"")+")":""}</button></div>{pastMode&&pastSample&&<select aria-label="Select past paper entry" value={pastSample.signal.id} onChange={e=>setPastId(e.target.value)}>{pastData?.samples.map(({signal:s})=><option key={s.id} value={s.id}>{clock(s.filled_at??undefined)} · {s.side.toUpperCase()} · {signalStatus(s)}{s.hits.length?" · TP"+s.hits.length:""}</option>)}</select>}{pastMode&&<label><input type="checkbox" checked={fitPlan} onChange={e=>setFitPlan(e.target.checked)}/> Fit entry &amp; TPs</label>}<small>{pastMode?"Historical M5 paper replay · 30-day audit · chart UTC":"Amber = confirmed / waiting for retest · green/red = simulated fill"}</small></div>}
          {!(isSelective&&pastMode)&&<div className="chart-tools"><div className="chart-controls"><label><input type="checkbox" checked={mapOn} onChange={e=>setMapOn(e.target.checked)}/> APA levels &amp; zones</label><label><input type="checkbox" checked={markersOn} onChange={e=>setMarkersOn(e.target.checked)}/> Structure markers</label><label><input type="checkbox" checked={fitPlan} onChange={e=>setFitPlan(e.target.checked)}/> Fit plan</label></div><span className="map-legend"><i className="buy-key"/> Buy watch <i className="sell-key"/> Sell watch <i className="major-key"/> {isSelective?"Directional target":"Major level"}</span></div>}
          <div className="chart-wrap">{isSelective&&pastMode?(pastSample?<ReplayChart candles={pastSample.candles} signal={pastSample.signal} fitLevels={fitPlan}/>:<div className="chart loading">{pastError|| (pastData?"No filled qualifying entry in this audit window.":"Loading historical entries…")}</div>):current?<Chart strictForward={isVision21} data={{...current,candles:isVision?visionCandles||current.candles:current.candles,price_map:map}} frame={frame} markersOn={markersOn} mapOn={mapOn} healthy={healthy} plan={plan} fitPlan={fitPlan} signal={shownSignal} vision={isVision?(visionMap.projection?{side:"wait",stage:"wait"}:vision||{side:"wait",stage:"pending"}):undefined} visionHistory={isVision?visionHistory:[]} historicalVision={historical} history={isV42?current.internal_history||[]:isV41?current.selective_history||[]:[]}/>:<div className="chart loading">{error||"Loading chart…"}</div>}{!pastMode&&current&&!current.candles.length?<div className="chart-overlay">{current.error||"Waiting for Deriv candles…"}</div>:null}</div>
          <div className="notice">{isSelective&&pastMode?(pastSample?("Historical simulated entry: "+clock(pastSample.signal.filled_at??undefined)+" · "+signalStatus(pastSample.signal)+" · "+(pastSample.signal.net_r!=null?pastSample.signal.net_r+"R":"Open at audit end")):"Historical replay only; no live signal."):(current?.error||error||(isVision?visionChartNotice:frame===(isV4?"M5":"M15")?frame+" arrows mark confirmation and simulated entry fills on closed candles. No actual orders.":"Switch to "+(isV4?"M5":"M15")+" for the exact entry candle."))} <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">Charts by TradingView</a></div>
        </section>
        <aside className="analysis-panel"><div className="panel-head"><strong>{pastMode&&isSelective?"Live multi-timeframe analysis":"Multi-timeframe analysis"}</strong><span className="muted">D1 → {isV4||isVision?"M5":"M15"}</span></div>
          <div className="frame-list">{FRAMES.map((f,i)=>{const ext=isStructure?research?.structure?.[f]:undefined;const bias=isVision?(vision?.biases?.[f]||"unreviewed"):ext?.bias||a?.frames[f]?.bias||"undetermined";return <button key={f} className={"frame-row "+(f===frame?"selected":"")} onClick={()=>{setPastMode(false);setFrame(f)}}><b>{f}</b><span>{ext?f==="H1"?"Protected H1 structure":f==="H4"?"External protected swing":"Daily external context":ROLES[i]}</span><strong className={tone(bias)}>{(a?.issues[f]||a?.execution_issues?.[f])?"NO DATA":bias.toUpperCase()}</strong></button>;})}</div>
          {isVision?<VisionPanel v2={isVision2} v21={isVision21} key={market} vision={vision} markup={visionMap} historical={historical} healthy={healthy} market={market} code={code} setCode={setCode} analyze={()=>void analyzeVision()} busy={busy} error={reviewError} configured={Boolean(current?.ai_configured)} used={current?.ai_requests_today} limit={current?.ai_daily_limit} auto={current?.ai_auto_enabled} showM5={()=>setFrame("M5")}/>:<div className="thesis map-thesis">
            <div className="thesis-head"><span className={"status-pill "+(healthy&&map?.source==="ai"?"green":"muted")}>{isV42?"V4.2 INTERNAL LIQUIDITY TEST":isV41?"V4.1 SELECTIVE LIQUIDITY":isV4?"V4 LIQUIDITY SWEEP":isV3?"V3 ADVANCED PRICE ACTION":isResearch?"V2 PAPER TEST":healthy&&map?.source==="ai"?"AI APA MAP":"APA STRUCTURE MAP"}</span><span className="muted">{isResearch?"PAPER RESEARCH":current?.ai_auto_enabled?"AUTO ON":"MANUAL"}</span></div>
            <h2 className={tone(healthy?tracked?tracked.side+"_"+tracked.state:isResearch?research?.watch||"wait":map?.focus||"waiting":"unavailable")}>{!healthy?"Data unavailable":tracked?signalStatus(tracked):isResearch?watchLabel(research?.watch):map?.focus==="buy"?buy?.status==="reaction"?"Buy confirming":"Buy watch":map?.focus==="sell"?sell?.status==="reaction"?"Sell confirming":"Sell watch":map?.focus==="both"?"Two-sided watch":"Wait for confirmation"}</h2>
            {healthy&&isSelective&&research?.direction&&<small className={tone(research.direction)}>H4 directional context: {research.direction==="buy"?"BUY":"SELL"}</small>}
            {isV42&&healthy&&<div className="setup-progress" aria-label="Paper setup progression">{["Watch","Sweep","Shift","Retest","Entry"].map((label,i)=><span key={label} className={i<setupStage?"done":i===setupStage?research?.stage==="blocked"&&!tracked?"blocked":"current":""}>{i===2&&research?.stage==="blocked"&&!tracked?"Blocked":label}</span>)}</div>}
            {healthy&&map&&!isResearch&&<div className="plan-switch">{(["auto","buy","sell"] as const).map(v=><button className={planSide===v?"selected":""} key={v} onClick={()=>setPlanSide(v)}>{v==="auto"?"Auto":v==="buy"?"Buy plan":"Sell plan"}</button>)}</div>}
            {healthy&&plan?<div className={"trade-plan "+plan.side}><div className="plan-title"><b>{plan.side.toUpperCase()} · {modelName(plan.model)}</b><span>{plan.source_frame}</span></div><small>{planStatus}{(plan.trigger_at||plan.reaction_at)&&<button className="entry-candle-link" onClick={()=>{setPastMode(false);setFrame(entryFrame)}} title="View the exact entry candle"> · {entryFrame} {new Date(((plan.trigger_at||plan.reaction_at||0)-entrySeconds)*1000).toLocaleTimeString([],{hour:"2-digit",minute:"2-digit"})} ↗</button>}</small><div className="plan-levels"><div><span>{shownSignal?.filled_at!=null?"Simulated entry":plan.entry_mode==="next_open"?"Estimated next open":"Potential retest entry"}</span><b className="entry-color">{fmt(plan.entry)}</b></div><div><span>Stop loss</span><b className="red">{fmt(plan.stop_loss)}</b></div>{plan.targets.map((t,i)=><div key={i}><span>TP{i+1} · {i+1}R {shownSignal?.hits.some(h=>h.tp===i+1)?"✓":""}</span><b className="green">{fmt(t.price)}</b></div>)}<div><span>Reward/risk to final TP</span><b>{plan.rr.toFixed(2)}R</b></div>{plan.objective&&<div><span>{plan.objective.frame} objective</span><b>{fmt(plan.objective.price)} · {plan.objective.max_r}R</b></div>}<div><span>{entryFrame} invalidation level</span><b>{fmt(plan.invalidation)}</b></div>{isStructure&&plan.confirmation&&<><div><span>Setup type</span><b>{plan.confirmation.setup_type==="countertrend"?"Counter H4/D1 context":plan.confirmation.setup_type==="neutral"?"Neutral context":"Continuation"}</b></div><div><span>{plan.model==="external_retest"?"Broken level":"Swept liquidity"}</span><b>{fmt(plan.confirmation.anchor_level??plan.confirmation.swept_level)}</b></div><div><span>H4 protected level</span><b>{fmt(plan.confirmation.protected_h4)}</b></div>{isV4&&<div><span>M5 structure shift</span><b>{fmt(plan.confirmation.m5_shift_level)}</b></div>}</>}</div></div>:healthy&&<small>{isResearch?research?.reason||"Waiting for research analysis.":"No complete structural entry/stop/target plan for this side."}</small>}
            {healthy&&shownSignal&&<div className="signal-lifecycle"><div>Confirmed <b>{clock(shownSignal.ready_at)}</b></div><div>Entry candle <b>{shownSignal.filled_at!=null?clock(shownSignal.filled_at):shownSignal.plan.entry_mode==="next_open"?"Waiting for next open":"Waiting for retest"}</b></div>{shownSignal.closed_at&&<div>Outcome <b>{shownSignal.close_reason} {shownSignal.net_r!=null?shownSignal.net_r+"R":""}</b></div>}</div>}
            {healthy&&plan&&(!shownSignal||["ready","active"].includes(shownSignal.state))&&<SignalBox key={market+plan.side+(shownSignal?.id||"watch")} market={market} plan={plan} signal={shownSignal}/>}
            {healthy&&map&&(["buy","sell"] as const).map(side=>{const z=map[side];if(isSelective&&!z)return null;return <div key={side} className={"watch-row "+side}><div><b>{isSelective&&z?.kind==="sweep_watch"?(z.sweep_class==="internal"?"INTERNAL SWEEP WATCH":"SWEEP WATCH"):side==="buy"?"BUY WATCH":"SELL WATCH"}</b><span>{z?.frame||"No valid zone"}</span></div>{z&&<><strong>{zoneRange(z,n=>fmt(n))}</strong><small>{z.strength||modelName(z.kind)} · {z.kind==="external_retest_level"?"break level":z.kind==="sweep_watch"?"sweep level":z.kind==="liquidity_level"?"liquidity":"invalidation"} {fmt(side==="buy"?z.lower:z.upper)}</small></>}</div>;})}
            {healthy&&isV42&&!shownSignal&&researchZone?.confirm_level!=null&&<div className="major-list"><div><span>M5 {researchZone.shift_at?"observed shift":"confirmation level"}</span><b>{fmt(researchZone.confirm_level)}</b></div></div>}
            {healthy&&map?.major.length? <div className="major-list">{map.major.map(z=><div key={z.id}><span>{z.frame} {z.kind==="protected_swing"?z.side==="buy"?"protected low":"protected high":z.kind==="external_range"?"external range":z.kind==="target_liquidity"?"directional target liquidity":z.kind==="liquidity_level"?(z.side==="buy"?"sell-side liquidity":"buy-side liquidity"):z.side==="buy"?"support":"resistance"}</span><b>{fmt(z.level)}</b></div>)}</div>:null}
            {healthy&&map?.review_at&&<small>AI markup {clock(map.review_at)}</small>}
            {healthy&&isResearch&&<small>{isV4?"Sweep-first model · experimental, not validated.":isV3?"Independent advanced price-action research · unvalidated.": "Public-method interpretation · unverified entry rules. Independent paper tracking."}</small>}{healthy&&!isResearch&&map?.source!=="ai"&&<small>Chart-derived research levels · awaiting AI selection</small>}
            {!isResearch&&<button className="refresh map-analyze" disabled={busy||!current?.ai_configured} onClick={()=>{setTab("ai");if(code){void analyze();}else{requestAnimationFrame(()=>{document.getElementById("ai-controls")?.scrollIntoView({behavior:"smooth",block:"nearest"});document.getElementById("analysis-code")?.focus();});}}}>{busy?"Analyzing…":"Analyze "+market}</button>}
          </div>}
        </aside>
      </div>
      <section className="detail-panel"><div className="tabs">{(["analysis","journal","ai","backtest"] as const).map(t=><button key={t} className={tab===t?"selected":""} onClick={()=>{setTab(t);if(t==="ai"){if(!isVision)setLiveModel("vision2");setFrame("M5");setPastMode(false);setPlanSide("auto");setMapOn(true)}}}>{t==="analysis"?"Structure details":t==="journal"?"Setup journal":t==="backtest"?"Backtest":"AI chart markup"}</button>)}</div>
      {tab==="backtest"&&<BacktestPanel key={market+liveModel} api={API} market={market} code={code} setCode={setCode} visionModel={isVision21?"vision21":isVision2?"vision2":undefined} onViewTrade={(symbol,id,model)=>{setLiveModel(model);chooseMarket(symbol);selectVision(id);setTab("ai");setPastMode(false);setPlanSide("auto")}}/>}
      {tab==="analysis"&&isVision&&<div className="detail-content"><p className="muted">{isVision21?"V2.1 uses confirmed higher-timeframe structure and independent M5 patterns.":"The chart analyst uses unannotated six-timeframe candles, not the rule-engine structure."} Select a timeframe above to inspect its chart. Use the older modes for their separate structure details.</p></div>}
      {tab==="analysis"&&!isVision&&<div className="detail-content"><div className="detail-grid">{FRAMES.map(f=>{const s=a?.frames[f],e=s?.events.at(-1),sw=s?.sweeps.at(-1);return <article key={f}><h3>{f} <span className={tone(s?.bias||"")}>{s?.bias||"—"}</span></h3><p>{a?.issues[f]||a?.execution_issues?.[f]||"Last break: "+(e?e.kind+" · "+e.direction+" @ "+fmt(e.broken_level):"—")}</p><p>Last sweep: {sw?sw.kind.replace("_"," ")+" @ "+fmt(sw.level):"—"}</p>{isStructure&&research?.structure?.[f]&&<p>Protected external: {fmt(research.structure[f]?.protected)} · {research.structure[f]?.bias}</p>}<p>Closed: {clock(s?.last_closed_time??undefined)}</p></article>;})}</div><p className="muted">Market catalog: {catalog||"Checking…"} · AI chart analyst reads raw D1, H4, H1, M30, M15 and M5 candles and images; the previous deterministic models remain separately available. Not verified LowKeyFX methodology.</p></div>}
      {tab==="journal"&&isVision&&<div className="detail-content"><h3>{isVision21?"V2.1 forward paper journal":isVision2?"V2 forward paper journal":"Independent AI paper observation"}</h3>{isVision2&&savedVision?.v2_stats&&<div className="major-list">{Object.entries(savedVision.v2_stats).map(([k,n])=><div key={k}><span>{({watches:"Saved watches",shifts:"M5 breaks / shifts",approved:isVision21?"Rule confirmations":"AI confirmed",entries:"Paper entries",targets:"All TPs",stops:"Stops (including partial TP)",tp1_plus:"Reached TP1+"} as Record<string,string>)[k]}</span><b>{n}</b></div>)}</div>}<p className="muted">{isVision21?"V2.1 records only its own forward watches, confirmations and paper entries.":isVision2?"V2 counts forward observations only; original AI reviews are also available below.":"Review the saved AI setups for this market. Historical rule-engine results are separate; no AI win rate is claimed."}</p><div className="table-wrap"><table><thead><tr><th>Review</th><th>Status</th><th>Entry</th><th>Targets hit</th><th>Chart</th></tr></thead><tbody>{visionHistory.map(v=><tr key={v.event_key}><td>{clock(v.published_at)}</td><td>{v.side.toUpperCase()} · {visionLabel(v.stage,v.side,v.execution_policy)}</td><td>{clock(v.entry_at??undefined)}</td><td>{v.hit_count||0}/{v.plan?.targets.length||0}</td><td><button className="refresh" onClick={()=>{selectVision(v.event_key||"");setTab("ai")}}>View setup</button></td></tr>)}</tbody></table></div></div>}
      {tab==="journal"&&!isVision&&<div className="detail-content"><h3>{isV42?"V4.2 internal liquidity paper journal":isV41?"V4.1 selective liquidity paper journal":isV4?"V4 liquidity sweep paper journal":isV3?"V3 advanced paper journal":isResearch?"V2 experimental paper journal":"V1 baseline journal"}</h3><div className="table-wrap"><table><thead><tr><th>Market</th><th>Status</th><th>Confirmed</th><th>Entry candle</th><th>Targets hit</th><th>Outcome</th></tr></thead><tbody>{(isV42?internalSignals:isV41?selectiveSignals:isV4?liquiditySignals:isV3?advancedSignals:isResearch?researchSignals:liveSignals).map(s=><tr key={s.id}><td><button className="refresh" onClick={()=>{chooseMarket(s.symbol);setPastMode(false);setFrame(isV4?"M5":"M15")}}>{s.symbol}</button></td><td className={tone(s.side+"_"+s.state)}>{s.side.toUpperCase()} · {signalStatus(s)}</td><td>{clock(s.ready_at)}</td><td>{clock(s.filled_at??undefined)}</td><td>{s.hits.length}/{s.plan.targets.length}</td><td>{s.net_r===null?s.close_reason||"—":s.net_r+"R"}</td></tr>)}</tbody></table></div>{!(isV42?internalSignals:isV41?selectiveSignals:isV4?liquiditySignals:isV3?advancedSignals:isResearch?researchSignals:liveSignals).length&&<p className="muted">No tracked confirmations since the new lifecycle engine started.</p>}<h3>Legacy research log</h3><div className="table-wrap"><table><thead><tr><th>Market</th><th>Side</th><th>State</th><th>Invalidation</th><th>Recorded</th></tr></thead><tbody>{journal.map(e=><tr key={e.seq}><td>{e.symbol}</td><td className={tone(e.setup.side)}>{e.setup.side.toUpperCase()}</td><td className={tone(e.status)}>{statusText(e.status)}</td><td>{fmt(e.setup.invalidation)}</td><td>{clock(e.at)}</td></tr>)}</tbody></table></div>{!journal.length&&<p className="muted">No recorded setups yet. Waiting for qualifying conditions.</p>}</div>}
      {tab==="ai"&&isVision&&<div className="detail-content ai-markup-detail" id="ai-controls">
        <div className="ai-markup-heading"><div><h3>AI chart markup · {selectedName}</h3><small className="muted">Inspect saved OpenAI chart analysis or request a new one. No screenshots needed.</small></div><span className="status-pill">{current?.ai_daily_limit!=null?(current.ai_requests_today??0)+"/"+current.ai_daily_limit+" AI requests today":"Connecting"}</span></div>
        <div className="ai-review-strip">
          <strong>All markets <span className="muted">({reviewedMarkets.length})</span></strong>
          <div className="ai-review-buttons">{reviewedMarkets.map(m=><button key={m.key} className={"refresh "+(m.key===market?"selected":"")} onClick={()=>{chooseMarket(m.key);setFrame("M5");setPastMode(false);setMapOn(true)}}><b>{m.key}</b><small className={["entered","ready","review_pending","swept","watch"].includes(m.vision_watch||"")?tone(m.vision_side||"wait"):"muted"}>{visionLabel(m.vision_watch,m.vision_side,m.vision_policy)}</small></button>)}
          {!reviewedMarkets.length&&<small className="muted">Market catalog is loading.</small>}</div>
        </div>
        <div className="workspace-grid ai-markup-workspace">
          <section className="chart-panel"><div className="panel-head"><div><strong>{selectedName}</strong><div className="chart-price">{fmt(quote?.price)} <span className={connected?"green":"muted"}>{connected?"Live quote":"Not live"}</span></div></div><div className="time-toolbar">{FRAMES.map(f=><button key={f} className={frame===f?"selected":""} onClick={()=>setFrame(f)}>{f}</button>)}</div></div>
            <div className="chart-tools"><span className="map-legend"><i className="buy-key"/> Buy <i className="sell-key"/> Sell <i className="major-key"/> Target liquidity</span><label><input type="checkbox" checked={fitPlan} onChange={e=>setFitPlan(e.target.checked)}/> Fit levels</label></div>
            {historyPicker}<div className="ai-chart-status" role="status">{visionChartNotice}</div>
            <div className="chart-wrap">{current?<Chart strictForward={isVision21} data={{...current,candles:visionCandles||current.candles,price_map:visionMap.map}} frame={frame} markersOn={false} mapOn={true} healthy={healthy} plan={visionMap.plan} fitPlan={fitPlan} signal={null} vision={visionMap.projection?{side:"wait",stage:"wait"}:vision||{side:"wait",stage:"pending"}} visionHistory={visionHistory} historicalVision={historical}/>:<div className="chart loading">{error||"Loading chart…"}</div>}</div>
            <div className="notice">{isVision21?"Blue = published live watch; amber = M5 confirmation; green/red = recorded paper entry.":"Blue = watch reference (not entry); amber = M5 confirmation; green/red = simulated entry."} <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">Charts by TradingView</a></div></section>
          <aside className="analysis-panel"><VisionPanel v2={isVision2} v21={isVision21} key={"markup-"+market} vision={vision} markup={visionMap} historical={historical} healthy={healthy} market={market} code={code} setCode={setCode} analyze={()=>void analyzeVision()} busy={busy} error={reviewError} configured={Boolean(current?.ai_configured)} used={current?.ai_requests_today} limit={current?.ai_daily_limit} auto={current?.ai_auto_enabled} showM5={()=>setFrame("M5")}/></aside>
        </div>
      </div>}{tab==="ai"&&!isVision&&<div className="detail-content ai-grid" id="ai-controls"><div><h3>Analyze chart</h3><label>Private analysis access code<input id="analysis-code" type="password" value={code} onChange={e=>setCode(e.target.value)} autoComplete="off" placeholder="Enter your private code"/></label><details><summary>Optional screenshot review</summary><label>Chart screenshots<input type="file" accept="image/png,image/jpeg,image/webp" multiple onChange={e=>setImages(Array.from(e.target.files||[]))}/></label><small className="muted">Screenshot-only reviews are separate from verified live chart markings.</small><button className="refresh screenshot-button" disabled={busy||!current?.ai_configured||!images.length} onClick={()=>void analyze(true)}>Review screenshots</button></details><button className="refresh" disabled={busy||!current?.ai_configured} onClick={()=>void analyze()}>{busy?"Analyzing…":"Analyze "+market}</button>{!current?.ai_configured&&<p className="muted">AI is not configured on the server.</p>}{reviewError&&<p className="red" role="alert">{reviewError}</p>}</div><div className="markup-status"><h3>{marketReview?.mode==="screenshot_unverified"?"Screenshot observations":"Chart markup"}</h3>{marketReview?.mode==="screenshot_unverified"&&marketReview.review?<div>{Object.entries(marketReview.review).map(([k,v])=><div key={k} className="screenshot-line"><b>{k.replaceAll("_"," ")}</b><span>{v}</span></div>)}</div>:<><div className="map-indicator"><i className={healthy&&map?.source==="ai"?"green":"muted"}/> {healthy&&map?.source==="ai"?"AI markup applied to chart":"Chart-derived map displayed"}</div><small className="muted">Legacy AI level selection applies to V1 only. Use the AI chart analyst mode for independent vision analysis. All modes are paper research.</small></>}</div></div>}

      </section>
      <footer>Research only · No order execution · All levels are hypotheses, not validated trade recommendations.</footer>
    </div>
  </main>;
}



