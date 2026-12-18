#!/bin/bash
# Poll for a new RPI issue and record when it first becomes downloadable.
# Usage: watch_issue.sh N OUTDIR MAX_HOURS
# Checks https://revistas.inpi.gov.br/txt/RM{N}.zip every 5 minutes (HEAD only).
# Each check appends a line to OUTDIR/_watch_RM{N}.tsv. On the first 200 it records
# Last-Modified and downloads the zip with fetch_rpi.sh's checks, then exits.
set -u
n=$1; out=$2; maxh=$3
log="$out/_watch_RM$n.tsv"
ua="Mozilla/5.0 (research-client)"
end=$(( $(date +%s) + maxh * 3600 ))
here="$(cd "$(dirname "$0")" && pwd)"
while [ "$(date +%s)" -lt "$end" ]; do
  h=$(curl -sI -A "$ua" --max-time 30 "https://revistas.inpi.gov.br/txt/RM$n.zip" | tr -d '\r')
  code=$(printf "%s" "$h" | head -1 | cut -d' ' -f2)
  lm=$(printf "%s\n" "$h" | grep -i '^last-modified:' | cut -d' ' -f2-)
  printf "%s\t%s\t%s\n" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$code" "$lm" >> "$log"
  if [ "$code" = "200" ]; then
    "$here/fetch_rpi.sh" "$n" "$n" 1 0 "$out"
    echo "RM$n available; first seen $(date -u +%Y-%m-%dT%H:%M:%SZ); Last-Modified: $lm"
    exit 0
  fi
  sleep 300
done
echo "RM$n not seen within $maxh hours"
