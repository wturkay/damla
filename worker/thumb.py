"""Tiny AVIF thumbnails (about 2-3 KB) as data URIs.

ytimg(video_id)      -> from YouTube's own thumbnail, fetched on the runner
frame(path, seconds) -> from a frame of a local video file
"""
import base64
import os
import subprocess
import tempfile
import urllib.request

W, H = 192, 108


def _avif(src_args):
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "t.avif")
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *src_args,
                            "-frames:v", "1", "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}",
                            "-c:v", "libaom-av1", "-still-picture", "1", "-crf", "42", "-cpu-used", "6",
                            "-pix_fmt", "yuv420p", out], capture_output=True)
        if r.returncode or not os.path.exists(out):
            return None
        return "data:image/avif;base64," + base64.b64encode(open(out, "rb").read()).decode()


def ytimg(video_id):
    try:
        with urllib.request.urlopen(f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg", timeout=15) as r:
            data = r.read()
    except Exception:
        return None
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as f:
        f.write(data)
    try:
        return _avif(["-i", f.name])
    finally:
        os.remove(f.name)


def frame(path, seconds):
    return _avif(["-ss", str(max(0, seconds)), "-i", path])


if __name__ == "__main__":  # python thumb.py frame FILE SECONDS > out.txt
    import sys
    if sys.argv[1] == "frame":
        print(frame(sys.argv[2], float(sys.argv[3])) or "")
    else:
        print(ytimg(sys.argv[2]) or "")
