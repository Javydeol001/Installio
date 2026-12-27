"""Look up and download one link as video, audio, or both."""
import copy
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

import requests
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadCancelled, DownloadError

from . import audio, spotify, video
from .links import detect

WAV_BYTES_PER_SECOND = 48000 * 2 * 2
MP3_BYTES_PER_SECOND = 320_000 // 8


class Cancelled(Exception):
    pass


class NeedsCheck(Exception):
    """The Spotify match is uncertain; the user should choose from .matches."""

    def __init__(self, track, matches):
        super().__init__(f"Not sure which song matches '{track.title}'.")
        self.track, self.matches = track, matches


class _Quiet:
    def debug(self, m): pass
    info = warning = error = debug


def _options(**extra) -> dict:
    return {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True,
            "windowsfilenames": True, "js_runtimes": {"node": {}}, "logger": _Quiet(), **extra}


def _selection(resolution: int | None) -> dict:
    if resolution is None:
        return {"format": "ba/b", "format_sort": ["channels:2"]}
    # 'res' is the shorter side, so vertical videos are measured correctly too.
    return {"format": "bv*+ba/b", "merge_output_format": "mp4",
            "format_sort": [f"res:{resolution}", "vcodec:h264", "channels:2", "acodec:aac"]}


def _tiktok_blocked() -> bool:
    """Where TikTok is banned, every page leads to one like tiktok.com/in/about."""
    try:
        r = requests.get("https://www.tiktok.com/explore", timeout=8, stream=True, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/143.0.0.0 Safari/537.36"})
        r.close()
        return bool(re.fullmatch(r"/[a-z]{2}/about/?", urlsplit(r.url).path))
    except requests.RequestException:
        return False


def _friendly(err: Exception) -> RuntimeError:
    text = str(err)
    low = text.lower()
    if "login" in low or "cookies" in low or "sign in" in low or "authentication" in low:
        return RuntimeError("This site asked for a login for that post.")
    if "[tiktok]" in low and "unexpected response" in low:
        if _tiktok_blocked():
            return RuntimeError("TikTok isn't available in your country, so it won't send its videos to this "
                                "internet connection. Try the same video on Instagram or YouTube.")
        return RuntimeError("TikTok didn't send the video. Try again in a few minutes.")
    if "private" in low:
        return RuntimeError("That post is private.")
    if "no video formats" in low or "there is no video" in low or "no video could be found" in low:
        return RuntimeError("There's no video in that post. Photo posts aren't supported yet.")
    return RuntimeError(text.replace("ERROR: ", "").split("; please report")[0])


def _side(f: dict) -> int:
    return min(f.get("width") or 0, f.get("height") or 0)


def _bytes(f: dict, seconds: float | None) -> int | None:
    size = f.get("filesize") or f.get("filesize_approx")
    if size:
        return int(size)
    if (f.get("protocol") or "").startswith("http") and f.get("url"):
        try:
            r = requests.head(f["url"], headers=f.get("http_headers"), timeout=6,
                              allow_redirects=True)
            if r.ok and int(r.headers.get("Content-Length", 0)) > 0:
                return int(r.headers["Content-Length"])
        except (requests.RequestException, ValueError):
            pass
    if f.get("tbr") and seconds:
        return int(f["tbr"] * 125 * seconds)
    return None


def _length(f: dict) -> float | None:
    """Ask the file itself how long it is, for sites that don't say."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                            "csv=p=0", f["url"]], capture_output=True, text=True, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return round(float(r.stdout), 2)
    except (KeyError, ValueError, OSError, subprocess.TimeoutExpired):
        return None


def _shape(f: dict) -> dict:
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                            "-of", "csv=p=0", f["url"]], capture_output=True, text=True, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        wide, high = r.stdout.strip().split(",")[:2]
        return {"width": int(wide), "height": int(high)}
    except (KeyError, ValueError, OSError, subprocess.TimeoutExpired):
        return {}


_last: dict = {}  # the last post looked at, so watching it doesn't mean asking the site again


def _read(y: YoutubeDL, url: str, fresh: bool = False) -> list[dict]:
    """Every video in a post, as the site describes it."""
    if not fresh and _last.get("url") == url and time.time() - _last["at"] < 1200:
        y.cookiejar = _last["cookies"]
        return copy.deepcopy(_last["entries"])
    raw = y.extract_info(url, download=False, process=False)
    while raw.get("_type") in ("url", "url_transparent"):
        raw = y.extract_info(raw["url"], download=False, process=False)
    entries = [e for e in raw["entries"] if e] if raw.get("_type") == "playlist" else [raw]
    if not entries:
        raise RuntimeError("There's no video in that post.")
    _last.update(url=url, at=time.time(), entries=copy.deepcopy(entries), cookies=y.cookiejar)
    return entries


def _playable(formats: list[dict], site: str) -> list[dict]:
    """One file with picture and sound, or one of each. The list runs from worst to best."""
    odd = ("hev", "hvc", "bytevc", "h265", "dvh")  # not every PC can play these
    fs = [f for f in formats if (f.get("protocol") or "").startswith("http") and "dash" not in f["protocol"]
          and f.get("url") and not (f.get("vcodec") or "").startswith(odd) and _side(f) <= 1080]
    pic = [f for f in fs if f.get("vcodec") != "none"]
    full = [f for f in pic if f.get("acodec") != "none" and (site != "youtube" or _side(f))]
    if full and (site != "youtube" or _side(full[-1]) >= 480):
        return [full[-1]]
    small = [f for f in pic if f.get("acodec") == "none" and _side(f) <= 720] or [f for f in pic if f.get("acodec") == "none"]
    sound = [f for f in fs if f.get("vcodec") == "none" and f.get("acodec") != "none"]
    easy = [f for f in sound if (f.get("acodec") or "").startswith("mp4a") and (f.get("audio_channels") or 2) <= 2]
    if small and sound:
        big = max(_side(f) for f in small)
        same = [f for f in small if _side(f) == big]
        h264 = [f for f in same if (f.get("vcodec") or "").startswith("avc1")]
        return [(h264 or same)[-1], (easy or sound)[-1]]
    return full[-1:] or small[-1:]


def watch(url: str, number: int = 0, fresh: bool = False) -> dict:
    """Where to play a post from, without saving it. parts are (address, headers)."""
    link = detect(url)
    if not link or link.site == "spotify":
        raise ValueError("There's no video to watch behind that link.")
    try:
        with YoutubeDL(_options(format="all")) as y:
            entries = _read(y, url, fresh)
            raw = entries[max(0, min(number, len(entries) - 1))]
            info = y.process_ie_result(copy.deepcopy(raw), download=False)
            parts = []
            for f in _playable(info.get("formats") or [], link.site):
                headers = dict(f.get("http_headers") or {})
                if cookie := y.cookiejar.get_cookie_header(f["url"]):
                    headers["Cookie"] = cookie
                parts.append((f["url"], headers))
    except DownloadError as err:
        raise _friendly(err) from err
    if not parts:
        raise RuntimeError("This one can't be played here. You can still download it.")
    return {"title": info.get("title") or "Untitled", "count": len(entries), "parts": parts}


def probe(url: str) -> dict:
    """Title, length, and each real resolution with the size of its download."""
    link = detect(url)
    if not link:
        raise ValueError("That link isn't from a site this app supports.")
    if link.site == "spotify":
        track = spotify.read_track(url)
        matches = spotify.find_matches(track)
        if not matches:
            raise RuntimeError("No matching song was found on YouTube.")
        return {"site": "spotify", "url": url, "title": track.title, "seconds": track.seconds,
                "by": ", ".join(track.artists), "choices": [],
                "thumbnail": f"https://i.ytimg.com/vi/{matches[0].url.split('=')[-1]}/hqdefault.jpg",
                "matches": [{"url": m.url, "title": m.title, "by": ", ".join(m.artists),
                             "seconds": m.seconds, "sure": m.confident} for m in matches]}
    try:
        with YoutubeDL(_options()) as y:
            entries = _read(y, url)
            count, raw = len(entries), entries[0]
            if not any(_side(f) for f in raw.get("formats") or []):
                for f in (raw.get("formats") or [])[-3:]:  # some sites don't say how big the picture is
                    f.update(_shape(f))
            sides = sorted({_side(f) for f in raw.get("formats") or []
                            if f.get("vcodec") != "none" and _side(f) >= 240}, reverse=True)
            choices, seen, seconds = [], {}, raw.get("duration")
            for side in sides[:7]:
                y.params.update(_selection(side))
                y.format_selector = y.build_format_selector(y.params["format"])
                info = y.process_ie_result(copy.deepcopy(raw), download=False)
                parts = info.get("requested_formats") or [info]
                main = max(parts, key=_side)
                seconds = seconds or _length(main)
                sizes = []
                for p in parts:
                    key = p.get("format_id")
                    if key not in seen:
                        seen[key] = _bytes(p, seconds)
                    sizes.append(seen[key])
                codec = (main.get("vcodec") or "").split(".")[0]
                choices.append({"res": side, "bytes": None if None in sizes else sum(sizes),
                                "fps": round(main["fps"]) if main.get("fps") else None,
                                "ready": codec in ("avc1", "h264", "")})
    except DownloadError as err:
        raise _friendly(err) from err
    return {"site": link.site, "url": url, "title": raw.get("title") or "Untitled",
            "seconds": seconds, "by": raw.get("uploader") or raw.get("channel"),
            "thumbnail": raw.get("thumbnail") or next(
                (t["url"] for t in reversed(raw.get("thumbnails") or []) if t.get("url")), None),
            "choices": choices, "count": count, "matches": []}


def download(url: str, dest: str | Path, mode: str = "both", resolution: int = 1080,
             audio_format: str = "wav", progress: Callable[[dict], None] | None = None,
             cancelled: Callable[[], bool] = lambda: False,
             trim: tuple[float, float] | None = None, h264: bool = False) -> list[Path]:
    """Return the saved files. mode is 'video', 'audio' or 'both'."""
    if mode not in ("video", "audio", "both"):
        raise ValueError("mode must be video, audio or both")
    if audio_format not in audio.CODECS:
        raise ValueError("audio format must be wav or mp3")
    if trim and not 0 <= trim[0] < trim[1]:
        raise ValueError("The end time must be after the start time.")
    link = detect(url)
    if not link:
        raise ValueError("That link isn't from a site this app supports.")
    song = None
    if link.site == "spotify":
        track = spotify.read_track(url)
        song = track.title
        matches = spotify.find_matches(track)
        if not matches or not matches[0].confident:
            raise NeedsCheck(track, matches)
        url, mode = matches[0].url, "audio"

    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    done: dict[str, int] = {}

    def tell(**now):
        if cancelled():
            raise DownloadCancelled("cancelled")
        if progress:
            progress(now)

    def hook(d):
        done[d.get("filename", "")] = d.get("downloaded_bytes") or 0
        about = d.get("info_dict") or {}
        tell(stage="Downloading", got=sum(done.values()), speed=d.get("speed"),
             found={"title": song or about.get("title"), "thumb": about.get("thumbnail")})

    opts = _options(outtmpl=str(dest / "%(title).100B [%(id)s].%(ext)s"), progress_hooks=[hook],
                    **_selection(None if mode == "audio" else resolution))
    try:
        with YoutubeDL(opts) as y:
            info = y.extract_info(url, download=True)
        saved = []
        for item in ([i for i in info["entries"] if i] if "entries" in info else [info]):
            for got in item.get("requested_downloads") or []:
                source = Path(got["filepath"])
                codec = (item.get("vcodec") or "").split(".")[0]
                if mode != "audio" and (trim or (h264 and codec not in ("avc1", "h264", ""))):
                    tell(stage="Cutting" if trim else "Converting for editing")
                    out = source.with_name(source.stem + " - ready.mp4")
                    video.encode(source, out, *(trim or (None, None)))
                    source.unlink()
                    source = out.rename(source.with_suffix(".mp4"))
                if mode != "audio":
                    saved.append(source)
                if mode != "video":
                    tell(stage="Saving audio")
                    target = source.with_name(f"{source.stem}{' - audio' if source.suffix == '.' + audio_format else ''}.{audio_format}")
                    if mode == "audio" and trim:
                        audio._ffmpeg("-ss", f"{trim[0]:.3f}", "-t", f"{trim[1] - trim[0]:.3f}", "-i",
                                      source, "-vn", "-ac", "2", *audio.CODECS[audio_format], target)
                    else:
                        audio.convert(source, target)
                    saved.append(target)
                    if mode == "audio":
                        source.unlink()
    except DownloadCancelled as err:
        raise Cancelled from err
    except DownloadError as err:
        raise _friendly(err) from err
    if not saved:
        raise RuntimeError("Nothing downloadable was found. Photo posts aren't supported yet.")
    return saved
