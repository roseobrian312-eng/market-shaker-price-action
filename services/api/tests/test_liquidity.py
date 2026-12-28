import sqlite3,unittest
from copy import deepcopy
from unittest.mock import patch
from app.liquidity import A,B,C,D,FRAMES_V4,_sweeps,_shift,candidate_v4,watch_v4
from app.signals import SignalJournal,advance,configure_management
from app.structure import Pivot
from app.main import v2_market_watch

def bar(t,price=100,lo=None,hi=None,op=None):
    return {"time":t,"open":price if op is None else op,"close":price,"low":price-.2 if lo is None else lo,"high":price+.2 if hi is None else hi}

def fixture():
    now=1800000 # exact M5/M15/H1 boundary
    h={}
    for f,sec in FRAMES_V4.items():
        end=now//sec*sec
        h[f]=[bar(end-(60-i)*sec,100) for i in range(60)]
    b=h["M5"]
    b[-7]=bar(b[-7]["time"],101,100.2,102,100.5)
    b[-6]=bar(b[-6]["time"],100,99.5,100.5)
    b[-5]=bar(b[-5]["time"],100,99.5,100.5)
    b[-4]=bar(b[-4]["time"],98.8,97,99.8,99.3)
    b[-3]=bar(b[-3]["time"],99.3,98.5,100,98.8)
    b[-2]=bar(b[-2]["time"],100,99.5,100.5,99.5)
    b[-1]=bar(b[-1]["time"],103.0,101,103.2,101.1)
    anchor={"frame":"H1","side":"buy","at":b[-15]["time"],"known_at":b[-10]["time"],"price":98,"index":0}
    p=Pivot("swing_high",53,55,b[-7]["time"],102)
    return h,now,anchor,p

