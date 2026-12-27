"""Versioned, causal market-structure heuristics. Not a validated trading strategy."""
from __future__ import annotations

from dataclasses import dataclass
from statistics import median
from typing import Any
import math

METHOD = "price-action-v1"

@dataclass(frozen=True)
class Pivot:
    kind: str
    index: int
    confirmed_index: int
    time: int
    price: float

    def as_dict(self):
        return vars(self)


def closed_candles(candles, timeframe_seconds, now_epoch):
    return [c for c in candles if c["time"] + timeframe_seconds <= now_epoch]


def find_pivots(candles, left=3, right=3):
    if left < 1 or right < 1:
        raise ValueError("Pivot widths must be positive")
    pivots = []
    for i in range(left, len(candles) - right):
        neighbors = candles[i-left:i] + candles[i+1:i+right+1]
        for kind, key, compare in (
            ("swing_high", "high", lambda a,b: a > b),
            ("swing_low", "low", lambda a,b: a < b),
        ):
            if all(compare(candles[i][key], c[key]) for c in neighbors):
                pivots.append(Pivot(kind, i, i+right, candles[i]["time"], candles[i][key]))
    return sorted(pivots, key=lambda p:(p.confirmed_index,p.index,p.kind))


def analyse_structure(candles, timeframe_seconds, now_epoch, left=3, right=3):
    closed = closed_candles(candles, timeframe_seconds, now_epoch)
    pivots = find_pivots(closed, left, right)
    events, sweeps = [], []
    broken, swept = set(), set()
    last = {}
    bias = "undetermined"
    by_confirmation = {}
    for p in pivots:
        by_confirmation.setdefault(p.confirmed_index, []).append(p)
    for i, candle in enumerate(closed):
        # Evaluate levels known at the start of the candle; then confirm new pivots.
        for kind, direction, key, break_op, sweep_op in (
            ("swing_high", "bullish", "high", lambda a,b:a>b, lambda a,b:a>b),
            ("swing_low", "bearish", "low", lambda a,b:a<b, lambda a,b:a<b),
        ):
            p = last.get(kind)
            if not p or (kind,p.index) in broken:
                continue
            ident = (kind,p.index)
            close = candle["close"]
            if break_op(close,p.price):
                bodies = [abs(c["close"]-c["open"]) for c in closed[max(0,i-20):i]]
                body = abs(close-candle["open"])
                baseline = median(bodies) if len(bodies) >= 10 else 0
                displacement = bool(baseline > 0 and body >= 1.5*baseline and
                    body >= 0.6*(candle["high"]-candle["low"]) and
                    (close > candle["open"] if direction == "bullish" else close < candle["open"]))
                events.append({"kind":"CHoCH" if bias not in ("undetermined",direction) else "BOS",
                    "direction":direction,"time":candle["time"],"price":close,
                    "broken_level":p.price,"pivot_time":p.time,"displacement":displacement})
                bias=direction
                broken.add(ident)
            elif ident not in swept and sweep_op(candle[key],p.price) and (
                close < p.price if direction=="bullish" else close > p.price):
                sweeps.append({"kind":"buy_side" if direction=="bullish" else "sell_side",
                    "direction":"bearish" if direction=="bullish" else "bullish",
                    "time":candle["time"],"level":p.price,"extreme":candle[key],"pivot_time":p.time})
                swept.add(ident)
        for p in by_confirmation.get(i, []):
            last[p.kind]=p
    return {
        "bias":bias,"closed_candles":len(closed),
        "last_closed_time":closed[-1]["time"] if closed else None,
        "pivots":[p.as_dict() for p in pivots[-30:]],
        "events":events[-30:], "sweeps":sweeps[-30:],
        "method":METHOD, "status":"research_only",
    }


def data_issue(candles, seconds, now, minimum=50):
    """Reject malformed, stale or gapped recent history before creating a setup."""
    closed = closed_candles(candles, seconds, now)
    if len(closed) < minimum:
        return "Insufficient closed candles"
    recent = closed[-minimum:]
    for c in recent:
        values = [c[k] for k in ("open","high","low","close")]
        if not all(math.isfinite(v) and v > 0 for v in values) or c["high"] < max(c["open"],c["close"]) or c["low"] > min(c["open"],c["close"]):
            return "Invalid OHLC data"
    if any(b["time"]-a["time"] != seconds for a,b in zip(recent,recent[1:])):
        return "Gap in recent candle history"
    if now - (recent[-1]["time"]+seconds) >= seconds+60:
        return "Stale candle history"
    return None
