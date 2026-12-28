import { test } from "node:test";
import assert from "node:assert/strict";
import { entryArrow, watchLabel } from "./entry-marker.ts";
const plan={side:"buy",status:"trigger_observed",trigger_at:3600,reaction_at:2700};
const times=new Set([1800,2700,3600]);
test("buy trigger is on the closed candle, not the next candle",()=>{
 const m=entryArrow(plan,"buy","M15",times,3600);
 assert.equal(m.time,2700);assert.equal(m.shape,"arrowUp");assert.equal(m.text,"BUY TRIGGER");
});
test("sell trigger above candle and context conflict marked wait",()=>{
 const m=entryArrow({...plan,side:"sell"},"wait","M15",times,3600);
 assert.equal(m.shape,"arrowDown");assert.equal(m.position,"aboveBar");assert.equal(m.text,"SELL TRIGGER · WAIT");
});
test("observed reaction marked as retest rather than an entry",()=>{
 const m=entryArrow({...plan,status:"reaction",trigger_at:null},"buy","M15",times,3600);
 assert.equal(m.time,1800);assert.equal(m.text,"BUY RETEST · WAIT");
});
test("no future candle, absent candle, pending setup or inferred higher timeframe marker",()=>{
 assert.equal(entryArrow(plan,"buy","M15",times,3599),null);
 assert.equal(entryArrow(plan,"buy","M15",new Set(),3600),null);
 assert.equal(entryArrow({...plan,status:"watch"},"buy","M15",times,3600),null);
 assert.equal(entryArrow(plan,"buy","H1",times,3600),null);
});
test("watch labels display separately from feed",()=>{
 assert.equal(watchLabel("buy"),"Buy watch");assert.equal(watchLabel("sell"),"Sell watch");assert.equal(watchLabel("wait"),"Wait");assert.equal(watchLabel("unavailable"),"Data unavailable");
});
test("V4 confirmation uses the exact closed M5 or M1 candle, never M15",()=>{
 const m5={...plan,entry_frame:"M5",trigger_at:3900};
 assert.equal(entryArrow(m5,"buy","M5",new Set([3600,3900]),3900).time,3600);
 assert.equal(entryArrow(m5,"buy","M15",new Set([3000]),3900),null);
 const m1={...plan,entry_frame:"M1",trigger_at:3960};
 assert.equal(entryArrow(m1,"buy","M1",new Set([3900,3960]),3960).time,3900);
 assert.equal(entryArrow(m1,"buy","M1",new Set([3900]),3959),null);
});
