"""Audio tools behind the window: open or fetch, trim, split, change, save."""
import math
import re
import shutil
import threading
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf

from . import audio, downloader, stretch

PEAKS = 600
WHOLE_SECONDS = 15 * 60
TOO_LONG = "Select 15 minutes or less to save a changed sound"
KEEP_OPEN = 4
MIN_SECONDS = 0.05


@dataclass
class Item:
    id: str
    name: str
    folder: Path
    original: Path
    wav: Path
    frames: int
    rate: int
    is_video: bool
    stems: dict[str, Path] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def seconds(self) -> float:
        return self.frames / self.rate


@dataclass
class Settings:
    start: float
    end: float
    fade_in: float
    fade_out: float
    voice: bool
    background: bool
    tempo: float
    semitones: float
    format: str
    as_video: bool


def peaks(path: Path, count: int = PEAKS) -> list[float]:
    """Loudest point in each slice, 0 to 1, for drawing the waveform."""
    with sf.SoundFile(str(path)) as f:
        if not f.frames:
            return []
        edges = np.linspace(0, f.frames, min(count, f.frames) + 1, dtype=np.int64)
        out = []
        for a, b in zip(edges, edges[1:]):
            x = f.read(int(b - a), dtype="float32")
            out.append(round(min(float(np.abs(x).max()), 1.0), 3) if x.size else 0.0)
    return out


def find_key(x: np.ndarray, rate: int) -> list | None:
    """[0 to 11 counting up from C, "major" or "minor"], from how much each note is used."""
    import librosa
    x = librosa.effects.harmonic(x)
    # Judge by the whole sound and by its lower part, where chords and bass sit.
    heard = [librosa.feature.chroma_cens(y=x, sr=rate).mean(1),
             librosa.feature.chroma_cqt(y=x, sr=rate, fmin=librosa.note_to_hz("C2"), n_octaves=5).mean(1)]
    if min(n.std() for n in heard) < 1e-4:
        return None
    # How much each note is expected in a key: listening tests (Krumhansl), classical (Temperley), electronic
    fits = {"major": ([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88],
                      [.748, .060, .488, .082, .670, .460, .096, .715, .104, .366, .057, .400],
                      [1, .1, .42, .1, .63, .53, .15, .77, .1, .45, .35, .4]),
            "minor": ([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17],
                      [.712, .084, .474, .618, .049, .460, .105, .747, .404, .067, .133, .330],
                      [1, .1, .36, .5, .12, .4, .1, .75, .35, .1, .42, .15])}
    _, tonic, mode = max((sum(float(np.corrcoef(n, np.roll(p, t))[0, 1]) for n in heard for p in ps), t, m)
                         for m, ps in fits.items() for t in range(12))
    return [tonic, mode]


def _number(raw: dict, key: str, default: float, low: float, high: float, label: str) -> float:
    value = raw.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be a number")
    if not low <= value <= high:
        raise ValueError(f"{label} must be between {low:g} and {high:g}")
    return float(value)


def _flag(raw: dict, key: str, default: bool) -> bool:
    value = raw.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"{key} must be on or off")
    return value


