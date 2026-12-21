"""Print the GitHub Actions build matrix from countries.json.

WANT = comma-separated country codes (blank = all). Unknown codes fail the run, so only
listed countries ever reach the build steps.
"""
import json, os, sys

countries = json.load(open("countries.json"))["countries"]
want = [c.strip().upper() for c in os.environ.get("WANT", "").split(",") if c.strip()]
known = {c["code"] for c in countries}
bad = [c for c in want if c not in known]
if bad:
    sys.exit(f"unknown country codes: {bad}; add them to countries.json first")
pick = [c for c in countries if not want or c["code"] in want]
rows = [{"code": c["code"], "name": c["name"], "geofabrik": c["geofabrik"],
         "bbox": " ".join(str(v) for v in c["bbox"])} for c in pick]
print("matrix=" + json.dumps(rows))
