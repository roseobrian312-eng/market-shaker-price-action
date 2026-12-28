import unittest
import sqlite3
from unittest.mock import patch
from app.refined import VERSION, closed_rejection, precise_plan, candidate_v2, watch_v2
from app.signals import SignalJournal, configure_management, advance
from test_signals import signal, bar

def zone(side="buy"):
    return {"id":"z","side":side,"kind":"new_invalidation","basis_time":0,"lower":98,"upper":100,
            "level":98,"watch_eligible":True,"plan":{"reaction_at":1800,"trigger_at":3600,"status":"trigger_observed"}}

class RefinedTests(unittest.TestCase):
    def test_rejection_requires_closed_interacting_directional_bar(self):
        z=zone()
        c={"time":1800,"open":99,"low":97,"high":102,"close":101}
        self.assertIsNone(closed_rejection(z,[c],3599))
        self.assertEqual(closed_rejection(z,[c],3600),c)
        self.assertIsNone(closed_rejection(z,[dict(c,low=100.1)],3600))
        self.assertIsNone(closed_rejection(z,[dict(c,close=99)],3600))
        self.assertIsNone(closed_rejection(dict(z,basis_time=3600),[c],3600))

    def test_structural_retest_entry_stop_and_objective(self):
        from app.price_map import FRAMES
        z=zone()
        event={"time":2700,"broken_level":101,"price":103,"direction":"bullish"}
        rejection={"time":0,"low":97,"high":102}
        h={f:[] for f in FRAMES}
        h["M15"]=[bar(900,96,100),bar(1800,99,101),bar(2700,100,104)]
        with patch("app.refined.target_levels",return_value=[{"side":"buy","frame":"H4","price":120,"at":0}]):
            p=precise_plan(z,event,rejection,h,3600,.1)
            self.assertEqual(p["entry"],101)
            self.assertEqual(p["stop_loss"],95.9)
            self.assertEqual(p["invalidation"],96)
            self.assertEqual(len(p["targets"]),3)
            self.assertIsNone(precise_plan(z,dict(event,broken_level=99),rejection,h,3600,.1))
        with patch("app.refined.target_levels",return_value=[{"side":"buy","frame":"H4","price":106,"at":0}]):
            self.assertIsNone(precise_plan(z,event,rejection,h,3600,.1))

    def test_wait_for_h1_alignment_and_fresh_displacement(self):
        from app.price_map import FRAMES
        h={f:[bar(2700,99,103)] for f in FRAMES}
        e={"time":2700,"displacement":True,"direction":"bullish"}
        def structure(_,seconds,now):
            return {"bias":"bearish" if seconds==3600 else "bullish","events":[e]}
        with patch("app.refined.data_issue",return_value=None),patch("app.refined.analyse_structure",side_effect=structure):
            self.assertIsNone(candidate_v2("V25",h,3600,.1,catalog={"candidates":[zone()]}))
        with patch("app.refined.data_issue",return_value=None),patch("app.refined.analyse_structure",return_value={"bias":"bullish","events":[dict(e,time=1800)]}):
            self.assertIsNone(candidate_v2("V25",h,3600,.1,catalog={"candidates":[zone()]}))
        a={"frames":{f:{"bias":"bearish" if f=="H1" else "bullish"} for f in FRAMES}}
        self.assertEqual(watch_v2(a,{"candidates":[zone()]},h,3600)["watch"],"wait")

    def test_fixed_tp_and_stop(self):
        s=configure_management(signal(n=4),"fixed2")
        advance(s,bar(900,99,101));advance(s,bar(1800,99,102))
        advance(s,bar(2700,97,103))
        self.assertEqual(s["net_r"],-1)
        s=configure_management(signal(n=4),"fixed2")
        advance(s,bar(900,99,105));self.assertFalse(s["hits"])
        advance(s,bar(1800,99,105));self.assertEqual(s["net_r"],2)
        self.assertIsNone(configure_management(signal(n=2),"fixed3"))

    def test_break_even_next_bar_only_and_same_bar_priority(self):
        s=configure_management(signal(n=2),"be1")
        advance(s,bar(900,99,101));advance(s,bar(1800,99,102))
        self.assertEqual(s["state"],"active")
        advance(s,bar(2700,99,105))
        self.assertEqual(s["net_r"],.5)
        s=configure_management(signal(n=2),"be1")
        advance(s,bar(900,99,101));advance(s,bar(1800,97,105))
        self.assertEqual(s["net_r"],-1)

    def test_separate_journals(self):
        db=sqlite3.connect(":memory:")
        v1=SignalJournal(db);v2=SignalJournal(db,VERSION)
        s=signal();v1.save(s);self.assertIsNone(v2.latest("V25"))
        v2.save(dict(s,method=VERSION,state="active"))
        self.assertEqual(v1.latest("V25")["state"],"ready")
        self.assertEqual(v2.latest("V25")["state"],"active")
        db.close()
