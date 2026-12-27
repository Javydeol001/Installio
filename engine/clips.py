"""The Clips screen: open a long video, look through its shots, save the chosen ones."""
import re
import shutil
import subprocess
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import scenes, video
from .jobs import free_name


class Clips:
    API = ("open", "state", "save", "stop")

    def __init__(self, temp: Path, base: Callable[[], Path], media: Callable[[Path], str]):
        self.temp, self.base, self.media = temp, base, media
        self.items: dict[str, dict] = {}
        self.stills = threading.Semaphore(4)
        temp.mkdir(parents=True, exist_ok=True)

    def _item(self, id) -> dict:
        if id not in self.items:
            raise ValueError("Open the video again.")
        return self.items[id]

    def open(self, path: str) -> dict:
        p = Path(path)
        if not p.is_absolute() or not p.is_file():
            raise ValueError("That file was moved or deleted.")
        about = scenes.look(p)
        for id, old in list(self.items.items()):  # one video at a time
            old["stop"] = True
            if old["status"] != "looking" and not (old["saving"] and old["saving"]["busy"]):
                del self.items[id]
                for f in self.temp.glob(f"{id}*"):
                    f.unlink(missing_ok=True)
        id = uuid.uuid4().hex
        it = self.items[id] = dict(id=id, path=p, about=about, status="looking", progress=0.0, cuts=[],
                                   stop=False, error=None, saving=None, copy=self.temp / f"{id}.mp4", film=None)
        threading.Thread(target=self._look, args=(it,), daemon=True).start()
        return {"id": id, "name": p.stem, "seconds": about["seconds"], "rate": float(about["rate"]),
                "size": f"{about['width']} × {about['height']}"}

    def _look(self, it):
        try:
            it["cuts"] = scenes.find(it["path"], it["about"], it["copy"], lambda x: it.update(progress=x), lambda: it["stop"])
            it["film"] = self.media(it["copy"])
            it["status"] = "stopped" if it["stop"] else "ready"
        except Exception as err:
            it.update(status="failed", error=str(err) or type(err).__name__)

    def state(self, id) -> dict:
        it = self._item(id)
        s = it["saving"]
        return {"status": it["status"], "progress": it["progress"], "error": it["error"],
                "cuts": it["cuts"] if it["status"] == "ready" else [],
                "film": it["film"],
                "saving": s and {k: s[k] for k in ("done", "total", "busy", "folder", "error", "first")}}

    def stop(self, id):
        it = self._item(id)
        it["stop"] = True
        if it["saving"]:
            it["saving"]["stop"] = True

    def _span(self, it, start, end) -> tuple[float, float]:
        total = it["about"]["seconds"]
        if isinstance(start, bool) or isinstance(end, bool) or not 0 <= float(start) < float(end) <= total + 1:
            raise ValueError("That clip isn't inside the video.")
        return float(start), min(float(end), total)

    def still(self, id, second: float) -> Path:
        it = self._item(id)
        if not 0 <= second <= it["about"]["seconds"] + 1:
            raise ValueError("That moment isn't inside the video.")
        out = self.temp / f"{id}-{round(second * 1000)}.jpg"
        with self.stills:
            if not out.exists():
                part = out.with_suffix(f".{uuid.uuid4().hex[:6]}.jpg")
                subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{second:.3f}", "-i", str(it["copy"]),
                                "-map", "0:v:0", "-frames:v", "1", "-vf", "scale=400:-2", "-q:v", "4", str(part)],
                               stdin=subprocess.DEVNULL, capture_output=True, creationflags=scenes.QUIET, timeout=30)
                if not part.exists():
                    raise ValueError("No picture there.")
                part.replace(out)
        return out

    def save(self, id, clips: list, sound: bool = True) -> dict:
        """clips are [number, start, end]."""
        it = self._item(id)
        if it["saving"] and it["saving"]["busy"]:
            raise ValueError("Already saving. Wait for it to finish.")
        if not clips:
            raise ValueError("Choose at least one clip.")
        todo, rate = [], it["about"]["rate"]
        for n, a, b in clips:
            first, last = (round(x * rate) for x in self._span(it, a, b))
            todo.append((int(n), first, max(1, last - first)))
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", it["path"].stem).strip(" .")[:60].strip(" .") or "Video"
        folder = self.base() / name
        folder.mkdir(parents=True, exist_ok=True)
        s = it["saving"] = dict(done=0, total=len(todo), busy=True, folder=str(folder), error=None, stop=False, first=None)
        threading.Thread(target=self._save, args=(it, s, todo, folder, name, bool(sound)), daemon=True).start()
        return self.state(id)

    def _save(self, it, s, todo, folder, name, sound):
        work, lock = self.temp / uuid.uuid4().hex, threading.Lock()
        work.mkdir()

        def one(clip):
            n, first, count = clip
            if s["stop"] or s["error"]:
                return
            made = video.clip(it["path"], work / f"{n}.mp4", first, count, it["about"]["rate"], sound)
            with lock:
                to = free_name(folder / f"{name} - {n:03}.mp4")
                shutil.move(made, to)
                s["done"] += 1
                s["first"] = s["first"] or str(to)
        try:
            with ThreadPoolExecutor(3) as pool:
                for r in [pool.submit(one, c) for c in todo]:
                    try:
                        r.result()
                    except Exception as err:
                        s["error"] = str(err) or type(err).__name__
        finally:
            shutil.rmtree(work, ignore_errors=True)
            s["busy"] = False
