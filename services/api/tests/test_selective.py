import sqlite3,unittest
from copy import deepcopy
from unittest.mock import patch
from app.selective import VERSION,strong_pools,target_pool,candidate_closed,watch
from app.signals import SignalJournal,advance
from app.liquidity import _available_pools
from test_liquidity import fixture,bar

def context(bias="bullish"):
    return {f:{"bias":bias,"protected":90,"protected_at":0,"break_at":0,
               "break_level":110,"kind":"BOS","range_low":90,"range_high":125}
            for f in ("D1","H4","H1")}

class Selective(unittest.TestCase):
    def test_evidence_is_not_just_a_swing_and_is_causal(self):
        sec=3600
        bars=[bar(i*sec,100,99.5,100.5) for i in range(40)]
        # Minor swing, no large departure, no confirmed equal or opposite BOS.
        bars[14]=bar(14*sec,100,99.4,100.6)
        self.assertFalse(strong_pools({"H1":bars[:20]},"H1"))
        # Strong new external low. Confirmation requires three subsequent bars.
        bars[23]=bar(23*sec,96.5,95,97)
        bars[24]=bar(24*sec,98,97,99)
        bars[25]=bar(25*sec,99,98,100)
        bars[26]=bar(26*sec,100,99,101)
        before=strong_pools({"H1":bars[:26]},"H1")
        after=strong_pools({"H1":bars[:27]},"H1")
        self.assertFalse(any(a["price"]==95 for a in before))
        low=next(a for a in after if a["price"]==95)
        self.assertEqual(low["known_at"],27*sec)
        self.assertEqual(low["strength"],"external prominence")
        self.assertEqual(next(a for a in strong_pools({"H1":bars},"H1") if a["price"]==95),low)

    def test_only_one_nearest_strong_directional_target(self):
        h,now,a,p=fixture()
        rows=[{"frame":f,"price":price,"side":"sell","at":0,"known_at":0,"strength":"external prominence"}
              for f,price in (("M30",104),("H1",115),("H4",128),("D1",132),("H1",94))]
        with patch("app.selective.untouched",return_value=rows) as pool:
            result=target_pool(h,"buy",103)
            self.assertEqual(len(result),1)
            self.assertEqual(result[0]["price"],115)
            self.assertEqual(result[0]["side"],"buy")
            self.assertEqual(pool.call_args.args[1],"sell")

    def test_direction_and_real_retest(self):
        h,now,a,p=fixture()
        a={**a,"strength":"equal extremes"}
        target={"frame":"H4","price":130,"side":"buy","at":0,"known_at":0}
        with patch("app.selective.structure_context",return_value=context()),patch("app.liquidity._available_pools",side_effect=lambda h,side,*args:[a] if side=="buy" else []),patch("app.selective.target_pool",return_value=[target]):
            s=candidate_closed("V25",h,.1)
            self.assertIsNotNone(s);self.assertEqual(s["method"],VERSION)
            self.assertEqual(s["plan"]["entry"],102)
            self.assertEqual(s["plan"]["entry_mode"],"retest")
            self.assertEqual(s["plan"]["stop_loss"],96.9)
            self.assertEqual(s["plan"]["objective"]["price"],130)
            self.assertIsNone(s["filled_at"])
            advance(s,bar(now,102,101.8,103,102.8))
            self.assertEqual(s["filled_at"],now)
            self.assertEqual(s["hits"],[])
            db=sqlite3.connect(":memory:");j=SignalJournal(db,VERSION);j.save(s)
            self.assertEqual(j.for_symbol("V25")[0]["id"],s["id"])
            self.assertEqual(j.for_symbol("V10"),[])
            self.assertIsNone(SignalJournal(db).latest("V25"))
        with patch("app.selective.structure_context",return_value=context("bearish")),patch("app.liquidity._available_pools",side_effect=lambda h,side,*args:[a] if side=="buy" else []):
            self.assertIsNone(candidate_closed("V25",h,.1))

    def test_watch_displays_only_directional_target_and_sweep(self):
        h,now,a,_=fixture();a={**a,"strength":"equal extremes","price":90}
        b={**a,"price":80};target={**a,"price":120}
        with patch("app.selective.structure_context",return_value=context()),patch("app.selective.target_pool",return_value=[target]),patch("app.selective._sweeps",return_value=[]),patch("app.selective.untouched",return_value=[a,b]):
            w=watch("V25",h,now)
            self.assertEqual(w["watch"],"buy")
            self.assertEqual(w["zone"]["level"],90)
            self.assertEqual(w["zone"]["kind"],"sweep_watch")
            self.assertEqual([z["kind"] for z in w["major"]],["target_liquidity"])
            self.assertEqual(w["major"][0]["level"],120)
        with patch("app.selective.structure_context",return_value=context("undetermined")):
            self.assertEqual(watch("V25",h,now)["major"],[])

if __name__=="__main__":unittest.main()
