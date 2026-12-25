#!/usr/bin/env bash
# Saves a country's timetables and live feeds as they are, to test the builder with: sample.sh MY <folder>
# One call every 16 seconds for each of the two services: data.gov.my takes 4 a minute.
set -uo pipefail
cd "$(dirname "$0")"
mkdir -p "$2"
read -r STATIC LIVE EVERY < <(jq -r --arg c "$1" '.[$c] | "\(.static) \(.live) \(.every)"' feeds.json)
while IFS=$'\t' read -r name path; do
  curl -sSL --max-time 60 -o "$2/$name.zip" -w "$name timetable %{http_code} %{size_download}\n" "$STATIC$path" &
  curl -sSL --max-time 30 -o "$2/$name.pb" -w "$name live %{http_code} %{size_download} $(date -u +%s)\n" "$LIVE$path" &
  sleep "$EVERY"
done < <(jq -r --arg c "$1" '.[$c].feeds | to_entries[] | "\(.key)\t\(.value)"' feeds.json) | tee "$2/log.txt"
wait
