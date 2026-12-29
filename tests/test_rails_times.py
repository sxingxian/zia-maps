import io
import pathlib
import sys
import unittest
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bus"))
from rails_times import build  # noqa: E402

# A line of five stations, a kilometre apart, and another one that shares the first three
RAILS = {"format": 1, "stations": [[n, 900 * i, 0, []] for i, n in enumerate("ABCDE")] + [["F", 1800, 900, []], ["G", 1800, 1800, []]], "lines": [
    {"id": "1", "no": "1", "name": "One", "kind": "tram", "stops": [0, 1, 2, 3, 4], "line": 0}, {"id": "2", "no": "1", "name": "One", "kind": "tram", "stops": [4, 3, 2, 1, 0], "line": 0},
    {"id": "3", "no": "2", "name": "Two", "kind": "tram", "stops": [0, 1, 2, 5, 6], "line": 2}]}
FEED = {"credit": "Us", "terms": "https://example.org"}
STOPS = "stop_id,stop_lon,stop_lat\n" + "\n".join(f"{n},{.009 * i + .0005},0.0003" for i, n in enumerate("abcde")) + "\nx,0.045,0\nf,0.018,0.009\ng,0.018,0.018\nz,1,1\n"


def times(trip, stops, start, every=2):
    return "".join(f"{trip},{s},{i},{start // 60:02}:{start % 60 + i * every:02}:00,\n" for i, s in enumerate(stops))


def feed(trips, calls, frequencies="", routes="r1,1,,0\nr2,2,,900\n"):
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("agency.txt", "agency_name,agency_timezone\nUs,Europe/Paris\n")
        z.writestr("routes.txt", "route_id,route_short_name,route_long_name,route_type\n" + routes)
        z.writestr("calendar.txt", "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nw,1,1,1,1,1,0,0,20261201,20270110\n")
        z.writestr("calendar_dates.txt", "service_id,date,exception_type\nw,20270101,2\ns,20270102,1\n")
        z.writestr("stops.txt", STOPS)
        z.writestr("trips.txt", "trip_id,route_id,service_id,trip_headsign\n" + trips)
        z.writestr("stop_times.txt", "trip_id,stop_id,stop_sequence,arrival_time,departure_time\n" + calls)
        if frequencies:
            z.writestr("frequencies.txt", "trip_id,start_time,end_time,headway_secs,exact_times\n" + frequencies)
    f.seek(0)
    return f


def made(*feeds):
    return build(RAILS, [FEED] * len(feeds), feeds, 20261228)  # a Monday


class RailTimes(unittest.TestCase):
    def test_trips_of_a_line(self):
        m = made(feed("t1,r1,w,\nt2,r1,w,\nt3,r1,s,\n", times("t1", "abcde", 480) + times("t2", "abcde", 490) + times("t3", "edcba", 1430)))
        there, back = m["ways"]
        self.assertEqual((there["line"], there["stops"], there["runs"]), (0, [0, 1, 2, 3, 4], [[0, 2, 4, 6, 8]]))
        self.assertEqual(there["trips"], [[0, 0, 480, 10]])
        self.assertEqual(back["stops"], [4, 3, 2, 1, 0])
        days = int(m["services"][0], 16)
        self.assertEqual([days >> i & 1 for i in range(8)], [1, 1, 1, 1, 0, 0, 0, 1])  # not on New Year's Day, nor at the weekend
        self.assertEqual(int(m["services"][back["trips"][0][0]], 16), 1 << 5)
        self.assertEqual((m["zones"], m["credits"]), (["Europe/Paris"], [["Us", "https://example.org", 0, 11]]))

    def test_the_number_decides_where_lines_share_a_road(self):
        self.assertEqual([w["line"] for w in made(feed("t1,r2,w,\nt2,r1,w,\n", times("t1", "abc", 480) + times("t2", "abc", 480)))["ways"]], [0, 2])

    def test_a_stop_that_the_map_does_not_have(self):
        w = made(feed("t1,r1,w,To X\n", times("t1", "abcdex", 480)))["ways"][0]
        self.assertEqual((w["stops"], w["to"]), ([0, 1, 2, 3, 4], "To X"))

    def test_elsewhere_is_left_out(self):
        self.assertEqual(made(feed("t1,r1,w,\n", times("t1", "zxz", 480)))["ways"], [])

    def test_a_line_with_holes_is_left_out(self):
        its = "".join(f"t{i},r1,w,\n" for i in range(4))
        self.assertEqual(made(feed(its, "".join(times(f"t{i}", "abcde" if i else "zxz", 480 + i) for i in range(4))))["ways"], [])

    def test_every_so_many_minutes(self):
        w = made(feed("t1,r1,w,\nt2,r1,w,\n", times("t1", "abcde", 0) + times("t2", "edcba", 0), "t1,06:00:00,09:00:00,300,0\nt2,06:00:00,06:30:00,600,1\n"))["ways"]
        self.assertEqual((w[0]["often"], "trips" in w[0]), ([[0, 0, 360, 540, 5]], False))
        self.assertEqual(w[1]["trips"], [[0, 0, 360, 10, 10]])

    def test_a_line_has_one_timetable_and_a_bad_file_stops_nothing(self):
        good = lambda at: feed("t1,r1,w,\n", times("t1", "abcde", at))
        self.assertEqual([w["trips"] for w in made(io.BytesIO(b"no"), good(480), good(485))["ways"]], [[[0, 0, 480]]])


if __name__ == "__main__":
    unittest.main()
