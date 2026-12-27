"""Persistent append-only research event log. No trades are sent."""
import json
import sqlite3
from pathlib import Path

class Journal:
    def __init__(self,path):
        Path(path).parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS events(
        seq INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, setup_id TEXT NOT NULL,
        status TEXT NOT NULL, at INTEGER NOT NULL, payload TEXT NOT NULL,
        UNIQUE(setup_id,status))""")
        self.db.commit()

    def record(self,symbol,setup,status,now):
        self.db.execute("INSERT OR IGNORE INTO events(symbol,setup_id,status,at,payload) VALUES(?,?,?,?,?)",
                       (symbol,setup["id"],status,now,json.dumps(setup,allow_nan=False)))
        self.db.commit()

    def latest(self,symbol):
        rows=self.db.execute("""SELECT * FROM events WHERE symbol=? AND seq IN
          (SELECT MAX(seq) FROM events WHERE symbol=? GROUP BY setup_id) ORDER BY seq DESC""",
          (symbol,symbol)).fetchall()
        return [self.decode(r) for r in rows]

    @staticmethod
    def decode(r):
        return {"seq":r[0],"symbol":r[1],"id":r[2],"status":r[3],"at":r[4],"setup":json.loads(r[5])}

    def history(self,limit=100):
        return [self.decode(r) for r in self.db.execute("SELECT * FROM events ORDER BY seq DESC LIMIT ?",(limit,))]

    def update(self,analysis,m15,now):
        symbol=analysis["symbol"]
        prior=self.latest(symbol)
        for event in prior:
            if event["status"] not in ("developing","confirmed_research"):
                continue
            setup=event["setup"]
            # No missed-invalidation claims when the relevant feed is incomplete.
            if "M15" in analysis["issues"]:
                continue
            after=setup.get("entry_time") or setup["created_from"]
            for candle in m15:
                if candle["time"]<after or candle["time"]+900>now:
                    continue
                invalid=candle["close"]<=setup["invalidation"] if setup["side"]=="buy" else candle["close"]>=setup["invalidation"]
                if invalid:
                    self.record(symbol,{**setup,"outcome_candle":candle["time"]},"invalidated",now)
                    break
            else:
                # Only developing theses expire when their M30 observation window ends.
                if event["status"]=="developing" and (now-setup["created_from"]>6*1800 or (not analysis["issues"] and analysis.get("direction")!=setup["side"])):
                    self.record(symbol,setup,"expired",now)
        setup=analysis.get("setup")
        if not setup:
            return
        prev={x["id"]:x for x in self.latest(symbol)}.get(setup["id"])
        if prev and prev["status"] in ("invalidated","expired"):
            analysis.update(setup=None,status="waiting",reason="This specific sweep thesis is closed; waiting for a new setup.")
            return
        if prev and prev["status"]=="confirmed_research":
            analysis.update(setup=prev["setup"],status="confirmed_research",reason="Previously recorded research confirmation; not a new entry.")
            return
        status=analysis["status"]
        if status=="confirmed_research" and not (prev and prev["status"]=="developing" and prev["at"]<=setup["entry_time"]-900):
            # Prevent claiming a historical signal when coming online after the trigger.
            status="developing"
            setup={**setup,"entry":None,"entry_time":None,"target":None}
            setup.pop("trigger",None)
            analysis.update(setup=setup,status=status,reason="Initial observation made after the trigger began; waiting for fresh confirmation.")
        self.record(symbol,setup,status,now)
