import type { PricePlan } from "./price-map";

type Arrow = {time:number;position:"aboveBar"|"belowBar";shape:"arrowUp"|"arrowDown";color:string;text:string;size:number};

/**
 * Both API event timestamps describe completed M15 candle closes.
 * A future/unobserved retest is deliberately never placed on a past candle.
 * On higher timeframes the exact M15 trigger isn't visible, so use M15.
 */
export function entryArrow(plan:PricePlan|null, focus:string|undefined, frame:string,
                           candleTimes:ReadonlySet<number>, asOf:number|undefined):Arrow|null {
  if(!plan || frame!=="M15" || !asOf || plan.status==="watch")return null;
  const triggered=plan.status==="trigger_observed"&&!!plan.trigger_at;
  const close=triggered?plan.trigger_at:plan.reaction_at;
  if(!close || close>asOf || close%900!==0)return null;
  const time=close-900;
  if(!candleTimes.has(time))return null;
  const buy=plan.side==="buy", label=buy?"BUY":"SELL";
  const aligned=triggered&&(focus===plan.side||focus==="both");
  return {time,position:buy?"belowBar":"aboveBar",shape:buy?"arrowUp":"arrowDown",
          color:aligned?(buy?"#35c69a":"#f07a84"):"#edb865",
          text:aligned?label+" TRIGGER":triggered?label+" TRIGGER · WAIT":label+" RETEST · WAIT",size:1.25};
}

export function watchLabel(watch?:string){
  const states:Record<string,string>={reaction:"Confirming",ready:"Ready",active:"Active",invalidated:"Invalidated",expired:"Expired",win:"Win",loss:"Loss",breakeven:"Break even",unresolved:"Unresolved"};
  const [side,state]=(watch||"").split("_");
  if((side==="buy"||side==="sell")&&states[state])return (side==="buy"?"Buy ":"Sell ")+states[state];
  return ({buy:"Buy watch",sell:"Sell watch",both:"Buy / sell watch",wait:"Wait",unavailable:"Data unavailable",loading:"Loading"} as Record<string,string>)[watch||""]||"Wait";
}
