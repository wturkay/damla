# Shared encoding settings. Estimates in probe.py / search.py use the same numbers.
VIDEO_HEIGHT = 720
AUDIO_ONLY_KBPS = 32   # Opus for music/podcast mode
SVT_PRESET = 8         # 0 slowest/best .. 13 fastest
MAX_PARALLEL = 20      # GitHub free plan: 20 jobs at once
CHUNK_SEC = 30         # short chunks -> first one ready fast
CONTAINER_OVERHEAD = 1.04
SPONSOR_CATEGORIES = ["sponsor", "selfpromo", "interaction", "intro", "outro"]

# Quality levels: video kbps up to 30 fps, video kbps above 30 fps, audio kbps,
# and how much the encoder really overshoots the target (measured).
QUALITIES = {
    "tasarruf": {"v": 60, "v_hfr": 75, "a": 24, "over": 1.45},
    "dengeli": {"v": 170, "v_hfr": 210, "a": 32, "over": 1.2},
    "yuksek": {"v": 400, "v_hfr": 500, "a": 48, "over": 1.1},
}
DEFAULT_QUALITY = "dengeli"


def q(name):
    return QUALITIES.get(name) or QUALITIES[DEFAULT_QUALITY]


def video_kbps(fps, quality=DEFAULT_QUALITY):
    p = q(quality)
    return p["v_hfr"] if (fps or 30) > 31 else p["v"]


def audio_kbps(quality=DEFAULT_QUALITY):
    return q(quality)["a"]


def estimate_mb(seconds, fps=30, quality=DEFAULT_QUALITY):
    p = q(quality)
    kbps = video_kbps(fps, quality) * p["over"] + p["a"]
    return round(seconds * kbps / 8000 * CONTAINER_OVERHEAD, 1)


def estimates(seconds, fps=30):
    return {name: estimate_mb(seconds, fps, name) for name in QUALITIES}


def audio_mb(seconds):
    return round(seconds * AUDIO_ONLY_KBPS / 8000 * CONTAINER_OVERHEAD, 1)
