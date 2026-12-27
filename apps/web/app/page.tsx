"use client";

import { useEffect, useRef, useState } from "react";
import { createChart, createSeriesMarkers, CandlestickSeries, ColorType, LineStyle, type ISeriesApi, type ISeriesMarkersPluginApi, type Time, type IPriceLine, type SeriesMarker, type UTCTimestamp } from "lightweight-charts";

const API = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/,"");
const FRAMES = ["D1", "H4", "H1", "M30", "M15"] as const;
type Frame=typeof FRAMES[number];
const MARKET_NAMES:Record<string,string>={"V10":"Volatility 10","V10 1S":"Volatility 10 (1s)","V25":"Volatility 25","V100":"Volatility 100","V100S":"Volatility 100 (1s)"};
const ROLES=["Macro context","Major structure","Directional bias","Setup zone","Entry trigger"];
type Candle={time:number;open:number;high:number;low:number;close:number};
type Pivot={kind:string;time:number;price:number};
type Break={kind:string;direction:string;time:number;price:number;broken_level:number;displacement:boolean};
type Sweep={kind:string;direction:string;time:number;level:number;extreme:number};
type Structure={bias:string;pivots:Pivot[];events:Break[];sweeps:Sweep[];last_closed_time:number|null};
type Setup={id:string;side:string;invalidation:number;invalidation_rule:string;entry:number|null;target:number|null;entry_time:number|null};
type Analysis={as_of?:number;status:string;direction?:string;reason:string;frames:Partial<Record<Frame,Structure>>;setup:Setup|null;issues:Record<string,string>};
type Quote={price:number;time:number;stale:boolean};
type Review={at:number;mode:string;model:string;review:Record<string,string>;event_key:string|null};
type Workspace={symbol:string;timeframe:Frame;candles:Candle[];quote:Quote|null;analysis:Analysis;latest_ai:Review|null;error:string|null;ai_configured:boolean};
type Market={key:string;symbol:string;quote:Quote|null;status:string;direction?:string};
type JournalEvent={seq:number;symbol:string;status:string;at:number;setup:Setup};

