"""Installio: a private window over a server only this computer can reach."""
import argparse
import ctypes
import json
import mimetypes
import re
import secrets
import shutil
import socketserver
import subprocess
import sys
import threading
import uuid
import webbrowser
import zlib
from pathlib import Path
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

import bottle
import requests

from engine import downloader, stretch
from engine.audio_tools import AudioTools
from engine.clips import Clips
from engine.inbox import DISCORD, Inbox
from engine.jobs import Jobs
from engine.links import find_links

ROOT = Path(__file__).resolve().parent
UI = ROOT / "ui"
TITLE = "Installio"
WINDOWS_ID = "Installio.App"
PIECE = 8 << 20  # YouTube slows down when asked for more at once


class App:
    def __init__(self, home: Path, base: Path, discord: str = DISCORD):
        self.home, self.token = home, secrets.token_urlsafe(24)
        self.jobs = Jobs(home, base)
        self.jobs.picture = self._thumb
        self.inbox = Inbox(home, self.jobs, discord)
        self.files: dict[str, Path] = {}
        self.window = None
        self.playing: dict[str, tuple[str, dict]] = {}  # addresses of posts being watched
        self.prefs_lock = threading.Lock()
        self.prefs_file, self.prefs = home / "choices.json", {}
        try:
            self.prefs = dict(json.loads(self.prefs_file.read_text("utf-8")))
        except (OSError, ValueError, TypeError):
            pass
        self.thumbs = home / "thumbs"
        self.thumbs.mkdir(parents=True, exist_ok=True)
        copies = home / "audio-temp"  # only this app's temporary copies live here
        shutil.rmtree(copies, ignore_errors=True)
        self.audio = AudioTools(copies, lambda: self.jobs.place("Audio edits"), self.media)
        shutil.rmtree(home / "clips-temp", ignore_errors=True)
        self.clips = Clips(home / "clips-temp", lambda: self.jobs.place("Clips"), self.media)

    def pick_video(self):
        if not self.window:
            return None
        import webview
        got = self.window.create_file_dialog(webview.FileDialog.OPEN, file_types=(
            "Videos (*.mp4;*.mkv;*.mov;*.webm;*.avi;*.m4v;*.ts;*.wmv)", "All files (*.*)"))
        return got[0] if got else None

    def media(self, path: Path) -> str:
        key = uuid.uuid4().hex
        self.files[key] = Path(path)
        return f"/media/{key}"

    # --- called by the page ---
    def lookup(self, text):
        links = find_links(text)
        if not links:
            raise ValueError("No link from a supported site found in that text.")
        if len(links) > 1:
            return {"links": [{"url": l.url, "site": l.site} for l in links]}
        info = downloader.probe(links[0].url)
        info["thumb"] = self._thumb(info.pop("thumbnail"))
        info["already"] = self.jobs.already(links[0].url)
        return info

    def watch(self, url, number=0, fresh=False):
        got = downloader.watch(url, int(number), bool(fresh))
        keys = [uuid.uuid4().hex for _ in got["parts"]]
        self.playing = dict([*self.playing.items(), *zip(keys, got.pop("parts"))][-6:])
        return {**got, "video": f"/watch/{keys[0]}", "sound": f"/watch/{keys[1]}" if keys[1:] else None}

    def remember(self, key, value):
        """The page's own storage is emptied when the window closes, so choices are kept here."""
        if not isinstance(key, str) or not isinstance(value, str) or len(key) > 40 or len(value) > 2000:
            raise ValueError("Unknown choice")
        with self.prefs_lock:
            self.prefs[key] = value
            tmp = self.prefs_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.prefs, ensure_ascii=False), "utf-8")
            tmp.replace(self.prefs_file)

    def _thumb(self, url):
        if not url:
            return None
        try:
            r = requests.get(url, timeout=8)
            if r.ok and r.headers.get("Content-Type", "").startswith("image/") and len(r.content) < 8e6:
                name = uuid.uuid4().hex + (mimetypes.guess_extension(r.headers["Content-Type"].split(";")[0]) or ".jpg")
                (self.thumbs / name).write_bytes(r.content)
                return f"/thumb/{name}"
        except requests.RequestException:
            pass
        return None

    def add(self, **options):
        found = find_links(options.get("url", ""))
        if len(found) != 1:
            raise ValueError("That isn't a supported link.")
        options.update(url=found[0].url, site=options.get("site") or found[0].site)
        return {"id": self.jobs.add(**options)["id"]}

    def state(self):
        base = self.jobs.base
        probe = base
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        folders = self.jobs.folders()
        hide = ("cancel", "trim")
        with self.jobs.lock:
            rows = [{k: v for k, v in j.items() if k not in hide} for j in self.jobs.jobs]
        return {"base": str(base), "free": shutil.disk_usage(probe).free, "jobs": rows,
                "folders": None if folders is None else [{"id": i, "name": n} for i, n in folders.items()]}

    def cancel(self, id): self.jobs.cancel(id)
    def retry(self, id): self.jobs.retry(id)
    def clear(self): self.jobs.clear()

    # --- the phone ---
    def phone(self): return self.inbox.state()
    def phone_connect(self, key): return self.inbox.connect(key)
    def phone_disconnect(self): return self.inbox.disconnect()
    def phone_settings(self, **s): return self.inbox.settings(**s)
    def phone_address(self): return self.inbox.address()

    def phone_page(self, which):
        pages = {"bot": lambda: "https://discord.com/developers/applications", "invite": self.inbox.invite}
        if which not in pages:
            raise ValueError("Unknown page")
        webbrowser.open(pages[which]())

    def reveal(self, path):
        p = Path(path)
        if not p.is_absolute() or not p.exists():
            raise ValueError("That file was moved or deleted.")
        subprocess.Popen(["explorer", str(p)] if p.is_dir() else f'explorer /select,"{p}"')

    def open_base(self):
        self.jobs.base.mkdir(parents=True, exist_ok=True)
        self.reveal(str(self.jobs.base))

    def clipboard(self):
        import tkinter
        root = tkinter.Tk()
        root.withdraw()
        try:
            return root.clipboard_get()
        except tkinter.TclError:
            return ""
        finally:
            root.destroy()

    def pick_folder(self):
        if self.window:
            import webview
            got = self.window.create_file_dialog(webview.FileDialog.FOLDER)
            if got:
                self.jobs.set_base(Path(got[0]))

    def pick_file(self):
        if not self.window:
            return None
        import webview
        got = self.window.create_file_dialog(webview.FileDialog.OPEN, file_types=(
            "Audio and video (*.wav;*.mp3;*.m4a;*.flac;*.ogg;*.opus;*.aac;*.mp4;*.mkv;*.mov;*.webm)",
            "All files (*.*)"))
        return got[0] if got else None

    API = ("lookup", "watch", "remember", "add", "state", "cancel", "retry", "clear", "reveal", "open_base",
           "clipboard", "pick_folder", "pick_file", "pick_video", "phone", "phone_connect", "phone_disconnect",
           "phone_settings", "phone_address", "phone_page")


