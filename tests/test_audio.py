import subprocess

import numpy as np
import pytest
import soundfile as sf

from engine import audio, downloader
from engine.audio_tools import AudioTools
from engine.spotify import Match, Track

RATE = 48000


@pytest.fixture
def tools(tmp_path):
    return AudioTools(tmp_path / "work", lambda: tmp_path / "out", lambda p: f"/media/{p.name}")


@pytest.fixture
def noise(tmp_path):
    """Random samples, so any one-sample shift would be caught."""
    x = np.random.default_rng(1).integers(-9000, 9000, (RATE * 4, 2), dtype=np.int16)
    path = tmp_path / "noise.wav"
    sf.write(path, x, RATE, subtype="PCM_16")
    return path, x


def load(result):
    return sf.read(result["path"], dtype="int16", always_2d=True)[0]


def test_open_describes_the_file(tools, noise):
    o = tools.open(str(noise[0]))
    assert o["seconds"] == 4 and o["name"] == "noise" and not o["is_video"]
    assert len(o["peaks"]) == 600 and 0.2 < max(o["peaks"]) <= 1


def test_trim_is_exact_to_the_sample(tools, noise):
    path, x = noise
    o = tools.open(str(path))
    got = load(tools.save(o["id"], {"start": 1.2345, "end": 2.5}))
    assert np.array_equal(got, x[round(1.2345 * RATE):round(2.5 * RATE)])


def test_untouched_save_is_identical(tools, noise):
    o = tools.open(str(noise[0]))
    assert np.array_equal(load(tools.save(o["id"], {})), noise[1])


