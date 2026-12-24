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
print(f"geofabrik={c['geofabrik']}")
# OpenStreetMap France spells some paths differently; "mirror" in countries.json covers the rest
region, _, name = c["geofabrik"].replace("australia-oceania/", "oceania/").rpartition("/")
print("mirror=" + c.get("mirror", f"{region}/{name.replace('-', '_')}".lstrip("/")))
print(f"bbox={w} {s} {e} {n}")
print(f"origin={(w + e) / 2} {(s + n) / 2}")
