"""Long-window replay must fetch all pages and never invent omitted candles."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from fastapi import HTTPException

from app.backtest import history_for, replay
from app.main import get_backtest, start_backtest
from app.market_data import TIMEFRAMES
from app.signals import WINDOW


class PagedHistory:
    def __init__(self,seconds,first=None,gap=None,page_size=1000):
        self.seconds=seconds
        self.first=first
        self.gap=gap
        self.page_size=page_size
        self.calls=0

    async def request(self,symbol,frame,count,end):
        self.calls+=1
        last=int(end)//self.seconds*self.seconds
        start=last-(min(count,self.page_size)-1)*self.seconds
        if self.first is not None:start=max(start,self.first)
        rows=[{"time":t,"open":100,"high":101,"low":99,"close":100} for t in range(start,last+self.seconds,self.seconds) if t!=self.gap]
        if not rows:raise ValueError("No candle history returned")
        return rows


class LongBacktestTests(unittest.TestCase):
    @patch("app.backtest.asyncio.sleep",new_callable=AsyncMock)
    def test_90_day_m5_complete(self,_):
        end=1_800_000_000
        start=end-90*86400
        con=PagedHistory(300)
        rows=asyncio.run(history_for("V25","M5",start,end,con))
        self.assertEqual(len(rows),90*288+WINDOW)
        self.assertEqual(rows[0]["time"],start-WINDOW*300)
        self.assertEqual(rows[-1]["time"],end-300)
        self.assertGreater(con.calls,16)

    @patch("app.backtest.asyncio.sleep",new_callable=AsyncMock)
    def test_90_day_m1_over_old_16_page_cap(self,_):
        end=1_800_000_000;start=end-90*86400
        con=PagedHistory(60,page_size=5000)
        rows=asyncio.run(history_for("V25","M1",start,end,con))
        self.assertEqual(len(rows),90*1440+WINDOW)
        self.assertGreater(con.calls,16)

    @patch("app.backtest.asyncio.sleep",new_callable=AsyncMock)
    def test_gap_and_truncation_not_fabricated(self,_):
        end=1_800_000_000;start=end-60*86400
        with self.assertRaisesRegex(ValueError,"gaps"):
            asyncio.run(history_for("V25","M5",start,end,PagedHistory(300,gap=start+300)))
        with self.assertRaises(ValueError):
            asyncio.run(history_for("V25","M5",start,end,PagedHistory(300,first=start+300)))

    @patch("app.backtest.asyncio.sleep",new_callable=AsyncMock)
    def test_missing_history_retained_without_interpolation(self,_):
        end=1_800_000_000;start=end-60*86400;gap=start+60
        rows=asyncio.run(history_for("V25","M1",start,end,PagedHistory(60,gap=gap,page_size=5000),allow_gaps=True))
        self.assertEqual(len(rows),60*1440+WINDOW-1)
        self.assertNotIn(gap,{c["time"] for c in rows})

    def test_30_60_90_endpoints(self):
        backtests=SimpleNamespace(start=lambda *x:{"status":"running"},status=lambda *x:{"status":"idle"})
        req=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(backtests=backtests)))
        for days in (7,30,60,90):
            with patch("app.main.settings.analysis_access_code",""):
                self.assertEqual(asyncio.run(start_backtest(req,"V25",days,"liquidity-v42","ladder",0,""))["status"],"running")
                self.assertEqual(asyncio.run(get_backtest(req,"V25",days,"liquidity-v42","ladder",0))["status"],"idle")
        for days,offset in ((31,0),(60,60),(90,90)):
            with self.assertRaises(HTTPException):
                asyncio.run(get_backtest(req,"V25",days,"liquidity-v42","ladder",offset))

    def test_replay_progress_90_day_window(self):
        # Test window traversal and progress independently of entry selectivity.
        end=1_800_000_000;start=end-90*86400
        frames=("D1","H4","H1","M30","M15","M5")
        history={}
        for f in frames:
            sec=TIMEFRAMES[f]
            history[f]=[{"time":t,"open":100,"high":101,"low":99,"close":100} for t in range(start//sec*sec-WINDOW*sec,end//sec*sec,sec)]
        progress=[]
        with patch("app.backtest.internal_closed",return_value=None):
            result=replay("V25",history,start,end,.001,"liquidity-v42",on_progress=progress.append)
        self.assertEqual(result["status"],"complete")
        self.assertEqual(result["start"],start)
        self.assertEqual(result["end"],end)
        self.assertEqual(progress[0],0)
        self.assertEqual(progress[-1],100)
        self.assertEqual(result["summary"]["filled"],0)
        self.assertIsNone(result["summary"]["win_rate"])
        gap=start+3000
        history["M5"]=[c for c in history["M5"] if c["time"]!=gap]
        with patch("app.backtest.internal_closed",return_value=None):
            result=replay("V25",history,start,end,.001,"liquidity-v42")
        self.assertEqual(result["coverage"]["missing_execution_bars"],1)
        self.assertEqual(result["coverage"]["missing_by_frame"],{"M5":1})
        self.assertEqual(result["coverage"]["skipped_evaluation_bars"],49)

if __name__=="__main__": unittest.main()
