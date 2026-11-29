#!/usr/bin/env bash
# Worker K of W encodes chunks K, K+W, K+2W ... in order (lowest first = playable sooner).
# Output: fragmented MP4 per chunk so the player can stream before all are done.
# Usage: chunk.sh K W N
set -euo pipefail
cd "$(dirname "$0")/.."
K=$1; W=$2; N=$3

read -r H PRESET < <(python -c "
import sys; sys.path.insert(0,'worker'); import settings as s; print(s.VIDEO_HEIGHT, s.SVT_PRESET)")

for ((c = K; c < N; c += W)); do
  I=$(printf "%03d" "$c")
  gh release download "w-$JOB_ID" -p "seg$I.mkv.enc" -D in --clobber
  python worker/crypt.py dec "in/seg$I.mkv.enc" seg.mkv

  read -r KBPS FPS < <(python - <<'E'
import subprocess, sys
sys.path.insert(0, "worker"); import settings as s
r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate",
                    "-of", "csv=p=0", "seg.mkv"], capture_output=True, text=True).stdout.strip()
try:
    n, d = r.split("/"); fps = float(n) / float(d)
except Exception:
    fps = 30.0
print(s.video_kbps(fps), max(1, round(fps)))
E
)

  ffmpeg -hide_banner -loglevel error -nostats -y -i seg.mkv -an -map_metadata -1 \
    -vf "scale=-2:${H}:flags=lanczos" \
    -c:v libsvtav1 -preset "$PRESET" -b:v "${KBPS}k" -g "$((FPS * 10))" \
    -svtav1-params "rc=1:tune=0:enable-overlays=1:scd=1:overshoot-pct=5:enable-variance-boost=1:variance-boost-strength=2:enable-qm=1:qm-min=0" -pix_fmt yuv420p10le \
    -movflags empty_moov+default_base_moof+frag_keyframe \
    "v$I.mp4"

  python worker/crypt.py enc "v$I.mp4" "v$I.mp4.enc"
  gh release upload "w-$JOB_ID" "v$I.mp4.enc" --clobber
  rm -f seg.mkv "in/seg$I.mkv.enc" "v$I.mp4" "v$I.mp4.enc"
done
