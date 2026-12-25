"""Builds the timetable files of a country, ready to be a release:

    python3 bus/publish.py MY <folder with name.zip> <folder with the release before, may be empty> <out>

index.json says which file covers which area; the app fetches only the areas it is shown. A timetable that is missing,
broken, over, or suddenly much smaller is replaced by the one of the release before.

Phones fetch a new release again, so there is one a week, or sooner when a timetable is about to end and the next is out.
"""
import json
import os
import pathlib
import sys
from datetime import date, datetime, timezone

from timetable import build


def usable(made, before, today):
    if not made or not made["lines"] or made["until"] < today:
        return False
    return not before or before["until"] < today or len(made["stops"]) * 2 > len(before["stops"])


def day(n):
    return date(n // 10000, n // 100 % 100, n % 100)


def due(index, before, today):
    """Is it time for a new release?"""
    if os.environ.get("NOW") or not before or (day(today) - day(before["made"])).days >= 7:
        return True
    old = {a["name"]: a["until"] for a in before["areas"]}
    return any(a["name"] not in old or ((day(old[a["name"]]) - day(today)).days <= 2 and a["until"] > old[a["name"]]) for a in index["areas"])


def publish(country, zips, prev, out, today):
    areas, notes = [], []
    for name in country["feeds"]:
        file, made, before, why = f"{name}.json", None, None, "smaller or over"
        try:
            before = json.loads((prev / file).read_text())
        except (OSError, ValueError):
            pass
        try:
            made, facts = build((zips / f"{name}.zip").read_bytes(), country["box"], today)
        except Exception as e:  # one bad timetable must not stop the others
            why = f"{type(e).__name__}: {e}"
        good = usable(made, before, today)
        use = made if good else before
        if not use:
            notes.append(f"{name}: left out, {why}")
            continue
        text = json.dumps(use, ensure_ascii=False, separators=(",", ":"))
        (out / file).write_text(text)
        areas.append({"name": name, "file": file, "box": use["box"], "until": use["until"], "live": True, "bytes": len(text.encode())})
        notes.append(f"{name}: {facts if good else 'the one before, ' + why}, {len(text.encode())} bytes")
    if len(areas) * 2 < len(country["feeds"]):
        raise SystemExit("\n".join([*notes, "less than half of the timetables: nothing is published"]))
    index = {"format": 1, "made": today, "attribution": country["attribution"], "areas": areas}
    (out / "index.json").write_text(json.dumps(index, separators=(",", ":")))
    try:
        before = json.loads((prev / "index.json").read_text())
    except (OSError, ValueError):
        before = None
    return notes, due(index, before, today)


if __name__ == "__main__":
    code, *folders = sys.argv[1:]
    zips, prev, out = map(pathlib.Path, folders)
    out.mkdir(parents=True, exist_ok=True)
    feeds = json.loads((pathlib.Path(__file__).parent / "feeds.json").read_text())
    notes, now = publish(feeds[code], zips, prev, out, int(datetime.now(timezone.utc).strftime("%Y%m%d")))
    print("\n".join([*notes, "a new release" if now else "no new release needed"]))
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"due={str(now).lower()}\n")
