"""Local audio tools: convert, tempo and pitch, split voice from background."""
import json
import subprocess
from pathlib import Path

CODECS = {"wav": ["-c:a", "pcm_s16le"], "mp3": ["-c:a", "libmp3lame", "-b:a", "320k"]}
MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
SPLIT_MODEL = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"


def _ffmpeg(*args) -> None:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                        *map(str, args)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        raise RuntimeError("Audio processing failed: " + r.stderr.strip()[-500:])


def _codec(path: Path) -> list[str]:
    try:
        return CODECS[path.suffix.lower().lstrip(".")]
    except KeyError:
        raise ValueError("Save audio as .wav or .mp3") from None


def convert(source: Path, target: Path) -> Path:
    source, target = Path(source), Path(target)
    codec = _codec(target)
    if source.resolve() == target.resolve():
        return target
    _ffmpeg("-i", source, "-vn", "-ac", "2", *codec, target)  # stereo, even from surround
    return target


def change(source: Path, target: Path, tempo: float = 1.0, semitones: float = 0.0) -> Path:
    """Tempo and pitch are independent. tempo 1.25 = 25% faster; semitones +/-12."""
    source, target = Path(source), Path(target)
    if not 0.5 <= tempo <= 2:
        raise ValueError("Tempo must be between 0.5x and 2x")
    if not -12 <= semitones <= 12:
        raise ValueError("Pitch must be between -12 and +12 semitones")
    if source.resolve() == target.resolve():
        raise ValueError("Choose a new file name so the original is kept")
    _codec(target)
    plain = target.with_name(target.stem + " - working.wav")
    try:
        decode(source, plain)
        reshape(plain, plain, tempo, semitones)
        _ffmpeg("-i", plain, *_codec(target), target)
    finally:
        plain.unlink(missing_ok=True)
    return target


def reader(f):
    """Read stereo frames from anywhere in an open file, with silence outside it."""
    import numpy as np

    def read(first: int, count: int):
        out = np.zeros((count, 2), np.float32)
        a, b = max(first, 0), min(first + count, f.frames)
        if b > a:
            f.seek(a)
            out[a - first:b - first] = f.read(b - a, dtype="float32", always_2d=True)[:, :2]
        return out
    return read


def reshape(source: Path, target: Path, tempo: float, semitones: float,
            start: float = 0, end: float | None = None) -> Path:
    """Change speed and pitch of a WAV, or just start..end of it, keeping full quality."""
    import soundfile as sf
    from . import stretch
    with sf.SoundFile(str(source)) as f:
        rate = f.samplerate
        first = round(start * rate)
        last = f.frames if end is None else min(round(end * rate), f.frames)
        out, _ = stretch.piece(reader(f), rate, tempo, semitones, round((last - first) / tempo), first)
    sf.write(str(target), stretch.safe_volume(out, rate), rate, subtype="FLOAT")
    return Path(target)


def split(source: Path, out_dir: Path | None = None) -> dict[str, Path]:
    """Save '<name> - voice.wav' and '<name> - background.wav'."""
    from audio_separator.separator import Separator
    source = Path(source)
    out_dir = Path(out_dir or source.parent)
    out_dir.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(exist_ok=True)
    mix = out_dir / f"{source.stem} - splitting.wav"
    names = {"Vocals": f"{source.stem} - voice", "Instrumental": f"{source.stem} - background"}
    try:
        _ffmpeg("-i", source, "-vn", "-ar", "44100", "-ac", "2", *CODECS["wav"], mix)
        sep = Separator(output_dir=str(out_dir), output_format="WAV",
                        model_file_dir=str(MODELS_DIR))
        sep.load_model(model_filename=SPLIT_MODEL)
        sep.separate(str(mix), custom_output_names=names)
    finally:
        mix.unlink(missing_ok=True)
    out = {"voice": out_dir / (names["Vocals"] + ".wav"),
           "background": out_dir / (names["Instrumental"] + ".wav")}
    missing = [k for k, p in out.items() if not p.exists()]
    if missing:
        raise RuntimeError("Splitting finished without: " + ", ".join(missing))
    return out


def replace_audio(video: Path, sound: Path, target: Path) -> Path:
    """Copy the video untouched and swap in a different soundtrack."""
    _ffmpeg("-i", video, "-i", sound, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "320k", target)
    return Path(target)


def info(path: Path) -> dict:
    """Length, sound and real video streams (album art doesn't count as video)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-of", "json", "-show_entries",
                        "format=duration:stream=codec_type:stream_disposition=attached_pic",
                        str(path)], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        raise ValueError("That file can't be read as audio or video")
    data = json.loads(r.stdout)
    streams = data.get("streams", [])
    return {"has_audio": any(s.get("codec_type") == "audio" for s in streams),
            "is_video": any(s.get("codec_type") == "video"
                            and not s.get("disposition", {}).get("attached_pic") for s in streams)}


def decode(source: Path, target: Path, keep_sync: bool = False) -> Path:
    """Stereo WAV at the source's own rate, with loud peaks kept. keep_sync pads a late soundtrack."""
    sync = ["-af", "aresample=async=1:first_pts=0"] if keep_sync else []
    _ffmpeg("-i", source, "-map", "0:a:0", "-vn", *sync, "-ac", "2", "-c:a", "pcm_f32le", target)
    return Path(target)


def tame(path: Path, seconds: float, whole: float) -> None:
    """Some MP3s are louder than a file can hold, which distorts. Turn those down once, here."""
    import numpy as np
    import soundfile as sf
    from . import stretch
    with sf.SoundFile(str(path)) as f:
        rate = f.samplerate
        peak = max((float(np.abs(b).max()) for b in f.blocks(1 << 18, dtype="float32")), default=0)
    if peak <= 1:
        return
    calm = path.with_name("calm.wav")
    if seconds <= whole:
        y, _ = sf.read(str(path), dtype="float32", always_2d=True)
        sf.write(str(calm), stretch.safe_volume(y, rate), rate, subtype="FLOAT")
    else:
        with sf.SoundFile(str(path)) as f, sf.SoundFile(str(calm), "w", rate, 2, "FLOAT") as g:
            for b in f.blocks(1 << 18, dtype="float32", always_2d=True):
                g.write(b * (stretch.CEILING / peak))
    calm.replace(path)


def render(source: Path, target: Path, start: int, end: int, rate: int,
           fade_in: float = 0.0, fade_out: float = 0.0) -> Path:
    """Cut [start, end) exactly, in samples, and fade the ends."""
    chain = [f"atrim=start_sample={start}:end_sample={end}", "asetpts=PTS-STARTPTS"]
    if fade_in:
        chain.append(f"afade=t=in:d={fade_in:.6f}")
    if fade_out:
        at = (end - start) / rate - fade_out
        chain.append(f"afade=t=out:st={max(at, 0):.6f}:d={fade_out:.6f}")
    _ffmpeg("-i", source, "-af", ",".join(chain), *_codec(Path(target)), target)
    return Path(target)


def cut_video(video: Path, sound: Path, target: Path, start: float, seconds: float) -> Path:
    """Frame-accurate cut with a new soundtrack. Uses the graphics card when it can."""
    def run(*encoder):
        _ffmpeg("-ss", f"{start:.6f}", "-i", video, "-i", sound, "-map", "0:v:0", "-map", "1:a:0",
                "-t", f"{seconds:.6f}", *encoder, "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart", target)
    try:
        run("-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19", "-b:v", "0")
    except RuntimeError:
        run("-c:v", "libx264", "-preset", "medium", "-crf", "18")
    return Path(target)
