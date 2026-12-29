import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bus"))
from rails_london import numbered  # noqa: E402


def test_numbers():
    stop = lambda k, name, lon, lat, *modes: {"naptanId": k, "commonName": name, "lon": lon, "lat": lat, "modes": list(modes)}
    rails = {"stations": [["Bank", -8910, 5151263, [], []], ["Bank", -8803, 5151184, [], []], ["King's Cross St Pancras", -12390, 5153036, [], []], ["Bank", 100000, 5151263, [], []]],
             "lines": [{"name": "Central line", "kind": "metro", "stops": [0, 2, 3]}, {"name": "DLR", "kind": "light", "stops": [1]}, {"name": "Glasgow Subway", "kind": "metro", "stops": [3]}]}
    assert numbered(rails, [
        stop("940GZZLUBNK", "Bank Underground Station", -.0889, 51.5133, "tube"), stop("940GZZDLBNK", "Bank DLR Station", -.0880, 51.5130, "dlr"), stop("0400ZZLUBNK1", "Bank", -.0889, 51.5133, "tube"),
        stop("940GZZLUKSX", "King's Cross St. Pancras Underground Station", -.1239, 51.5303, "tube"),
    ]) == 3
    assert [s[4] for s in rails["stations"]] == [["940GZZLUBNK"], ["940GZZDLBNK"], ["940GZZLUKSX"], []]
