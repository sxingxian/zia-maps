#!/usr/bin/env bash
# Fetch what detail.py needs for Singapore from data.gov.sg (Singapore Open Data Licence), in WGS84.
# usage: pipeline/fetch_detail.sh DIR    (needs curl, jq and ogr2ogr)
set -euo pipefail
D=$1; mkdir -p "$D"
get() { # dataset, file. The service allows few requests a minute without a key, so wait and try again.
  for wait in 0 15 30 60 120 300; do
    sleep $wait
    url=$(curl -fsSL "https://api-open.data.gov.sg/v1/public/api/datasets/$1/poll-download" | jq -r '.data.url // empty') || continue
    [[ "$url" == https://* ]] && curl -fsSL --retry 3 --proto '=https' -o "$2" "$url" && return 0
  done
  echo "::error::$2 ($1) could not be fetched from data.gov.sg"; return 1
}
get d_fa71cc0c433275f4d2b0133358cc4fbf "$D/lane.geojson"  # LTA Lane Marking
get d_45d62178079823aea49a2a7d3d7803c7 "$D/kerb.geojson"  # LTA Kerb Line
get d_17f5382f26140b1fdae0ba2ef6239d2f "$D/hdb.csv"       # HDB Property Information
get d_7e8ecc485c30c0f22eb323f02b9075f1 "$D/carpark.geojson"  # HDB Car Parks Outlines
get d_3f172c6feb3f4f92a2f47d93eed2908a "$D/busstop.geojson"  # LTA Bus Stop
get d_44cc2bba6131f9057fb92f367eba69ed "$D/signal.geojson"   # LTA Traffic Signal Aspect
get d_90d86daa5bfaa371668b84fa5f01424f "$D/plan.geojson"    # URA Master Plan 2019 Land Use: 175 MB
# one feature a line, so a big file need not be held in memory
ogr2ogr -f GeoJSONSeq -select TYP_CD -lco COORDINATE_PRECISION=7 "$D/lane.geojsonl" "$D/lane.geojson"
ogr2ogr -f GeoJSONSeq -select Description -lco COORDINATE_PRECISION=7 "$D/kerb.geojsonl" "$D/kerb.geojson"
ogr2ogr -f GeoJSONSeq -select OBJECTID -lco COORDINATE_PRECISION=7 "$D/carpark.geojsonl" "$D/carpark.geojson"
ogr2ogr -f GeoJSONSeq -select BUS_STOP_NUM -lco COORDINATE_PRECISION=7 "$D/busstop.geojsonl" "$D/busstop.geojson"
ogr2ogr -f GeoJSONSeq -select TYP_NAM,BEARG_NUM -lco COORDINATE_PRECISION=7 "$D/signal.geojsonl" "$D/signal.geojson"
ogr2ogr -f GeoJSONSeq -select LU_DESC -lco COORDINATE_PRECISION=7 -explodecollections "$D/plan.geojsonl" "$D/plan.geojson" \
  -where "LU_DESC IN ('PLACE OF WORSHIP', 'EDUCATIONAL INSTITUTION', 'HEALTH & MEDICAL CARE', 'CIVIC & COMMUNITY INSTITUTION', 'HOTEL', 'BUSINESS 1', 'BUSINESS 2', 'COMMERCIAL')"
rm "$D"/{lane,kerb,carpark,busstop,signal,plan}.geojson
# a cut-short or changed file must stop the build, not make an empty map
lanes=$(wc -l < "$D/lane.geojsonl"); kerbs=$(wc -l < "$D/kerb.geojsonl"); blocks=$(wc -l < "$D/hdb.csv"); parks=$(wc -l < "$D/carpark.geojsonl")
stops=$(wc -l < "$D/busstop.geojsonl"); signals=$(wc -l < "$D/signal.geojsonl"); plan=$(wc -l < "$D/plan.geojsonl")
echo "$lanes painted lines, $kerbs kerbs, $blocks blocks, $parks car park outlines, $stops bus stops, $signals signals, $plan pieces of the land use plan"
[ "$lanes" -gt 200000 ] && [ "$kerbs" -gt 100000 ] && [ "$blocks" -gt 10000 ] && [ "$parks" -gt 20000 ] && [ "$stops" -gt 4000 ] && [ "$signals" -gt 30000 ] && [ "$plan" -gt 10000 ]
head -1 "$D/hdb.csv" | grep -q "blk_no,street,max_floor_lvl"
