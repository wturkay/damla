#!/usr/bin/env bash
# Encode one video chunk to AV1. Usage: chunk.sh INDEX
set -euo pipefail
cd "$(dirname "$0")/.."
I=$(printf "%03d" "$1")

gh release download "w-$JOB_ID" -p "seg$I.mkv.enc" -D in
python worker/crypt.py dec "in/seg$I.mkv.enc" seg.mkv

read -r H KBPS PRESET FPS < <(python - <<'E'
import subprocess, sys
sys.path.insert(0, "worker"); import settings as s
r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate",
                    "-of", "csv=p=0", "seg.mkv"], capture_output=True, text=True).stdout.strip()
try:
    n, d = r.split("/"); fps = float(n) / float(d)
except Exception:
    fps = 30.0
print(s.VIDEO_HEIGHT, s.video_kbps(fps), s.SVT_PRESET, round(fps))
E
)

ffmpeg -hide_banner -loglevel error -nostats -y -i seg.mkv -an -map_metadata -1 \
  -vf "scale=-2:${H}:flags=lanczos" \
  -c:v libsvtav1 -preset "$PRESET" -b:v "${KBPS}k" -g "$((FPS * 10))" \
  -svtav1-params "rc=1:tune=0:enable-overlays=1:scd=1:overshoot-pct=5" -pix_fmt yuv420p10le \
  "out$I.mp4"

python worker/crypt.py enc "out$I.mp4" "out$I.mp4.enc"
gh release upload "w-$JOB_ID" "out$I.mp4.enc"