def routes(app: App, port: int) -> bottle.Bottle:
    web = bottle.Bottle()
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    @web.hook("before_request")
    def local_only():
        if bottle.request.headers.get("Host") not in hosts:
            bottle.abort(403)

    @web.get("/")
    def index():
        bottle.response.content_type = "text/html; charset=utf-8"
        bottle.response.set_header("Cache-Control", "no-store")
        return (UI / "index.html").read_text("utf-8").replace("__TOKEN__", app.token).replace(
            "__CHOICES__", json.dumps(app.prefs).replace("<", "\\u003c"))

    @web.get("/ui/<name>")
    def ui(name):
        r = bottle.static_file(name, root=str(UI))
        r.set_header("Cache-Control", "no-store")
        return r

    @web.get("/thumb/<name>")
    def thumb(name):
        return bottle.static_file(name, root=str(app.thumbs))

    @web.get("/still/<id>/<second:float>")
    def still(id, second):
        try:
            p = app.clips.still(id, second)
        except Exception:
            bottle.abort(404)
        r = bottle.static_file(p.name, root=str(p.parent))
        r.set_header("Cache-Control", "max-age=86400")
        return r

    @web.get("/media/<key>")
    def media(key):
        p = app.files.get(key)
        if not p:
            bottle.abort(404)
        return bottle.static_file(p.name, root=str(p.parent))

    @web.get("/watch/<key>")
    def watch(key):
        """Pass a post's video on from its site, a piece at a time, without storing it."""
        if key not in app.playing:
            bottle.abort(404)
        url, headers = app.playing[key]
        asked = re.fullmatch(r"bytes=(\d+)-(\d*)", bottle.request.headers.get("Range", ""))
        first = int(asked[1]) if asked else 0
        last = min(int(asked[2]) if asked and asked[2] else 1 << 62, first + PIECE - 1)
        try:
            r = requests.get(url, stream=True, timeout=20, headers={
                **headers, "Accept-Encoding": "identity", "Range": f"bytes={first}-{last}"})
        except requests.RequestException:
            bottle.abort(502)
        if r.status_code not in (200, 206):
            r.close()
            bottle.abort(416 if r.status_code == 416 else 502)

        def pieces():
            with r:
                yield from r.iter_content(1 << 16)
        out = bottle.HTTPResponse(pieces(), r.status_code)
        for name in ("Content-Length", "Content-Range"):
            if name in r.headers:
                out.set_header(name, r.headers[name])
        kind = r.headers.get("Content-Type", "")
        out.set_header("Content-Type", kind if kind.startswith(("video/", "audio/")) else "video/mp4")
        out.set_header("Accept-Ranges", "bytes")
        out.set_header("Cache-Control", "no-store")
        return out

    def trusted():
        if not secrets.compare_digest(bottle.request.headers.get("X-Token", ""), app.token):
            bottle.abort(403)

    def failed(err):
        bottle.response.status = 400
        bottle.response.content_type = "application/json"
        return json.dumps({"error": str(err) or type(err).__name__})

    @web.post("/sound/stream")
    def stream():
        trusted()
        try:
            data, about = app.audio.stream(**bottle.request.json)
        except Exception as err:
            return failed(err)
        bottle.response.content_type = "application/octet-stream"
        bottle.response.set_header("X-About", json.dumps(about))
        return data

    @web.post("/sound/save")
    def save_sound():
        trusted()
        try:
            about = json.loads(bottle.request.headers.get("X-About", ""))
            bottle.response.content_type = "application/json"
            return json.dumps(app.audio.save_made(bottle.request.environ["wsgi.input"],
                                                  bottle.request.content_length, about["id"], about["settings"]))
        except Exception as err:
            return failed(err)

    @web.post("/api/<name:path>")
    def api(name):
        trusted()
        target, allowed = app, App.API
        if name.startswith("audio/"):
            target, allowed, name = app.audio, app.audio.API, name[6:]
        elif name.startswith("clips/"):
            target, allowed, name = app.clips, app.clips.API, name[6:]
        bottle.response.content_type = "application/json"
        if name not in allowed:
            bottle.response.status = 404
            return json.dumps({"error": "Unknown action"})
        try:
            return json.dumps(getattr(target, name)(**(bottle.request.json or {})))
        except Exception as err:
            return failed(err)

    return web


