import unittest
from app.vision_v2 import projection, arm
from app.vision_v21 import arm21, advance21, reconcile21
from app.vision_performance import recorded_r, compute_account
from test_vision_v2 import fixture, candle

class DualConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.candidate=projection(fixture(),{},102,1)
        self.d=arm21(self.candidate,"V25",6001)
        self.prior=[candle(t,102,104,101,103) for t in range(0,6300,300)]
    def test_strong_break_then_forward_fill(self):
        self.assertNotEqual(self.d["event_key"],arm(self.candidate,"V25",6001)["event_key"])
        bars=self.prior+[candle(6300,103,108,102,107)]
        d=advance21(self.d,bars,6600,6605)
        self.assertEqual((d["stage"],d["pattern"]),("ready","strong breakout"))
        bars += [candle(6600,107,109,106,108)]
        d=advance21(d,bars,6900,6905)
        self.assertIsNone(d["entry_at"])
        bars += [candle(6900,108,150,107,140)]
        d=advance21(d,bars,7200,7205)
        self.assertEqual(d["entry_at"],6900)
        self.assertEqual(d["hit_count"],2)
        self.assertEqual(d["hit_times"][0]["at"],6900)
        bars += [candle(7200,140,170,88,100)]
        d=advance21(d,bars,7500,7505)
        self.assertEqual((d["stage"],d["hit_count"]),("stopped",2))
    def test_weak_break_followthrough(self):
        bars=self.prior+[candle(6300,105,108,102,105.1)]
        d=advance21(self.d,bars,6600,6605)
        self.assertEqual(d["stage"],"watch")
        self.assertEqual(d["weak_break_at"],6300)
        bars += [candle(6600,105.1,111,104,110)]
        d=advance21(d,bars,6900,6905)
        self.assertEqual((d["stage"],d["pattern"]),("ready","breakout follow-through"))
    def test_sweep_route_without_strong_body(self):
        bars=self.prior+[candle(6300,102,104,98,103),candle(6600,104.9,106,101,105.5)]
        d=advance21(self.d,bars,6900,6905)
        self.assertEqual((d["stage"],d["pattern"]),("ready","sweep reversal"))
        self.assertEqual(d["sweep_at"],6300)
        self.assertFalse(d["quality"]["strong"])
        bars[-1]=candle(6600,104.9,106,101,104)
        self.assertEqual(reconcile21(d,bars,6910)["stage"],"unverified")
    def test_sell_break_mirror(self):
        d={**self.d,"side":"sell","liquidity":{"price":100},"confirmation":{"price":95},"plan":{"entry":95,"stop_loss":111,"target":30,"targets":[79,63,47,31],"rr":4}}
        bars=[candle(t,98,99,96,97) for t in range(0,6300,300)]+[candle(6300,97,98,92,93)]
        got=advance21(d,bars,6600,6605)
        self.assertEqual(got["pattern"],"strong breakout")

class PaperLedgerTests(unittest.TestCase):
    def test_partial_and_fixed_targets(self):
        d={"plan":{"targets":[110,120,130]},"hit_count":2,"stage":"stopped","entry_at":300,"last_processed":900,"hit_times":[{"tp":1,"at":300},{"tp":2,"at":600}]}
        self.assertEqual(recorded_r(d), (2/3,1200,"closed"))
        self.assertEqual(recorded_r(d,"fixed2"), (2.,900,"closed"))
        self.assertEqual(recorded_r(d,"fixed4")[2],"excluded")
    def test_risk_per_entry_overlap(self):
        rows=[{"id":"a","outcome":"closed","entry_at":0,"exit_at":600,"net_r":2},{"id":"b","outcome":"closed","entry_at":300,"exit_at":900,"net_r":-1}]
        r=compute_account(rows,200,5)
        self.assertEqual(r["ending_balance"],210)
        self.assertEqual(rows[1]["risk_usd"],10)

