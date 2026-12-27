import time

import pytest

from engine import downloader
from engine.jobs import Jobs, free_name

U = "https://youtu.be/x"


def wait(jobs, id, *states):
    for _ in range(200):
        if jobs.get(id)["status"] in states:
            return jobs.get(id)
        time.sleep(0.02)
    raise AssertionError(jobs.get(id))


def fake(url, dest, mode, res, fmt, progress, cancelled, trim, h264):
    dest.mkdir(parents=True, exist_ok=True)
    if "slow" in url:
        while not cancelled():
            time.sleep(0.01)
        raise downloader.Cancelled
    if "bad" in url:
        raise RuntimeError("no")
    f = dest / "clip.mp4"
    f.write_bytes(b"123")
    return [f]


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(downloader, "download", fake)
    j = Jobs(tmp_path / "home", tmp_path / "out")
    j.start()
    return j


def test_saves_without_overwriting_and_carries_on_after_failure(jobs, tmp_path):
    (tmp_path / "out" / "Ideas").mkdir(parents=True)
    ids = [jobs.add(u, "youtube", folder="Ideas")["id"] for u in (U, U + "bad", U)]
    a, b, c = (wait(jobs, i, "done", "failed") for i in ids)
    assert (a["status"], b["status"], c["status"]) == ("done", "failed", "done")
    assert sorted(p.name for p in (tmp_path / "out" / "Ideas").iterdir()) == ["clip (2).mp4", "clip.mp4"]
    assert not list((tmp_path / "home" / "work").iterdir())


def test_renamed_folders_are_followed(jobs, tmp_path):
    out = tmp_path / "out"
    for n in ("Ideas", "Intros"):
        (out / n).mkdir(parents=True)
    id = jobs.add(U, "youtube", folder="Ideas")["id"]
    wait(jobs, id, "done")
    key = next(i for i, n in jobs.folders().items() if n == "Ideas")
    (out / "Ideas").rename(out / "phone")
    (out / "Intros").rename(out / "Ideas")  # the old name now belongs to another folder
    again = Jobs(tmp_path / "home", out)  # renamed while the app was closed
    assert list(again.folders().values()) == ["Ideas", "phone"]
    assert again.get(id)["folder"] == "phone" and again.get(id)["files"] == [str(out / "phone" / "clip.mp4")]
    assert again.follow("Ideas", key) == ("phone", key)
    assert again.follow("Ideas", None)[0] == "Ideas" and again.follow("gone", None) == ("", None)


def test_the_apps_own_folders_can_be_renamed(jobs, tmp_path):
    out = tmp_path / "out"
    assert jobs.place("Clips") == out / "Clips" and (out / "Clips").is_dir()
    (out / "Clips").rename(out / "My shots")
    again = Jobs(tmp_path / "home", out)
    assert again.place("Clips") == out / "My shots" and not (out / "Clips").exists()
    (out / "My shots").rmdir()
    assert again.place("Clips") == out / "Clips" and (out / "Clips").is_dir()
    (out / "Audio edits").mkdir()
    again.folders()
    again.own.clear()  # as saved by a version that didn't remember these
    again.folders()
    (out / "Audio edits").rename(out / "Sounds")  # before anything was saved there
    assert again.place("Audio edits") == out / "Sounds"


def test_cancel_and_clear_keep_files(jobs, tmp_path):
    done = wait(jobs, jobs.add(U, "youtube")["id"], "done")
    slow = jobs.add(U + "slow", "youtube")["id"]
    wait(jobs, slow, "running")
    jobs.cancel(slow)
    assert wait(jobs, slow, "failed")["error"] == "Cancelled"
    jobs.clear()
    assert jobs.jobs == [] and (tmp_path / "out" / "clip.mp4").exists() and done["bytes"] == 3


def test_queue_survives_a_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(downloader, "download", fake)
    first = Jobs(tmp_path / "h", tmp_path / "o")
    id = first.add(U, "youtube")["id"]
    first.jobs[0]["status"] = "running"
    first._save()
    second = Jobs(tmp_path / "h", tmp_path / "elsewhere")
    assert second.base == tmp_path / "o"
    second.start()
    wait(second, id, "done")


@pytest.mark.parametrize("bad", [{"folder": "../x"}, {"folder": "gone"}, {"trim": [5, 2]}, {"audio_format": "exe"}])
def test_bad_options(jobs, bad, tmp_path):
    (tmp_path / "out").mkdir()
    with pytest.raises(ValueError):
        jobs.add(U, "youtube", **bad)


def test_free_name(tmp_path):
    (tmp_path / "a.wav").touch()
    assert free_name(tmp_path / "a.wav").name == "a (2).wav"