class Server(socketserver.ThreadingMixIn, WSGIServer):
    daemon_threads = True


class Quiet(WSGIRequestHandler):
    def log_message(self, *a): pass


def hash_of(path: Path) -> int:
    return zlib.crc32(str(path.resolve()).lower().encode())


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--no-window", action="store_true", help="serve only, for testing")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--home", type=Path, default=Path.home() / ".multi-downloader" / "phone-data")
    p.add_argument("--base", type=Path, default=Path.home() / "Videos" / "Multi downloader")
    p.add_argument("--discord", default=DISCORD, help="for testing")
    a = p.parse_args()
    a.home.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None:  # started without a console
        sys.stdout = sys.stderr = open(a.home / "log.txt", "w", encoding="utf-8", buffering=1)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    # Two copies running would both pick up the same links, so a second one just shows the first.
    kernel.CreateMutexW(None, False, "MultiDownloaderPhone" + str(hash_of(a.home)))
    if ctypes.get_last_error() == 183:
        user = ctypes.windll.user32
        # The phone version shares this queue and inbox, so only one of the two can be open
        window = user.FindWindowW(None, TITLE) or user.FindWindowW(None, "Multi downloader Phone")
        user.ShowWindow(window, 9)
        user.SetForegroundWindow(window)
        return
    app = App(a.home, a.base, a.discord)
    server = make_server("127.0.0.1", a.port, None, Server, Quiet)
    server.set_app(routes(app, server.server_port))
    app.jobs.start()
    app.inbox.start()
    threading.Thread(target=stretch.warm, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/"
    if a.no_window:
        print(url, flush=True)
        server.serve_forever()
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()
    # Its own place on the taskbar, instead of being grouped under Python
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(WINDOWS_ID)
    import webview
    app.window = webview.create_window(TITLE, url, width=1200, height=920,
                                       min_size=(420, 600), background_color="#131417")
    webview.start(icon=str(ROOT / "installio.ico"))


if __name__ == "__main__":
    sys.exit(main())
