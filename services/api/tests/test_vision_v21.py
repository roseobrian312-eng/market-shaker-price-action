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
