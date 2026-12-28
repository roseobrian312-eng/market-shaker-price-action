import unittest
from app.apa import plan_for
from app.market_data import volatility_catalog,market_label

def bar(t,low,high,open_,close):
    return {"time":t,"low":low,"high":high,"open":open_,"close":close}

class CatalogueTests(unittest.TestCase):
    def test_filters_real_standard_and_one_second(self):
        def row(n,code,suspended=0):
            return {"underlying_symbol_name":n,"underlying_symbol":code,"market":"synthetic_index","pip_size":0.01,"is_trading_suspended":suspended}
        c=volatility_catalog([row("Volatility 50 Index","R_50"),row("Volatility 10 (1s) Index","1HZ10V"),
                              row("Volatility 250 (1s) Index","1HZ250V"),row("High Frequency Volatility 50 Index","HF"),
                              row("Volatility 75 Index","R_75",1),row("Boom 1000 Index","BOOM1000")])
        self.assertEqual(list(c),["V10 1S","V50","V250S"])
        self.assertEqual(c["V250S"]["speed"],"1s")
        self.assertEqual(market_label("V10 1S"),"Volatility 10 (1s)")

class PlanTests(unittest.TestCase):
    def test_buy_prices_direction_and_untouched_targets(self):
        z={"side":"buy","lower":90,"upper":92,"frame":"H1","kind":"invalidation_point","at":0,"basis_time":0}
        targets=[{"side":"buy","price":p,"frame":"H1","at":0,"known_at":0} for p in (94,100,103)]
        p=plan_for(z,targets,{"M15":[]},{"events":[]},10000,95,.1)
        self.assertEqual(p["entry"],92)
        self.assertAlmostEqual(p["stop_loss"],89.9)
        self.assertEqual([t["price"] for t in p["targets"]],[94.1,96.2,98.3])
        self.assertEqual(p["status"],"watch")
        self.assertEqual(p["rr"],3.0)
    def test_sell_mirrored_and_no_fake_target(self):
        z={"side":"sell","lower":108,"upper":110,"frame":"H4","kind":"break_retest","at":0,"basis_time":0}
        targets=[{"side":"sell","price":p,"frame":"H1","at":0,"known_at":0} for p in (107,100,95)]
        p=plan_for(z,targets,{"M15":[]},{"events":[]},10000,105,.1)
        self.assertEqual(p["entry"],108)
        self.assertAlmostEqual(p["stop_loss"],110.1)
        self.assertEqual([t["price"] for t in p["targets"]],[105.9,103.8,101.7])
        self.assertIsNone(plan_for(z,[],{"M15":[]},{"events":[]},10000,105,.1))
    def test_reaction_is_not_confirmation_and_close_invalidates(self):
        z={"side":"buy","lower":90,"upper":92,"frame":"H1","kind":"break_retest","at":0,"basis_time":0}
        target={"side":"buy","price":120,"frame":"H4","at":0,"known_at":0}
        bars=[bar(900,91,95,92,94)]
        m15={"events":[]}
        p=plan_for(z,[target],{"M15":bars},m15,1800,94,.1)
        self.assertEqual(p["status"],"reaction")
        m15["events"]=[{"direction":"bullish","time":900,"displacement":True}]
        self.assertEqual(plan_for(z,[target],{"M15":bars},m15,1800,94,.1)["status"],"trigger_observed")
        bars.append(bar(1800,88,95,94,89))
        self.assertEqual(plan_for(z,[target],{"M15":bars},m15,2700,94,.1)["status"],"watch")

if __name__=="__main__":unittest.main()
