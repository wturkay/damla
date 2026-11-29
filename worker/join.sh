#!/usr/bin/env bash
# Join encoded chunks with the audio track, publish encrypted result.
set -euo pipefail
cd "$(dirname "$0")/.."

gh release download "w-$JOB_ID" -p "out*.mp4.enc" -p "audio.ogg.enc" -D in
for f in in/*.enc; do python worker/crypt.py dec "$f" "${f%.enc}"; done

: > list.txt
for f in $(ls in/out*.mp4 | sort); do echo "file '$PWD/$f'" >> list.txt; done

AUD=()
[ -s in/audio.ogg ] && AUD=(-i in/audio.ogg -map 1:a:0 -c:a copy)
ffmpeg -hide_banner -loglevel error -nostats -y -f concat -safe 0 -i list.txt "${AUD[@]}" \
  -map 0:v:0 -c:v copy -movflags +faststart final.mp4

python worker/crypt.py enc final.mp4 "$JOB_ID.mp4.enc"
gh release create "c-$JOB_ID" "$JOB_ID.mp4.enc" --draft --title "c-$JOB_ID" --notes "-"
gh release delete "w-$JOB_ID" -y || true
ls -l final.mp4 | awk '{print "final bytes:", $5}'
