import base64, io, unittest
from PIL import Image
from app.vision import FRAMES, chart_image, resolve, track
def candle(t,o,h,l,c):return {"time":t,"open":o,"high":h,"low":l,"close":c}
def fixture():
    frames={f:[candle(0,100,120,95,105),candle(300,103,110,100,106),candle(600,102,108,98,104)] for f in FRAMES}
    # 2R+ target relative to M5 trigger and stop
    frames["H1"][0]["high"]=140
    frames["H1"][0]["low"]=75
    snap={"symbol":"V25","as_of":1500,"pip":0.1,"frames":frames}
    ref=lambda f,i,k:{"frame":f,"index":i,"field":k}
    ans={"side":"buy","biases":{f:"bullish" for f in FRAMES},"liquidity":ref("M5",1,"low"),"confirmation":ref("M5",2,"high"),"invalidation":ref("M5",0,"low"),"target":ref("H1",0,"high"),"reason":"Sweep and reclaim"}
    return snap,ans
class VisionTest(unittest.TestCase):
    def test_render_and_anchor_resolution(self):
        snapshot,answer=fixture()
        img=Image.open(io.BytesIO(base64.b64decode(chart_image("V25","M5",snapshot["frames"]["M5"]).split(",")[1])))
        self.assertEqual(img.size,(1080,600))
        d=resolve(snapshot,answer);self.assertEqual(d["confirmation"]["price"],108);self.assertAlmostEqual(d["stop_loss"],94.9)
    def test_no_invented_anchors(self):
        s,a=fixture();a["confirmation"]["index"]=99
        with self.assertRaises(ValueError):resolve(s,a)
    def test_no_backdated_fill(self):
        s,a=fixture();d=resolve(s,a);d["published_at"]=1800
        bars=[candle(600,103,106,98,102),candle(900,103,110,102,109),candle(1200,109,110,107,109),candle(1500,109,112,107,109)]
        r=track(d,bars,1800)
        self.assertEqual(r["stage"],"ready");self.assertEqual(r["confirmation_at"],900);self.assertIsNone(r["entry_at"])
        r=track(d,bars+[candle(1800,109,112,107,110)],2100)
        self.assertEqual(r["stage"],"entered");self.assertEqual(r["entry_at"],1800)
    def test_old_confirmed_setup_is_marked_missed_and_never_backfilled(self):
        s,a=fixture();s["as_of"]=10800;d=resolve(s,a)
        # Legacy row persisted with recent-only scan floor; recover the older visible sweep.
        d["search_at"]=3600;d["published_at"]=10860
        bars=[candle(600,103,106,98,102),candle(900,103,110,102,109)]
        bars += [candle(t,110,112,109,110) for t in range(1200,10800,300)]
        r=track(d,bars,10860)
        self.assertEqual(r["stage"],"missed")
        self.assertEqual(r["sweep_at"],600)
        self.assertEqual(r["confirmation_at"],900)
        self.assertIsNone(r["entry_at"])
    def test_invalidation(self):
        s,a=fixture();d=resolve(s,a);d["published_at"]=1800
        r=track(d,[candle(600,103,106,94,102)],900)
        self.assertEqual(r["stage"],"invalidated")
    def test_sell_sign_and_targets(self):
        s,a=fixture();a.update(side="sell",liquidity={"frame":"M5","index":1,"field":"high"},confirmation={"frame":"M5","index":2,"field":"low"},invalidation={"frame":"M5","index":0,"field":"high"},target={"frame":"H1","index":0,"field":"low"})
        d=resolve(s,a);d["published_at"]=1800
        r=track(d,[candle(600,108,112,103,105),candle(900,105,106,96,97),candle(1200,97,99,96,97),candle(1500,97,99,96,97),candle(1800,97,99,96,97)],2100)
        self.assertEqual(r["stage"],"entered");self.assertLess(r["plan"]["targets"][0],r["plan"]["entry"])
    def test_unconfirmed_never_fills(self):
        s,a=fixture();d=resolve(s,a);d["published_at"]=900
        r=track(d,[candle(600,103,106,101,103),candle(900,103,109,101,108)],1200)
        self.assertEqual(r["stage"],"watch");self.assertIsNone(r["entry_at"])
    def test_wait_retains_valid_context_anchors(self):
        s,a=fixture()
        a.update(side="wait",major_support={"frame":"H1","index":0,"field":"low"},major_resistance={"frame":"H1","index":0,"field":"high"})
        d=resolve(s,a)
        self.assertEqual(d["major_support"]["price"],75)
        self.assertEqual(d["major_resistance"]["price"],140)
        self.assertIsNone(track(d,[],1800)["plan"])
    def test_incremental_tracking_survives_rolling_history(self):
        s,a=fixture();d=resolve(s,a);d["published_at"]=1800
        bars=[candle(600,103,106,98,102),candle(900,103,110,102,109),candle(1200,109,110,107,109),candle(1500,109,112,107,109),candle(1800,109,112,107,110)]
        first=track(d,bars,2100)
        self.assertEqual(first["stage"],"entered")
        update=track(d,[candle(2100,110,123,108,122)],2400,first)
        self.assertEqual(update["entry_at"],1800)
        self.assertEqual(update["hit_count"],1)
        finish=track(d,[candle(2400,122,124,94,100)],2700,update)
        self.assertEqual(finish["stage"],"stopped")
        self.assertEqual(finish["hit_count"],1)
        self.assertEqual(track(d,[],3000,finish),finish)
    def test_gap_retains_entry_but_not_live_status(self):
        s,a=fixture();d=resolve(s,a);d["published_at"]=1800
        bars=[candle(600,103,106,98,102),candle(900,103,110,102,109),candle(1200,109,110,107,109),candle(1500,109,112,107,109),candle(1800,109,112,107,110)]
        first=track(d,bars,2100)
        gap=track(d,[candle(2400,110,124,108,122)],2700,first)
        self.assertEqual(gap["stage"],"unavailable")
        self.assertEqual(gap["entry_at"],1800)
        self.assertEqual(gap["last_processed"],1800)
        self.assertEqual(gap["hit_count"],0)
    def test_expired_watch_cannot_enter_from_a_late_sweep(self):
        s,a=fixture();d=resolve(s,a);d["published_at"]=1800
        bars=[candle(t,104,106,101,104) for t in range(600,23400,300)]
        bars += [candle(23400,103,106,98,102),candle(23700,103,110,102,109),candle(24000,109,112,107,110)]
        result=track(d,bars,24300)
        self.assertEqual(result["stage"],"expired")
        self.assertIsNone(result["entry_at"])
if __name__=="__main__":unittest.main()
