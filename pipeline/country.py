"""Print one country's settings from countries.json as GitHub Actions outputs.

usage: WANT=SG python3 pipeline/country.py >> "$GITHUB_OUTPUT"

Unknown codes fail the run, so only listed countries ever reach the build steps. The origin
(the centre of the country's box) is shared by every region of the country.
"""
import json, os, sys

want = os.environ.get("WANT", "").strip().upper()
pick = [c for c in json.load(open("countries.json"))["countries"] if c["code"] == want]
if not pick:
    sys.exit(f"unknown country code {want!r}: add it to countries.json first")
c = pick[0]
w, s, e, n = c["bbox"]
print(f"code={c['code']}")
print(f"name={c['name']}")
# A US state is built with a strip of its neighbours ("near"), from their extracts too
sources = [c["geofabrik"], *c.get("near", [])]
print("geofabrik=" + " ".join(s or "-" for s in sources))  # "-": only the mirror has it
# Countries that share one extract share its cached copy, unless the mirror holds a different file for each
print("key=" + (sources[0] if len(sources) == 1 and not c.get("mirror") else c["code"]))


def mirror(path):  # OpenStreetMap France spells some paths differently; "mirror" in countries.json covers the rest
    region, _, name = path.replace("australia-oceania/", "oceania/").rpartition("/")
    return f"{region}/{name.replace('-', '_')}".lstrip("/")


print("mirror=" + " ".join([c.get("mirror") or mirror(sources[0]), *map(mirror, sources[1:])]))
print(f"detail={'yes' if c.get('detail') else ''}")  # street tiles by detail.py
print(f"flat={'yes' if c.get('flat') else ''}")  # a 2D map too, by flat.py
print(f"bbox={w} {s} {e} {n}")
# East of 180: the country crosses the date line, and is built turned half way round (dateline.py)
lon, lat = (w + e) / 2, (s + n) / 2
print(f"dateline={'yes' if e > 180 else ''}")
print(f"true_origin={lon - 360 if lon > 180 else lon} {lat}")
print(f"origin={lon - 180 if e > 180 else lon} {lat}")
