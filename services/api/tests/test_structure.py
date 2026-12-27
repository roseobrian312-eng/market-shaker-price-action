from app.structure import analyse_structure, find_pivots


def _c(i, high, low, close=None):
    return {"time": i * 900, "open": low, "high": high, "low": low, "close": close if close is not None else (high + low) / 2}


def test_pivot_requires_right_confirmation():
    candles = [_c(0, 2, 1), _c(1, 5, 2), _c(2, 3, 1)]
    assert find_pivots(candles, 1, 1)[0].confirmed_index == 2
    assert find_pivots(candles[:2], 1, 1) == []


def test_incomplete_candle_is_ignored():
    candles = [_c(0, 2, 1), _c(1, 5, 2), _c(2, 3, 1), _c(3, 8, 1, 8)]
    result = analyse_structure(candles, 900, now_epoch=3 * 900 + 10, left=1, right=1)
    assert result["closed_candles"] == 3
    assert result["events"] == []


def test_close_above_confirmed_swing_generates_bos_once():
    candles = [_c(0, 2, 1), _c(1, 5, 2), _c(2, 3, 1), _c(3, 6, 2, 6), _c(4, 7, 2, 7)]
    result = analyse_structure(candles, 900, now_epoch=6 * 900, left=1, right=1)
    assert len(result["events"]) == 1
    assert result["events"][0]["kind"] == "BOS"
    assert result["events"][0]["direction"] == "bullish"
