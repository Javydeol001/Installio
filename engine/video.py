"""Cut a video exactly, or convert it to H.264 so editing software opens it."""
from fractions import Fraction
from pathlib import Path

from .audio import _ffmpeg

NVENC = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0"]
CPU = ["-c:v", "libx264", "-preset", "fast", "-crf", "18"]
# Saved clips get edited and exported again, so they keep more detail
FINE = [["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0"],
        ["-c:v", "libx264", "-preset", "fast", "-crf", "17"]]


def encode(source: Path, target: Path, start: float | None = None, end: float | None = None,
           sound: bool = True) -> Path:
    seek = []
    if start is not None and end is not None:
        if not 0 <= start < end:
            raise ValueError("The end time must be after the start time.")
        seek = ["-ss", f"{start:.4f}", "-t", f"{end - start:.4f}"]
    return _write([*seek, "-i", source, "-map", "0:v:0", *(["-map", "0:a:0?"] if sound else [])],
                  (NVENC, CPU), target)


def clip(source: Path, target: Path, first: int, count: int, rate: Fraction, sound: bool = True) -> Path:
    """Save exactly `count` frames from frame `first`, all the same length, which editors need."""
    begin = max(0.0, (first - 0.5) / rate)  # half a frame early, so rounding can't lose the first one
    lead = float(first / rate - begin)
    kept = ["-map", "0:a:0?", "-af", f"atrim=start={lead:.6f},asetpts=PTS-STARTPTS"] if sound else []
    return _write(["-ss", f"{float(begin):.6f}", "-i", source, "-map", "0:v:0", *kept,
                   "-vf", "setpts=PTS-STARTPTS", "-fps_mode", "cfr", "-r", str(rate),
                   "-frames:v", str(count), "-t", f"{float(count / rate):.6f}"], FINE, target)


def _write(what: list, codecs, target: Path) -> Path:
    last = None
    for codec in codecs:  # graphics card first, processor if that fails
        try:
            _ffmpeg(*what, *codec, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k",
                    "-movflags", "+faststart", target)
            return Path(target)
        except RuntimeError as err:
            last = err
    raise last
