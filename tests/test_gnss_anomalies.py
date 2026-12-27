"""Offline regression coverage for the GNSS history report."""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import tempfile
import unittest

from src.analytics import gnss_anomalies as gnss

NOW = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)


def insert(path, node, time, lat, lon, *, packet_type="position", decrypted=1, protocol="meshtastic"):
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO packets VALUES(NULL,?,?,?,?,?,?)",
                   (node, time, json.dumps({"latitude":lat,"longitude":lon}), packet_type, protocol, decrypted))


class TestGNSSAnomalies(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.database = Path(tmp.name) / "packets.sqlite"
        with sqlite3.connect(self.database) as db:
            db.execute("""CREATE TABLE packets (
                id INTEGER PRIMARY KEY, source_id TEXT, timestamp TEXT,
                decoded_payload TEXT, packet_type TEXT, protocol TEXT, decrypted INTEGER)""")

    def test_distance_and_validation(self):
        self.assertAlmostEqual(gnss.distance_km((0, 179.9), (0, -179.9)), 22.24, delta=.1)
        self.assertAlmostEqual(gnss.distance_km((90,0),(-90,0)), 20015, delta=1)
        for bad in ('null','[]','{}','{"latitude":true,"longitude":2}',
                    '{"latitude":91,"longitude":2}','{"latitude":0,"longitude":0}',
                    '{"latitude":NaN,"longitude":1}','invalid'):
            assert gnss.coordinates(bad) is None


    def test_jumps_do_not_replace_baseline_and_latest_days_are_excluded(self):
        database = self.database
        insert(database,"a","2026-12-24T09:00:00+00:00",50,30)
        insert(database,"!A","2026-12-24T09:01:00+00:00",-12,-77)
        insert(database,"a","2026-12-24T09:02:00+00:00",-12,-77)
        insert(database,"a","2026-12-24T09:03:00+00:00",50.001,30)
        insert(database,"a","2026-12-24T09:04:00+00:00",0,0)
        insert(database,"a","2026-12-24T09:05:00+00:00",-12,-77,decrypted=0)
        insert(database,"a","2026-12-24T09:06:00+00:00",-12,-77,packet_type="text")
        insert(database,"a","2026-12-24T09:07:00+00:00",-12,-77,protocol="meshcore")
        insert(database,"a","2026-12-26T09:00:00+00:00",50,30)
        report=gnss.summarize(database,7,NOW)
        day=next(x for x in report["days"] if x["date"]=="2026-12-24")
        assert (day["positions"],day["comparable"],day["suspected"])==(4,3,2)
        assert set(day)=={"date","positions","comparable","suspected"}
        assert report["days"][-1]["date"]=="2026-12-25"
        assert not report["origin_cells"]
        assert not report["recent_cells"]
        assert report["unknown_origin"]==0
        assert report["below_map_threshold"]==2
        assert "source_id" not in json.dumps(report)


    def test_historical_cell_requires_distinct_nodes(self):
        database = self.database
        for n in range(2):
            insert(database,str(n),"2026-12-24T09:00:00+00:00",50,30)
            insert(database,str(n),"2026-12-24T09:01:00+00:00",-12.34,-77.12)
            insert(database,str(n),"2026-12-24T09:02:00+00:00",50,30)
        report=gnss.summarize(database,7,NOW)
        south,west,north,east=gnss.cell_for_position((50,30))
        assert report["origin_cells"]==[{"south":south,"west":west,"north":north,"east":east,"observations":2,
            "distinct_sources":2,"daily_observations":[{"date":"2026-12-24","observations":2}],"daily_withheld":0}]

    def test_nearest_place_and_recent_regions_are_local_and_sorted(self):
        place=gnss.nearest_place(-12.0461,-77.052)
        assert place["city"]=="Lima" and place["country"]=="Peru"
        assert place["distance_km"]==0
        for n in range(2):
            insert(self.database,"a"+str(n),"2026-12-23T09:00:00+00:00",-12.0461,-77.052)
            insert(self.database,"a"+str(n),"2026-12-23T09:01:00+00:00",-33.8688,151.2093)
            insert(self.database,"a"+str(n),"2026-12-23T09:02:00+00:00",-12.0461,-77.052)
            insert(self.database,"b"+str(n),"2026-12-24T09:00:00+00:00",35.6762,139.6503)
            insert(self.database,"b"+str(n),"2026-12-24T09:01:00+00:00",-12.0461,-77.052)
            insert(self.database,"b"+str(n),"2026-12-24T09:02:00+00:00",35.6762,139.6503)
        report=gnss.summarize(self.database,7,NOW)
        recent=report["recent_cells"]
        assert [c["last_detected"] for c in recent]==["2026-12-24","2026-12-23"]
        assert recent[0]["place"]["country"]=="Japan"
        assert recent[1]["place"]["country"]=="Peru"
        assert set(recent[0])=={"south","west","north","east","observations","last_detected","place",
                                 "distinct_sources","daily_observations","daily_withheld"}

    def test_daily_details_require_distinct_sources_per_day(self):
        for day, nodes in [("2026-12-23",["a","b"]),("2026-12-24",["a"])]:
            for node in nodes:
                insert(self.database,node,day+"T09:00:00+00:00",38,25)
                insert(self.database,node,day+"T09:01:00+00:00",-12,-77)
                insert(self.database,node,day+"T09:02:00+00:00",38,25)
        report=gnss.summarize(self.database,7,NOW)
        cell=report["origin_cells"][0]
        self.assertEqual(cell["observations"],3)
        self.assertEqual(cell["distinct_sources"],2)
        self.assertEqual(cell["daily_observations"],[{"date":"2026-12-23","observations":2}])
        self.assertEqual(cell["daily_withheld"],1)

    def test_unconfirmed_origin_remains_unknown(self):
        for n in range(2):
            insert(self.database,str(n),"2026-12-24T09:00:00+00:00",50,30)
            insert(self.database,str(n),"2026-12-24T09:01:00+00:00",-12,-77)
        report=gnss.summarize(self.database,7,NOW)
        assert report["unknown_origin"]==2
        assert not report["origin_cells"]
        assert not report["recent_cells"]

    def test_confirmed_prior_region_and_repeated_jumps(self):
        for n in range(2):
            insert(self.database,str(n),"2026-12-24T09:00:00+00:00",38,25)
            insert(self.database,str(n),"2026-12-24T09:02:00+00:00",38,25)
            insert(self.database,str(n),"2026-12-24T09:03:00+00:00",-12,-77)
            insert(self.database,str(n),"2026-12-24T09:04:00+00:00",-33.8,151.2)
        report=gnss.summarize(self.database,7,NOW)
        assert report["unknown_origin"]==0
        south,west,north,east=gnss.cell_for_position((38,25))
        assert report["origin_cells"]==[{"south":south,"west":west,"north":north,"east":east,"observations":4,
            "distinct_sources":2,"daily_observations":[{"date":"2026-12-24","observations":4}],"daily_withheld":0}]

    def test_grid_center_within_ten_km_at_all_latitudes(self):
        for lat in (-90,-89.999,-89.9,-85,-70,-45,-12.34,-0.1,0,0.1,45,50,70,85,89.9,89.999,90):
            for lon in (-180,-179.999,-77.12,-0.001,0,30,179.999,180):
                south,west,north,east=gnss.cell_for_position((lat,lon))
                center=((south+north)/2,(west+east)/2)
                for point in ((lat,lon),(south,west),(south,east),(north,west),(north,east)):
                    self.assertLessEqual(gnss.distance_km(point,center),10)
                self.assertLessEqual(south-1e-9,lat)
                self.assertLessEqual(lat,north+1e-9)
                self.assertLessEqual(west-1e-9,lon)
                self.assertLessEqual(lon,east+1e-9)


    def test_stale_baseline_not_classified_and_utc_midnight(self):
        database = self.database
        insert(database,"a","2026-12-22T06:00:00+00:00",50,30)
        insert(database,"a","2026-12-24T00:01:00+00:00",-12,-77)
        report=gnss.summarize(database,7,NOW)
        day=next(x for x in report["days"] if x["date"]=="2026-12-24")
        assert (day["positions"],day["comparable"],day["suspected"])==(1,0,0)


    def test_report_uses_only_packet_data_and_utc(self):
        # A stray file in the data directory does not participate in analysis.
        path=self.database.parent/"other-daily.csv"
        path.write_text("date,value\n2026-12-25,3600\n")
        report=gnss.summarize(self.database,7,NOW)
        assert report["timezone"]=="UTC"
        assert all(set(d)=={"date","positions","comparable","suspected"} for d in report["days"])
        assert path.read_text()=="date,value\n2026-12-25,3600\n"

    def test_report_limits(self):
        database = self.database
        with self.assertRaises(ValueError):
            gnss.summarize(database,31,NOW)
        old = gnss.MAX_ROWS
        self.addCleanup(setattr, gnss, "MAX_ROWS", old)
        gnss.MAX_ROWS = 1
        insert(database,"a","2026-12-24T09:00:00+00:00",50,30)
        insert(database,"a","2026-12-24T09:01:00+00:00",51,30)
        with self.assertRaises(ValueError):
            gnss.summarize(database,7,NOW)
