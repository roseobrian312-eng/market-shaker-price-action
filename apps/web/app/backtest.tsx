"use client";
import {useEffect,useMemo,useRef,useState} from "react";
import {createChart,createSeriesMarkers,CandlestickSeries,ColorType,LineStyle,type AutoscaleInfoProvider,type UTCTimestamp,type ISeriesPrimitive,type IPrimitivePaneView,type IPrimitivePaneRenderer,type SeriesAttachedParameter,type ISeriesApi,type Time,type SeriesMarker} from "lightweight-charts";
import {priceText,signalStatus,accountLedger,type Signal} from "./signals";
import {PaperPerformancePanel} from "./paper-performance";
import audit from "./v4-audit.json";
type Candle={time:number;open:number;high:number;low:number;close:number};
type Summary={signals:number;filled:number;closed:number;wins:number;losses:number;breakeven:number;win_rate:number|null;unfilled:number;open:number;total_r:number;expectancy_r?:number|null;max_drawdown_r?:number;profit_factor?:number|null;tp1_touched?:number;tp2_touched?:number;tp3_touched?:number};
type Result={coverage?:{expected_execution_bars:number;available_execution_bars:number;missing_execution_bars:number;skipped_evaluation_bars:number;missing_by_frame:Record<string,number>;unresolved:number};progress?:number;execution_frame?:string;status:string;message?:string;symbol?:string;start?:number;end?:number;method?:string;management?:string;trades?:Signal[];candles?:Candle[];summary?:Summary;comparison?:(Summary&{model:string;management:string})[]};
const MODELS=[{value:"vision-v21-replay",label:"AI V2.1 · dual confirmation (rule replay)"},{value:"vision-v2-rule-replay",label:"AI V2 · break baseline (rule replay)"},{value:"liquidity-v42",label:"V4.2 · M15/M30 internal sweep, M5 retest"},{value:"liquidity-v42-a",label:"V4.2-A · expanded M5 sweep (audit only)"},{value:"liquidity-v41",label:"V4.1 · selective liquidity, M5 retest"},{value:"apa-r-v1",label:"V1 · original baseline"},{value:"apa-structure-v2",label:"V2 · structure confirmation (test)"},{value:"price-action-v3",label:"V3 · advanced price action (paper)"},{value:"liquidity-v4-a",label:"V4-A · M5 shift, next open"},{value:"liquidity-v4-b",label:"V4-B · M5 shift, retest"},{value:"liquidity-v4-c",label:"V4-C · M5 imbalance retest"},{value:"liquidity-v4-d",label:"V4-D · M5 shift + M1 retest rejection"}];
const MANAGEMENTS=[{value:"ladder",label:"Equal TP allocation · original SL",description:"Equal risk split across all targets; remaining size retains original SL."},{value:"fixed2",label:"Entire position at 2R",description:"Entire position exits at TP2; TP1 is tracked but is not a partial exit."},{value:"fixed3",label:"Entire position at 3R",description:"Entire position exits at TP3; earlier target touches do not take profit."},{value:"fixed4",label:"Entire position at 4R",description:"Entire position exits at TP4; earlier target touches do not take profit."},{value:"be1",label:"Partial exits + break-even after TP1",description:"Equal risk allocation; remaining size moves to entry after the TP1 candle closes."}];
const modelLabel=(key?:string)=>MODELS.find(x=>x.value===key)?.label||key||"—";
const managementLabel=(key?:string)=>MANAGEMENTS.find(x=>x.value===key)?.label||key||"—";
const money=(n:number)=>n.toLocaleString("en-US",{style:"currency",currency:"USD",maximumFractionDigits:2});
const time=(x:number|null|undefined)=>x!=null?new Date(x*1000).toLocaleString():"—";
const highestTP=(s:Signal)=>s.hits.reduce((n,h)=>Math.max(n,h.tp),0);
const outcome=(s:Signal)=>signalStatus(s)+(highestTP(s)?" · TP1"+(highestTP(s)>1?"–TP"+highestTP(s):"")+" reached":"");
const achieved=(s:Signal)=>highestTP(s)?`TP${highestTP(s)} · 1:${highestTP(s)}`:s.filled_at!==null?"No TP":"Not filled";
const signedR=(n:number|null)=>n==null?"—":(n>0?"+":"")+Number(n.toFixed(3))+"R";
class PositionOverlay implements ISeriesPrimitive<Time>{
  constructor(private series:ISeriesApi<"Candlestick">,private chart:ReturnType<typeof createChart>,private signal:Signal){}
  private view:IPrimitivePaneView={renderer:()=>({draw:(target:Parameters<IPrimitivePaneRenderer["draw"]>[0])=>{
    const {signal,series,chart}=this;
    if(signal.filled_at===null)return;
    const x1=chart.timeScale().timeToCoordinate(signal.filled_at as UTCTimestamp);
    const seconds=signal.execution_seconds||900;
    const last=signal.closed_at?signal.closed_at-seconds:signal.last_checked-seconds;
    const x2=chart.timeScale().timeToCoordinate(last as UTCTimestamp);
    const y=series.priceToCoordinate(signal.plan.entry),stop=series.priceToCoordinate(signal.plan.stop_loss),tp=series.priceToCoordinate(signal.plan.targets.at(-1)!.price);
    if(x1===null||x2===null||y===null||stop===null||tp===null)return;
    target.useMediaCoordinateSpace(({context:ctx,mediaSize})=>{
      const x=Math.max(0,Math.min(x1,x2)),w=Math.max(6,Math.min(mediaSize.width,Math.max(x1,x2)+4)-x);
      for(const [end,color] of [[stop,"rgba(240,122,132,.24)"],[tp,"rgba(53,198,154,.20)"]] as const){
        const top=Math.max(0,Math.min(y,end)),bottom=Math.min(mediaSize.height,Math.max(y,end));
        if(bottom>top){ctx.fillStyle=color;ctx.fillRect(x,top,w,bottom-top);}
      }
      ctx.font="bold 12px system-ui";ctx.fillStyle="#cad9e5";ctx.fillText(outcome(signal),Math.max(4,x+5),Math.max(14,Math.min(mediaSize.height-6,y-7)));
    });
  }}),zOrder:()=>"normal"};
  paneViews(){return [this.view];}
  attached(_p:SeriesAttachedParameter<Time>){}
}
export function ReplayChart({candles,signal,fitLevels=true}:{candles:Candle[];signal:Signal;fitLevels?:boolean}){
  const host=useRef<HTMLDivElement>(null);
  useEffect(()=>{
    if(!host.current||!candles.length)return;
    const chart=createChart(host.current,{autoSize:true,layout:{background:{type:ColorType.Solid,color:"#101820"},textColor:"#9aaaba",attributionLogo:true},grid:{vertLines:{color:"#202a35"},horzLines:{color:"#202a35"}},timeScale:{timeVisible:true,secondsVisible:false}});
    const series=chart.addSeries(CandlestickSeries,{upColor:"#2fbe97",downColor:"#ee747e",borderVisible:false,wickUpColor:"#2fbe97",wickDownColor:"#ee747e",priceFormat:{type:"price",precision:6,minMove:.000001}});
    series.setData(candles.map(c=>({...c,time:c.time as UTCTimestamp})));
    const p=signal.plan, buy=signal.side==="buy";
    const markerTimes=new Set(candles.map(c=>c.time));
    const marks:SeriesMarker<UTCTimestamp>[]=[];
    function mark(t:number,text:string,color:string,shape:"arrowUp"|"arrowDown"|"circle"|"square",opposite=false,size=1.2){
      if(markerTimes.has(t))marks.push({time:t as UTCTimestamp,position:(buy!==opposite)?"belowBar":"aboveBar",shape,color,text,size});
    }
    const seconds=signal.execution_seconds||900;
    if(p.confirmation?.sweep_at!=null){const stamp=p.confirmation.sweep_at;mark(stamp,"SWEEP","#edb865","circle");}
    if(p.confirmation?.swept_level!=null)series.createPriceLine({title:"SWEPT LIQ",price:p.confirmation.swept_level,color:"#edb865",lineWidth:1,lineStyle:LineStyle.Dotted,axisLabelVisible:true});
    mark(signal.ready_at-seconds,seconds===300?"M5 SHIFT · READY":"READY","#edb865","square",true,1.05);
    if(signal.filled_at!==null)mark(signal.filled_at,buy?"BUY ENTRY":"SELL ENTRY",buy?"#35c69a":"#f07a84",buy?"arrowUp":"arrowDown",false,1.7);
    for(const hit of signal.hits)mark(hit.at,"TP"+hit.tp+" ✓","#35c69a","circle");
    if(signal.closed_at!==null)mark(signal.closed_at-seconds,signalStatus(signal),signal.state==="loss"?"#f07a84":"#b2c5d2","square");
    createSeriesMarkers(series,marks.sort((a,b)=>Number(a.time)-Number(b.time)));
    for(const [name,price,color] of [["ENTRY",p.entry,"#61bceb"],["SL",p.stop_loss,"#ed7480"],...p.targets.map((t,i)=>["TP"+(i+1)+" · "+(i+1)+"R",t.price,"#39cfa0"]),...(p.objective?[["TARGET LIQ",p.objective.price,"#a79ad5"]]:[])] as [string,number,string][])series.createPriceLine({title:name,price,color,lineWidth:1,lineStyle:LineStyle.Solid,axisLabelVisible:true});
    if(fitLevels){
      const values=[p.entry,p.stop_loss,...p.targets.map(t=>t.price),...(p.objective?[p.objective.price]:[])];
      series.applyOptions({autoscaleInfoProvider:((original)=>{
        const base=original();if(!base?.priceRange)return base;
        return {...base,priceRange:{minValue:Math.min(base.priceRange.minValue,...values),maxValue:Math.max(base.priceRange.maxValue,...values)}};
      }) as AutoscaleInfoProvider});
    }
    series.attachPrimitive(new PositionOverlay(series,chart,signal));
    const from=Math.max(candles[0].time,signal.ready_at-20*seconds),to=Math.min(candles.at(-1)!.time,(signal.closed_at||signal.last_checked)+20*seconds);
    chart.timeScale().setVisibleRange({from:from as UTCTimestamp,to:to as UTCTimestamp});
    return()=>chart.remove();
  },[candles,signal,fitLevels]);
  return <div className="replay-chart" ref={host}/>;
}
type BacktestProps={api:string;market:string;code:string;setCode:(v:string)=>void;visionModel?:"vision2"|"vision21";onViewTrade?:(symbol:string,id:string,model:"vision2"|"vision21")=>void};
export function BacktestPanel(props:BacktestProps){
  const [mode,setMode]=useState(props.visionModel?"paper":"history");
  return <><div className="detail-content"><div className="plan-switch"><button className={mode==="paper"?"selected":""} onClick={()=>setMode("paper")}>Recorded AI paper trades</button><button className={mode==="history"?"selected":""} onClick={()=>setMode("history")}>Historical replay</button></div></div>{mode==="paper"?<PaperPerformancePanel api={props.api} market={props.market} initialModel={props.visionModel||"vision2"} onViewTrade={props.onViewTrade}/>:<HistoricalBacktestPanel {...props}/>}</>;
}
function HistoricalBacktestPanel({api,market,code,setCode,visionModel}:BacktestProps){
  const [days,setDays]=useState(30),[result,setResult]=useState<Result>({status:"idle"}),[running,setRunning]=useState(false),[selected,setSelected]=useState<string|null>(null),[refresh,setRefresh]=useState(0);
  const [balance,setBalance]=useState("200"),[risk,setRisk]=useState("5"),[auditScope,setAuditScope]=useState<"all"|"market">("all");
  const [model,setModel]=useState(visionModel==="vision21"?"vision-v21-replay":visionModel==="vision2"?"vision-v2-rule-replay":"liquidity-v42"),[management,setManagement]=useState("ladder"),[windowIndex,setWindowIndex]=useState(0),[showUnfilled,setShowUnfilled]=useState(false);
  const ruleReplay=model==="vision-v21-replay"||model==="vision-v2-rule-replay";
  const chartRef=useRef<HTMLDivElement>(null);
  const url=api+"/api/backtest?symbol="+encodeURIComponent(market)+"&days="+days+"&model="+model+"&management="+management+"&offset="+((days===7||days===30)?windowIndex*days:0);
  useEffect(()=>{
    setSelected(null);setResult({status:"idle"});
    const c=new AbortController();let timer:ReturnType<typeof setTimeout>;
    async function poll(){
      try{
        const r=await fetch(url,{signal:c.signal,cache:"no-store"});
        if(!r.ok)throw new Error("Could not load the backtest. Try again.");
        const value:Result=await r.json();if(c.signal.aborted)return;setResult(value);
        if(value.status==="running")timer=setTimeout(poll,2500);
      }catch(e){if(!c.signal.aborted)setResult({status:"error",message:String(e)});}
    }
    void poll();return()=>{c.abort();clearTimeout(timer);};
  },[url,refresh]);
  async function run(){
    setRunning(true);setResult({status:"running",message:"Starting replay…"});
    try{
      const r=await fetch(url,{method:"POST",headers:{"X-Analysis-Code":code}}),value=await r.json();
      if(!r.ok)throw new Error(value.detail||"Replay failed");
      setResult(value);if(value.status==="running"||value.status==="complete")setRefresh(x=>x+1);
    }catch(e){setResult({status:"error",message:e instanceof Error?e.message:String(e)});}
    finally{setRunning(false);}
  }
  const complete=result.status==="complete"&&Boolean(result.summary);
  const trades=useMemo(()=>complete?result.trades||[]:[],[complete,result.trades]),summary=complete?result.summary:undefined;
  const filled=useMemo(()=>trades.filter(t=>t.filled_at!==null),[trades]);
  const displayed=showUnfilled?trades:filled;
  const chosen=displayed.find(s=>s.id===selected)||filled[0]||displayed[0];
  const chartCandles=useMemo(()=>{
    if(!chosen||!result.candles?.length)return [];
    const sec=chosen.execution_seconds||900;
    // Only paint the chosen position and its context, not all 90 days at once.
    const first=Math.min(chosen.ready_at-30*sec,(chosen.plan.confirmation?.sweep_at??chosen.ready_at)-10*sec);
    const last=(chosen.closed_at||chosen.last_checked)+30*sec;
    return result.candles.filter(c=>c.time>=first&&c.time<=last);
  },[chosen,result.candles]);
  const audited=audit.windows.find(w=>w.days===days);
  const auditRows=audited?(auditScope==="market"?audited.per_market.filter(r=>r.symbol===market):audited.summary):[];
  const valid=balance.trim()!==""&&Number(balance)>0&&Number.isFinite(Number(balance))&&risk.trim()!==""&&Number.isFinite(Number(risk))&&Number(risk)>=0&&Number(risk)<=100;
  const simulation=useMemo(()=>valid&&complete?accountLedger(trades,Number(balance),Number(risk)):null,[valid,complete,trades,balance,risk]);
  const initialRisk=valid?Number(balance)*Number(risk)/100:null;
  const locked=running||result.status==="running";
  function selectTrade(id:string){setSelected(id);requestAnimationFrame(()=>chartRef.current?.scrollIntoView({behavior:"smooth",block:"start"}));}
  return <div className="detail-content backtest-panel">
    <div className="backtest-title"><h3>Account backtest · {market}</h3><small className="muted">Historical paper simulation using the selected deterministic strategy. No OpenAI requests are used.</small></div>
    <div className="backtest-calculator simple-calculator">
      <div className="calc-setup"><h3>Account settings</h3><div className="calc-inputs">
        <label>Starting balance (USD)<input type="number" min="1" step="any" value={balance} onChange={e=>setBalance(e.target.value)}/></label>
        <label>Risk per trade (%)<input type="number" min="0" max="100" step=".5" value={risk} onChange={e=>setRisk(e.target.value)}/></label>
        <label>First trade risk <output>{initialRisk===null?"—":money(initialRisk)}</output></label>
      </div><div className="period-control"><small>History period</small><div className="plan-switch">{(ruleReplay?[7,30,60,90,180,365]:[7,30,60,90]).map(d=><button type="button" key={d} className={d===days?"selected":""} disabled={locked} onClick={()=>{setDays(d);setWindowIndex(0)}}>{d===365?"1 year":d+" days"}</button>)}</div></div>
      <label className="strategy-field">Backtest strategy<select disabled={locked} value={model} onChange={e=>{const value=e.target.value;setModel(value);if(value.startsWith("vision-"))setManagement("ladder");else if(days>90)setDays(90);setWindowIndex(0)}}>{MODELS.map(x=><option key={x.value} value={x.value}>{x.label}</option>)}</select></label>
      {ruleReplay&&<small className="amber">Rule-only replay: uses historical completed candles and simulated next-open fills, not live quote execution or past OpenAI judgments. A year may take time and depends on available Deriv history.</small>}
      <div className="run-backtest-row"><label>Private analysis code<input type="password" autoComplete="off" value={code} onChange={e=>setCode(e.target.value)} placeholder="Access code"/></label><button className="refresh run-backtest" disabled={locked||!valid} onClick={()=>void run()}>{locked?"Backtesting…":"Run backtest"}</button></div>
      {!valid&&<small className="red">Enter a positive balance and a risk percentage from 0 to 100.</small>}
      <details className="backtest-advanced"><summary>Exit policy &amp; historical window</summary><div className="backtest-controls">
        <label>Exit management<select disabled={locked||ruleReplay} value={management} onChange={e=>setManagement(e.target.value)}>{MANAGEMENTS.map(x=><option key={x.value} value={x.value}>{x.label}</option>)}</select></label>
        {(days===7||days===30)&&<label>Window<select disabled={locked} value={windowIndex} onChange={e=>setWindowIndex(Number(e.target.value))}><option value={0}>Most recent</option><option value={1}>Preceding period</option><option value={2}>Third (older) period</option></select></label>}
      </div><small className="muted">{MANAGEMENTS.find(x=>x.value===management)?.description}</small></details>
      </div>
      <div className="calc-result backtest-balance"><small>Simulated ending balance</small><strong>{simulation?money(simulation.equity):"—"}</strong><div className="calc-pnl"><small>Net profit / loss</small><b className={simulation&&simulation.profit>0?"green":simulation&&simulation.profit<0?"red":"muted"}>{simulation?(simulation.profit>0?"+":"")+money(simulation.profit):"—"}</b></div><small>Account return · {simulation?(simulation.profit/Number(balance)*100).toFixed(2)+"%":"—"}</small><small>Closed-trade drawdown · {simulation?simulation.maxDrawdown.toFixed(2)+"%":"—"}</small><small>{complete?simulation?.closed+" closed trades":"Run a backtest to calculate results."}</small></div>
    </div>
    {result.message&&<div className={result.status==="error"?"backtest-message red":"backtest-message muted"} role="status">{result.message}{locked&&result.progress!=null&&<progress aria-label="Backtest progress" value={result.progress} max={100}/>}</div>}
    {summary&&<>
      <div className="backtest-result-header"><h3>{days}-day results · {market}</h3><small className="muted">{time(result.start)} – {time(result.end)} · {modelLabel(result.method)} · {managementLabel(result.management)} · closed {result.execution_frame||"M15"} candles</small></div>
      {result.coverage&&Object.keys(result.coverage.missing_by_frame).length>0&&<div className="research-notice"><b>Historical data coverage · {((result.coverage.available_execution_bars/result.coverage.expected_execution_bars)*100).toFixed(2)}% of execution candles available</b><small>Remaining provider gaps: {Object.entries(result.coverage.missing_by_frame).map(([f,n])=>f+": "+n).join(" · ")} (includes warm-up). {result.coverage.skipped_evaluation_bars} evaluation candles skipped until fresh contiguous history returned; {result.coverage.unresolved} setup outcomes unresolved. No missing prices or outcomes invented.</small></div>}
      <div className="backtest-stats">{[["Trades entered",summary.filled],["Wins",summary.wins],["Losses",summary.losses],["Win rate",summary.win_rate==null?"—":summary.win_rate+"%"],["Break even",summary.breakeven],["Open / pending",summary.open],["Unresolved",result.coverage?.unresolved??trades.filter(t=>t.state==="unresolved").length],["TP1 reached",summary.tp1_touched??"—"],["TP2 reached",summary.tp2_touched??"—"],["TP3 reached",summary.tp3_touched??"—"],["Total realized R",signedR(summary.total_r)]].map(([label,value])=><div key={label}><small>{label}</small><strong className={label==="Wins"?"green":label==="Losses"?"red":""}>{value}</strong></div>)}</div>
      {chosen&&chartCandles.length>0&&<div ref={chartRef} className="backtest-trade-chart"><div className="replay-title"><h3>{chosen.side.toUpperCase()} · {outcome(chosen)}</h3><span>{time(chosen.filled_at??chosen.ready_at)} · {signedR(chosen.net_r)}</span></div><ReplayChart candles={chartCandles} signal={chosen}/><div className="selected-trade-levels"><span>Entry <b>{priceText(chosen.plan.entry)}</b></span><span>SL <b className="red">{priceText(chosen.plan.stop_loss)}</b></span><span>Highest target <b className="green">{achieved(chosen)}</b></span><span>Realized <b className={chosen.net_r!=null&&chosen.net_r<0?"red":"green"}>{signedR(chosen.net_r)}</b></span><span>P/L <b>{simulation?.rows[chosen.id]?money(simulation.rows[chosen.id].pnl):"—"}</b></span></div></div>}
      <div className="backtest-trade-heading"><h3>Trade history · {displayed.length}</h3><label><input type="checkbox" checked={showUnfilled} onChange={e=>setShowUnfilled(e.target.checked)}/> Include unfilled setups</label></div>
      {displayed.length?<div className="table-wrap"><table className="backtest-trade-table"><thead><tr><th>Entry time</th><th>Side</th><th>Entry</th><th>SL</th><th>Result</th><th>Highest TP</th><th>Realized R</th><th>Risk (USD)</th><th>P/L (USD)</th><th>Balance</th><th>Chart</th></tr></thead><tbody>{[...displayed].reverse().map(t=>{const row=simulation?.rows[t.id];return <tr key={t.id} className={chosen?.id===t.id?"selected-trade":""}><td>{time(t.filled_at??t.ready_at)}</td><td className={t.side==="buy"?"green":"red"}>{t.side.toUpperCase()}</td><td>{priceText(t.plan.entry)}</td><td>{priceText(t.plan.stop_loss)}</td><td className={t.state==="win"?"green":t.state==="loss"?"red":"muted"}>{signalStatus(t)}</td><td className={highestTP(t)?"green":"muted"}>{achieved(t)}</td><td className={t.net_r!=null&&t.net_r>0?"green":t.net_r!=null&&t.net_r<0?"red":"muted"}>{signedR(t.net_r)}</td><td>{row?money(row.risk):"—"}</td><td className={row&&row.pnl>0?"green":row&&row.pnl<0?"red":"muted"}>{row?(row.pnl>0?"+":"")+money(row.pnl):"—"}</td><td>{row?money(row.after):"—"}</td><td><button className="refresh" onClick={()=>selectTrade(t.id)}>View chart</button></td></tr>})}</tbody></table></div>:<p className="muted">{trades.length?"No setups filled in this period. Enable unfilled setups to inspect the watches.":"No qualifying setups in this period. No performance estimate available."}</p>}
      <small className="muted">Highest TP shows the furthest target touched (1:2, 1:3, etc.); realized R includes partial exits and any remaining stop. Risk compounds on closed trades. Unfilled and open trades are excluded from realized P/L and win rate. Before spread, fees, slippage, margin and lot-size constraints. Historical deterministic simulation, not an AI V1/V2 performance claim.</small>
    </>}
    {!ruleReplay&&<details className="backtest-advanced research-notice"><summary>Optional research audits &amp; model comparisons</summary>
    {audited&&<details className="research-notice"><summary><b>Historical audit · {audited.markets.length} markets · {audited.days} days</b></summary>
      <small>{time(audited.start)} – {time(audited.end)} · fixed historical snapshot, separate from the selected replay.</small><div className="plan-switch"><button className={auditScope==="all"?"selected":""} onClick={()=>setAuditScope("all")}>All {audited.markets.length} markets</button><button className={auditScope==="market"?"selected":""} onClick={()=>setAuditScope("market")}>{market}</button></div>
      <div className="table-wrap"><table><thead><tr><th>Strategy</th><th>Exit policy</th><th>Closed</th><th>Wins</th><th>Win rate</th><th>Net R</th></tr></thead><tbody>{auditRows.map(r=><tr key={r.model+":"+r.management}><td>{modelLabel(r.model)}</td><td>{managementLabel(r.management)}</td><td>{r.closed}</td><td>{r.wins}</td><td>{r.win_rate==null?"—":r.win_rate+"%"}</td><td className={r.total_r>0?"green":r.total_r<0?"red":"muted"}>{r.total_r.toFixed(2)}R</td></tr>)}</tbody></table></div>
      <small>{audit.note} One hypothetical setup per market; this is not an account-equity curve. No orders placed.</small>
    </details>}
    <details className="research-notice"><summary><b>Separate earlier week · V4.1 vs V4.2</b></summary><small>{time(audit.earlier_week.start)} – {time(audit.earlier_week.end)} · non-overlapping with main 30-day sample · 13 markets</small><div className="table-wrap"><table><thead><tr><th>Strategy</th><th>Exit policy</th><th>Closed</th><th>Wins</th><th>Win rate</th><th>Net R</th></tr></thead><tbody>{(auditScope==="market"?audit.earlier_week.per_market.filter(r=>r.symbol===market):audit.earlier_week.summary).map(r=><tr key={r.model+":"+r.management}><td>{modelLabel(r.model)}</td><td>{managementLabel(r.management)}</td><td>{r.closed}</td><td>{r.wins}</td><td>{r.win_rate==null?"—":r.win_rate+"%"}</td><td className={r.total_r>0?"green":r.total_r<0?"red":"muted"}>{r.total_r.toFixed(2)}R</td></tr>)}</tbody></table></div><small>Separate unseen week at the time the V4.2 rules were selected; very small sample, before trading costs.</small></details>
    {!!result.comparison?.length&&<div className="table-wrap research-comparison"><h3>Same-window comparisons</h3><table><thead><tr><th>Model</th><th>Exit policy</th><th>Closed</th><th>Win rate</th><th>Net R</th><th>R / trade</th><th>Drawdown R</th></tr></thead><tbody>{result.comparison.map(c=><tr key={c.model+":"+c.management}><td>{modelLabel(c.model)}</td><td>{managementLabel(c.management)}</td><td>{c.closed}</td><td>{c.win_rate==null?"—":c.win_rate+"%"}</td><td className={c.total_r>0?"green":c.total_r<0?"red":"muted"}>{c.total_r}R</td><td>{c.expectancy_r??"—"}</td><td>{c.max_drawdown_r??"—"}</td></tr>)}</tbody></table><small className="muted">Run another policy on this market and window to add its results. No automatic promotion based on these comparisons.</small></div>}
    </details>}
  </div>;
}
