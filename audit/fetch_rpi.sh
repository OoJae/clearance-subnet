#!/bin/bash
# Download INPI RPI trademark issues RM{n}.zip, newest first, politely.
# Usage: fetch_rpi.sh FIRST LAST STEP OFFSET OUTDIR
#   Walks n = LAST-OFFSET down to FIRST in steps of STEP (two workers: STEP=2, OFFSET=0 and 1).
# Each file is kept only if `unzip -t` passes and its size matches Content-Length.
# One TSV line per issue goes to OUTDIR/_fetch_log.tsv:
#   n  status  bytes  last_modified  tries  fetched_at_utc
set -u
first=$1; last=$2; step=$3; offset=$4; out=$5
mkdir -p "$out"
log="$out/_fetch_log.tsv"
ua="Mozilla/5.0 (research-client)"
for ((n=last-offset; n>=first; n-=step)); do
  f="$out/RM$n.zip"
  if [ -s "$f" ] && unzip -tqq "$f" >/dev/null 2>&1; then continue; fi
  status="fail"; bytes=0; lm=""; try=0
  for try in 1 2 3 4 5 6 7 8; do
    hdr="$out/.hdr.$n"; tmp="$out/.part.$n"
    code=$(curl -s -A "$ua" --max-time 600 -D "$hdr" -o "$tmp" -w "%{http_code}" "https://revistas.inpi.gov.br/txt/RM$n.zip")
    if [ "$code" = "302" ] || [ "$code" = "404" ]; then status="missing"; rm -f "$tmp" "$hdr"; break; fi
    if [ "$code" = "200" ]; then
      cl=$(grep -i '^content-length:' "$hdr" | tail -1 | tr -dc '0-9')
      sz=$({ wc -c < "$tmp" || echo 0; } 2>/dev/null | tr -d ' ')
      if { [ -z "$cl" ] || [ "$cl" = "$sz" ]; } && unzip -tqq "$tmp" >/dev/null 2>&1; then
        mv "$tmp" "$f"; status="ok"; bytes=$sz
        lm=$(grep -i '^last-modified:' "$hdr" | tail -1 | cut -d' ' -f2- | tr -d '\r')
        rm -f "$hdr"; break
      fi
    fi
    rm -f "$tmp" "$hdr"
    sleep $((try * 5))
  done
  printf "%s\t%s\t%s\t%s\t%s\t%s\n" "$n" "$status" "$bytes" "$lm" "$try" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$log"
  sleep 1
done
