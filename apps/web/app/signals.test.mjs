import test from "node:test";
import assert from "node:assert/strict";
import {signalMessage,botPayload,simulate} from "./signals.ts";
const plan={side:"buy",entry:1000.1,stop_loss:998.1,targets:[{price:1002.1},{price:1004.1}]};
test("copy values omit thousands separators and clearly label unconfirmed plan",()=>{
  const m=signalMessage("V10",plan,null);
  assert.match(m.header,/UNCONFIRMED/);
  assert.equal(m.values[0][1],"1000.1");
  assert.match(m.text,/TP2: 1004.1/);
});
test("Telegram inline button copies exclusively the requested price",()=>{
  const payload=JSON.parse(botPayload("V10",plan,{state:"ready",side:"buy"}));
  assert.equal(payload.reply_markup.inline_keyboard[1][0].copy_text.text,"998.1");
  assert.match(payload.text,/BUY READY/);
});
test("calculator compounds only closed net R and reports drawdown",()=>{
  const v=simulate([{closed_at:10,net_r:-1},{closed_at:20,net_r:2},{net_r:null}],200,5);
  assert.equal(v.equity,209);
  assert.equal(v.closed,2);
  assert.equal(v.maxDrawdown,5);
});
