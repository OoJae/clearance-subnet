#!/bin/bash
# Download one large file with K parallel HTTP range requests, then verify the size.
# Usage: fetch_ranges.sh URL OUTFILE K
set -u
url=$1; out=$2; k=$3
ua="Mozilla/5.0 (research-client)"
len=$(curl -sI -A "$ua" --max-time 30 "$url" | tr -d '\r' | grep -i '^content-length:' | tail -1 | cut -d' ' -f2)
[ -n "$len" ] || { echo "no content-length"; exit 1; }
part=$(( (len + k - 1) / k ))
pids=()
for ((i=0; i<k; i++)); do
  s=$(( i * part )); e=$(( s + part - 1 )); [ $e -ge $len ] && e=$(( len - 1 ))
  ( for t in 1 2 3 4 5 6 7 8 9 10; do
      have=0; [ -f "$out.part$i" ] && have=$(wc -c < "$out.part$i" | tr -d ' ')
      want=$(( e - s + 1 ))
      [ "$have" -ge "$want" ] && break
      curl -s -f -A "$ua" --max-time 3600 -r $(( s + have ))-$e "$url" >> "$out.part$i"
      sleep $(( t * 5 ))
    done ) &
  pids+=($!)
done
for p in "${pids[@]}"; do wait $p; done
cat $(for ((i=0; i<k; i++)); do echo "$out.part$i"; done) > "$out"
got=$(wc -c < "$out" | tr -d ' ')
if [ "$got" = "$len" ]; then rm -f "$out".part*; echo "ok $got bytes"; else echo "size mismatch: $got vs $len"; exit 1; fi
