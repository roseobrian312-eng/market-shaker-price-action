"use client";
import {useEffect,useRef,useState} from "react";
import {createChart,createSeriesMarkers,CandlestickSeries,ColorType,LineStyle,type AutoscaleInfoProvider,type UTCTimestamp,type ISeriesPrimitive,type IPrimitivePaneView,type IPrimitivePaneRenderer,type SeriesAttachedParameter,type ISeriesApi,type Time,type SeriesMarker} from "lightweight-charts";
import {priceText,signalStatus,simulate,type Signal} from "./signals";
import audit from "./v4-audit.json";
type Candle={time:number;open:number;high:number;low:number;close:number};
type Summary={signals:number;filled:number;closed:number;wins:number;losses:number;breakeven:number;win_rate:number|null;unfilled:number;open:number;total_r:number;expectancy_r?:number|null;max_drawdown_r?:number;profit_factor?:number|null;tp1_touched?:number;tp2_touched?:number;tp3_touched?:number};
type Result={execution_frame?:string;status:string;message?:string;symbol?:string;start?:number;end?:number;method?:string;management?:string;trades?:Signal[];candles?:Candle[];summary?:Summary;comparison?:(Summary&{model:string;management:string})[]};
const MODELS=[{value:"liquidity-v42",label:"V4.2 · M15/M30 internal sweep, M5 retest"},{value:"liquidity-v42-a",label:"V4.2-A · expanded M5 sweep (audit only)"},{value:"liquidity-v41",label:"V4.1 · selective liquidity, M5 retest"},{value:"apa-r-v1",label:"V1 · original baseline"},{value:"apa-structure-v2",label:"V2 · structure confirmation (test)"},{value:"price-action-v3",label:"V3 · advanced price action (paper)"},{value:"liquidity-v4-a",label:"V4-A · M5 shift, next open"},{value:"liquidity-v4-b",label:"V4-B · M5 shift, retest"},{value:"liquidity-v4-c",label:"V4-C · M5 imbalance retest"},{value:"liquidity-v4-d",label:"V4-D · M5 shift + M1 retest rejection"}];
const MANAGEMENTS=[{value:"ladder",label:"Equal TP allocation · original SL",description:"Equal risk split across all targets; remaining size retains original SL."},{value:"fixed2",label:"Entire position at 2R",description:"Entire position exits at TP2; TP1 is tracked but is not a partial exit."},{value:"fixed3",label:"Entire position at 3R",description:"Entire position exits at TP3; earlier target touches do not take profit."},{value:"fixed4",label:"Entire position at 4R",description:"Entire position exits at TP4; earlier target touches do not take profit."},{value:"be1",label:"Partial exits + break-even after TP1",description:"Equal risk allocation; remaining size moves to entry after the TP1 candle closes."}];
const modelLabel=(key?:string)=>MODELS.find(x=>x.value===key)?.label||key||"—";
const managementLabel=(key?:string)=>MANAGEMENTS.find(x=>x.value===key)?.label||key||"—";
const money=(n:number)=>n.toLocaleString("en-US",{style:"currency",currency:"USD",maximumFractionDigits:2});
const time=(x:number|null|undefined)=>x!=null?new Date(x*1000).toLocaleString():"—";
const outcome=(s:Signal)=>signalStatus(s)+(s.hits.length?" · TP1"+(s.hits.length>1?"–TP"+s.hits.length:"")+" reached":"");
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
export function BacktestPanel({api,market,code,setCode}:{api:string;market:string;code:string;setCode:(v:string)=>void}){
  const [days,setDays]=useState(7),[result,setResult]=useState<Result>({status:"idle"}),[running,setRunning]=useState(false),[selected,setSelected]=useState<string|null>(null),[refresh,setRefresh]=useState(0);
  const [balance,setBalance]=useState("200"),[risk,setRisk]=useState("5"),[auditScope,setAuditScope]=useState<"all"|"market">("all");
  const [model,setModel]=useState("liquidity-v42"),[management,setManagement]=useState("ladder"),[windowIndex,setWindowIndex]=useState(0);
  const url=api+"/api/backtest?symbol="+encodeURIComponent(market)+"&days="+days+"&model="+model+"&management="+management+"&offset="+(windowIndex*days);
  useEffect(()=>{
    setSelected(null);setResult({status:"idle"});
    const c=new AbortController();let timer:ReturnType<typeof setTimeout>;
    async function poll(){
      try{const r=await fetch(url,{signal:c.signal,cache:"no-store"});if(!r.ok)throw new Error("Replay request failed");const value:Result=await r.json();if(c.signal.aborted)return;setResult(value);if(value.status==="running")timer=setTimeout(poll,2000);}
      catch(e){if(!c.signal.aborted)setResult({status:"error",message:String(e)});}
    }
    void poll();return()=>{c.abort();clearTimeout(timer);};
  },[url,refresh]);
  async function run(){
    setRunning(true);setResult({status:"running",message:"Starting replay…"});
    try{
      const r=await fetch(url,{method:"POST",headers:{"X-Analysis-Code":code}}),value=await r.json();
      if(!r.ok)throw new Error(value.detail||"Replay failed");setResult(value);if(value.status==="running"||value.status==="complete")setRefresh(x=>x+1);
    }catch(e){setResult({status:"error",message:e instanceof Error?e.message:String(e)});}
    finally{setRunning(false);}
  }
  const trades=result.trades||[],summary=result.summary;
  const chosen=trades.find(s=>s.id===selected)||trades.find(t=>t.filled_at!==null)||trades[0];
  const audited=audit.windows.find(w=>w.days===days);
  const auditRows=audited?(auditScope==="market"?audited.per_market.filter(r=>r.symbol===market):audited.summary):[];
  const valid=balance.trim()!==""&&Number(balance)>0&&Number.isFinite(Number(balance))&&risk.trim()!==""&&Number(risk)>=0&&Number(risk)<=100;
  const simulation=valid?simulate(trades,Number(balance),Number(risk)):null;
  return <div className="detail-content backtest-panel">
    <div className="backtest-controls"><div><h3>APA historical replay · {market}</h3><small className="muted">Compare V4.2 against previous models and exit policies.</small></div><label>Strategy<select disabled={running} value={model} onChange={e=>setModel(e.target.value)}>{MODELS.map(x=><option key={x.value} value={x.value}>{x.label}</option>)}</select></label><label>Exit management<select disabled={running} value={management} onChange={e=>setManagement(e.target.value)}>{MANAGEMENTS.map(x=><option key={x.value} value={x.value}>{x.label}</option>)}</select></label><label>Period<select disabled={running} value={days} onChange={e=>setDays(Number(e.target.value))}><option value={7}>7 days</option><option value={30}>30 days</option></select></label><label>Window<select disabled={running} value={windowIndex} onChange={e=>setWindowIndex(Number(e.target.value))}><option value={0}>Most recent</option><option value={1}>Preceding period</option><option value={2}>Third (older) period</option></select></label><label>Private analysis code<input type="password" value={code} onChange={e=>setCode(e.target.value)} placeholder="Access code"/></label><button className="refresh" disabled={running||result.status==="running"} onClick={()=>void run()}>{result.status==="running"?"Replaying…":"Run backtest"}</button></div>
    <div className="research-notice"><b>{model==="liquidity-v42-a"?"V4.2-A expanded M5 pool checklist":model==="liquidity-v42"?"V4.2 internal liquidity checklist":model==="liquidity-v41"?"V4.1 selective liquidity checklist":model.startsWith("liquidity-v4")?"V4 liquidity-first checklist":model==="price-action-v3"?"V3 confirmation checklist":model==="apa-structure-v2"?"V2 confirmation checklist":"V1 baseline"}</b><small>{model==="liquidity-v42-a"?"Expanded variant: also accepts M5 local sweep pools. Same confirmation and retest lifecycle; audit-only because performance was weaker.":model==="liquidity-v42"?"Intact H4 protected direction · D1/H1 context · significant M30/M15 internal or strong higher-frame sweep · closed M5 shift within 2 hours · first retest within 1 hour · 2R minimum to strong H1/H4/D1 target. Expanded paper hypothesis, not validated.":model==="liquidity-v41"?"H4 direction, D1 context, H1 agreement on counter-D1 setups · strong confirmed sweep pool · M5 reclaim and closed shift · first retest within six M5 candles · nearest strong H1/H4/D1 target in direction, minimum 2R. Independent paper hypothesis.":model.startsWith("liquidity-v4")?"Confirmed D1/H4/H1/M30 liquidity pool → first breach and M5 reclaim → closed M5 internal shift. "+modelLabel(model)+". Sweep extreme stop, at least 2R to opposing liquidity. M1 variant uses closed M1 retest rejection. Experimental paper rules.":model==="price-action-v3"?"Protected H4 swing · Daily context · H1/M30 break retest OR liquidity sweep and M15 internal break · closed M15 confirmation · breakout retest enters next open; sweep confirmation waits up to 2h for retest · stop beyond sweep extreme · at least 2R before opposing structure. Independent, unvalidated research rules.":model==="apa-structure-v2"?"D1 + H4 + H1 alignment · closed M30 reaction at specific APA anchor · closed M15 displacement · retest of broken level · stop beyond reaction extreme · at least 2R structural target. Public-methodology interpretation; not verified LowKeyFX rules.":"Original body-zone retest and structural stop; comparison benchmark, not a validated trading system."}</small><small>{MANAGEMENTS.find(x=>x.value===management)?.description}</small></div>
    {audited&&<details className="research-notice" open><summary><b>Historical audit · {audited.markets.length} markets · {audited.days} days</b></summary>
      <small>{time(audited.start)} – {time(audited.end)} · fixed historical snapshot, separate from the selected replay.</small><div className="plan-switch"><button className={auditScope==="all"?"selected":""} onClick={()=>setAuditScope("all")}>All {audited.markets.length} markets</button><button className={auditScope==="market"?"selected":""} onClick={()=>setAuditScope("market")}>{market}</button></div>
      <div className="table-wrap"><table><thead><tr><th>Strategy</th><th>Exit policy</th><th>Closed</th><th>Wins</th><th>Win rate</th><th>Net R</th></tr></thead><tbody>{auditRows.map(r=><tr key={r.model+":"+r.management}><td>{modelLabel(r.model)}</td><td>{managementLabel(r.management)}</td><td>{r.closed}</td><td>{r.wins}</td><td>{r.win_rate==null?"—":r.win_rate+"%"}</td><td className={r.total_r>0?"green":r.total_r<0?"red":"muted"}>{r.total_r.toFixed(2)}R</td></tr>)}</tbody></table></div>
      <small>{audit.note} One hypothetical setup per market; this is not an account-equity curve. No orders placed.</small>
    </details>}
    <details className="research-notice"><summary><b>Separate earlier week · V4.1 vs V4.2</b></summary><small>{time(audit.earlier_week.start)} – {time(audit.earlier_week.end)} · non-overlapping with main 30-day sample · 13 markets</small><div className="table-wrap"><table><thead><tr><th>Strategy</th><th>Exit policy</th><th>Closed</th><th>Wins</th><th>Win rate</th><th>Net R</th></tr></thead><tbody>{(auditScope==="market"?audit.earlier_week.per_market.filter(r=>r.symbol===market):audit.earlier_week.summary).map(r=><tr key={r.model+":"+r.management}><td>{modelLabel(r.model)}</td><td>{managementLabel(r.management)}</td><td>{r.closed}</td><td>{r.wins}</td><td>{r.win_rate==null?"—":r.win_rate+"%"}</td><td className={r.total_r>0?"green":r.total_r<0?"red":"muted"}>{r.total_r.toFixed(2)}R</td></tr>)}</tbody></table></div><small>Separate unseen week at the time the V4.2 rules were selected; very small sample, before trading costs.</small></details>
    {result.message&&<p className={result.status==="error"?"red":"muted"} role="status">{result.message}</p>}
    {!!result.comparison?.length&&<div className="table-wrap research-comparison"><h3>Same-window comparisons</h3><table><thead><tr><th>Model</th><th>Exit policy</th><th>Closed</th><th>Win rate</th><th>Net R</th><th>R / trade</th><th>Drawdown R</th></tr></thead><tbody>{result.comparison.map(c=><tr key={c.model+":"+c.management}><td>{modelLabel(c.model)}</td><td>{managementLabel(c.management)}</td><td>{c.closed}</td><td>{c.win_rate==null?"—":c.win_rate+"%"}</td><td className={c.total_r>0?"green":c.total_r<0?"red":"muted"}>{c.total_r}R</td><td>{c.expectancy_r??"—"}</td><td>{c.max_drawdown_r??"—"}</td></tr>)}</tbody></table><small className="muted">Run another policy on this market and window to add its results. No automatic promotion based on these comparisons.</small></div>}
    {summary&&result.status==="complete"&&<>
      <small className="muted">{time(result.start)} – {time(result.end)} · {modelLabel(result.method)} · {managementLabel(result.management)} · closed {result.execution_frame||"M15"} candles</small>
      <div className="backtest-stats">{[["Signals",summary.signals],["Filled",summary.filled],["Wins",summary.wins],["Losses",summary.losses],["Break even",summary.breakeven],["Win rate",summary.win_rate==null?"—":summary.win_rate+"%"],["Open / pending",summary.open],["TP1 touched",summary.tp1_touched??"—"],["TP2 touched",summary.tp2_touched??"—"],["TP3 touched",summary.tp3_touched??"—"],["Total realized R",summary.total_r+"R"],["R per trade",summary.expectancy_r??"—"],["Drawdown (R)",summary.max_drawdown_r??"—"]].map(([label,value])=><div key={label}><small>{label}</small><strong>{value}</strong></div>)}</div>
      <div className="backtest-calculator"><div><h3>Hypothetical account calculator</h3><div className="calc-inputs"><label>Starting balance (USD)<input type="number" min="1" value={balance} onChange={e=>setBalance(e.target.value)}/></label><label>Risk per setup (%)<input type="number" min="0" max="100" step=".5" value={risk} onChange={e=>setRisk(e.target.value)}/></label></div></div>
      <div className="calc-result"><small>Ending balance</small><strong>{simulation?money(simulation.equity):"—"}</strong><small>Net P/L · {simulation?money(simulation.profit):"—"}</small><small>Closed-trade drawdown · {simulation?simulation.maxDrawdown.toFixed(2)+"%":"—"}</small></div></div>
      <small className="muted">{MANAGEMENTS.find(x=>x.value===result.management)?.description||"Equal risk allocation across all targets."} Risk compounds on closed setups; one open setup per market. Stops take priority in an ambiguous candle, and no target credit on the entry candle. Actual next-open fills recalculate R before the candle is evaluated. No spreads, fees, slippage, minimum lot sizes, margin or open P/L modeled. Unfilled and unresolved outcomes excluded from win rate. Historical simulation, not an expected return.</small>
      {chosen&&result.candles&&<><div className="replay-title"><h3>{chosen.side.toUpperCase()} · {outcome(chosen)}</h3><span>{time(chosen.filled_at??chosen.ready_at)} · {chosen.net_r===null?"Unclosed":chosen.net_r+"R"}</span></div><ReplayChart candles={result.candles} signal={chosen}/></>}
      {trades.length?<div className="table-wrap"><table><thead><tr><th>Confirmed</th><th>Side</th><th>Entry</th><th>SL</th><th>Outcome</th><th>Realized R</th><th>Chart</th></tr></thead><tbody>{[...trades].reverse().map(t=><tr key={t.id}><td>{time(t.ready_at)}</td><td className={t.side==="buy"?"green":"red"}>{t.side.toUpperCase()}</td><td>{priceText(t.plan.entry)}</td><td>{priceText(t.plan.stop_loss)}</td><td className={t.state==="win"?"green":t.state==="loss"?"red":"muted"}>{outcome(t)}</td><td>{t.net_r??"—"}</td><td><button className="refresh" onClick={()=>setSelected(t.id)}>View</button></td></tr>)}</tbody></table></div>:<p className="muted">No qualifying confirmed setups in this period. No performance estimate available.</p>}
    </>}
  </div>;
}
