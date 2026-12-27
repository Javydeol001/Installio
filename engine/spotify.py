"""Turn a Spotify track link into a matching YouTube link.

Only the public song name, artist and length are read. Spotify's own
(protected) audio is never requested.
"""
import json
import re
from dataclasses import dataclass
from difflib import SequenceMatcher

import requests

from .links import detect

VERSION_WORDS = ("live", "remix", "cover", "sped up", "slowed", "nightcore",
                 "karaoke", "instrumental", "acoustic", "8d", "reverb")


@dataclass
class Track:
    title: str
    artists: list[str]
    seconds: float


@dataclass
class Match:
    url: str
    title: str
    artists: list[str]
    seconds: float
    score: float

    @property
    def confident(self) -> bool:
        return self.score >= 0.8


def parse_embed(html: str) -> Track:
    data = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not data:
        raise ValueError("Spotify changed its page, so the song name couldn't be read.")
    try:
        e = json.loads(data[1])["props"]["pageProps"]["state"]["data"]["entity"]
        return Track(e["name"], [a["name"] for a in e["artists"]], e["duration"] / 1000)
    except (KeyError, TypeError, ValueError) as err:
        raise ValueError("Couldn't read this song's details from Spotify.") from err


def read_track(url: str) -> Track:
    if "spotify.link" in url:
        url = requests.get(url, timeout=15).url
        link = detect(url)
        if not link or link.site != "spotify":
            raise ValueError("That short Spotify link didn't lead to Spotify.")
    m = re.search(r"/track/([A-Za-z0-9]+)", url)
    if not m:
        raise ValueError("Only single Spotify songs work for now, not playlists or albums.")
    r = requests.get(f"https://open.spotify.com/embed/track/{m[1]}", timeout=15)
    r.raise_for_status()
    r.encoding = "utf-8"
    return parse_embed(r.text)


def _clean(s: str) -> str:
    s = re.sub(r"\((feat|ft|with)\.?[^)]*\)", "", s.lower())
    return " ".join(re.findall(r"\w+", s))


def score(track: Track, title: str, artists: list[str], seconds: float) -> float:
    names = SequenceMatcher(None, _clean(track.title), _clean(title)).ratio()
    want = {_clean(a) for a in track.artists}
    artist = 1.0 if want & {_clean(a) for a in artists} else 0.0
    length = max(0.0, 1 - abs(track.seconds - seconds) / 15)
    total = 0.45 * names + 0.3 * artist + 0.25 * length
    a, b = f" {_clean(track.title)} ", f" {_clean(title)} "
    if any((f" {w} " in a) != (f" {w} " in b) for w in VERSION_WORDS):
        total -= 0.3
    return round(max(total, 0), 3)


def find_matches(track: Track, limit: int = 5) -> list[Match]:
    from ytmusicapi import YTMusic
    rows = YTMusic().search(f"{track.title} {' '.join(track.artists)}", filter="songs", limit=10)
    out = []
    for r in rows:
        if not r.get("videoId"):
            continue
        artists = [a["name"] for a in r.get("artists") or []]
        secs = r.get("duration_seconds") or 0
        out.append(Match(f"https://www.youtube.com/watch?v={r['videoId']}", r["title"],
                         artists, secs, score(track, r["title"], artists, secs)))
    return sorted(out, key=lambda m: -m.score)[:limit]
