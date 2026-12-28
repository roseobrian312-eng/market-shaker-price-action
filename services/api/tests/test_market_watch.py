import unittest
from app.main import market_watch

class MarketWatchTests(unittest.TestCase):
    def test_watch_matches_chart_focus(self):
        analysis={"status":"waiting","issues":{}}
        quote={"stale":False}
        for side in ("buy","sell","both","wait"):
            self.assertEqual(market_watch(analysis,quote,{"focus":side}),side)

    def test_never_show_watch_on_stale_or_missing_data(self):
        analysis={"status":"waiting","issues":{}}
        self.assertEqual(market_watch(analysis,{"stale":True},{"focus":"buy"}),"unavailable")
        self.assertEqual(market_watch({"status":"waiting","issues":{"M15":"stale"}},{"stale":False},{"focus":"sell"}),"unavailable")
        self.assertEqual(market_watch({},None,{"focus":"buy"}),"loading")

if __name__=="__main__": unittest.main()