class ReplayTests(unittest.TestCase):
    def test_causal_replay_both_models(self):
        from unittest.mock import patch
        from app.vision_replay import run_vision_replay
        from app.vision_v21 import REPLAY, BASELINE_REPLAY
        from app.vision import FRAMES
        from app.market_data import TIMEFRAMES
        start=86400*100;end=start+3600
        history={f:[candle(t,102,104,101,103) for t in range((start//TIMEFRAMES[f]-65)*TIMEFRAMES[f],end,TIMEFRAMES[f])] for f in FRAMES}
        # First candidate is created at start+900. The candle already open is skipped.
        mutations={start+1200:candle(start+1200,103,108,102,107),
                   start+1500:candle(start+1500,107,109,106,108),
                   start+1800:candle(start+1800,108,150,107,140),
                   start+2100:candle(start+2100,140,170,88,100)}
        history["M5"]=[mutations.get(c["time"],c) for c in history["M5"]]
        cand=projection(fixture(),{},102,1)
        for model in (REPLAY,BASELINE_REPLAY):
            with patch("app.vision_replay.market_plan",return_value={}),patch("app.vision_replay.pick_plan",return_value=[(cand,"structure")]):
                result=run_vision_replay("V25",history,start,end,1,model)
            self.assertEqual(result["summary"]["filled"],1)
            self.assertEqual(result["trades"][0]["filled_at"],start+1800)
            self.assertEqual(len(result["trades"][0]["hits"]),2)
            self.assertEqual(result["summary"]["closed"],1)
            self.assertTrue(result["rule_only"])

class ForwardQuoteTests(unittest.TestCase):
    def setUp(self):
        from app.vision_v21 import LIVE_POLICY
        self.d=arm21(projection(fixture(),{},102,1),"V25",6001,quote={"price":102,"time":6000},last_close=103)
        self.bars=[candle(t,102,104,101,103) for t in range(0,6300,300)]+[candle(6300,103,108,102,107)]
        self.ready=advance21(self.d,self.bars,6600,6605)
        self.assertEqual(self.ready["stage"],"ready")
        self.assertEqual(self.ready["tracking_policy"],LIVE_POLICY)
    def test_only_fresh_live_tick_and_locked_watch(self):
        from app.vision_v21 import enter_live_quote
        self.assertIsNone(enter_live_quote(self.ready,107,6604,6606)["entry_at"])
        entry=enter_live_quote(self.ready,107,6606,6607)
        self.assertEqual(entry["entry_at"],6606)
        self.assertEqual(entry["entry_observed_at"],6607)
        self.assertEqual(entry["plan"]["entry"],107)
        self.assertEqual(entry["watch_plan"], self.d["plan"])
        self.assertEqual(entry["published_at"],6001)
        self.assertEqual(entry["entry_source"],"live_deriv_quote")
    def test_no_retroactive_fill_or_stale_confirmation(self):
        from app.vision_v21 import enter_live_quote
        self.assertEqual(enter_live_quote(self.ready,107,6650,6650)["stage"],"missed")
        later=self.bars+[candle(6600,107,109,106,108),candle(6900,108,130,107,125)]
        self.assertEqual(advance21(self.ready,later,7200)["stage"],"missed")
        missed=advance21(self.d,later,7200)
        self.assertEqual(missed["stage"],"missed")
        self.assertIsNone(missed["confirmation_at"])
        self.assertIsNone(missed["entry_at"])
    def test_no_chasing(self):
        from app.vision_v21 import enter_live_quote
        got=enter_live_quote(self.ready,122,6606,6607)
        self.assertEqual(got["stage"],"missed")
        self.assertIsNone(got["entry_at"])
    def test_first_bar_only_verified_ticks(self):
        from app.vision_v21 import enter_live_quote,observe_first_bar_tick
        entry=enter_live_quote(self.ready,107,6606,6607)
        # A high visible on the whole candle is insufficient if not seen after entry.
        after=self.bars+[candle(6600,107,127,106,108)]
        unverified=advance21(entry,after,6900)
        self.assertEqual(unverified["stage"],"unverified")
        self.assertEqual(unverified["entry_at"],6606)
        observed=observe_first_bar_tick(entry,126,6700)
        verified=advance21(observed,after,6900)
        self.assertEqual(verified["stage"],"entered")
        self.assertEqual(verified["hit_count"],1)
        self.assertEqual(verified["hit_times"][0]["observed_at"],6700)
        self.assertEqual(recorded_r(verified,"fixed1"),(1.,6700,"closed"))
    def test_published_record_is_immutable_and_tick_persisted(self):
        import sqlite3
        from types import SimpleNamespace
        from app.vision_v21 import Vision21Tracker
        db=sqlite3.connect(":memory:")
        tracker=Vision21Tracker(SimpleNamespace(db=db,reviewer=None))
        tracker.save(self.d)
        tracker.save(self.ready)
        tracker.on_tick("V25",107,6606,6607)
        got=tracker.records("V25")[0]
        self.assertEqual(got["entry_at"],6606)
        self.assertEqual(got["watch_plan"],self.d["plan"])
        with self.assertRaises(ValueError):tracker.save({**got,"published_at":5999})