class AudioTools:
    API = ("open", "fetch", "bpm", "split", "save")

    def __init__(self, work_dir: Path, out_dir: Callable[[], Path], media: Callable[[Path], str]):
        self.work_dir, self.out_dir, self.media = Path(work_dir), out_dir, media
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self._items: OrderedDict[str, Item] = OrderedDict()
        self._lock = threading.Lock()
        self._gpu = threading.Lock()

    # ---- opening

    def _folder(self) -> Path:
        folder = self.work_dir / f"audio-{uuid.uuid4().hex}"
        folder.mkdir()
        return folder

    def open(self, path: str) -> dict:
        source = Path(path)
        if not source.is_file():
            raise ValueError("That file doesn't exist any more")
        return self._load(source, re.sub(r" \[[\w-]{6,30}\]", "", source.stem), self._folder())

    def fetch(self, url: str) -> dict:
        folder = self._folder()
        try:
            saved = downloader.download(url.strip(), folder, mode="audio", audio_format="wav")
        except downloader.NeedsCheck as err:
            shutil.rmtree(folder, ignore_errors=True)
            return {"matches": [{"title": m.title, "artists": m.artists, "seconds": m.seconds,
                                 "url": m.url} for m in err.matches]}
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return self._load(saved[0], re.sub(r" \[[^\[\]]+\]$", "", saved[0].stem), folder)

    def _load(self, source: Path, name: str, folder: Path) -> dict:
        try:
            about = audio.info(source)
            if not about["has_audio"]:
                raise ValueError("That file has no sound in it")
            wav = audio.decode(source, folder / "source.wav", keep_sync=about["is_video"])
            facts = sf.info(str(wav))
            audio.tame(wav, facts.duration, WHOLE_SECONDS)
            if facts.frames < MIN_SECONDS * facts.samplerate:
                raise ValueError("That file is too short to edit")
            item = Item(uuid.uuid4().hex, name, folder, source, wav, facts.frames,
                        facts.samplerate, about["is_video"])
            shape = peaks(wav)
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        with self._lock:
            self._items[item.id] = item
            old = [self._items.popitem(last=False)[1]
                   for _ in range(len(self._items) - KEEP_OPEN)]
        for gone in old:  # only our own temporary copies
            shutil.rmtree(gone.folder, ignore_errors=True)
        return {"id": item.id, "name": name, "seconds": item.seconds, "bpm": None,
                "peaks": shape, "url": self.media(wav), "is_video": item.is_video}

    def _item(self, id: str) -> Item:
        with self._lock:
            if id not in self._items:
                raise ValueError("Open the file again first")
            self._items.move_to_end(id)
            return self._items[id]

    # ---- tools

    def bpm(self, id: str) -> dict:
        """Beat and key. Separate from open, because working them out takes a few seconds."""
        import librosa
        item = self._item(id)
        x, rate = librosa.load(str(item.wav), sr=22050, mono=True, duration=120)
        if len(x) < rate * 4 or float(np.abs(x).max()) < 0.01:
            return {"bpm": None, "key": None}
        tempo, beats = librosa.beat.beat_track(y=x, sr=rate)
        value = float(np.atleast_1d(tempo)[0])
        return {"bpm": round(value) if value > 0 and len(beats) >= 4 else None,
                "key": find_key(x, rate)}

    def split(self, id: str) -> dict:
        item = self._item(id)
        with item.lock:
            if not item.stems:
                with self._gpu:
                    item.stems = audio.split(item.wav, item.folder)
        return {k: {"peaks": peaks(p), "url": self.media(p)} for k, p in item.stems.items()}

    def _settings(self, item: Item, raw: dict | None) -> Settings:
        raw = raw or {}
        if not isinstance(raw, dict):
            raise ValueError("Settings are missing")
        full = item.seconds
        # The page rounds times for display, so allow a hair past the end.
        start = min(_number(raw, "start", 0, 0, full + 0.01, "Start"), full)
        end = min(_number(raw, "end", full, 0, full + 0.01, "End"), full)
        if end - start < MIN_SECONDS:
            raise ValueError("The end must be after the start")
        tempo = _number(raw, "tempo", 1, 0.5, 2, "Speed")
        s = Settings(start, end, _number(raw, "fade_in", 0, 0, 60, "Fade in"),
                     _number(raw, "fade_out", 0, 0, 60, "Fade out"),
                     _flag(raw, "voice", True), _flag(raw, "background", True), tempo,
                     _number(raw, "semitones", 0, -6, 6, "Pitch"), raw.get("format", "wav"),
                     _flag(raw, "as_video", False))
        if s.format not in audio.CODECS:
            raise ValueError("Save as WAV or MP3")
        if s.fade_in + s.fade_out > (end - start) / tempo + 1e-6:
            raise ValueError("The fades are longer than the selection")
        if not (s.voice or s.background):
            raise ValueError("Keep the voice, the background, or both")
        if not (s.voice and s.background) and not item.stems:
            raise ValueError("Split the voice and background first")
        if s.as_video and not item.is_video:
            raise ValueError("This file has no picture, so it can't be saved as a video")
        if s.as_video and tempo != 1:
            raise ValueError("Set the speed back to 1.00x to save the video")
        return s

    def _source(self, item: Item, s: Settings) -> Path:
        return item.wav if s.voice and s.background else item.stems["voice" if s.voice else "background"]

    def stream(self, id: str, settings: dict, want: float, at: float | None = None,
               go_on: list | None = None, steps: list | None = None) -> tuple[bytes, dict]:
        """The next `want` seconds to play, made on the spot. go_on continues the last piece.

        steps are (end second, speed, pitch), for songs where those change along the way.
        """
        item = self._item(id)
        s = self._settings(item, settings)

        def number(value, low, high, label):
            return _number({"x": value}, "x", low, low, high, label)
        want = number(want, 0.05, 30, "Length")
        steps = [(number(e, 0, 1e6, "Step"), number(t, 0.5, 2, "Speed"), number(p, -6, 6, "Pitch"))
                 for e, t, p in steps or [(item.seconds, s.tempo, s.semitones)]]
        with sf.SoundFile(str(self._source(item, s))) as f:
            rate = f.samplerate
            if go_on is not None:
                state = [number(v, -1e12, 1e12, "Position") for v in go_on]
                if len(state) != 4:
                    raise ValueError("Position is missing")
            else:
                second = _number({"at": at}, "at", s.start, 0, item.seconds + 0.01, "Position")
                place = second * rate
                state = [second, round(place) if steps[0][1:] == (1, 0) else place, None, 0.0]
            out, path, on = stretch.walk(audio.reader(f), rate, steps, round(want * rate), state)
        return out.T.tobytes(), {"rate": rate, "go_on": [float(v) for v in on], "path": path}

    def _render(self, item: Item, s: Settings, target: Path, made: Path | None) -> None:
        """made is the finished sound when the page has already added effects."""
        source, first = made or self._source(item, s), None
        rate = sf.info(str(source)).samplerate
        changed = item.folder / f"sound-{uuid.uuid4().hex}.wav"
        try:
            if made:
                first, last = 0, sf.info(str(made)).frames
            elif s.tempo != 1 or s.semitones:
                if s.end - s.start > WHOLE_SECONDS:
                    raise ValueError(TOO_LONG)
                source = audio.reshape(source, changed, s.tempo, s.semitones, s.start, s.end)
                first, last = 0, sf.info(str(source)).frames
            else:
                first, last = round(s.start * rate), round(s.end * rate)
            audio.render(source, target, first, last, rate, s.fade_in, s.fade_out)
        finally:
            changed.unlink(missing_ok=True)

    def save_made(self, body, size: int, id: str, settings: dict) -> dict:
        """Save sound the page has added effects to: raw stereo floats, left and right in turn."""
        item = self._item(id)
        s = self._settings(item, settings)
        if s.end - s.start > WHOLE_SECONDS:
            raise ValueError(TOO_LONG)
        rate = sf.info(str(self._source(item, s))).samplerate
        if abs(size / 8 - (s.end - s.start) / s.tempo * rate) > 64 or size % 8:
            raise ValueError("The finished sound has the wrong length. Try saving again")
        made = item.folder / f"made-{uuid.uuid4().hex}.wav"
        try:
            with sf.SoundFile(str(made), "w", rate, 2, "FLOAT") as f:
                while size and (part := body.read(min(size, 1 << 23))):
                    f.write(np.frombuffer(part, "<f4").reshape(-1, 2))
                    size -= len(part)
            return self.save(id, settings, made)
        finally:
            made.unlink(missing_ok=True)

    def save(self, id: str, settings: dict | None = None, made: Path | None = None) -> dict:
        item = self._item(id)
        s = self._settings(item, settings)
        whole = s.start == 0 and s.end == item.seconds
        plain = not made and s.voice and s.background and s.tempo == 1 and s.semitones == 0
        label = "trim" if plain and not whole else "edit"
        if s.voice != s.background:
            label = "voice" if s.voice else "background"
        target = self._reserve(f"{item.name[:120].rstrip(' .')} - {label}",
                               "mp4" if s.as_video else s.format)
        try:
            if s.as_video:
                sound = item.folder / f"track-{uuid.uuid4().hex}.wav"
                self._render(item, s, sound, made)
                if whole:
                    audio.replace_audio(item.original, sound, target)
                else:
                    audio.cut_video(item.original, sound, target, s.start, s.end - s.start)
                sound.unlink(missing_ok=True)
            else:
                self._render(item, s, target, made)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        return {"path": str(target), "size": target.stat().st_size}

    def _reserve(self, name: str, ext: str) -> Path:
        """Create the new file first, so an existing one can never be overwritten."""
        folder = Path(self.out_dir())
        folder.mkdir(parents=True, exist_ok=True)
        for n in range(1, 10000):
            target = folder / (f"{name}.{ext}" if n == 1 else f"{name} ({n}).{ext}")
            try:
                target.open("x").close()
                return target
            except FileExistsError:
                continue
        raise RuntimeError("Too many files with that name already")
