"""A saved queue that downloads one link at a time and survives restarts."""
import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path

from . import audio, downloader

OWN = ("Audio edits", "Clips")  # folders the app saves to by itself
KEEP = ("id", "url", "site", "title", "thumb", "res", "audio", "audio_format", "split", "trim",
        "h264", "folder", "total", "status", "error", "files", "bytes", "added", "phone")


def free_name(path: Path) -> Path:
    n, out = 2, path
    while out.exists():
        out = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return out


class Jobs:
    def __init__(self, home: Path, base: Path):
        self.home, self.file = home, home / "queue.json"
        self.work = home / "work"
        self.lock, self.wake = threading.RLock(), threading.Event()
        self.jobs: list[dict] = []
        self.base = base
        self.seen: dict[str, str] = {}  # each folder's Windows id and its last known name
        self.own: dict[str, str] = {}  # ids of the folders the app makes itself, like "Clips"
        self.picture = lambda url: None  # set by the app: saves a picture and returns where it is
        home.mkdir(parents=True, exist_ok=True)
        if self.file.exists():
            try:
                data = json.loads(self.file.read_text("utf-8"))
                self.base, self.jobs = Path(data["base"]), data["jobs"]
                self.seen = data.get("folders") or {}
                self.own = data.get("own") or {}
            except (ValueError, KeyError, TypeError):
                self.file.replace(self.file.with_suffix(".broken.json"))
        for j in self.jobs:
            if j["status"] == "running":
                j["status"] = "waiting"

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _save(self):
        data = {"base": str(self.base), "folders": self.seen, "own": self.own, "jobs": [{k: j.get(k) for k in KEEP} for j in self.jobs]}
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(self.file)

    def set_base(self, path: Path):
        with self.lock:
            self.base, self.seen, self.own = path, {}, {}
            self._save()

    def folders(self) -> dict[str, str] | None:
        """The folders inside the download folder, as id and name. None if it can't be reached.

        A folder keeps its id when it's renamed, so downloads made before the rename follow it.
        """
        with self.lock:
            try:
                with os.scandir(self.base) as all_:
                    now = {str(f.inode()): f.name for f in all_ if f.is_dir() and not f.name.startswith(".")}
            except OSError:
                return None
            now = dict(sorted(now.items(), key=lambda f: f[1].lower()))
            new_names = now != self.seen
            if new_names:
                new = {old: now[id] for id, old in self.seen.items() if id in now and now[id] != old}
                for j in self.jobs:
                    if j["folder"] in new:
                        old, j["folder"] = self.base / j["folder"], new[j["folder"]]
                        j["files"] = [str(self.base / j["folder"] / Path(f).name) if Path(f).parent == old else f
                                      for f in j["files"]]
                self.seen = now
            # Known from the start, so a rename before the first save counts too
            own = {n: i for i, n in now.items() if n in OWN and self.own.get(n) not in now}
            self.own.update(own)
            if new_names or own:
                self._save()
            return dict(now)

    def place(self, name: str) -> Path:
        """The app's own folder, made if needed. If it was renamed, the renamed one is used."""
        with self.lock:
            now = self.folders() or {}
            if self.own.get(name) in now:
                return self.base / now[self.own[name]]
            (self.base / name).mkdir(parents=True, exist_ok=True)
            now = self.folders() or {}
            self.own[name] = next((i for i, n in now.items() if n.lower() == name.lower()), "")
            self._save()
            return self.base / name

    def follow(self, folder: str, id: str | None) -> tuple[str, str | None]:
        """Where a chosen folder is now: found by id, else by name, else no folder."""
        now = self.folders()
        if now is None or not folder:
            return folder, id
        if id in now:
            return now[id], id
        return next(((n, i) for i, n in now.items() if n == folder), ("", None))

    def add(self, url, site, title="", res=1080, audio=True, audio_format="wav", split=False,
            trim=None, h264=True, folder="", total=None, thumb=None, phone=False) -> dict:
        now = self.folders()
        if folder and (folder != Path(folder).name or now is not None and folder not in now.values()):
            raise ValueError("That folder was renamed or deleted. Choose the folder again.")
        if res is not None and not isinstance(res, int):
            raise ValueError("Unknown quality")
        if audio_format not in ("wav", "mp3"):
            raise ValueError("Audio must be WAV or MP3")
        if trim and not 0 <= float(trim[0]) < float(trim[1]):
            raise ValueError("The end time must be after the start time.")
        job = dict(id=uuid.uuid4().hex, url=url, site=site, title=title or url, res=res,
                   audio=bool(audio), audio_format=audio_format, split=bool(split), trim=trim,
                   h264=bool(h264), folder=folder, total=total, thumb=thumb, status="waiting",
                   error=None, files=[], bytes=None, added=time.time(), phone=bool(phone))
        with self.lock:
            self.jobs.insert(0, job)
            self._save()
        self.wake.set()
        return job

    def get(self, id):
        for j in self.jobs:
            if j["id"] == id:
                return j
        raise ValueError("That download is no longer in the list.")

    def cancel(self, id):
        with self.lock:
            j = self.get(id)
            if j["status"] == "running":
                j["cancel"] = True
            else:  # only leaves the list; saved files stay
                self.jobs.remove(j)
            self._save()

    def retry(self, id):
        with self.lock:
            j = self.get(id)
            if j["status"] == "failed":
                j.update(status="waiting", error=None)
                self._save()
        self.wake.set()

    def clear(self):
        with self.lock:
            self.jobs = [j for j in self.jobs if j["status"] in ("waiting", "running")]
            self._save()

    def already(self, url) -> bool:
        return any(j["url"] == url and j["status"] == "done" for j in self.jobs)

    def _loop(self):
        while True:
            with self.lock:
                j = next((j for j in reversed(self.jobs) if j["status"] == "waiting"), None)
                if j:
                    j.update(status="running", stage="Starting", got=0, speed=None, cancel=False)
            if not j:
                self.wake.wait()
                self.wake.clear()
                continue
            try:
                self._run(j)
                j["status"] = "done"
            except downloader.Cancelled:
                j.update(status="failed", error="Cancelled")
            except Exception as err:
                j.update(status="failed", error=str(err) or type(err).__name__)
            with self.lock:
                self._save()

    def _illustrate(self, j, url):
        j["thumb"] = self.picture(url)
        with self.lock:
            self._save()

    def _progress(self, j):
        """Links from the phone arrive without a name, so take it from the site while downloading."""
        def tell(now):
            found = now.pop("found", None)
            if found and j.get("phone") and not j.get("named"):
                j.update(named=True, title=found["title"] or j["title"])
                if found["thumb"]:
                    threading.Thread(target=self._illustrate, args=(j, found["thumb"]), daemon=True).start()
            j.update(now)
        return tell

    def _run(self, j):
        work = self.work / j["id"]
        try:
            mode = "audio" if j["res"] is None else "both" if j["audio"] else "video"
            files = downloader.download(
                j["url"], work, mode, j["res"] or 1080, j["audio_format"], self._progress(j),
                lambda: j.get("cancel"), tuple(map(float, j["trim"])) if j["trim"] else None, j["h264"])
            if j["split"]:
                j.update(stage="Splitting voice and background", speed=None)
                files += audio.split(files[-1], work).values()
            if j.get("cancel"):
                raise downloader.Cancelled
            self.folders()  # it may have been renamed while this was downloading
            out = self.base / j["folder"] if j["folder"] else self.base
            out.mkdir(parents=True, exist_ok=True)
            j["files"] = [str(shutil.move(f, free_name(out / f.name))) for f in files]
            j["bytes"] = sum(Path(f).stat().st_size for f in j["files"])
        finally:
            shutil.rmtree(work, ignore_errors=True)
