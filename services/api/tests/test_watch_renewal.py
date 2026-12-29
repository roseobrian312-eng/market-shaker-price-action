import unittest
from app.vision_v2 import projection, arm, advance, watch_needs_refresh, fresh_candidates, prospective_candidate, apply_review, renew_saved_geometry
from test_vision_v2 import fixture, candle

class WatchRenewalTests(unittest.TestCase):
    def setUp(self):
        self.plan=projection(fixture(),{},102,1)
        self.watch=arm(self.plan,"V25",1501)

    def test_original_geometry_unchanged(self):
        self.assertEqual(projection(fixture(),{},106,1)["plan"]["entry"],105)
        prospective=projection(fixture(),{},106,1,prospective=True)
        self.assertEqual(prospective["plan"]["entry"],110)
        self.assertEqual(prospective["plan"]["stop_loss"],89)
        self.assertEqual(prospective["plan"]["target"],170)
        self.assertEqual(prospective["plan"]["targets"],[131,152])

    def test_never_arm_behind_quote_or_final_close(self):
        self.assertFalse(prospective_candidate(self.plan,106,104))
        self.assertFalse(prospective_candidate(self.plan,104,106))
        self.assertFalse(prospective_candidate(self.plan,88,104))
        self.assertTrue(prospective_candidate(self.plan,102,104))
        self.assertIsNone(projection(fixture(),{},112,1,prospective=True))

    def test_fresh_candidate_prefers_ai_when_prospective(self):
        ai={**self.plan,"stage":"watch","event_key":"vision:v25:1"}
        candidates=list(fresh_candidates(fixture(),{},ai,102,104,1))
        self.assertEqual(candidates[0]["source_kind"],"ai_v1")
        candidates=list(fresh_candidates(fixture(),{},ai,106,107,1))
        self.assertEqual(len(candidates),1)
        self.assertEqual(candidates[0]["plan"]["entry"],110)

    def test_past_trigger_without_fresh_break_renewed(self):
        d=advance(self.watch,[candle(1500,107,109,106,108),candle(1800,108,111,107,110),
                              candle(2100,110,113,109,112),candle(2400,112,113,108,111)],2700)
        self.assertEqual(d["stage"],"watch")
        self.assertTrue(watch_needs_refresh(d,[candle(1800,108,111,107,110),candle(2100,110,113,109,112),candle(2400,112,113,108,111)]))

    def test_one_r_travelled_without_cross_renewed(self):
        d=advance(self.watch,[candle(1500,106,109,106,108),candle(1800,108,123,107,122)],2100)
        self.assertEqual(d["stage"],"watch")
        self.assertTrue(watch_needs_refresh(d,[candle(1800,108,123,107,122)]))

    def test_real_cross_kept_even_if_price_moves_far(self):
        rows=[candle(1500,102,104,101,103),candle(1800,103,124,102,123)]
        d=advance(self.watch,rows,2100)
        self.assertEqual(d["stage"],"review_pending")
        self.assertFalse(watch_needs_refresh(d,rows))
        self.assertFalse(watch_needs_refresh(apply_review(d,True,"Approved",2100),rows))

    def test_no_renewal_for_still_waiting_or_short_excursion(self):
        rows=[candle(1500,107,109,106,108),candle(1800,108,110,107,109),
              candle(2100,109,110,103,104)]
        d=advance(self.watch,rows,2400)
        self.assertFalse(watch_needs_refresh(d,rows))
        self.assertFalse(watch_needs_refresh({**d,"stage":"entered"},rows))

    def test_renewal_preserves_saved_invalidation_and_objective(self):
        missed={**self.watch,"stage":"missed","watch_renewal":True}
        bars=[candle(1800,106,108,105,107)]
        fresh=renew_saved_geometry(missed,fixture(),bars,107,107)
        self.assertEqual(fresh["confirmation"]["price"],110)
        self.assertEqual(fresh["plan"]["stop_loss"],89)
        self.assertEqual(fresh["plan"]["target"],170)
        self.assertEqual(fresh["source_event_key"],self.watch["event_key"])

    def test_no_saved_renewal_after_stop_or_objective_or_wrong_direction(self):
        missed={**self.watch,"stage":"missed","watch_renewal":True}
        for bar in [candle(1800,106,108,88,107),candle(1800,106,170,105,107)]:
            self.assertIsNone(renew_saved_geometry(missed,fixture(),[bar],107,107))
        f=fixture()
        f["research_v42"]["direction"]="sell"
        self.assertIsNone(renew_saved_geometry(missed,f,[candle(1800,106,108,105,107)],107,107))

if __name__=="__main__":unittest.main()
