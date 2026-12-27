"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { createChart, CandlestickSeries, ColorType, type IChartApi, type UTCTimestamp } from "lightweight-charts";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const MARKETS = [
  { key: "V10", code: "R_10" },
  { key: "V10 1S", code: "1HZ10V" },
  { key: "V25", code: "R_25" },
  { key: "V100", code: "R_100" },
  { key: "V100S", code: "1HZ100V" },
];
const FRAMES = ["D1", "H4", "H1", "M30", "M15"];

type Candle = { time: number; open: number; high: number; low: number; close: number };

export default function Home() {
  const [market, setMarket] = useState("V25");
  const [frame, setFrame] = useState("M15");
  const [candles, setCandles] = useState<Candle[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const chartHost = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);

  const load = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const response = await fetch(`${API}/api/candles?symbol=${encodeURIComponent(market)}&timeframe=${frame}&count=300`);
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || "Unable to load candles");
      setCandles(payload.candles);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Market data request failed");
    } finally { setLoading(false); }
  }, [market, frame]);

  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    if (!chartHost.current) return;
    const chart = createChart(chartHost.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "#101923" }, textColor: "#9aabba", fontFamily: "DM Mono, monospace" },
      grid: { vertLines: { color: "#1b2935" }, horzLines: { color: "#1b2935" } },
      rightPriceScale: { borderColor: "#293744" },
      timeScale: { borderColor: "#293744", timeVisible: true, secondsVisible: false },
      crosshair: { vertLine: { color: "#46606e" }, horzLine: { color: "#46606e" } },
    });
    const series = chart.addSeries(CandlestickSeries, {
      upColor: "#35bd87", downColor: "#ed6c75", borderUpColor: "#35bd87",
      borderDownColor: "#ed6c75", wickUpColor: "#35bd87", wickDownColor: "#ed6c75",
    });
    chartRef.current = chart;
    const resize = new ResizeObserver(() => chart.applyOptions({ width: chartHost.current?.clientWidth || 600 }));
    resize.observe(chartHost.current);
    return () => { resize.disconnect(); chart.remove(); chartRef.current = null; };
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || candles.length === 0) return;
    const series = chart.addSeries(CandlestickSeries, {
      upColor: "#35bd87", downColor: "#ed6c75", borderUpColor: "#35bd87",
      borderDownColor: "#ed6c75", wickUpColor: "#35bd87", wickDownColor: "#ed6c75",
    });
    series.setData(candles.map(c => ({ ...c, time: c.time as UTCTimestamp })));
    chart.timeScale().fitContent();
    return () => { try { chart.removeSeries(series); } catch { /* chart may already be disposed */ } };
  }, [candles]);

  return (
    <main className="shell">
      <header className="topbar">
        <div className="brand"><div className="mark">MS</div><div>MARKET SHAKER<small>PRICE ACTION INTELLIGENCE</small></div></div>
        <div className="status">● ANALYSIS TERMINAL</div>
      </header>
      <section className="content">
        <div className="eyebrow">Research workspace / Milestone 01</div>
        <h1>Price Action Terminal</h1>
        <p className="sub">Synthetic indices · Multi-timeframe market context · Invalidation-first analysis</p>

        <div className="market-grid">
          {MARKETS.map(item => <button key={item.key} className={market === item.key ? "market active" : "market"} onClick={() => setMarket(item.key)}>
            <strong>{item.key}</strong><span>{item.code}</span>
          </button>)}
        </div>
        <div className="toolbar">
          <span className="eyebrow">Timeframe</span>
          {FRAMES.map(item => <button key={item} className={frame === item ? "refresh" : "refresh"} style={frame === item ? {} : { opacity: .55, background: "#0b131d", borderColor: "#2a3948", color: "#aab8c5" }} onClick={() => setFrame(item)}>{item}</button>)}
          <button className="refresh" onClick={() => void load()} disabled={loading}>{loading ? "Loading…" : "↻ Refresh candles"}</button>
        </div>

        <section className="chart-panel">
          <div className="panel-head"><strong>{market} / {frame}</strong><span>{candles.length ? `${candles.length} HISTORICAL CANDLES` : "WAITING FOR MARKET DATA"}</span></div>
          <div className="chart" ref={chartHost} />
          {error && <div className="error">{error}</div>}
          <div className="notice">Historical candle view only. Live streaming and AI analysis are not enabled in this milestone. Data availability depends on Deriv symbol access and the server-side application ID.</div>
        </section>

        <div className="bottom-grid">
          <article className="info"><h3>01 / Higher-timeframe context</h3><p>D1 and H4 structure will define directional context, major swing points and important price zones.</p><span className="pill">NOT YET ACTIVE</span></article>
          <article className="info"><h3>02 / Setup development</h3><p>H1 and M30 will track structure shifts, liquidity events and displacement without forcing a trade.</p><span className="pill">NOT YET ACTIVE</span></article>
          <article className="info"><h3>03 / Entry confirmation</h3><p>M15 confirmation and explicit structural invalidation will be required before a setup can be marked confirmed.</p><span className="pill">NOT YET ACTIVE</span></article>
        </div>
      </section>
    </main>
  );
}
