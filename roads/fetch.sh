#!/usr/bin/env bash
# roads/fetch.sh SG out.osm.pbf: downloads the map data of an area and cuts it to the area's box.
# Geofabrik's file is checked against its md5. When Geofabrik turns the runner away, OpenStreetMap France's mirror
# (no md5 files) is used, and must read cleanly from end to end. As in build-packs.yml.
set -euo pipefail
area() { python3 -c "import json, sys; v = json.load(open('$(dirname "$0")/areas.json'))[sys.argv[1]][sys.argv[2]]; print(*(v if isinstance(v, list) else [v]), sep=sys.argv[3])" "$@"; }
code=$1 out=$2
geofabrik=$(area "$code" geofabrik " ") mirror=$(area "$code" mirror " ") box=$(area "$code" box ,)
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
get() { curl -fsSL --retry 2 --retry-all-errors --retry-delay 20 -o "$@"; }
from_geofabrik() {
  local g=https://download.geofabrik.de/$geofabrik-latest.osm.pbf
  get "$t/md5" "$g.md5" && get "$t/0.osm.pbf" "$g" && echo "$(cut -d' ' -f1 "$t/md5")  $t/0.osm.pbf" | md5sum -c -
}
from_mirror() {
  local n=0 m
  for m in $mirror; do
    get "$t/$n.osm.pbf" "https://download.openstreetmap.fr/extracts/$m-latest.osm.pbf" && osmium fileinfo -e "$t/$n.osm.pbf" > /dev/null || return 1
    n=$((n + 1))
  done
}
for wait in 0 120 300 600 1200 1800; do
  sleep $wait
  from_geofabrik && break
  rm -f "$t"/*
  from_mirror && break
  rm -f "$t"/*
done
ls "$t"/*.osm.pbf > /dev/null # nothing came: stop
osmium merge "$t"/*.osm.pbf -o "$t/all.pbf"
osmium time-filter "$t/all.pbf" -o "$t/now.pbf" # two extracts of different days hold a changed thing twice: the newer one counts
osmium extract -b "$box" --strategy smart -S types=multipolygon,boundary "$t/now.pbf" -o "$out"
