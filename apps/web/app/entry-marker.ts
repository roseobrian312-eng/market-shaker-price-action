import type { PricePlan } from "./price-map";

type Arrow = {time:number;position:"aboveBar"|"belowBar";shape:"arrowUp"|"arrowDown";color:string;text:string;size:number};

/**
 * API event timestamps describe closes of the model execution candle.
 * A future/unobserved retest is deliberately never placed on a past candle.
 * On other timeframes the exact trigger is not inferred.
 */
export function entryArrow(plan:PricePlan|null, focus:string|undefined, frame:string,
                           candleTimes:ReadonlySet<number>, asOf:number|undefined):Arrow|null {
  if(!plan || frame!==(plan.entry_frame||"M15") || !asOf || plan.status==="watch")return null;
  const seconds=frame==="M1"?60:frame==="M5"?300:900;
  const triggered=plan.status==="trigger_observed"&&!!plan.trigger_at;
  const close=triggered?plan.trigger_at:plan.reaction_at;
  if(!close || close>asOf || close%seconds!==0)return null;
  const time=close-seconds;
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
