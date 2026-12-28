"use client";
import {useState} from "react";
import {botPayload,signalMessage,signalStatus,type Signal} from "./signals";
import type {PricePlan} from "./price-map";
export function SignalBox({market,plan,signal}:{market:string;plan:PricePlan;signal:Signal|null}){
  const [feedback,setFeedback]=useState("");
  const {header,values,text}=signalMessage(market,plan,signal);
  async function copy(value:string, label:string){
    try{await navigator.clipboard.writeText(value);setFeedback(label+" copied");}
    catch{setFeedback("Clipboard unavailable. Select the text manually.");}
  }
  async function richCopy(){
    try{
      const safe=(s:string)=>s.replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;");
      const html="<b>"+safe(header)+"</b><br>"+values.map(([l,v])=>safe(l)+": <code>"+safe(v)+"</code>").join("<br>")+"<br>Experimental research setup · conditional retest";
      if(typeof ClipboardItem==="undefined")throw new Error("Plain fallback");
      await navigator.clipboard.write([new ClipboardItem({"text/plain":new Blob([text],{type:"text/plain"}),"text/html":new Blob([html],{type:"text/html"})})]);
      setFeedback("Signal copied · monospace where supported");
    }catch{await copy(text,"Signal");}
  }
  return <div className="signal-box">
    <div className="signal-box-head"><b>Telegram signal</b><span className={signal?.state==="ready"||signal?.state==="active"?"green":"muted"}>{signal?signalStatus(signal):"WATCH"}</span></div>
    <b className="signal-market">{header}</b>
    <div className="signal-values">{values.map(([label,value])=><div className="signal-value" key={label}><span>{label}</span><button onClick={()=>void copy(value,label)} title={"Copy "+label}>{value} <span aria-hidden="true">⧉</span></button></div>)}</div>
    <button className="refresh signal-copy" onClick={()=>void richCopy()}>Copy Telegram signal</button>
    <details><summary>Telegram copy buttons</summary><small>Native tap-to-copy buttons require a Telegram bot to send the message. Copy this payload for a bot integration; nothing is sent automatically.</small><button className="refresh" onClick={()=>void copy(botPayload(market,plan,signal),"Bot payload")}>Copy bot payload</button></details>
    <small role="status">{feedback||"Tap any value to copy it."}</small>
  </div>;
}
