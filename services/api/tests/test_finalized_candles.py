import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from app.monitor import Monitor, finalized_watermark
from app.vision_v2 import ConfirmationTracker, arm, advance, apply_review, reconcile_break, EXECUTION_POLICY
from test_vision_v2 import fixture, candle, projection

class FinalizedFeedTests(unittest.TestCase):
    def test_boundary_does_not_finalize_cached_forming_bar(self):
        rows=[candle(1800,103,108,102,107),candle(2100,107,109,106,108)]
        self.assertEqual(finalized_watermark(rows,300,2099),1500)
        self.assertEqual(finalized_watermark(rows,300,2104),1500)
        self.assertEqual(finalized_watermark(rows,300,2105),1800)
        self.assertEqual(finalized_watermark(rows[:1],300,2115),1500)

    def test_slow_request_started_before_boundary_cannot_certify_close(self):
        rows=[candle(1500,102,104,101,103),candle(1800,103,108,102,107)]
        monitor=Monitor.__new__(Monitor)
        monitor.history={"V25":{}}
        monitor.last_attempt={};monitor.last_fetch={};monitor.finalized_through={};monitor.errors={}
        monitor.pool=SimpleNamespace(get=AsyncMock(return_value=rows))
        with patch("app.monitor.time.time",side_effect=[2099,2106]):
            asyncio.run(monitor.refresh("V25","M5"))
        self.assertEqual(monitor.last_fetch[("V25","M5")],2106)
        self.assertEqual(monitor.finalized_candles("V25","M5"),rows[:1])
        corrected=[rows[0],candle(1800,103,108,102,104),candle(2100,104,106,103,105)]
        monitor.pool.get=AsyncMock(return_value=corrected)
        with patch("app.monitor.time.time",side_effect=[2110,2111]):
            asyncio.run(monitor.refresh("V25","M5"))
        self.assertEqual(monitor.finalized_candles("V25","M5"),corrected[:2])
        d=arm(projection(fixture(),{},102,1),"V25",1501)
        self.assertEqual(advance(d,monitor.finalized_candles("V25","M5"),2111)["stage"],"watch")

    def test_tracker_refuses_old_cached_snapshot(self):
        t=ConfirmationTracker.__new__(ConfirmationTracker)
        now=18000
        bars=[candle(i*300,100,102,99,101) for i in range(61)]
        m=SimpleNamespace(quote=lambda s:{"price":101,"stale":False},tick_state="connected",
                          finalized_candles=lambda s,f:bars[:59],history={"V25":{"M5":bars}})
        self.assertFalse(t.fresh(m,"V25",now))
        m.finalized_candles=lambda s,f:bars[:60]
        self.assertTrue(t.fresh(m,"V25",now))

class ReconcileTests(unittest.TestCase):
    def setUp(self):
        self.plan=arm(projection(fixture(),{},102,1),"V25",1501)
        self.previous=candle(1500,102,104,101,103)
        self.fake=candle(1800,103,108,102,107)
        self.real=candle(1800,103,108,102,104)
        self.pending=advance(self.plan,[self.previous,self.fake],2100)
        self.ready=apply_review(self.pending,True,"Approved",2110)

    def test_v25_falsely_approved_break_withdrawn_and_watch_preserved(self):
        result=reconcile_break(self.ready,[self.previous,self.real],2200)
        self.assertEqual(result["stage"],"watch")
        self.assertIsNone(result["approved_at"])
        self.assertIsNone(result["confirmation_at"])
        self.assertEqual(result["plan"],self.plan["plan"])
        self.assertEqual(result["data_correction"]["original"]["break_close"],107)
        self.assertEqual(result["data_correction"]["finalized_break_close"],104)
        self.assertEqual(result["tracking_from"],2200)
        self.assertEqual(result["last_processed"],2100)
        self.assertEqual(result["event_key"],self.plan["event_key"])

    def test_valid_finalized_confirmation_remains_ready(self):
        self.assertEqual(reconcile_break(self.ready,[self.previous,self.fake],2200),self.ready)

    def test_recorded_fill_with_bad_evidence_not_counted(self):
        ready=apply_review(self.pending,True,"Approved",2100)
        entered=advance(ready,[candle(2100,108,110,107,109)],2400)
        result=reconcile_break(entered,[self.previous,self.real,candle(2100,108,110,107,109)],2400)
        self.assertEqual(result["stage"],"unverified")
        self.assertIsNone(result["entry_at"])
        self.assertEqual(result["data_correction"]["original"]["entry_at"],2100)
        self.assertEqual(result["plan"],self.plan["plan"])

    def test_do_not_resurrect_a_plan_if_another_active(self):
        result=reconcile_break(self.ready,[self.previous,self.real],2200,allow_resume=False)
        self.assertEqual(result["stage"],"unverified")

    def test_revised_close_even_if_still_beyond_level_requires_new_confirmation(self):
        result=reconcile_break(self.ready,[self.previous,candle(1800,103,108,102,106)],2200)
        self.assertEqual(result["stage"],"watch")
        self.assertIsNone(result["approved_at"])

    def test_stop_or_objective_after_false_confirm_prevents_rearming(self):
        result=reconcile_break(self.ready,[self.previous,self.real,candle(2100,104,109,88,90)],2400)
        self.assertEqual(result["stage"],"unverified")

if __name__=="__main__":unittest.main()
