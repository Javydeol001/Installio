import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from fake_discord import KEY, Fake

from engine.inbox import Inbox
from engine.jobs import Jobs

INSTA = "https://www.instagram.com/reel/abc/?igsh=x"


def until(check):
    for _ in range(300):
        if check():
            return
        time.sleep(0.02)
    raise AssertionError("took too long")


@pytest.fixture
def world(tmp_path):
    fake, jobs = Fake(), Jobs(tmp_path, tmp_path / "out")  # the queue isn't started, so nothing downloads
    box = Inbox(tmp_path, jobs, fake.url, every=0.05)
    box.start()
    yield fake, jobs, box, tmp_path
    fake.server.shutdown()


def ready(world):
    fake, _, box, _ = world
    box.connect(KEY)
    fake.joined = True
    until(lambda: box.state()["stage"] == "on")


def test_setup_from_key_to_first_link(world):
    fake, jobs, box, _ = world
    assert box.state()["stage"] == "off"
    assert box.connect(f" Bot {KEY}\n")["stage"] == "invite" and fake.flags == 1 << 19
    assert "client_id=42" in box.invite()
    time.sleep(0.2)
    assert box.state()["stage"] == "invite"
    fake.joined = True
    until(lambda: box.state()["stage"] == "on")
    assert box.address()["url"].startswith("https://discord.com/api/webhooks/")
    assert box.address()["qr"].startswith("data:image/svg")
    fake.phone(f"video {INSTA}")
    until(lambda: jobs.jobs)
    j = jobs.jobs[0]
    assert (j["url"], j["res"], j["audio"], j["folder"], j["phone"]) == (INSTA, 1080, False, "", True)


def test_audio_spotify_captions_and_no_link(world):
    fake, jobs, box, tmp = world
    ready(world)
    with pytest.raises(ValueError):
        box.settings("Songs", 2160, True)
    (tmp / "out" / "Songs").mkdir(parents=True)
    box.settings("Songs", 2160, True)
    (tmp / "out" / "Songs").rename(tmp / "out" / "Music")
    fake.phone(f"Audio {INSTA}")
    fake.phone("video Look at this! https://open.spotify.com/track/1 #anime")
    fake.phone("video https://youtu.be/a and https://vm.tiktok.com/b/")
    fake.phone("video hello")
    until(lambda: box.state()["last_text"] == "no-link")
    got = [(j["site"], j["res"], j["audio"]) for j in reversed(jobs.jobs)]
    assert got == [("instagram", None, True), ("spotify", None, True), ("youtube", 2160, True), ("tiktok", 2160, True)]
    assert box.state()["count"] == 4 and jobs.jobs[0]["folder"] == box.state()["folder"] == "Music"
    assert box.state()["folders"] == ["Music"]
    (tmp / "out" / "Music").rmdir()
    fake.phone(f"video {INSTA}")
    until(lambda: len(jobs.jobs) == 5)
    assert jobs.jobs[0]["folder"] == box.state()["folder"] == ""


def test_strangers_are_ignored(world):
    fake, jobs, box, _ = world
    ready(world)
    fake.say(f"video {INSTA}", author="someone")
    fake.say(f"video {INSTA}", author="bot", hook="999")
    fake.say("https://youtu.be/mine", author="owner")
    until(lambda: jobs.jobs)
    assert [j["url"] for j in jobs.jobs] == ["https://youtu.be/mine"]


def test_waits_while_closed_and_never_repeats(world):
    fake, jobs, box, home = world
    ready(world)
    fake.phone("video https://youtu.be/first")
    until(lambda: jobs.jobs)
    box.token = None  # as if the app was closed
    time.sleep(0.2)
    for i in range(250):
        fake.phone(f"video https://youtu.be/v{i}")
    jobs2 = Jobs(home, home / "out")
    again = Inbox(home, jobs2, fake.url, every=0.05)
    again.start()
    until(lambda: len(jobs2.jobs) >= 251)
    time.sleep(0.2)
    urls = [j["url"] for j in reversed(jobs2.jobs)]
    assert urls == ["https://youtu.be/first"] + [f"https://youtu.be/v{i}" for i in range(250)]


def test_keys_are_not_readable_on_disk(world):
    _, _, box, home = world
    ready(world)
    saved = (home / "phone.json").read_text()
    assert KEY not in saved and "webhooks" not in saved and KEY not in str(box.state())


def test_trouble(world):
    fake, jobs, box, _ = world
    with pytest.raises(ValueError, match="doesn't look like"):
        box.connect("hello")
    with pytest.raises(ValueError, match="didn't accept"):
        box.connect("a.b.c")
    ready(world)
    fake.status = 429
    time.sleep(0.3)
    fake.status = None
    fake.phone("video https://youtu.be/after")
    until(lambda: jobs.jobs)
    old = box.address()["url"]
    fake.channels.clear()
    until(lambda: fake.channels and box.state()["stage"] == "on" and box.address()["url"] != old)
    fake.key = "new.key.now"
    until(lambda: box.state()["stage"] == "off")
    assert "stopped working" in box.state()["problem"]


def test_disconnect_forgets(world):
    _, _, box, home = world
    ready(world)
    assert box.disconnect()["stage"] == "off"
    assert "token" not in (home / "phone.json").read_text()


def test_name_and_picture_arrive_with_the_download(tmp_path, monkeypatch):
    from engine import downloader

    def fake(url, dest, mode, res, fmt, progress, *rest):
        dest.mkdir(parents=True)
        progress({"stage": "Downloading", "got": 1, "found": {"title": "Real name", "thumb": "http://x/p.jpg"}})
        (dest / "a.mp4").write_bytes(b"1")
        return [dest / "a.mp4"]
    monkeypatch.setattr(downloader, "download", fake)
    jobs = Jobs(tmp_path / "h", tmp_path / "o")
    jobs.picture = lambda url: "/thumb/p.jpg"
    jobs.start()
    a = jobs.add("https://youtu.be/a", "youtube", title="YouTube link", phone=True)
    c = jobs.add("https://youtu.be/b", "youtube", title="My title")
    until(lambda: a["status"] == c["status"] == "done" and a["thumb"])
    assert (a["title"], a["thumb"], c["title"], c["thumb"]) == ("Real name", "/thumb/p.jpg", "My title", None)
