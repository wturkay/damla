"""Turn a yt-dlp log into a failure release the local app understands.

Usage: python worker/fail.py TAG LOGFILE
Writes {"error": "cookie"|"failed"} (no video details) as a draft release.
"""
import json
import re
import subprocess
import sys

tag, log = sys.argv[1], sys.argv[2]
try:
    text = open(log, encoding="utf-8", errors="replace").read()
except OSError:
    text = ""
cookie = bool(re.search(r"Sign in to confirm|cookies are no longer valid|--cookies|not a bot|LOGIN_REQUIRED", text))
for line in text.splitlines():
    if "ERROR" in line:
        print(re.sub(r"[\w-]{11}", "<id>", line))
with open("error.json", "w") as f:
    json.dump({"error": "cookie" if cookie else "failed"}, f)
subprocess.run(["gh", "release", "create", tag, "error.json", "--draft", "--title", tag, "--notes", "failed"])
sys.exit(1)
