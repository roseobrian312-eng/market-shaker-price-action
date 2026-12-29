import type { PricePlan, Zone } from "./price-map";

export type Signal = {
  id:string;symbol:string;method?:string;management?:string;execution_seconds?:number;side:"buy"|"sell";zone:Zone;plan:PricePlan;
  state:"ready"|"active"|"win"|"loss"|"breakeven"|"expired"|"invalidated"|"unresolved";
  ready_at:number;filled_at:number|null;closed_at:number|null;last_checked:number;
  hits:{tp:number;at:number;price:number}[];net_r:number|null;close_reason:string|null;
};
export const signalStatus=(s:Signal)=>s.state==="ready"?s.side.toUpperCase()+" READY":s.state==="active"?s.side.toUpperCase()+" ACTIVE":s.state==="win"?"WIN":s.state==="loss"?"LOSS":s.state==="breakeven"?"BREAK EVEN":s.state.toUpperCase();
export const priceText=(n:number)=>n.toLocaleString("en-US",{useGrouping:false,maximumFractionDigits:8});
export function signalMessage(market:string,plan:PricePlan,signal:Signal|null){
  const header=(signal?.method==="liquidity-v42"?"V4.2 PAPER RESEARCH · ":signal?.method==="liquidity-v41"?"V4.1 PAPER RESEARCH · ":signal?.method?.startsWith("liquidity-v4")?"V4 PAPER RESEARCH · ":signal?.method==="price-action-v3"?"V3 PAPER RESEARCH · ":signal?.method==="apa-structure-v2"?"V2 PAPER TEST · ":"")+market+" · "+(signal?signalStatus(signal):plan.side.toUpperCase()+" WATCH — UNCONFIRMED");
  const values=[[plan.entry_mode==="next_open"&&signal?.filled_at==null?"Est. entry":"Entry",priceText(plan.entry)],["SL",priceText(plan.stop_loss)],...plan.targets.map((t,i)=>["TP"+(i+1),priceText(t.price)])];
  const footer=plan.entry_mode==="next_open"?"Experimental paper setup · next-open fill"+(signal?.filled_at==null?" estimate":""):"Experimental research setup · conditional retest";
  return {header,values,footer,text:[header,...values.map(([label,value])=>label+": "+value),footer].join("\n")};
}
export function botPayload(market:string,plan:PricePlan,signal:Signal|null){
  const {text,values}=signalMessage(market,plan,signal);
  return JSON.stringify({text,reply_markup:{inline_keyboard:values.map(([label,value])=>[{text:"Copy "+label+" · "+value,copy_text:{text:value}}])}},null,2);
}
export function simulate(trades:Signal[], balance:number,riskPercent:number){
  let equity=balance,peak=balance,maxDrawdown=0;
  const closed=trades.filter(t=>t.net_r!==null).sort((a,b)=>(a.closed_at||0)-(b.closed_at||0));
  for(const t of closed){
    const risk=equity*riskPercent/100;
    equity+=risk*(t.net_r||0);
    peak=Math.max(peak,equity);
    maxDrawdown=Math.max(maxDrawdown,peak>0?(peak-equity)/peak*100:0);
  }
  return {equity,profit:equity-balance,maxDrawdown,closed:closed.length};
}
