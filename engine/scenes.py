"""Find where the camera changes in a video."""
import json
import subprocess
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path

import numpy as np

WIDE, HIGH = 48, 28
QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NEAR = 0.1  # seconds looked at on each side of a possible cut
FLOOR = 0.05  # anything weaker is never offered as a cut


def look(path: Path) -> dict:
    """Length, frame rate and size of a video."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=codec_name,width,height,avg_frame_rate,r_frame_rate,duration:format=duration:"
                        "stream_disposition=attached_pic", "-of", "json", str(path)],
                       capture_output=True, text=True, encoding="utf-8", creationflags=QUIET)
    try:
        data = json.loads(r.stdout or "{}")
        s = data["streams"][0]
        rate = Fraction(s["avg_frame_rate"]) if s["avg_frame_rate"] not in ("0/0", "0") else Fraction(s["r_frame_rate"])
        seconds = float(s.get("duration") or data["format"]["duration"])
        if s.get("disposition", {}).get("attached_pic") or not rate or seconds <= 0:
            raise ValueError
    except (KeyError, IndexError, ValueError, ZeroDivisionError):
        raise ValueError("There's no video in that file, or it can't be read.") from None
    return {"rate": rate, "seconds": seconds, "width": s["width"], "height": s["height"], "codec": s["codec_name"]}


def _frames(path: Path, about: dict, copy: Path, stop: Callable[[], bool]):
    """Tiny pictures of every frame, in blocks. The graphics card does it if it can.

    The same pass writes a small copy of the video, so pictures and previews are instant later.
    """
    rate, size = about["rate"], WIDE * HIGH * 3
    high = min(480, about["height"]) // 2 * 2
    wide = max(2, round(about["width"] * high / about["height"] / 2) * 2)
    tiny = f"scale={WIDE}:{HIGH}:flags=area[tiny]"
    each = ["-fps_mode", "cfr", "-r", str(rate)]
    ends = ["-map", "[small]", "-map", "0:a:0?", *each, "-g", str(max(1, round(rate / 2)))]
    after = ["-pix_fmt", "yuv420p", "-c:a", "aac", "-ac", "2", "-b:a", "128k", str(copy),
             "-map", "[tiny]", *each, "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    ways = (["-hwaccel", "cuda", "-hwaccel_output_format", "cuda", "-i", str(path), "-filter_complex",
             f"[0:v:0]scale_cuda={wide}:{high}:format=nv12,split[small][b];"
             f"[b]scale_cuda=192:112:format=nv12,hwdownload,format=nv12,{tiny}",
             *ends, "-c:v", "h264_nvenc", "-preset", "p1", "-rc", "vbr", "-cq", "28", "-b:v", "0", "-bf", "0"],
            ["-i", str(path), "-filter_complex", f"[0:v:0]scale={wide}:{high},split[small][b];[b]{tiny}",
             *ends, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26"])
    for way in ways:
        p = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-y", *way,
                              *(after[2:] if "h264_nvenc" in way else after)],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=QUIET)
        got = 0
        try:
            while not stop():
                data = p.stdout.read(size * 512)
                n = len(data) // size
                if not n:
                    p.wait(60)  # let it finish writing the copy
                    break
                got += n
                yield np.frombuffer(data, np.uint8, n * size).reshape(n, HIGH, WIDE, 3)
        finally:
            p.kill()
            p.stdout.close()
            p.wait()
        if stop() or got and p.returncode == 0:
            return
        if got:
            raise ValueError("Part of that video couldn't be read.")
    raise ValueError("That video couldn't be read.")


def _marks(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """What each frame looks like: its picture, and how much of each brightness and colour it has."""
    n = len(x)
    bins = (x >> 4).reshape(n, -1, 3).astype(np.int64) + np.array([0, 16, 32])
    bins += np.arange(n)[:, None, None] * 48
    hist = np.bincount(bins.ravel(), minlength=n * 48).reshape(n, 3, 16).astype(np.float32) / (WIDE * HIGH * 3)
    pad = np.pad(hist, ((0, 0), (0, 0), (1, 1)), "edge")
    hist = pad[..., :-2] / 4 + pad[..., 1:-1] / 2 + pad[..., 2:] / 4  # small brightness shifts aren't cuts
    return x.reshape(n, -1).astype(np.float32) / 255, hist.reshape(n, 48)


def _apart(m, a, b) -> np.ndarray:
    return np.abs(m[0][a] - m[0][b]).mean(1) + 0.5 * np.abs(m[1][a] - m[1][b]).sum(1)


def strengths(blocks, near: int) -> np.ndarray:
    """For each frame, how surely a new shot starts there.

    A cut looks different across it, but calm on both sides. A flash comes back to the same
    picture, and fast movement is not calm, so neither counts.
    """
    out, keep = [np.zeros(near + 1, np.float32)], None
    for x in blocks:
        x = x if keep is None else np.concatenate([keep, x])
        i = np.arange(near + 1, len(x) - near)
        keep = x[-(2 * near + 1):] if len(i) else x
        if not len(i):
            continue
        m = _marks(x)
        jump = _apart(m, i - 1, i)
        across = np.minimum(_apart(m, i - 1, i + near), _apart(m, i - 1 - near, i))
        moving = np.maximum(_apart(m, i - 1 - near, i - 1), _apart(m, i, i + near))
        out.append(np.minimum(jump, across) - 0.6 * moving)
    out.append(np.zeros(near, np.float32))
    return np.concatenate(out)


def find(path: Path, about: dict, copy: Path, progress: Callable[[float], None] = lambda x: None,
         stop: Callable[[], bool] = lambda: False) -> list[list[float]]:
    """Possible cuts as [second, strength], weak ones included so the choice can be tuned."""
    rate, total = about["rate"], about["seconds"] * float(about["rate"])
    near = max(2, round(NEAR * rate))
    done = 0

    def counted():
        nonlocal done
        for x in _frames(path, about, copy, stop):
            done += len(x)
            progress(min(0.99, done / total))
            yield x
    s = strengths(counted(), near)
    cuts = []
    for i in np.flatnonzero(s > FLOOR):
        if s[i] >= s[max(0, i - near):i + near + 1].max() and not (cuts and i - cuts[-1][0] <= near):
            cuts.append([int(i), float(s[i])])
    return [[round(i / float(rate), 4), round(v, 3)] for i, v in cuts]
