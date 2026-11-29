# Shared encoding settings. Estimates in probe.py use the same numbers.
VIDEO_HEIGHT = 720
VIDEO_KBPS = 75        # AV1 video bitrate, up to 30 fps
VIDEO_KBPS_HFR = 95    # AV1 video bitrate, above 30 fps (60 fps kept)
VIDEO_AUDIO_KBPS = 24  # Opus audio inside video
AUDIO_ONLY_KBPS = 32   # Opus for music/podcast mode
SVT_PRESET = 8         # 0 slowest/best .. 13 fastest
MAX_PARALLEL = 20      # GitHub runners used at once
MIN_CHUNK_SEC = 60     # chunk length lower bound
CONTAINER_OVERHEAD = 1.04
SPONSOR_CATEGORIES = ["sponsor", "selfpromo", "interaction", "intro", "outro"]


def video_kbps(fps):
    return VIDEO_KBPS_HFR if (fps or 30) > 31 else VIDEO_KBPS
