import sqlite3,unittest
from unittest.mock import patch
from app.internal import VERSION,EXPANDED,SOURCES,EXPANDED_SOURCES,local_pools,pullback_pool,context_side,candidate_closed,watch
from app.signals import SignalJournal,advance
from app.liquidity import _sweeps
from test_liquidity import fixture,bar

def context():
    return {f:{"bias":"bullish" if f=="H4" else "bearish","protected":90,"protected_at":0,"break_at":0,
               "break_level":110,"kind":"BOS","range_low":90,"range_high":125}
            for f in ("D1","H4","H1")}

class InternalLiquidity(unittest.TestCase):
    def test_internal_pool_requires_causal_departure(self):
        sec=900
        bars=[bar(i*sec,100,99.5,100.5) for i in range(30)]
        bars[12]=bar(12*sec,100,99.4,100.6)
        self.assertFalse(any(p["price"]==99.4 for p in local_pools({"M15":bars[:18]},"M15")))
        bars[20]=bar(20*sec,97,96,98)
        bars[21]=bar(21*sec,98,97,99)
        bars[22]=bar(22*sec,99,98,100)
        self.assertFalse(any(p["price"]==96 for p in local_pools({"M15":bars[:22]},"M15")))
        p=next(p for p in local_pools({"M15":bars[:23]},"M15") if p["price"]==96)
        self.assertEqual(p["known_at"],23*sec)
        self.assertEqual(p["strength"],"internal turn + departure")

    def test_m5_sweeps_only_in_expanded_a(self):
        self.assertIn("M15",SOURCES);self.assertIn("M30",SOURCES)
        self.assertNotIn("M5",SOURCES);self.assertIn("M5",EXPANDED_SOURCES)

    def test_h4_intact_direction_daily_h1_context(self):
        h,now,a,p=fixture()
        with patch("app.internal.structure_context",return_value=context()):
            ctx,side,setup=context_side(h)
            self.assertEqual(side,"buy")
            self.assertEqual(setup,"countertrend")
            self.assertTrue(pullback_pool({"frame":"M15","price":95,"at":10},ctx,"buy"))
            self.assertFalse(pullback_pool({"frame":"M15","price":89,"at":10},ctx,"buy"))
            h["M5"][-1]["close"]=89
            self.assertIsNone(context_side(h)[1])

    def test_pending_entry_and_separate_journal(self):
        h,now,a,_=fixture();a={**a,"frame":"M15","strength":"internal turn + departure"}
        target={"frame":"H4","price":130,"side":"buy","at":0,"known_at":0}
        with patch("app.internal.structure_context",return_value=context()),patch("app.liquidity._available_pools",side_effect=lambda h,side,*args:[a] if side=="buy" else []),patch("app.internal.target_pool",return_value=[target]):
            s=candidate_closed("V25",h,.1)
            self.assertIsNotNone(s);self.assertEqual(s["method"],VERSION)
            self.assertEqual(s["plan"]["confirmation"]["sweep_class"],"internal")
            self.assertEqual(s["pending_bars"],12);self.assertEqual(s["plan"]["entry"],102)
            self.assertIsNone(s["filled_at"]);self.assertEqual(s["state"],"ready")
            advance(s,bar(now,102,101.8,103,102.8))
            self.assertEqual(s["filled_at"],now);self.assertEqual(s["hits"],[])
            db=sqlite3.connect(":memory:");j=SignalJournal(db,VERSION);j.save(s)
            self.assertEqual(j.for_symbol("V25")[0]["id"],s["id"])
            from app.selective import VERSION as V41
            self.assertIsNone(SignalJournal(db,V41).latest("V25"))
            expanded=candidate_closed("V25",h,.1,model=EXPANDED)
            self.assertEqual(expanded["method"],EXPANDED)

    def test_watch_without_directional_target_still_maps_internal_level(self):
        h,now,a,_=fixture();a={**a,"frame":"M15","strength":"internal turn + departure","price":94}
        with patch("app.internal.structure_context",return_value=context()),patch("app.internal.target_pool",return_value=[]),patch("app.internal.sweeps",return_value=[]),patch("app.internal._available_pools",return_value=[a]):
            w=watch("V25",h,now,.1)
            self.assertEqual(w["watch"],"wait")
            self.assertEqual(w["stage"],"watch")
            self.assertEqual(w["zone"]["sweep_class"],"internal")
            self.assertEqual(w["major"],[])
            self.assertIsNone(w["zone"]["plan"])

if __name__=="__main__":unittest.main()
