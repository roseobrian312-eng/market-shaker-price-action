import unittest,sqlite3
from unittest.mock import patch
from app.advanced import (VERSION,external_structure,_sweeps,_internal_break,
    candidate_v3,watch_v3,_side_info,_first_retest,_retest_reaction)
from app.signals import SignalJournal,advance,VERSION as V1
from app.structure import Pivot,find_pivots
from app.price_map import FRAMES

def bar(t,v,low=None,high=None,op=None):
    return {"time":t,"open":v if op is None else op,"close":v,"high":v+.4 if high is None else high,"low":v-.4 if low is None else low}

def fixture():
    # Rising external structure with a recent H1/M30 low sweep; the next
    # internal confirmation breaks a prior known M15 high at 101.
    n=60
    bars=[bar(i*900,99) for i in range(n)]
    bars[-5]=bar((n-5)*900,100,99,101,100)
    bars[-4]=bar((n-4)*900,99,98,100,99)
    bars[-3]=bar((n-3)*900,99,98.5,100,99)
    bars[-2]=bar((n-2)*900,99.5,97,100,98)
    bars[-1]=bar((n-1)*900,102,99.5,102.3,99.6)
    now=n*900; h={"M15":bars}
    for f,sec in FRAMES.items():
        if f!="M15":
            last=(now//sec)*sec-sec
            h[f]=[bar(last-(59-i)*sec,100) for i in range(60)]
    anchor={"frame":"H1","price":98,"at":bars[-8]["time"],"known_at":bars[-6]["time"]}
    sweep={"anchor":anchor,"bar":bars[-2],"extreme":97}
    ctx={"D1":{"bias":"bullish"},"H4":{"bias":"bullish","range_low":90,"range_high":120,"protected":90,"break_at":1234},"H1":{"bias":"bearish"}}
    return h,now,sweep,ctx

class ProtectedStructureTests(unittest.TestCase):
    def test_internal_pullback_does_not_flip_and_wick_does_not_change_bias(self):
        values=[10,12,15,13,11,9,11,13,16,18,16,14,17,18.5,19,17,16,20,21,18]
        bars=[bar(i*900,v) for i,v in enumerate(values)]
        s=external_structure(bars,900,1)
        self.assertEqual(s["bias"],"bullish")
        p=s["protected"]
        # Wick below the external protected point but close above: no flip.
        wick=bar(len(bars)*900,p+.5,low=p-1,high=p+1,op=p+.2)
        self.assertEqual(external_structure(bars+[wick],900,1)["bias"],"bullish")
        close=bar((len(bars)+1)*900,p-1,low=p-1.5,high=p+.2,op=p+.1)
        reversal=external_structure(bars+[wick,close],900,1)
        self.assertEqual(reversal["bias"],"bearish");self.assertEqual(reversal["kind"],"CHoCH")
        self.assertEqual(reversal["break_level"],p)

    def test_same_broken_high_is_not_promoted_repeatedly(self):
        values=[10,12,15,13,11,9,11,13,16,17,18]
        seq=[bar(i*900,v) for i,v in enumerate(values)]
        a=external_structure(seq[:9],900,1);b=external_structure(seq,900,1)
        self.assertEqual(a["break_at"],b["break_at"])
        self.assertEqual(a["protected"],b["protected"])

    def test_daily_context_not_forced_h1_alignment_but_countertrend_requires_it(self):
        self.assertEqual(_side_info({"D1":{"bias":"bullish"},"H4":{"bias":"bullish"},"H1":{"bias":"bearish"}}),("buy","continuation"))
        self.assertEqual(_side_info({"D1":{"bias":"bearish"},"H4":{"bias":"bullish"},"H1":{"bias":"bearish"}}),(None,None))
        self.assertEqual(_side_info({"D1":{"bias":"bearish"},"H4":{"bias":"bullish"},"H1":{"bias":"bullish"}}),("buy","countertrend"))

class SweepTests(unittest.TestCase):
    def test_first_breach_must_reclaim_and_cannot_reuse_consumed_liquidity(self):
        h,now,sweep,ctx=fixture();a=sweep["anchor"];bars=h["M15"]
        with patch("app.advanced.liquidity_anchors",return_value=[a]):
            # The confirmed anchor in the fixture gets first touched at the sweep.
            self.assertEqual(_sweeps(h,"buy")[0]["extreme"],97)
            broken=dict(h,M15=[dict(c) for c in bars])
            broken["M15"][-2]["close"]=97.5
            self.assertEqual(_sweeps(broken,"buy"),[])
            old=dict(h,M15=[dict(c) for c in bars]);old["M15"][-4]["low"]=97.9
            self.assertEqual(_sweeps(old,"buy"),[])
        with patch("app.advanced._pivots",return_value=[Pivot("swing_low",57,59,h["H1"][57]["time"],98)]):
            # No future-confirmed levels are yielded by the actual helper at an earlier cutoff.
            from app.advanced import liquidity_anchors
            self.assertTrue(all(x["known_at"]<=bars[-1]["time"]+900 for x in liquidity_anchors(h,"buy")))

    def test_internal_break_checks_pre_sweep_confirmation_and_fresh_close(self):
        h,_,sweep,_=fixture();bars=h["M15"]; recent=bars[-32:]
        p=Pivot("swing_high",27,29,recent[27]["time"],101)
        # pivot confirmation on the previous bar is known at the sweep open
        p=Pivot("swing_high",26,28,recent[26]["time"],101)
        self.assertEqual(_internal_break(bars,"buy",sweep,[p]),p)
        late=Pivot("swing_high",27,30,recent[27]["time"],101)
        self.assertIsNone(_internal_break(bars,"buy",sweep,[late]))

    def test_signal_has_exact_structure_entry_stop_and_minimum_room(self):
        h,now,sweep,ctx=fixture()
        # Explicit pivot from a closed pre-sweep bar. Mock the isolated structural
        # inputs here and keep all price/target/invalidation validation real.
        recent=h["M15"][-32:];p=Pivot("swing_high",26,28,recent[26]["time"],101)
        levels=[{"price":115,"frame":"H1","side":"buy","at":0},{"price":125,"frame":"H4","side":"buy","at":0}]
        with patch("app.advanced.structure_context",return_value=ctx),patch("app.advanced._sweeps",return_value=[sweep]),patch("app.advanced.find_pivots",return_value=[p]),patch("app.advanced.target_levels",return_value=levels):
            s=candidate_v3("V25",h,now,.1)
            self.assertIsNotNone(s);self.assertEqual(s["plan"]["entry"],101)
            self.assertEqual(s["plan"]["invalidation"],97);self.assertEqual(s["plan"]["stop_loss"],96.9)
            self.assertEqual(s["ready_at"],now);self.assertIsNone(s["filled_at"])
            self.assertEqual(s["plan"]["confirmation"]["protected_h4"],90)
            # Even if a future M15 bar is present, the same closed snapshot is used.
            h["M15"].append(bar(now,500))
            self.assertEqual(candidate_v3("V25",h,now,.1),s)
            with patch("app.advanced.target_levels",return_value=[{"price":106,"frame":"H1","side":"buy","at":0}]):
                self.assertIsNone(candidate_v3("V25",h,now,.1))

    def test_external_retest_is_a_separate_entry_route(self):
        h,now,sweep,ctx=fixture();bars=h["M15"];c=bars[-1]
        a={"frame":"H1","price":100,"at":bars[-6]["time"],"known_at":c["time"],"external_kind":"BOS","protected":95}
        with patch("app.advanced.structure_context",return_value=ctx),patch("app.advanced._sweeps",return_value=[]),patch("app.advanced._break_retest_levels",return_value=[a]),patch("app.advanced.target_levels",return_value=[{"price":120,"frame":"H4","side":"buy","at":0}]):
            s=candidate_v3("V25",h,now,.1)
            self.assertIsNotNone(s);self.assertEqual(s["plan"]["model"],"external_retest")
            self.assertEqual(s["plan"]["entry"],102);self.assertEqual(s["plan"]["stop_loss"],99.4);self.assertEqual(s["plan"]["entry_mode"],"next_open")
            self.assertEqual(s["plan"]["reaction_at"],now);self.assertIsNone(s["filled_at"])
            # The actual next open, not the prior close or the retest level,
            # is the fill. The stop and structural ceiling do not move.
            advance(s,bar(now,103,low=101,high=110,op=102.5))
            self.assertEqual(s["filled_at"],now);self.assertEqual(s["plan"]["entry"],102.5)
            self.assertEqual(s["plan"]["stop_loss"],99.4);self.assertEqual(s["plan"]["targets"][0]["price"],105.6)
            self.assertEqual(s["hits"],[])
            self.assertEqual(s["plan"]["confirmation"]["entry_estimate"],102)
            # Prior failed touch cannot be reused as fresh support.
            old=dict(a,known_at=bars[-3]["time"])
            with patch("app.advanced._break_retest_levels",return_value=[old]):
                self.assertIsNone(candidate_v3("V25",h,now,.1))

    def test_expiration_on_first_target_and_v3_journal_isolation(self):
        h,now,sweep,ctx=fixture();p=Pivot("swing_high",26,28,h["M15"][-6]["time"],101)
        with patch("app.advanced.structure_context",return_value=ctx),patch("app.advanced._sweeps",return_value=[sweep]),patch("app.advanced.find_pivots",return_value=[p]),patch("app.advanced.target_levels",return_value=[{"price":125,"frame":"H4","side":"buy","at":0}]):
            s=candidate_v3("V25",h,now,.1)
        self.assertIsNotNone(s)
        advance(s,bar(now,106,low=105,high=107))
        self.assertEqual(s["state"],"expired");self.assertIsNone(s["filled_at"])
        db=sqlite3.connect(":memory:");v1=SignalJournal(db,V1);v3=SignalJournal(db,VERSION)
        v3.save(s);self.assertIsNone(v1.latest("V25"));self.assertEqual(v3.latest("V25")["id"],s["id"]);db.close()

if __name__=="__main__":unittest.main()
