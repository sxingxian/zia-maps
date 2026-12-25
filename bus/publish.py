"""Builds the timetable files of a country, ready to be a release:

    python3 bus/publish.py MY <folder with name.zip> <folder with the release before, may be empty> <out>

index.json says which file covers which area; the app fetches only the areas it is shown. A timetable that is missing,
broken, over, or suddenly much smaller is replaced by the one of the release before."""
import json
import pathlib
import sys
from datetime import datetime, timezone

from timetable import build


def usable(made, before, today):
    if not made or not made["lines"] or made["until"] < today:
        return False
    return not before or before["until"] < today or len(made["stops"]) * 2 > len(before["stops"])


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
    (out / "index.json").write_text(json.dumps({"format": 1, "attribution": country["attribution"], "areas": areas}, separators=(",", ":")))
    return notes


if __name__ == "__main__":
    code, *folders = sys.argv[1:]
    zips, prev, out = map(pathlib.Path, folders)
    out.mkdir(parents=True, exist_ok=True)
    feeds = json.loads((pathlib.Path(__file__).parent / "feeds.json").read_text())
    print("\n".join(publish(feeds[code], zips, prev, out, int(datetime.now(timezone.utc).strftime("%Y%m%d")))))
