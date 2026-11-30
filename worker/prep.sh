#!/usr/bin/env bash
# Download source, cut sponsors, encode audio once, split video into chunks.
# Everything leaving this job is encrypted and stored in draft releases.
# Outputs: "workers" (JSON list of worker indices) and "n" (chunk count).
set -euo pipefail
cd "$(dirname "$0")/.."

eval "$(python - <<'E'
import json, shlex, sys
sys.path.insert(0, "worker"); import settings as s
p = json.load(open("p.json"))
Q = p.get("quality") if p.get("quality") in s.QUALITIES else s.DEFAULT_QUALITY
for k, v in {"URL": p["url"], "MODE": p["mode"], "Q": Q, "AO": s.AUDIO_ONLY_KBPS, "AK": s.audio_kbps(Q),
             "CATS": ",".join(s.SPONSOR_CATEGORIES), "MAXP": s.MAX_PARALLEL, "CHUNK": s.CHUNK_SEC}.items():
    print(f"{k}={shlex.quote(str(v))}")
E
)"

COOK=()
[ -f cookies.txt ] && COOK=(--cookies cookies.txt)
quiet_fail() { python worker/fail.py "c-$JOB_ID" "$1"; exit 1; }
FF=(ffmpeg -hide_banner -loglevel error -nostats -y)
# YouTube sometimes refuses one client; retry with other player clients before giving up.
CLIENTS=("default" "default,mweb" "tv,web_safari" "web_embedded,mweb")
ytdl() {
  for c in "${CLIENTS[@]}"; do
    rm -f src.*
    yt-dlp "${COOK[@]}" --extractor-args "youtube:player_client=$c" "$@" 2>>ytdlp.log && return 0
    echo "retry with next client" >&2; sleep 3
  done
  return 1
}

if [ "$MODE" = "audio" ]; then
  ytdl -q --no-progress --no-playlist -N 8 --mark-watched -f "ba/b" \
    --sponsorblock-remove "$CATS" -x --audio-format best -o "src.%(ext)s" "$URL" || quiet_fail ytdlp.log
  SRC=$(ls src.* | head -n1)
  "${FF[@]}" -i "$SRC" -vn -map_metadata -1 -c:a libopus -b:a "${AO}k" -vbr on -application audio out.ogg
  python worker/crypt.py enc out.ogg "$JOB_ID.ogg.enc"
  gh release create "c-$JOB_ID" "$JOB_ID.ogg.enc" --draft --title "c-$JOB_ID" --notes "-"
  { echo "workers=[]"; echo "n=0"; } >> "$GITHUB_OUTPUT"
  exit 0
fi

ytdl -q --no-progress --no-playlist -N 8 -f "bv*[height<=720]+ba/b[height<=720]/bv*+ba/b" \
  --sponsorblock-remove "$CATS" --embed-chapters --mark-watched --merge-output-format mkv -o "src.%(ext)s" "$URL" || quiet_fail ytdlp.log
SRC=$(ls src.* | head -n1)

DUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$SRC")
# GitHub matrix holds at most 256 jobs but we use <=20 workers looping, so only keep chunks sane.
SEG=$(python -c "import math;print(max($CHUNK, math.ceil(float('$DUR')/600)))")

mkdir -p parts
gh release create "w-$JOB_ID" --draft --title "w-$JOB_ID" --notes "-"

# Video chunks first (workers wait on them), audio after.
"${FF[@]}" -i "$SRC" -map 0:v:0 -an -c copy -map_metadata -1 \
  -f segment -segment_time "$SEG" -reset_timestamps 1 \
  -segment_list parts/segs.csv -segment_list_type csv "parts/seg%03d.mkv"
N=$(ls parts/seg*.mkv | wc -l)

ls parts/seg*.mkv | xargs -P 8 -I{} python worker/crypt.py enc {} {}.enc
ls parts/seg*.mkv.enc | xargs -P 8 -n 4 gh release upload "w-$JOB_ID"

W=$(( N < MAXP ? N : MAXP ))
{ echo "workers=$(python -c "import json;print(json.dumps(list(range($W))))")"; echo "n=$N"; echo "quality=$Q"; } >> "$GITHUB_OUTPUT"

# Audio as fragmented MP4 (streamable), plus manifest for the player.
"${FF[@]}" -i "$SRC" -map 0:a:0? -vn -map_metadata -1 -c:a libopus -b:a "${AK}k" -ac 2 \
  -movflags empty_moov+default_base_moof -frag_duration 10000000 parts/audio.mp4 2>/dev/null || : > parts/audio.mp4
FPS=$(ffprobe -v error -select_streams v:0 -show_entries stream=avg_frame_rate -of csv=p=0 "$SRC")
ffprobe -v error -show_chapters -of json "$SRC" > parts/chapters.json || echo '{}' > parts/chapters.json
python worker/thumb.py frame "$SRC" "$(python -c "print(float('$DUR')*0.15)")" > parts/thumb.txt || : > parts/thumb.txt
python - "$DUR" "$FPS" <<'E'
import csv, json, sys
dur, fps = float(sys.argv[1]), sys.argv[2]
try:
    n, d = fps.split("/"); fps = float(n) / float(d)
except Exception:
    fps = 30.0
rows = list(csv.reader(open("parts/segs.csv")))
starts = [float(r[1]) for r in rows]
# Chapters already shifted by yt-dlp for removed sponsor parts; drop the removed-part markers.
chapters = []
for c in json.load(open("parts/chapters.json")).get("chapters", []):
    title = (c.get("tags") or {}).get("title") or ""
    if title.startswith("[SponsorBlock]"):
        continue
    chapters.append({"start": round(float(c["start_time"]), 2), "title": title})
thumb = open("parts/thumb.txt").read().strip() or None
json.dump({"n": len(rows), "starts": starts, "duration": dur, "fps": fps, "chapters": chapters, "thumb": thumb},
          open("parts/manifest.json", "w"), ensure_ascii=False)
E
python worker/crypt.py enc parts/audio.mp4 parts/audio.mp4.enc
python worker/crypt.py enc parts/manifest.json parts/manifest.json.enc
gh release upload "w-$JOB_ID" parts/audio.mp4.enc parts/manifest.json.enc
echo "split into $N chunks"
