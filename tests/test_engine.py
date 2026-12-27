import json
import math
import struct
import wave

import pytest

from engine import audio
from engine.links import detect, find_links
from engine.spotify import Track, parse_embed, score


def test_finds_links_in_captions_once():
    t = ("look https://vm.tiktok.com/abc/, and https://www.instagram.com/reel/X1/?igsh=1 "
         "(https://youtu.be/q) https://youtu.be/q https://example.com/no")
    assert [l.site for l in find_links(t)] == ["tiktok", "instagram", "youtube"]
    assert find_links(t)[2].url == "https://youtu.be/q"


@pytest.mark.parametrize("url", ["https://youtube.com.evil.test/x", "https://notyoutube.com/x",
                                 "file:///c:/x", "https://evil.test/youtube.com"])
def test_rejects_lookalikes(url):
    assert detect(url) is None


def test_spotify_page_and_scoring():
    e = {"name": "Song", "artists": [{"name": "Band"}], "duration": 200000}
    html = '<script id="__NEXT_DATA__" type="application/json">%s</script>' % json.dumps(
        {"props": {"pageProps": {"state": {"data": {"entity": e}}}}})
    t = parse_embed(html)
    assert t == Track("Song", ["Band"], 200)
    assert score(t, "Song", ["Band"], 201) >= 0.8
    assert score(t, "Song (Live)", ["Band"], 201) < 0.8
    assert score(t, "Song", ["Someone else"], 201) < 0.8


def _tone(path, hz=440, secs=4, rate=44100):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * hz * i / rate)))
                               for i in range(secs * rate)))
    return path


def _measure(path):
    with wave.open(str(path)) as w:
        n, r, ch = w.getnframes(), w.getframerate(), w.getnchannels()
        x = struct.unpack(f"<{n * ch}h", w.readframes(n))[::ch]
    mid = x[n // 4: 3 * n // 4]
    ups = sum(a < 0 <= b for a, b in zip(mid, mid[1:]))
    return n / r, ups / (len(mid) / r)


@pytest.mark.parametrize("tempo,semi,secs,hz", [(2, 0, 2, 440), (1, 12, 4, 880),
                                                (0.8, -5, 5, 329.6)])
def test_tempo_and_pitch_are_independent(tmp_path, tempo, semi, secs, hz):
    out = audio.change(_tone(tmp_path / "in.wav"), tmp_path / "out.wav", tempo, semi)
    got_secs, got_hz = _measure(out)
    assert got_secs == pytest.approx(secs, abs=0.15)
    assert got_hz == pytest.approx(hz, rel=0.02)


def test_never_overwrites_original(tmp_path):
    f = _tone(tmp_path / "in.wav", secs=1)
    with pytest.raises(ValueError):
        audio.change(f, f, 1.2)


def test_surround_becomes_stereo(tmp_path):
    import subprocess
    src = tmp_path / "surround.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "anoisesrc=d=1,aformat=channel_layouts=5.1", str(src)], check=True)
    with wave.open(str(audio.convert(src, tmp_path / "out.wav"))) as w:
        assert w.getnchannels() == 2
