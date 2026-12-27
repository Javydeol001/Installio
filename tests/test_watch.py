import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from wsgiref.simple_server import make_server

import pytest
import requests

import app as main
from engine.downloader import _playable

DATA = bytes(range(256)) * 100


def f(id, v, a, side=0, proto="https"):
    return {"format_id": id, "protocol": proto, "vcodec": v, "acodec": a, "width": side * 2, "height": side, "url": "u"}


def pick(site, *formats):
    return [x["format_id"] for x in _playable(list(formats), site)]


def test_picks_something_a_browser_can_play():
    yt = [f("talk", "none", "mp4a.40"), f("5.1", "none", "ec-3"), f("odd", None, None), f("18", "avc1", "mp4a", 360),
          f("720", "avc1", "none", 720), f("720v", "vp09", "none", 720), f("1080", "avc1", "none", 1080), f("live", "avc1", "mp4a", 720, "m3u8_native")]
    assert pick("youtube", *yt) == ["720", "talk"]
    assert pick("instagram", f("a", "none", "mp4a"), f("1", None, None), f("v", "vp09", "none", 720)) == ["1"]
    assert pick("tiktok", f("h264", "h264", "aac", 720), f("new", "h265", "aac", 1080)) == ["h264"]
    assert pick("x", f("live", "avc1", "mp4a", 720, "m3u8_native")) == []


@pytest.fixture
def served(tmp_path):
    class Site(BaseHTTPRequestHandler):
        seen = []

        def do_GET(self):
            self.seen.append((self.headers["Range"], self.headers["Cookie"]))
            a, b = self.headers["Range"][6:].split("-")
            part = DATA[int(a):int(b) + 1]
            self.send_response(206 if part else 416)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(part)))
            self.send_header("Content-Range", f"bytes {a}-{int(a) + len(part) - 1}/{len(DATA)}")
            self.end_headers()
            self.wfile.write(part)

        def log_message(self, *a): pass
    site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    a = main.App(tmp_path / "h", tmp_path / "o")
    server = make_server("127.0.0.1", 0, None, main.Server, main.Quiet)
    server.set_app(main.routes(a, server.server_port))
    for s in (site, server):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    yield a, f"http://127.0.0.1:{server.server_port}", f"http://127.0.0.1:{site.server_port}/v", Site
    server.shutdown()
    site.shutdown()


def test_watching_passes_pieces_on_and_saves_nothing(served, tmp_path, monkeypatch):
    a, here, there, site = served
    monkeypatch.setattr(main, "PIECE", 1000)
    monkeypatch.setattr(main.downloader, "watch", lambda *x: {"title": "t", "count": 1, "parts": [(there, {"Cookie": "k=1"})]})
    files = sorted(tmp_path.rglob("*"))
    got = a.watch("https://x.com/a/status/1")
    assert got["sound"] is None and "parts" not in got
    r = requests.get(here + got["video"], headers={"Range": "bytes=500-"})
    assert (r.status_code, r.content) == (206, DATA[500:1500]) and r.headers["Content-Range"] == f"bytes 500-1499/{len(DATA)}"
    assert site.seen == [("bytes=500-1499", "k=1")]
    assert requests.get(here + got["video"], headers={"Range": "bytes=900000-"}).status_code == 416
    assert requests.get(here + "/watch/nope").status_code == 404
    assert sorted(tmp_path.rglob("*")) == files


def test_choices_outlive_the_window(served, tmp_path):
    a, here, *_ = served
    send = lambda token: requests.post(here + "/api/remember", json={"key": "choices", "value": "</script>é"}, headers={"X-Token": token})
    assert send("no").status_code == 403 and send(a.token).status_code == 200
    again = main.App(tmp_path / "h", tmp_path / "o")
    assert again.prefs == {"choices": "</script>é"}
    assert "\\u003c/script>" in requests.get(here).text


@pytest.mark.parametrize("page,blocked", [("/in/about", True), ("/explore", False), ("/login", False)])
def test_says_when_tiktok_is_blocked_in_the_country(monkeypatch, page, blocked):
    d = main.downloader

    class Answer:
        url = "https://www.tiktok.com" + page
        def close(self): pass
    monkeypatch.setattr(d.requests, "get", lambda *a, **k: Answer())
    said = str(d._friendly(Exception("ERROR: [TikTok] 1: Unexpected response from webpage request")))
    assert ("country" in said) == blocked
