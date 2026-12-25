"""python3 -m unittest tests/test_timetable.py, with a made-up timetable"""
import io
import pathlib
import sys
import unittest
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bus"))
from timetable import build, fill, fnv1a, polyline, sign, simplify  # noqa: E402

DAILY = "monday,tuesday,wednesday,thursday,friday,saturday,sunday"


def feed(**changed):
    files = {
        "agency": "agency_id,agency_name,agency_url,agency_timezone\n1,Bas,https://x,Asia/Kuala_Lumpur",
        "routes": "route_id,route_short_name,route_long_name,route_type\nR1,T789,LRT Uni - PPUM,3\nK,KJL,Train,1",
        "stops": "stop_id,stop_name,stop_lat,stop_lon\nA,LRT Uni,3.11,101.66\nB,  PPUM\t2 ,3.12,101.65\nC,Pantai,3.13,101.64\nZ,Broken,0,0",
        "calendar": f"service_id,{DAILY},start_date,end_date\nwk,1,1,1,1,1,0,0,20260101,20271231\nold,1,1,1,1,1,1,1,20200101,20201231",
        "calendar_dates": "service_id,date,exception_type\nwk,20261225,2\nwk,20261226,1",
        "trips": "route_id,service_id,trip_id,trip_headsign,direction_id,shape_id\nR1,wk,t1,Pantai,0,s\nR1,wk,t2,Pantai,0,s\nR1,wk,t3,,1,\nR1,old,t4,Pantai,0,s\nR1,wk,t5,Pantai,0,s\nK,wk,t6,X,0,",
        "stop_times": "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
        "t1,06:00:00,06:00:00,A,1\nt1,,,B,2\nt1,06:10:00,06:10:00,C,10\n"
        "t2,24:30:00,24:30:00,A,1\nt2,24:35:00,24:35:00,B,2\nt2,24:40:00,24:40:00,C,10\n"
        "t3,07:00:00,07:00:00,C,1\nt3,07:03:00,07:03:00,Z,2\nt3,07:09:00,07:09:00,A,3\nt4,06:00:00,06:00:00,A,1\nt4,06:10:00,06:10:00,C,2\nt6,06:00:00,06:00:00,A,1",
        "shapes": "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\ns,3.13,101.64,3\ns,3.11,101.66,1\ns,3.12,101.65,2",
        **changed,
    }
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in files.items():
            z.writestr(f"{k}.txt", v)
    return b.getvalue()


class Timetable(unittest.TestCase):
    def test_a_small_feed(self):
        t, facts = build(feed(), box=(99, 0.8, 120, 8), today=20261225)
        self.assertEqual(t["zone"], "Asia/Kuala_Lumpur")
        self.assertEqual([s[:2] for s in t["stops"]], [["A", "LRT Uni"], ["B", "Ppum 2"], ["C", "Pantai"]])
        self.assertEqual(t["days"], [[31, 20260101, 20271231, [20261226], [20261225]]])
        there, back = t["lines"]
        self.assertEqual((there["no"], there["to"], there["stops"]), ("T789", "Pantai", [0, 1, 2]))
        self.assertEqual((there["runs"], there["trips"]), ([[0, 5, 10]], [0, 0, 360, 0, 0, 1470]))
        self.assertEqual(there["ids"], [fnv1a("t1"), fnv1a("t2")])
        self.assertEqual((back["to"], back["stops"], "shape" in back), ("LRT Uni", [2, 0], False))  # the broken stop is left out
        self.assertEqual((facts["trips"], facts["trips_without_times"]), (3, 1))  # no train, nothing that is over

    def test_every_so_many_minutes(self):
        t, _ = build(feed(frequencies="trip_id,start_time,end_time,headway_secs\nt1,06:00:00,07:00:00,1200"), today=20261225)
        self.assertEqual(t["lines"][0]["trips"], [0, 0, 360, 0, 0, 380, 0, 0, 400, 0, 0, 1470])
        self.assertEqual(t["lines"][0]["ids"][:3], [fnv1a("t1")] * 3)

    def test_over(self):
        t, facts = build(feed(), today=20280101)
        self.assertEqual((t["lines"], t["box"], facts["until"]), ([], None, 20271231))

    def test_names(self):
        self.assertEqual(sign("KL2145 HOTEL SCOTT KL SENTRAL", ""), ("Hotel Scott KL Sentral", "KL2145"))
        self.assertEqual(sign("HAB KG. PANDAN (TIMUR)", "12"), ("Hab Kg. Pandan (Timur)", "12"))
        self.assertEqual(sign("Opp Jalan Nanas 1", "14188"), ("Opp Jalan Nanas 1", "14188"))
        self.assertEqual(sign("SS18", ""), ("SS18", ""))

    def test_parts(self):
        self.assertEqual(fill([0, None, None, 90]), [0, 30, 60, 90])
        self.assertIsNone(fill([0, 10, 5]))
        self.assertIsNone(fill([None, 10]))
        self.assertEqual(fnv1a("a"), 0xE40C292C)
        self.assertEqual(polyline([(-120.2, 38.5), (-120.95, 40.7), (-126.453, 43.252)]), "_p~iF~ps|U_ulLnnqC_mqNvxq`@")
        self.assertEqual(len(simplify([(101 + i / 1e4, 3) for i in range(50)])), 2)


if __name__ == "__main__":
    unittest.main()
