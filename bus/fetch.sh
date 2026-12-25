#!/usr/bin/env bash
# Saves a country's timetables as they are published: fetch.sh MY <folder> [live]
# With "live" also the positions of the buses at this moment, to test with.
# One call every few seconds for each of the two services: data.gov.my takes 4 a minute.
set -uo pipefail
FEEDS="$(dirname "$0")/feeds.json"
mkdir -p "$2"
read -r STATIC LIVE EVERY < <(jq -r --arg c "$1" '.[$c] | "\(.static) \(.live) \(.every)"' "$FEEDS")
while IFS=$'\t' read -r name path; do
  curl -sSLf --max-time 60 -o "$2/$name.zip" -w "$name timetable %{http_code} %{size_download}\n" "$STATIC$path" &
  [ "${3:-}" = live ] && curl -sSLf --max-time 30 -o "$2/$name.pb" -w "$name live %{http_code} %{size_download} $(date -u +%s)\n" "$LIVE$path" &
  sleep "$EVERY"
done < <(jq -r --arg c "$1" '.[$c].feeds | to_entries[] | "\(.key)\t\(.value)"' "$FEEDS")
wait
