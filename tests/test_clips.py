import subprocess
import time
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from engine import scenes
from engine.clips import Clips

W, H, BITS = 320, 192, 12


def film(path: Path, rate: str, shots: list[int], flash: int | None = None):
    """Shots of slowly moving patterns. Every frame carries its own number in black and white blocks."""
    rng, frames, n = np.random.default_rng(3), [], 0
    for length in shots:
        small = rng.integers(0, 255, (6, 10, 3), np.uint8)
        art = np.repeat(np.repeat(small, 32, 0), 40, 1)
        for i in range(length):
            f = np.roll(art, i, 1)[:H, :W].copy()
            if n == flash:
                f[:] = 255
            for b in range(BITS):
                f[-16:, b * 16:b * 16 + 16] = 255 if n >> b & 1 else 0
            frames.append(f)
            n += 1
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", rate,
                    "-i", "-", "-f", "lavfi", "-i", "sine=440", "-shortest", "-c:v", "libx264", "-crf", "12", "-pix_fmt",
                    "yuv420p", "-c:a", "aac", str(path)], input=np.stack(frames).tobytes(), check=True)


def numbers(path: Path) -> list[int]:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-fps_mode", "passthrough", "-pix_fmt", "gray",
                          "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.uint8).reshape(-1, H, W)
    return [sum((int(f[-8, b * 16 + 8]) > 128) << b for b in range(BITS)) for f in x]


def until(check):
    for _ in range(600):
        if check():
            return
        time.sleep(0.05)
    raise AssertionError("took too long")


def ready(tmp_path, source):
    c = Clips(tmp_path / "temp", lambda: tmp_path / "out", str)
    got = c.open(str(source))
    until(lambda: c.state(got["id"])["status"] != "looking")
    return c, got["id"]


@pytest.mark.parametrize("rate", ["24000/1001", "60"])
def test_cuts_and_saved_clips_are_exact(tmp_path, rate):
    shots = [50, 31, 74, 45]
    film(tmp_path / "My: film.mp4".replace(":", ""), rate, shots, flash=100)
    c, id = ready(tmp_path, tmp_path / "My film.mp4")
    r, edges = float(Fraction(rate)), [0, 50, 81, 155, 200]
    cuts = [t for t, sure in c.state(id)["cuts"] if sure > 0.2]
    assert [round(t * r) for t in cuts] == edges[1:-1]
    ends = [0, *cuts, c._item(id)["about"]["seconds"]]
    c.save(id, [[2, ends[1], ends[2]], [4, ends[3], ends[4]], [1, ends[0], ends[1]]])
    until(lambda: not c.state(id)["saving"]["busy"])
    s = c.state(id)["saving"]
    assert (s["done"], s["error"]) == (3, None)
    out = tmp_path / "out" / "My film"
    for n in (1, 2, 4):
        assert numbers(out / f"My film - {n:03}.mp4") == list(range(edges[n - 1], edges[n]))
    look = scenes.look(out / "My film - 002.mp4")
    assert look["rate"] == Fraction(rate)


def test_sound_can_be_left_out_and_nothing_is_overwritten(tmp_path):
    film(tmp_path / "a.mp4", "30", [40, 40])
    c, id = ready(tmp_path, tmp_path / "a.mp4")
    for sound in (True, False):
        c.save(id, [[1, 0, 1]], sound)
        until(lambda: not c.state(id)["saving"]["busy"])

    def kinds(p):
        return subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(p)],
                              capture_output=True, text=True).stdout.split()
    out = tmp_path / "out" / "a"
    assert kinds(out / "a - 001.mp4") == ["video", "audio"] and kinds(out / "a - 001 (2).mp4") == ["video"]
    assert c.still(id, 0.5).stat().st_size > 500
    assert numbers(Path(c.state(id)["film"])) == list(range(80))  # the small copy matches frame for frame


def test_bad_requests(tmp_path):
    (tmp_path / "x.mp4").write_text("no")
    c = Clips(tmp_path / "t", lambda: tmp_path, str)
    with pytest.raises(ValueError, match="no video"):
        c.open(str(tmp_path / "x.mp4"))
    with pytest.raises(ValueError, match="moved"):
        c.open(str(tmp_path / "gone.mp4"))
    film(tmp_path / "a.mp4", "30", [40])
    c, id = ready(tmp_path, tmp_path / "a.mp4")
    for bad in ([[1, 5, 9]], [[1, 1, 0]], []):
        with pytest.raises(ValueError):
            c.save(id, bad)
    with pytest.raises(ValueError):
        c.state("nope")


def test_short_clips_join_across_the_weaker_cut():
    code = Path(__file__).parent.parent.joinpath("ui/clips.js").read_text("utf-8")
    check = """
    const W = (c, t, o) => ClipsView.work(c, t, o).map(x => [x.start, x.end]).join(' ');
    const same = (a, b) => { if (a !== b) throw new Error(a + ' is not ' + b); };
    same(W([[2, .5], [2.2, .9], [6, .1]], 10, {sure: .2, least: .5}), '0,2.2 2.2,10');
    same(W([[2, .9], [2.2, .5]], 10, {sure: .2, least: .5}), '0,2 2,10');
    same(W([[2, .9], [6, .1]], 10, {sure: .05, least: 0, minus: new Set([2])}), '0,6 6,10');
    same(W([[2, .9]], 10, {sure: .2, least: 3, plus: new Set([5, 5.1])}), '0,5 5,5.1 5.1,10');
    same(W([], 10, {sure: .2, least: 20}), '0,10');"""
    stub = "globalThis.localStorage={getItem:()=>null};"
    r = subprocess.run(["node", "-e", stub + code + check], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
