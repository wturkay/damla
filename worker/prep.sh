#!/usr/bin/env bash
# Download source, cut sponsors, encode audio once, split video into chunks.
# Everything leaving this job is encrypted and stored in draft releases.
# Writes "chunks" (JSON list of indices) to $GITHUB_OUTPUT.
set -euo pipefail
cd "$(dirname "$0")/.."

eval "$(python - <<'E'
import json, shlex, sys
sys.path.insert(0, "worker"); import settings as s
p = json.load(open("p.json"))
for k, v in {"URL": p["url"], "MODE": p["mode"], "AO": s.AUDIO_ONLY_KBPS, "AK": s.VIDEO_AUDIO_KBPS,
             "CATS": ",".join(s.SPONSOR_CATEGORIES), "MAXP": s.MAX_PARALLEL, "MINC": s.MIN_CHUNK_SEC}.items():
    print(f"{k}={shlex.quote(str(v))}")
E
)"

COOK=()
[ -f cookies.txt ] && COOK=(--cookies cookies.txt)
quiet_fail() { grep -h "ERROR" "$1" | sed -E 's/[A-Za-z0-9_-]{11}/<id>/g' || true; exit 1; }

if [ "$MODE" = "audio" ]; then
  yt-dlp "${COOK[@]}" -q --no-progress --no-playlist -f "ba/b" \
    --sponsorblock-remove "$CATS" -x --audio-format best -o "src.%(ext)s" "$URL" 2>ytdlp.log || quiet_fail ytdlp.log
  SRC=$(ls src.* | head -n1)
  ffmpeg -hide_banner -loglevel error -nostats -y -i "$SRC" -vn -map_metadata -1 \
    -c:a libopus -b:a "${AO}k" -vbr on -application audio out.ogg
  python worker/crypt.py enc out.ogg "$JOB_ID.ogg.enc"
  gh release create "c-$JOB_ID" "$JOB_ID.ogg.enc" --draft --title "c-$JOB_ID" --notes "-"
  echo "chunks=[]" >> "$GITHUB_OUTPUT"
  exit 0
fi

yt-dlp "${COOK[@]}" -q --no-progress --no-playlist -f "bv*[height<=1080]+ba/b[height<=1080]/b" \
  --sponsorblock-remove "$CATS" --merge-output-format mkv -o "src.%(ext)s" "$URL" 2>ytdlp.log || quiet_fail ytdlp.log
SRC=$(ls src.* | head -n1)

DUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$SRC")
SEG=$(python -c "import math;d=float('$DUR');print(max($MINC, math.ceil(d/$MAXP)))")

mkdir -p parts
ffmpeg -hide_banner -loglevel error -nostats -y -i "$SRC" -map 0:a:0? -vn -map_metadata -1 \
  -c:a libopus -b:a "${AK}k" -ac 2 parts/audio.ogg 2>/dev/null || : > parts/audio.ogg  # no audio track
ffmpeg -hide_banner -loglevel error -nostats -y -i "$SRC" -map 0:v:0 -an -c copy -map_metadata -1 \
  -f segment -segment_time "$SEG" -reset_timestamps 1 "parts/seg%03d.mkv"

gh release create "w-$JOB_ID" --draft --title "w-$JOB_ID" --notes "-"
FILES=()
for f in parts/*; do
  python worker/crypt.py enc "$f" "$f.enc"
  FILES+=("$f.enc")
done
gh release upload "w-$JOB_ID" "${FILES[@]}"

N=$(ls parts/seg*.mkv | wc -l)
echo "chunks=$(python -c "import json;print(json.dumps(list(range($N))))")" >> "$GITHUB_OUTPUT"
echo "split into $N chunks"
