import asyncio
import json
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import httpx

from app import ai
from app.config import settings
from app.price_map import validate_selection, make_map, current_map

def zone(ident,side,low,high,frame="H4",eligible=True):
    return {"id":ident,"side":side,"frame":frame,"lower":low,"upper":high,
            "level":low if side=="buy" else high,"at":100,"touches":2,"kind":"reaction","watch_eligible":eligible}

def sample():
    return {"version":2,"symbol":"V25","as_of":18000,"reference":100,"signature":"abc",
            "candidates":[zone("B","buy",98,99),zone("S","sell",102,103),zone("W","buy",70,99,eligible=False),
                          zone("O","sell",98.5,104)],
            "default":{"buy_zone_id":"B","sell_zone_id":"S","major_level_ids":["B","S"],"focus":"wait"}}

class MapTests(unittest.TestCase):
    def test_reject_fabricated_wrong_side_wide_overlapping(self):
        c=sample()
        for changes in ({"buy_zone_id":"fake"},{"buy_zone_id":"S"},{"buy_zone_id":"W"},{"sell_zone_id":"O"},{"major_level_ids":["B","B"]}):
            with self.assertRaises(ValueError):validate_selection(c,{**c["default"],**changes})
    def test_stale_and_invalidated_map(self):
        c=sample();selection={**c["default"],"focus":"buy"}
        review={"symbol":"V25","mode":"market_data_review","at":18000,"snapshot_at":18000,"selection":selection}
        self.assertEqual(current_map(c,review,[],18001,"buy")["source"],"ai")
        self.assertEqual(current_map(c,review,[{"time":18000,"close":97}],18900,"buy")["source"],"structure")
        self.assertEqual(current_map(c,review,[],40000,"buy")["source"],"structure")
        self.assertEqual(make_map(c,selection,18000,None)["focus"],"wait")

class AITest(unittest.IsolatedAsyncioTestCase):
    async def test_manual_selection_persists_and_screenshot_does_not(self):
        c=sample()
        answer=c["default"]
        runner=ai.AIReviewer(SimpleNamespace(db=sqlite3.connect(":memory:")))
        class FakeClient:
            def __init__(self,timeout):pass
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
            async def post(self,url,json,headers):
                schema=json["text"]["format"]["schema"]
                self.answer=answer if schema==ai.MAP_SCHEMA else {k:"Short observation" for k in ai.SCHEMA["required"]}
                return httpx.Response(200,json={"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":__import__("json").dumps(self.answer)}]}]})
        with patch.object(settings,"openai_api_key","test-key"),patch.object(settings,"ai_daily_limit",20),patch.object(ai.httpx,"AsyncClient",FakeClient):
            result=await runner.review("V25",{"zone_catalog":c})
            self.assertEqual(result["selection"],answer)
            self.assertEqual(runner.latest("V25")["price_map"]["source"],"ai")
            old=runner.latest("V25")
            img=await runner.review("V25",{"note":"screenshot"},["data:image/png;base64,AA=="])
            self.assertEqual(img["mode"],"screenshot_unverified")
            self.assertEqual(runner.latest("V25"),old)
            self.assertEqual(runner.count(),2)

if __name__=="__main__":unittest.main()