const fmt=(n:number|null|undefined)=>n==null?"—":n.toLocaleString("en-US",{maximumFractionDigits:6});
const clock=(epoch:number|undefined)=>epoch?new Date(epoch*1000).toLocaleString():"—";
function statusText(s:string){return ({confirmed_research:"Research confirmed",developing:"Developing",waiting:"Wait",unavailable:"Data unavailable",loading:"Loading",invalidated:"Invalidated",expired:"Expired"} as Record<string,string>)[s]||s;}
function tone(s:string){return ["bullish","buy","confirmed_research"].includes(s)?"green":["bearish","sell","invalidated","unavailable"].includes(s)?"red":s==="developing"?"amber":"muted";}
function Chart({data,frame,markersOn}:{data:Workspace;frame:Frame;markersOn:boolean}){
  const host=useRef<HTMLDivElement>(null);
  const series=useRef<ISeriesApi<"Candlestick">|null>(null);
  const markerApi=useRef<ISeriesMarkersPluginApi<Time>|null>(null);
  const lines=useRef<IPriceLine[]>([]);
  const chartKey=useRef("");
  const chartRef=useRef<ReturnType<typeof createChart>|null>(null);
  useEffect(()=>{
    if(!host.current)return;
    const chart=createChart(host.current,{
      autoSize:true,layout:{background:{type:ColorType.Solid,color:"#101820"},textColor:"#9aaaba",fontFamily:"system-ui",attributionLogo:true},
      grid:{vertLines:{color:"#202a35"},horzLines:{color:"#202a35"}},
      rightPriceScale:{borderColor:"#2b3945"},timeScale:{borderColor:"#2b3945",timeVisible:true,secondsVisible:false},
      crosshair:{vertLine:{color:"#536574"},horzLine:{color:"#536574"}},
    });
    const s=chart.addSeries(CandlestickSeries,{upColor:"#2fbe97",downColor:"#ee747e",borderVisible:false,wickUpColor:"#2fbe97",wickDownColor:"#ee747e",priceFormat:{type:"price",precision:4,minMove:.0001}});
    series.current=s;chartRef.current=chart;markerApi.current=createSeriesMarkers(s,[]);
    return()=>{chart.remove();series.current=null;chartRef.current=null;markerApi.current=null;lines.current=[];chartKey.current="";};
  },[]);
  useEffect(()=>{
    const s=series.current,c=chartRef.current;if(!s||!c)return;
    const key=data.symbol+"/"+frame;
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
    markerApi.current?.setMarkers(marks.sort((a,b)=>a.time-b.time));
    for(const l of lines.current)s.removePriceLine(l);lines.current=[];
    const setup=data.analysis.setup;
    if(markersOn&&setup&&!Object.keys(data.analysis.issues).length){
      for(const [name,price,color] of [["Invalidation",setup.invalidation,"#ee747e"],["Research entry",setup.entry,"#69b9ec"],["Target",setup.target,"#2fbe97"]] as const){
        if(price!=null)lines.current.push(s.createPriceLine({price,color,lineWidth:1,lineStyle:LineStyle.Dashed,axisLabelVisible:true,title:name}));
      }
    }
  },[data,frame,markersOn]);
  return <div className="chart" ref={host}/>;
}
async function getJSON(path:string,signal?:AbortSignal){
  const r=await fetch(API+path,{signal,cache:"no-store"});
  if(!r.ok)throw new Error("API unavailable ("+r.status+")");
  return r.json();
}
export default function Home(){
  const [market,setMarket]=useState("V25"),[frame,setFrame]=useState<Frame>("M15");
  const [data,setData]=useState<Workspace|null>(null),[markets,setMarkets]=useState<Market[]>([]);
  const [journal,setJournal]=useState<JournalEvent[]>([]),[error,setError]=useState("");
  const [tickState,setTickState]=useState("connecting"),[catalog,setCatalog]=useState("");
  const [markersOn,setMarkersOn]=useState(true),[tab,setTab]=useState<"analysis"|"journal"|"ai">("analysis");
  const [code,setCode]=useState(""),[images,setImages]=useState<File[]>([]),[review,setReview]=useState<Review|null>(null),[reviewError,setReviewError]=useState(""),[busy,setBusy]=useState(false);
  const [refresh,setRefresh]=useState(0);
  useEffect(()=>{
    const ctl=new AbortController();let timer:ReturnType<typeof setTimeout>;
    async function poll(){try{const d=await getJSON("/api/workspace?symbol="+encodeURIComponent(market)+"&timeframe="+frame,ctl.signal);if(!ctl.signal.aborted){setData(d);setError("");}}
      catch(e){if(!ctl.signal.aborted)setError(e instanceof Error?e.message:"Connection failed");}
      finally{if(!ctl.signal.aborted)timer=setTimeout(poll,2000);}}
    setData(null);setError("");void poll();
    return()=>{ctl.abort();clearTimeout(timer);};
  },[market,frame,refresh]);
  useEffect(()=>{
    const ctl=new AbortController();let timer:ReturnType<typeof setTimeout>;
    async function poll(){try{const [m,j]=await Promise.all([getJSON("/api/markets",ctl.signal),getJSON("/api/journal",ctl.signal)]);if(!ctl.signal.aborted){setMarkets(m.markets);setTickState(m.tick_feed);setCatalog(m.catalog);setJournal(j.events);}}catch{if(!ctl.signal.aborted)setTickState("offline");}
      finally{if(!ctl.signal.aborted)timer=setTimeout(poll,5000);}}
    void poll();return()=>{ctl.abort();clearTimeout(timer);};
  },[]);
  const current=data?.symbol===market&&data.timeframe===frame?data:null;
  const a=current?.analysis,setup=a?.setup;
  const quote=current?.quote;
  const connected=tickState==="connected"&&!error&&quote&&!quote.stale;
  async function analyze(){
    setBusy(true);setReviewError("");setReview(null);
    try{
      if(!code)throw new Error("Enter your private analysis access code.");
      if(images.length>5||images.some(f=>f.size>2_000_000))throw new Error("Use up to five images, under 2 MB each.");
      const encoded=await Promise.all(images.map(f=>new Promise<string>((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result));reader.onerror=()=>reject(new Error("Unable to read image"));reader.readAsDataURL(f);})));
      const r=await fetch(API+"/api/ai/review",{method:"POST",headers:{"Content-Type":"application/json","X-Analysis-Code":code},body:JSON.stringify({symbol:market,images:encoded})});
      const result=await r.json();if(!r.ok)throw new Error(result.detail||"AI review failed");setReview(result);
    }catch(e){setReviewError(e instanceof Error?e.message:"Review failed");}finally{setBusy(false);}
  }
  return <main className="shell">
    <header className="topbar"><div className="brand"><div className="mark">M<span>↗</span></div><div>MARKET SHAKER<small>PRICE ACTION AI</small></div></div><div className="header-status"><span className={"dot "+(connected?"green":"amber")}/>{connected?"DERIV LIVE":tickState==="offline"?"API OFFLINE":"FEED "+tickState.toUpperCase()}<span className="header-separator"/> <span className="desktop-only">RESEARCH TERMINAL</span></div></header>
    <div className="content">
      <div className="title-row"><div><h1>Market intelligence</h1><p className="sub">Synthetic indices · Invalidation-first research</p></div><button className="refresh" onClick={()=>setRefresh(x=>x+1)}>↻ Reconnect view</button></div>
      <div className="market-grid">{Object.keys(MARKET_NAMES).map(key=>{const m=markets.find(x=>x.key===key);return <button key={key} className={"market "+(market===key?"active":"")} onClick={()=>setMarket(key)}><div className="market-title"><strong>{key}</strong><span className={"dot "+(m?.quote&&!m.quote.stale?"green":"muted")}/></div><b>{fmt(m?.quote?.price)}</b><span className={tone(m?.status||"loading")}>{m?.direction?m.direction.toUpperCase()+" · ":""}{statusText(m?.status||"loading")}</span></button>;})}</div>
      <div className="workspace-grid">
        <section className="chart-panel">
          <div className="panel-head"><div><strong>{MARKET_NAMES[market]}</strong><div className="chart-price">{fmt(quote?.price)} <span className={connected?"green":"muted"}>{connected?"Live quote":"Not live"}</span></div></div><div className="time-toolbar">{FRAMES.map(f=><button className={frame===f?"selected":""} key={f} onClick={()=>setFrame(f)}>{f}</button>)}</div></div>
          <div className="chart-tools"><label><input type="checkbox" checked={markersOn} onChange={e=>setMarkersOn(e.target.checked)}/> Price-action markup</label><span>SH / SL · BOS / CHoCH · Sweep</span></div>
          <div className="chart-wrap">{current?<Chart data={current} frame={frame} markersOn={markersOn}/>:<div className="chart loading">{error||"Loading chart…"}</div>}{current&&!current.candles.length?<div className="chart-overlay">{current.error||"Waiting for Deriv candles…"}</div>:null}</div>
          <div className="notice">{current?.error||error||"Showing Deriv history and live quotes; only completed candles are used by the research engine."} <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">Charts by TradingView</a></div>
        </section>
        <aside className="analysis-panel"><div className="panel-head"><strong>Multi-timeframe analysis</strong><span className="muted">D1 → M15</span></div>
          <div className="frame-list">{FRAMES.map((f,i)=>{const bias=a?.frames[f]?.bias||"undetermined";return <button key={f} className={"frame-row "+(f===frame?"selected":"")} onClick={()=>setFrame(f)}><b>{f}</b><span>{ROLES[i]}</span><strong className={tone(bias)}>{a?.issues[f]?"NO DATA":bias.toUpperCase()}</strong></button>;})}</div>
          <div className="thesis"><div className="thesis-head"><span className={"status-pill "+tone(a?.status||"loading")}>{statusText(error?"unavailable":a?.status||"loading")}</span><span className="muted">RESEARCH</span></div>
            <h2 className={tone(error?"unavailable":setup?.side||a?.direction||"waiting")}>{error?"Data unavailable":setup?"Potential "+setup.side.toUpperCase():a?.direction?a.direction.toUpperCase()+" watch":"No setup"}</h2>
            <p>{error?"Connection interrupted. Cached analysis cannot be treated as current.":a?.reason||"Waiting for market data."}</p>
            <div className="levels"><div><span>Research entry</span><b>{error?"—":fmt(setup?.entry)}</b></div><div><span>Invalidation</span><b className="red">{error?"—":fmt(setup?.invalidation)}</b></div><div><span>Structural target</span><b className="green">{error?"—":fmt(setup?.target)}</b></div></div>
            {setup&&!error&&<small>{setup.invalidation_rule}</small>}
            <small>Updated {clock(a?.as_of)}</small>
          </div>
        </aside>
      </div>
      <section className="detail-panel"><div className="tabs">{(["analysis","journal","ai"] as const).map(t=><button key={t} className={tab===t?"selected":""} onClick={()=>setTab(t)}>{t==="analysis"?"Structure details":t==="journal"?"Setup journal":"OpenAI review"}</button>)}</div>
      {tab==="analysis"&&<div className="detail-content"><div className="detail-grid">{FRAMES.map(f=>{const s=a?.frames[f],e=s?.events.at(-1),sw=s?.sweeps.at(-1);return <article key={f}><h3>{f} <span className={tone(s?.bias||"")}>{s?.bias||"—"}</span></h3><p>{a?.issues[f]||"Last break: "+(e?e.kind+" · "+e.direction+" @ "+fmt(e.broken_level):"—")}</p><p>Last sweep: {sw?sw.kind.replace("_"," ")+" @ "+fmt(sw.level):"—"}</p><p>Closed: {clock(s?.last_closed_time??undefined)}</p></article>;})}</div><p className="muted">Market catalog: {catalog||"Checking…"} · Rules v1: strict higher-timeframe alignment, M30 rejection, fresh M15 displacement. Provisional research methodology.</p></div>}
      {tab==="journal"&&<div className="detail-content"><div className="table-wrap"><table><thead><tr><th>Market</th><th>Side</th><th>State</th><th>Invalidation</th><th>Recorded</th></tr></thead><tbody>{journal.map(e=><tr key={e.seq}><td>{e.symbol}</td><td className={tone(e.setup.side)}>{e.setup.side.toUpperCase()}</td><td className={tone(e.status)}>{statusText(e.status)}</td><td>{fmt(e.setup.invalidation)}</td><td>{clock(e.at)}</td></tr>)}</tbody></table></div>{!journal.length&&<p className="muted">No recorded setups yet. Waiting for qualifying conditions.</p>}</div>}
      {tab==="ai"&&<div className="detail-content ai-grid"><div><h3>Request a review</h3><p className="muted">Use the current numerical market snapshot, or upload up to five chart screenshots. Screenshot readings are qualitative and unverified.</p><label>Private analysis access code<input type="password" value={code} onChange={e=>setCode(e.target.value)} autoComplete="off" placeholder="Configured on backend"/></label><label>Optional chart screenshots<input type="file" accept="image/png,image/jpeg,image/webp" multiple onChange={e=>setImages(Array.from(e.target.files||[]))}/></label><button className="refresh" disabled={busy||!current?.ai_configured} onClick={()=>void analyze()}>{busy?"Reviewing…":"Analyze "+market}</button>{!current?.ai_configured&&<p className="muted">OpenAI key and analysis access code must be configured on the server.</p>}{reviewError&&<p className="red" role="alert">{reviewError}</p>}</div><div><h3>{review?"Manual review":"Latest automatic review"}</h3>{(review||current?.latest_ai)?<><small className="muted">{(review||current?.latest_ai)?.mode} · {clock((review||current?.latest_ai)?.at)}</small>{Object.entries((review||current?.latest_ai)!.review).map(([k,v])=><div key={k} className="review-section"><b>{k.replaceAll("_"," ")}</b><p>{v}</p></div>)}</>:<p className="muted">No AI review available yet. Deterministic market analysis works independently.</p>}</div></div>}
      </section>
      <footer>Research only · No order execution · All levels are hypotheses, not validated trade recommendations.</footer>
    </div>
  </main>;
}