class LiquidityV4(unittest.TestCase):
    def test_sweep_reclaim_and_micro_shift(self):
        h,now,a,p=fixture()
        with patch("app.liquidity._available_pools",return_value=[a]):
            s=_sweeps(h,"buy")[0]
            self.assertEqual(s["extreme"],97)
            self.assertEqual(s["at"],h["M5"][-4]["time"])
            self.assertEqual(_shift(h,s,[p])["at"],now)
            # Pivot confirmation during the sweep (not known at sweep start).
            late=Pivot("swing_high",54,56,p.time,102)
            self.assertIsNone(_shift(h,s,[late]))
            # Close never reclaimed, or old first breach, no sweep.
            broken=deepcopy(h)
            for c in broken["M5"][-4:-1]:c["close"]=97.8
            self.assertEqual(_sweeps(broken,"buy"),[])
            old=deepcopy(h); old["M5"][-10]["low"]=97.9
            self.assertEqual(_sweeps(old,"buy"),[])
            invalid=deepcopy(h);invalid["M5"][-1]["low"]=96.9
            self.assertEqual(_sweeps(invalid,"buy"),[])

    def test_no_entry_without_sweep_and_fresh_closed_m5(self):
        h,now,a,p=fixture()
        with patch("app.liquidity._available_pools",return_value=[]):
            self.assertIsNone(candidate_v4("V25",h,now,.1))
        with patch("app.liquidity._available_pools",side_effect=lambda h,side,*args:[a] if side=="buy" else []),patch("app.liquidity._opposing",return_value=[{"price":130,"frame":"H4","side":"buy","at":0,"known_at":0}]):
            s=candidate_v4("V25",h,now,.1,A); self.assertIsNotNone(s)
            self.assertEqual(s["plan"]["entry_frame"],"M5")
            self.assertEqual(s["plan"]["stop_loss"],96.9)
            self.assertEqual(s["plan"]["confirmation"]["m5_shift_level"],102)
            self.assertEqual(s["ready_at"],now)
            self.assertEqual(s["plan"]["entry"],103)
            self.assertIsNone(s["filled_at"])
            b=candidate_v4("V25",h,now,.1,B)
            self.assertEqual(b["plan"]["entry"],102)
            c=candidate_v4("V25",h,now,.1,C)
            self.assertEqual(c["plan"]["entry"],100.5)
            extra=deepcopy(h);extra["M5"].append(bar(now,400))
            self.assertEqual(candidate_v4("V25",extra,now,.1,A),s)
            self.assertIsNone(candidate_v4("V25",h,now-300,.1,A))
            # A required entry timeframe unavailable must fail closed.
            broken=deepcopy(h);broken["M5"].pop(-2)
            self.assertIsNone(candidate_v4("V25",broken,now,.1,A))

    def test_sell_mirror(self):
        h,now,a,p=fixture()
        for bars in h.values():
            for c in bars:
                c["open"],c["close"],c["high"],c["low"]=200-c["open"],200-c["close"],200-c["low"],200-c["high"]
        a={**a,"side":"sell","price":102}
        with patch("app.liquidity._available_pools",side_effect=lambda h,side,*args:[a] if side=="sell" else []),patch("app.liquidity._opposing",return_value=[{"price":70,"frame":"H4","side":"sell","at":0,"known_at":0}]):
            s=candidate_v4("V25",h,now,.1,A)
            self.assertIsNotNone(s);self.assertEqual(s["side"],"sell")
            self.assertEqual(s["plan"]["entry"],97)
            self.assertEqual(s["plan"]["stop_loss"],103.1)
            self.assertEqual(s["plan"]["confirmation"]["m5_shift_level"],98)

    def test_m1_requires_m5_first_and_m1_closed_rejection(self):
        h,now,a,p=fixture()
        with patch("app.liquidity._available_pools",side_effect=lambda h,side,*args:[a] if side=="buy" else []),patch("app.liquidity._opposing",return_value=[{"price":130,"frame":"H4","side":"buy","at":0,"known_at":0}]):
            self.assertIsNone(candidate_v4("V25",h,now,.1,D))
            h["M1"].append(bar(now,102.5,101.9,102.8,102.1))
            s=candidate_v4("V25",h,now+60,.1,D)
            self.assertIsNotNone(s);self.assertEqual(s["execution_seconds"],60);self.assertEqual(s["ready_at"],now+60)
            self.assertEqual(s["plan"]["confirmation"]["m5_shift_at"],now)
            self.assertIsNone(candidate_v4("V25",h,now,.1,D))

    def test_m5_entry_next_open_and_conservative_lifecycle(self):
        h,now,a,p=fixture()
        with patch("app.liquidity._available_pools",side_effect=lambda h,side,*args:[a] if side=="buy" else []),patch("app.liquidity._opposing",return_value=[{"price":130,"frame":"H4","side":"buy","at":0,"known_at":0}]):
            s=candidate_v4("V25",h,now,.1,A)
            s=configure_management(s,"fixed2")
            advance(s,bar(now,104,102.8,119,103.2))
            self.assertEqual(s["filled_at"],now);self.assertEqual(s["plan"]["entry"],103.2)
            self.assertEqual(s["last_checked"],now+300);self.assertEqual(s["hits"],[])
            advance(s,bar(now+300,100,96,130,104))
            self.assertEqual(s["net_r"],-1);self.assertEqual(s["closed_at"],now+600)
            db=sqlite3.connect(":memory:");j=SignalJournal(db,A);j.save(s)
            self.assertIsNone(SignalJournal(db).latest("V25"));self.assertEqual(j.latest("V25")["method"],A)
            db.close()

    def test_watch_blocks_stale_m5_without_blocking_legacy(self):
        a={"status":"waiting","issues":{},"execution_issues":{"M5":"stale"},"research_v4":{"watch":"buy"},"research_v3":{"watch":"buy"}}
        self.assertEqual(v2_market_watch(a,{"stale":False},version="research_v4"),"unavailable")
        self.assertEqual(v2_market_watch(a,{"stale":False},version="research_v3"),"buy")

if __name__=="__main__":unittest.main()
