"""Search YouTube on the runner, publish encrypted text-only results as draft release s-<JOB_ID>.

A result list is a few KB, far less than opening YouTube itself.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
import crypt
from settings import AUDIO_ONLY_KBPS, CONTAINER_OVERHEAD, VIDEO_AUDIO_KBPS, VIDEO_KBPS

job_id = os.environ["JOB_ID"]
req = json.load(open("p.json"))
query = req["query"]
count = int(req.get("count") or 20)

cmd = ["yt-dlp", "-J", "--flat-playlist", f"ytsearch{count}:{query}"]
if os.path.exists("cookies.txt"):
    cmd[1:1] = ["--cookies", "cookies.txt"]
with open("ytdlp.log", "w") as log:
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=log, text=True)
if r.returncode:
    os.execvp("python", ["python", "worker/fail.py", f"s-{job_id}", "ytdlp.log"])

results = []
for e in json.loads(r.stdout).get("entries") or []:
    if not e or not e.get("id") or e.get("live_status") == "is_live":
        continue
    dur = float(e.get("duration") or 0)
    results.append({
        "id": e["id"],
        "title": e.get("title"),
        "channel": e.get("channel") or e.get("uploader"),
        "duration": dur,
        "views": e.get("view_count"),
        "video_mb": round(dur * (VIDEO_KBPS + VIDEO_AUDIO_KBPS) / 8000 * CONTAINER_OVERHEAD, 1),
        "audio_mb": round(dur * AUDIO_ONLY_KBPS / 8000 * CONTAINER_OVERHEAD, 1),
    })

with open("results.enc", "wb") as f:
    f.write(crypt.seal(json.dumps({"query": query, "results": results}, ensure_ascii=False).encode()))
tag = f"s-{job_id}"
subprocess.run(["gh", "release", "create", tag, "results.enc", "--draft", "--title", tag, "--notes", "-"], check=True)
print(f"search ok: {len(results)} results")
