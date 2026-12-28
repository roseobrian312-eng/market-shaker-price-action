import unittest
from unittest.mock import patch
from app.apa import r_targets
from app.signals import advance, signal_watch, SignalJournal
from app.backtest import replay, history_for
import sqlite3

def bar(t,lo,hi,close=None):
    return {"time":t,"low":lo,"high":hi,"open":(lo+hi)/2,"close":(lo+hi)/2 if close is None else close}

def signal(side="buy",n=6):
    sign=1 if side=="buy" else -1
    return {"id":"test","symbol":"V25","side":side,"state":"ready","ready_at":900,
            "filled_at":None,"closed_at":None,"last_checked":900,"hits":[],"net_r":None,"close_reason":None,
            "plan":{"entry":100,"stop_loss":100-sign*2,"invalidation":100-sign*2,
                    "targets":[{"price":100+sign*2*i,"r":i} for i in range(1,n+1)]}}

class Targets(unittest.TestCase):
    def test_h4_primary_and_exact_full_r(self):
        levels=[{"price":p,"frame":f,"at":0} for p,f in [(104,"H1"),(112,"H4"),(120,"D1")]]
        t,objective=r_targets(100,98,"buy",levels,.01)
        self.assertEqual([x["price"] for x in t],[102,104,106,108,110,112])
        self.assertEqual([x["r"] for x in t],[1,2,3,4,5,6])
        self.assertEqual(objective["frame"],"H4")
    def test_short_ladder_and_fractional_ceiling(self):
        t,_=r_targets(100,102,"sell",[{"price":87.5,"frame":"H4","at":0}],.01)
        self.assertEqual([x["price"] for x in t],[98,96,94,92,90,88])
    def test_no_full_r(self):
        t,_=r_targets(100,98,"buy",[{"price":101,"frame":"H4","at":0}],.01)
        self.assertEqual(t,[])

class Lifecycle(unittest.TestCase):
    def test_trigger_candle_cannot_fill(self):
        s=signal()
        advance(s,bar(0,97,115))
        self.assertEqual(s["state"],"ready")
    def test_no_tp_credit_entry_bar_stop_first(self):
        s=signal();advance(s,bar(900,97,115))
        self.assertEqual((s["state"],s["net_r"],s["hits"]),("loss",-1,[]))
    def test_partial_targets_and_stop(self):
        s=signal(n=4);advance(s,bar(900,99,107))
        self.assertEqual(s["state"],"active");self.assertEqual(s["hits"],[])
        advance(s,bar(1800,101,104.5))
        self.assertEqual(len(s["hits"]),2)
        advance(s,bar(2700,97,110))
        self.assertEqual(s["state"],"win");self.assertEqual(s["net_r"],.25)
    def test_sell_all_targets(self):
        s=signal("sell",3);advance(s,bar(900,99,101));advance(s,bar(1800,93,100))
        self.assertEqual(s["state"],"win");self.assertEqual(s["net_r"],2)
    def test_unfilled_expiration_not_loss(self):
        s=signal();advance(s,bar(900,103,115))
        self.assertEqual(s["state"],"expired");self.assertIsNone(s["net_r"])
    def test_invalidation_before_entry(self):
        s=signal();advance(s,bar(900,95,97))
        self.assertEqual(s["state"],"invalidated");self.assertIsNone(s["net_r"])
    def test_gap_outcome_unknown(self):
        s=signal();advance(s,bar(1800,99,103))
        self.assertEqual(s["state"],"unresolved");self.assertIsNone(s["net_r"])
    def test_ready_active_watch_and_persistence(self):
        db=sqlite3.connect(":memory:");j=SignalJournal(db);s=signal()
        j.save(s);self.assertEqual(signal_watch(j.latest("V25")),"buy_ready")
        advance(s,bar(900,99,101));j.save(s)
        self.assertEqual(signal_watch(j.latest("V25")),"buy_active")
        db.close()

class Replay(unittest.TestCase):
    def test_only_visible_closed_data_and_same_lifecycle(self):
        from app.price_map import FRAMES
        history={f:[bar(t,99,101) for t in range(0,10800,sec)] for f,sec in FRAMES.items()}
        history["M15"][2]=bar(1800,99,101)
        history["M15"][3]=bar(2700,101,105)
        seen=[]
        def fake(symbol,window,now,increment,**kwargs):
            for f,candles in window.items():
                self.assertTrue(all(c["time"]+FRAMES[f]<=now for c in candles))
            seen.append(now)
            if now==1800:
                s=signal(n=2);s.update(ready_at=1800,last_checked=1800)
                return s
        with patch("app.backtest.analyse_structure",return_value={"bias":"bullish"}),patch("app.backtest.candidate",side_effect=fake):
            result=replay("V25",history,900,3600,.01)
        self.assertEqual(result["summary"]["wins"],1)
        self.assertEqual(result["summary"]["total_r"],1.5)
        self.assertEqual(result["trades"][0]["filled_at"],1800)
        self.assertEqual(seen,[1800,3600])

if __name__=="__main__": unittest.main()
