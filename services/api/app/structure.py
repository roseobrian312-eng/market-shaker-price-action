"""Deterministic, confirmed-candle-only price-action structure primitives.

This is an initial research engine, not a trade signal generator.
Pivot confirmation needs `right` *subsequent closed candles*, avoiding lookahead.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Pivot:
    kind: str
    index: int
    confirmed_index: int
    time: int
    price: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "index": self.index,
            "confirmed_index": self.confirmed_index,
            "time": self.time,
            "price": self.price,
        }


def _closed_candles(candles: list[dict[str, Any]], timeframe_seconds: int, now_epoch: int) -> list[dict[str, Any]]:
    # Deriv's last historical candle can still be forming; exclude it.
    return [
        c for c in candles
        if int(c["time"]) + timeframe_seconds <= now_epoch
    ]


def find_pivots(candles: list[dict[str, Any]], left: int = 3, right: int = 3) -> list[Pivot]:
    if left < 1 or right < 1:
        raise ValueError("Pivot widths must be positive")
    pivots: list[Pivot] = []
    for i in range(left, len(candles) - right):
        before = candles[i - left:i]
        after = candles[i + 1:i + right + 1]
        high = float(candles[i]["high"])
        low = float(candles[i]["low"])
        # Strict comparisons intentionally reject equal-high/equal-low plateaus.
        if all(high > float(c["high"]) for c in before + after):
            pivots.append(Pivot("swing_high", i, i + right, int(candles[i]["time"]), high))
        if all(low < float(c["low"]) for c in before + after):
            pivots.append(Pivot("swing_low", i, i + right, int(candles[i]["time"]), low))
    return sorted(pivots, key=lambda p: (p.confirmed_index, p.index, p.kind))


def analyse_structure(
    candles: list[dict[str, Any]],
    timeframe_seconds: int,
    now_epoch: int,
    left: int = 3,
    right: int = 3,
) -> dict[str, Any]:
    closed = _closed_candles(candles, timeframe_seconds, now_epoch)
    pivots = find_pivots(closed, left, right)
    events: list[dict[str, Any]] = []
    broken: set[tuple[str, int]] = set()
    last_high: Pivot | None = None
    last_low: Pivot | None = None
    bias = "undetermined"

    by_confirmation: dict[int, list[Pivot]] = {}
    for pivot in pivots:
        by_confirmation.setdefault(pivot.confirmed_index, []).append(pivot)

    for i, candle in enumerate(closed):
        for pivot in by_confirmation.get(i, []):
            if pivot.kind == "swing_high":
                last_high = pivot
            else:
                last_low = pivot

        close = float(candle["close"])
        if last_high and i > last_high.confirmed_index and close > last_high.price:
            key = (last_high.kind, last_high.index)
            if key not in broken:
                events.append({
                    "kind": "CHoCH" if bias == "bearish" else "BOS",
                    "direction": "bullish",
                    "time": int(candle["time"]),
                    "price": close,
                    "broken_level": last_high.price,
                    "pivot_time": last_high.time,
                })
                bias = "bullish"
                broken.add(key)
        if last_low and i > last_low.confirmed_index and close < last_low.price:
            key = (last_low.kind, last_low.index)
            if key not in broken:
                events.append({
                    "kind": "CHoCH" if bias == "bullish" else "BOS",
                    "direction": "bearish",
                    "time": int(candle["time"]),
                    "price": close,
                    "broken_level": last_low.price,
                    "pivot_time": last_low.time,
                })
                bias = "bearish"
                broken.add(key)

    return {
        "bias": bias,
        "closed_candles": len(closed),
        "last_closed_time": int(closed[-1]["time"]) if closed else None,
        "pivots": [p.as_dict() for p in pivots[-30:]],
        "events": events[-30:],
        "method": "confirmed pivots and candle-close breaks",
        "status": "research_only",
    }
