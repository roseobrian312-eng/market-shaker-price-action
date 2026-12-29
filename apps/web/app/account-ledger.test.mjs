import test from "node:test";
import assert from "node:assert/strict";
import { accountLedger, simulate } from "./signals.ts";

test("compound realized R per closed trade, recording actual dollar risk and P/L",()=>{
  const trades=[
    {id:"win2",closed_at:10,net_r:2},
    {id:"loss",closed_at:20,net_r:-1},
    {id:"win3",closed_at:30,net_r:3},
    {id:"open",closed_at:null,net_r:null},
  ];
  const l=accountLedger(trades,200,5);
  assert.equal(l.closed,3);
  assert.equal(l.rows.win2.risk,10);
  assert.equal(l.rows.win2.pnl,20);
  assert.equal(l.rows.loss.pnl,-11);
  assert.equal(l.rows.loss.after,209);
  assert.ok(Math.abs(l.equity-240.35)<1e-8);
  assert.equal(l.rows.open,undefined);
  assert.equal(simulate(trades,200,0).equity,200);
});

test("partial exits use net R, not the furthest target touched",()=>{
  const l=accountLedger([{id:"partial",closed_at:1,net_r:.5,hits:[{tp:1},{tp:2}]}],200,5);
  assert.equal(l.rows.partial.pnl,5);
  assert.equal(l.equity,205);
});

test("zero equity cannot generate subsequent simulated profit",()=>{
  const l=accountLedger([{id:"stop",net_r:-1,closed_at:1},{id:"later",net_r:3,closed_at:2}],200,100);
  assert.equal(l.equity,0);
  assert.equal(l.rows.later.risk,0);
  assert.equal(l.maxDrawdown,100);
});
