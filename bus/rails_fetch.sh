#!/usr/bin/env bash
# bus/rails_fetch.sh asia/gcc-states out.osm.pbf AE QA SA: downloads an extract and keeps only its rail lines and borders.
# Geofabrik's file is checked against its md5. When Geofabrik turns the runner away, OpenStreetMap France's mirror
# (no md5 files) is used, and must read cleanly from end to end. As in build-packs.yml.
set -euo pipefail
from=$1 out=$2; shift 2
t=$(mktemp -d -p .); trap 'rm -rf "$t"' EXIT
get() { curl -fsSL --connect-timeout 30 --speed-limit 50000 --speed-time 60 --retry 2 --retry-all-errors --retry-delay 20 -o "$@"; }
geofabrik() {
  local g=https://download.geofabrik.de/$from-latest.osm.pbf
  get "$t/md5" "$g.md5" && get "$t/all.pbf" "$g" && echo "$(cut -d' ' -f1 "$t/md5")  $t/all.pbf" | md5sum -c -
}
mirror() {
  local n=0 m
  for m in $mirrors; do
    get "$t/$n.pbf" "https://download.openstreetmap.fr/extracts/$m-latest.osm.pbf" && osmium fileinfo -e "$t/$n.pbf" > /dev/null || return 1
    n=$((n + 1))
  done
}
mirrors=$(python "$(dirname "$0")/rails.py" --mirrors "$@")
for wait in 0 120 300 600 1200 1800 2700; do
  sleep $wait
  geofabrik && break
  rm -f "$t"/*
  mirror && break
  rm -f "$t"/*
done
ls "$t"/*.pbf > /dev/null # nothing came: stop
readarray -t tags < <(python "$(dirname "$0")/rails.py" --tags "$@" | tr ' ' '\n')
mkdir "$t/few"
for f in "$t"/*.pbf; do osmium tags-filter "$f" "${tags[@]}" -o "$t/few/${f##*/}"; done
osmium merge "$t"/few/*.pbf -o "$t/one.osm.pbf"
osmium time-filter "$t/one.osm.pbf" -o "$t/now.osm.pbf" # files of different days hold a changed thing twice: the newer one counts
mv "$t/now.osm.pbf" "$out"
