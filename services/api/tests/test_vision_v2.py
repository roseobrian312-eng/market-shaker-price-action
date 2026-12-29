import asyncio
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from app.vision_v2 import projection, arm, advance, apply_review, ConfirmationTracker

def fixture():
    pivots=[{"kind":"swing_low","price":90,"time":300},{"kind":"swing_high","price":105,"time":600},{"kind":"swing_low","price":88,"time":900},{"kind":"swing_high","price":110,"time":1200}]
    zone={"id":"pool","side":"buy","frame":"H1","level":100,"lower":99,"upper":101,"at":0,"touches":2,"kind":"sweep_watch"}
    context={"zone":zone,"direction":"buy","major":[{"kind":"target_liquidity","level":170,"frame":"H4","at":0}],"structure":{"H4":{"range_high":180}}}
    return {"research_v42":context,"frames":{"M5":{"pivots":pivots,"bias":"bullish"}}}

def candle(t,o,h,l,c):
    return {"time":t,"open":o,"high":h,"low":l,"close":c}

class ConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.candidate=projection(fixture(),{},102,1)
        self.d=arm(self.candidate,"V25",1501)

    def shifted(self):
        return advance(self.d,[candle(1800,103,104,98,102),candle(2100,102,108,101,107)],2400)

    def test_projection(self):
        self.assertEqual(self.candidate["plan"]["entry"],105)
        self.assertEqual(self.candidate["plan"]["stop_loss"],89)
        self.assertEqual(self.candidate["plan"]["targets"],[121,137,153,169])
        self.assertEqual(self.candidate["confirmation"]["time"],600)
        self.assertEqual(arm(self.candidate,"V25",3000)["event_key"],self.d["event_key"])
        self.assertEqual(projection(fixture(),{},180,1),None)

    def test_no_prepublication_or_same_bar_confirmation(self):
        d=advance(self.d,[candle(1500,103,108,98,107),candle(1800,103,108,98,107)],2100)
        self.assertEqual(d["stage"],"swept")
        self.assertEqual(d["sweep_at"],1800)
        self.assertIsNone(d["confirmation_at"])

    def test_ai_required_and_forward_retest(self):
        pending=self.shifted()
        self.assertEqual(pending["stage"],"review_pending")
        self.assertEqual(pending["confirmation_at"],2100)
        # A retest while the AI request is in flight cannot be filled.
        pending=advance(pending,[candle(2400,107,109,104,106)],2700)
        self.assertIsNone(pending["entry_at"])
        ready=apply_review(pending,True,"Structure confirmed",2750)
        self.assertEqual(ready["stage"],"ready")
        # The candle already open when the approval arrived is ineligible.
        ready=advance(ready,[candle(2700,106,109,104,107)],3000)
        self.assertIsNone(ready["entry_at"])
        filled=advance(ready,[candle(3000,107,110,104,108)],3300)
        self.assertEqual(filled["entry_at"],3000)
        self.assertEqual(filled["stage"],"entered")
        tp=advance(filled,[candle(3300,108,140,106,139)],3600)
        self.assertEqual(tp["hit_count"],2)
        stopped=advance(tp,[candle(3600,139,142,88,90)],3900)
        self.assertEqual((stopped["stage"],stopped["hit_count"]),("stopped",2))
        self.assertEqual(advance(stopped,[],4200),stopped)

    def test_invalidated_while_waiting(self):
        pending=self.shifted()
        stopped=advance(pending,[candle(2400,107,112,88,100)],2700)
        self.assertEqual(stopped["stage"],"invalidated")
        self.assertEqual(apply_review(stopped,True,"late approval",2700),stopped)

    def test_objective_before_fill(self):
        missed=advance(self.shifted(),[candle(2400,107,172,104,169)],2700)
        self.assertEqual(missed["stage"],"missed")
        self.assertIsNone(missed["entry_at"])

    def test_gap_retained_and_recoverable(self):
        pending=self.shifted()
        gapped=advance(pending,[candle(2100,102,108,101,107),candle(2700,108,110,104,107)],3000)
        self.assertTrue(gapped["gap"])
        self.assertEqual(gapped["last_processed"],2100)
        self.assertEqual(apply_review(gapped,True,"approval",3000),gapped)
        recovered=advance(gapped,[candle(2400,107,109,104,106),candle(2700,106,110,104,107)],3000)
        self.assertFalse(recovered.get("gap",False))
        self.assertEqual(recovered["stage"],"review_pending")

    def test_reject_and_expiry(self):
        rejected=apply_review(self.shifted(),False,"Weak reclaim",2400)
        self.assertEqual(rejected["stage"],"rejected")
        self.assertIsNone(rejected["entry_at"])
        ready=apply_review(self.shifted(),True,"Too late",6000)
        self.assertEqual(ready["stage"],"rejected")

    def test_ambiguous_retest_is_not_fill(self):
        ready=apply_review(self.shifted(),True,"Approved",2400)
        d=advance(ready,[candle(2400,107,122,104,114)],2700)
        self.assertEqual(d["stage"],"invalidated")
        self.assertIsNone(d["entry_at"])

    def test_sell_mirror(self):
        d=self.d.copy()
        d["side"]="sell";d["liquidity"]={"price":100};d["plan"]={"entry":95,"stop_loss":111,"target":30,"targets":[79,63,47,31],"rr":4}
        p=advance(d,[candle(1800,97,102,96,98),candle(2100,98,99,92,93)],2400)
        self.assertEqual(p["stage"],"review_pending")
        p=apply_review(p,True,"Sell confirmed",2400)
        p=advance(p,[candle(2400,93,96,90,92)],2700)
        self.assertEqual((p["entry_at"],p["stage"]),(2400,"entered"))

    def test_persistence_and_budget(self):
        db=sqlite3.connect(":memory:")
        db.execute("CREATE TABLE ai_log(at INTEGER,event_key TEXT UNIQUE)")
        reviewer=SimpleNamespace(db=db,lock=asyncio.Lock(),count=lambda:100)
        analyst=SimpleNamespace(db=db,reviewer=reviewer)
        t=ConfirmationTracker(analyst,None)
        d=self.shifted();t.save(d)
        t=ConfirmationTracker(analyst,None)
        self.assertEqual(t.records("V25")[0]["confirmation_at"],2100)
        with patch.object(t,"fresh",return_value=True),patch("app.vision_v2.settings.ai_daily_limit",100):
            asyncio.run(t.review(None,d))
        self.assertEqual(t.records("V25")[0]["review_status"],"budget")
        self.assertEqual(db.execute("SELECT count(*) FROM ai_log").fetchone()[0],0)
        db.close()

if __name__=="__main__":unittest.main()
