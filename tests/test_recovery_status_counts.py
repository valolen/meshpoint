import sqlite3
import time
from datetime import datetime, timezone, timedelta
from src.recovery_status import collect_status, decode_status, WIRE, EXTRA, COUNTS

def test_counts_and_precision(tmp_path, monkeypatch):
    import src.recovery_status as status
    path = tmp_path/"db"
    now=datetime.now(timezone.utc).isoformat()
    old=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat()
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE nodes (protocol TEXT,last_heard TEXT)")
        db.executemany("INSERT INTO nodes VALUES (?,?)",[("meshtastic",now),("meshtastic",old),("lorawan",now)])
        db.execute("CREATE TABLE packets (timestamp TEXT,protocol TEXT,via_mqtt INTEGER,rssi REAL,hop_start INTEGER,hop_limit INTEGER,source_id TEXT)")
        db.executemany("INSERT INTO packets VALUES (?,?,?,?,?,?,?)",[(now,"meshtastic",0,-60,3,3,"a"),(now,"meshtastic",0,-60,3,3,"a"),(now,"meshtastic",1,-60,3,3,"b"),(now,"meshtastic",0,-60,3,2,"c"),(old,"meshtastic",0,-60,3,3,"d"),(now,"meshtastic",0,-60,0,0,"e")])
    monkeypatch.setattr(status,"_internet",lambda:1)
    data=collect_status(path,time.monotonic(),True,True,extended=True,counts=True,rssi=-37.399993896484375,snr=8.25)
    assert len(data)==WIRE.size+EXTRA.size+COUNTS.size
    assert len(data)+13<=128
    d=decode_status(data)
    assert (d["total_nodes"],d["active_nodes_24h"],d["direct_nodes_24h"])==(2,1,1)
    assert d["request_rssi"]==-37.4 and d["request_snr"]==8.25
    assert status._mesh_counts(tmp_path/"missing")== (65535,)*3
