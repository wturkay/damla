"""Probe a YouTube video on the runner: title, duration, sponsor time, size estimates.

Reads the decrypted request from p.json. Publishes encrypted info as a draft
release p-<JOB_ID> (drafts are invisible to the public). Prints nothing about
the video into the public log.
"""
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import crypt
from settings import (AUDIO_ONLY_KBPS, CONTAINER_OVERHEAD, SPONSOR_CATEGORIES,
                      VIDEO_AUDIO_KBPS, video_kbps)

job_id = os.environ["JOB_ID"]
req = json.load(open("p.json"))
url, mode = req["url"], req["mode"]

cmd = ["yt-dlp", "-J", "--no-playlist", url]
if os.path.exists("cookies.txt"):
    cmd[1:1] = ["--cookies", "cookies.txt"]
r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
if r.returncode:
    import re
    for line in r.stderr.splitlines():
        if "ERROR" in line:
            print(re.sub(r"[\w-]{11}", "<id>", line))
    sys.exit("yt-dlp failed")
info = json.loads(r.stdout)

duration = float(info.get("duration") or 0)
vid = info.get("id")
fps = info.get("fps") or 30

sponsor_sec = 0.0
try:
    q = urllib.parse.urlencode({"videoID": vid, "categories": json.dumps(SPONSOR_CATEGORIES)})
    with urllib.request.urlopen(f"https://sponsor.ajay.app/api/skipSegments?{q}", timeout=20) as resp:
        segs = json.load(resp)
    end = -1.0
    for a, b in sorted((s["segment"][0], s["segment"][1]) for s in segs):
        a = max(a, end)
        if b > a:
            sponsor_sec += b - a
            end = b
except Exception:
    pass  # 404 = no segments

kept = max(duration - sponsor_sec, 0)


def mb(seconds, kbps):
    return round(seconds * kbps / 8 / 1000 * CONTAINER_OVERHEAD, 1)


def fsize(f):
    return f.get("filesize") or f.get("filesize_approx") or 0


fmts = info.get("formats") or []
vids = [f for f in fmts if f.get("vcodec") not in (None, "none") and (f.get("height") or 0) <= 1080]
auds = [f for f in fmts if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")]
best_v = max(vids, key=lambda f: ((f.get("height") or 0), fsize(f)), default={})
best_a = max(auds, key=fsize, default={})
original_mb = round(((fsize(best_v) if mode == "video" else 0) + fsize(best_a)) / 1e6, 1)

out = {
    "job_id": job_id,
    "id": vid,
    "mode": mode,
    "title": info.get("title"),
    "channel": info.get("channel") or info.get("uploader"),
    "duration": duration,
    "fps": fps,
    "sponsor_seconds": round(sponsor_sec, 1),
    "estimate_mb": mb(kept, video_kbps(fps) + VIDEO_AUDIO_KBPS) if mode == "video" else mb(kept, AUDIO_ONLY_KBPS),
    "original_mb": original_mb,
}
with open("info.enc", "wb") as f:
    f.write(crypt.seal(json.dumps(out, ensure_ascii=False).encode()))

tag = f"p-{job_id}"
subprocess.run(["gh", "release", "create", tag, "info.enc", "--draft", "--title", tag, "--notes", "-"], check=True)
print("probe ok")