def test_fades(tools, tmp_path):
    p = tmp_path / "flat.wav"
    sf.write(p, np.full((RATE * 2, 2), 0.5), RATE, subtype="PCM_16")
    x = load(tools.save(tools.open(str(p))["id"], {"fade_in": 0.5, "fade_out": 0.5}))[:, 0] / 32768
    assert abs(x[0]) < 0.001 and abs(x[-1]) < 0.001
    assert x[RATE // 4] == pytest.approx(0.25, abs=0.01)
    assert x[RATE] == pytest.approx(0.5, abs=0.001)
    assert x[-RATE // 4] == pytest.approx(0.25, abs=0.01)


def test_voice_and_background_switches(tools, noise, monkeypatch):
    def fake_split(source, folder):
        out = {}
        for name, value in (("voice", 0.1), ("background", 0.3)):
            out[name] = folder / f"{name}.wav"
            sf.write(out[name], np.full((44100 * 4, 2), value), 44100, subtype="PCM_16")
        return out
    monkeypatch.setattr(audio, "split", fake_split)
    o = tools.open(str(noise[0]))
    with pytest.raises(ValueError, match="Split"):
        tools.save(o["id"], {"voice": False})
    assert set(tools.split(o["id"])) == {"voice", "background"}
    voice = load(tools.save(o["id"], {"background": False, "start": 1, "end": 2}))
    back = load(tools.save(o["id"], {"voice": False, "start": 1, "end": 2}))
    assert len(voice) == len(back) == 44100
    assert voice.mean() / 32768 == pytest.approx(0.1, abs=0.001)
    assert back.mean() / 32768 == pytest.approx(0.3, abs=0.001)
    with pytest.raises(ValueError, match="Keep"):
        tools.save(o["id"], {"voice": False, "background": False})


def test_tempo_and_trim_together(tools, noise):
    o = tools.open(str(noise[0]))
    x = load(tools.save(o["id"], {"start": 1, "end": 3, "tempo": 1.25, "semitones": -3}))
    assert len(x) / RATE == pytest.approx(1.6, abs=0.001)


def test_never_overwrites(tools, noise, tmp_path):
    o = tools.open(str(noise[0]))
    first = tools.save(o["id"], {"end": 1})
    before = open(first["path"], "rb").read()
    second = tools.save(o["id"], {"end": 2})
    assert second["path"] != first["path"]
    assert open(first["path"], "rb").read() == before
    assert np.array_equal(sf.read(noise[0], dtype="int16")[0], noise[1])


def test_failed_save_leaves_nothing_behind(tools, noise, tmp_path, monkeypatch):
    o = tools.open(str(noise[0]))
    monkeypatch.setattr(audio, "render", lambda *a: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError):
        tools.save(o["id"], {})
    assert not list((tmp_path / "out").iterdir())


@pytest.mark.parametrize("bad", [
    {"start": 3, "end": 2}, {"start": -1}, {"end": 99}, {"start": float("nan")}, {"start": "1"},
    {"start": True}, {"tempo": 3}, {"semitones": 7}, {"format": "exe"}, {"format": "../x"},
    {"fade_in": 3, "fade_out": 3}, {"voice": "no"}, {"as_video": True}])
def test_bad_settings(tools, noise, bad):
    o = tools.open(str(noise[0]))
    with pytest.raises(ValueError):
        tools.save(o["id"], bad)


def test_bad_files_and_ids(tools, tmp_path):
    text = tmp_path / "x.mp3"
    text.write_text("not audio")
    for path in (text, tmp_path / "gone.wav"):
        with pytest.raises(ValueError):
            tools.open(str(path))
    with pytest.raises(ValueError):
        tools.save("nope", {})
    assert not list((tmp_path / "work").iterdir())


def pieces(tools, id, edit, at, sizes):
    out, on = [], None
    for want in sizes:
        data, about = tools.stream(id, edit, want, at, on)
        out.append(np.frombuffer(data, np.float32).reshape(2, -1).T)
        on = about["go_on"]
    return np.concatenate(out)


def test_playing_untouched_sound_is_exact(tools, noise):
    o = tools.open(str(noise[0]))
    got = pieces(tools, o["id"], {}, 1.0, [0.4, 1, 1])
    assert np.array_equal(np.round(got * 32768), noise[1][RATE:RATE + len(got)])


def test_saved_sound_is_what_was_played(tools, noise):
    """Speed and pitch together, natural, so the pieces must meet exactly."""
    o = tools.open(str(noise[0]))
    edit = {"start": 1, "end": 3, "tempo": 0.8, "semitones": -3.9}
    saved = load(tools.save(o["id"], edit)) / 32768
    assert len(saved) == round(2 / 0.8 * RATE)
    played = pieces(tools, o["id"], edit, 1.0, [0.4, 0.7, 1])[:len(saved)]
    n = len(played)
    assert np.abs(saved[:n] - played).max() < 2e-3


def test_long_files_can_play_but_save_a_part(tools, noise, monkeypatch):
    from engine import audio_tools
    monkeypatch.setattr(audio_tools, "WHOLE_SECONDS", 2)
    o = tools.open(str(noise[0]))
    assert len(pieces(tools, o["id"], {"tempo": 1.5}, 0, [1])) == RATE
    assert len(load(tools.save(o["id"], {"start": 1, "end": 2.5, "tempo": 1.5}))) == RATE
    with pytest.raises(ValueError, match="15 minutes"):
        tools.save(o["id"], {"tempo": 1.5})


def test_saving_sound_with_effects(tools, noise):
    import io
    o = tools.open(str(noise[0]))
    edit = {"start": 1, "end": 2, "tempo": 0.5, "semitones": 1, "fade_out": 0.5}
    x = np.full((RATE * 2, 2), 0.25, "<f4").tobytes()
    got = load(tools.save_made(io.BytesIO(x), len(x), o["id"], edit)) / 32768
    assert len(got) == RATE * 2 and got[RATE, 0] == pytest.approx(0.25, abs=1e-3) and abs(got[-1, 0]) < 1e-3
    with pytest.raises(ValueError, match="length"):
        tools.save_made(io.BytesIO(x), len(x) - 800, o["id"], edit)


def test_too_loud_files_are_tamed_when_opened(tools, tmp_path):
    p = tmp_path / "loud.wav"
    t = np.arange(RATE) / RATE
    sf.write(p, np.column_stack([1.5 * np.sin(2 * np.pi * 200 * t)] * 2), RATE, subtype="FLOAT")
    x = load(tools.save(tools.open(str(p))["id"], {})) / 32768
    assert 0.9 < np.abs(x).max() < 0.97


def test_key():
    from engine.audio_tools import find_key
    t = np.arange(22050 * 2) / 22050
    chords = [[58, 61, 65], [63, 66, 70], [65, 68, 72], [58, 61, 65]]  # B flat minor: i iv v i
    x = np.concatenate([sum(np.sin(2 * np.pi * 440 * 2 ** ((n - 69) / 12) * t) for n in c) for c in chords])
    assert find_key((x / 4).astype(np.float32), 22050) == [10, "minor"]


def test_old_copies_are_cleaned_up(tools, noise, tmp_path):
    ids = [tools.open(str(noise[0]))["id"] for _ in range(6)]
    assert len(list((tmp_path / "work").iterdir())) == 4
    with pytest.raises(ValueError, match="again"):
        tools.save(ids[0], {})
    assert noise[0].exists()


def test_unsure_spotify_match_is_returned(tools, monkeypatch):
    def unsure(*a, **k):
        raise downloader.NeedsCheck(Track("T", ["A"], 9), [Match("https://youtu.be/x", "T", ["B"], 9, .5)])
    monkeypatch.setattr(downloader, "download", unsure)
    assert tools.fetch("https://open.spotify.com/track/x")["matches"][0] == {
        "title": "T", "artists": ["B"], "seconds": 9, "url": "https://youtu.be/x"}


def test_video_keeps_picture_with_trimmed_sound(tools, tmp_path):
    v = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=4",
                    "-f", "lavfi", "-i", "sine=440:d=4", "-c:v", "libx264", "-c:a", "aac",
                    "-shortest", str(v)], check=True)
    o = tools.open(str(v))
    assert o["is_video"]
    for settings, secs in (({"start": 1, "end": 2.5}, 1.5), ({"semitones": 2}, o["seconds"])):
        r = tools.save(o["id"], {**settings, "as_video": True})
        got = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
                              "-of", "csv=p=0", r["path"]], capture_output=True, text=True).stdout.split()
        assert {"video", "audio"} <= {g.strip(",") for g in got}
        assert float(got[-1]) == pytest.approx(secs, abs=0.07)
    with pytest.raises(ValueError, match="speed"):
        tools.save(o["id"], {"as_video": True, "tempo": 1.2})
