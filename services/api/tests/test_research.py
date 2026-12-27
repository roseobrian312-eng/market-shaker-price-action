import tempfile
import unittest
from unittest.mock import patch
from app.structure import analyse_structure,find_pivots,data_issue
from app.market_data import normalize_candles,MarketDataError
from app.strategy import evaluate,FRAMES
from app.journal import Journal
from app.monitor import Monitor

def candle(i,high,low,close=None,opened=None):
    return {"time":i*900,"open":low if opened is None else opened,"high":high,"low":low,
            "close":(high+low)/2 if close is None else close}

class EngineTests(unittest.TestCase):
    def test_causal_pivot(self):
        bars=[candle(0,2,1),candle(1,5,2),candle(2,3,1)]
        self.assertEqual(find_pivots(bars[:2],1,1),[])
        self.assertEqual(find_pivots(bars,1,1)[0].confirmed_index,2)
    def test_forming_candle_not_a_break(self):
        bars=[candle(0,2,1),candle(1,5,2),candle(2,3,1),candle(3,8,1,8)]
        self.assertEqual(analyse_structure(bars,900,2710,1,1)["events"],[])
    def test_break_only_once(self):
        bars=[candle(0,2,1),candle(1,5,2),candle(2,3,1),candle(3,6,2,6),candle(4,7,2,7)]
        self.assertEqual(len(analyse_structure(bars,900,5400,1,1)["events"]),1)
    def test_liquidity_sweep_is_not_break(self):
        bars=[candle(0,2,1),candle(1,5,2),candle(2,3,1),candle(3,6,2,4)]
        result=analyse_structure(bars,900,3600,1,1)
        self.assertEqual(result["events"],[])
        self.assertEqual(result["sweeps"][0]["kind"],"buy_side")
    def test_gap_rejected(self):
        bars=[candle(i,4,1) for i in range(51) if i!=30]
        self.assertEqual(data_issue(bars,900,51*900),"Gap in recent candle history")
    def test_missing_frames_wait(self):
        self.assertEqual(evaluate("V25",{},100000)["status"],"unavailable")
    def test_conflict_wait(self):
        hist={f:[{**candle(i,4,1),"time":i*sec} for i in range(60)] for f,sec in FRAMES.items()}
        now=60*86400
        with patch("app.strategy.data_issue",return_value=None),patch("app.strategy.analyse_structure",side_effect=[{"bias":"bullish"},{"bias":"bearish"},{"bias":"bullish"},{"bias":"bullish"},{"bias":"bullish"}]):
            self.assertEqual(evaluate("V25",hist,now)["status"],"waiting")
    def test_provider_bad_bar_rejected(self):
        with self.assertRaises(MarketDataError):
            normalize_candles([{"epoch":1,"open":"2","high":"1","low":"1","close":"1"}])
    def test_provider_sorted_and_deduplicated(self):
        raw=lambda t:{"epoch":t,"open":"2","high":"3","low":"1","close":"2"}
        self.assertEqual([c["time"] for c in normalize_candles([raw(2),raw(1),raw(2)])],[1,2])

class JournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.j=Journal(self.tmp.name+"/test.db")
        self.setup={"id":"V25:buy:0","side":"buy","created_from":1800,"invalidation":1,"entry":None,"entry_time":None,"target":None}
    def tearDown(self):
        self.j.db.close();self.tmp.cleanup()
    def analysis(self,status,setup=None):
        return {"symbol":"V25","direction":"buy","status":status,"setup":self.setup if setup is None else setup,"issues":{}}
    def test_cannot_backdate_confirmation(self):
        s={**self.setup,"entry":2,"entry_time":3600}
        a=self.analysis("confirmed_research",s)
        self.j.update(a,[],3700)
        self.assertEqual(a["status"],"developing")
        self.assertIsNone(a["setup"]["entry"])
    def test_invalidated_setup_stays_closed(self):
        self.j.update(self.analysis("developing"),[],1800)
        self.j.update(self.analysis("developing"),[candle(2,2,.5,.8)],2700)
        a=self.analysis("developing")
        self.j.update(a,[],2800)
        self.assertEqual(a["status"],"waiting")
        self.assertEqual([e["status"] for e in reversed(self.j.history())],["developing","invalidated"])
    def test_observed_confirmation_keeps_original_entry(self):
        self.j.update(self.analysis("developing"),[],1800)
        s={**self.setup,"entry":2,"entry_time":3600}
        self.j.update(self.analysis("confirmed_research",s),[],3605)
        a=self.analysis("developing")
        self.j.update(a,[],3610)
        self.assertEqual(a["setup"]["entry"],2)
    def test_stale_feed_does_not_claim_invalidation(self):
        self.j.update(self.analysis("developing"),[],1800)
        a=self.analysis("unavailable");a["setup"]=None;a["issues"]={"M15":"stale"}
        self.j.update(a,[candle(2,2,.5,.8)],2700)
        self.assertEqual(len(self.j.history()),1)

if __name__=="__main__":
    unittest.main()
