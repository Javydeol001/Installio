"""Find supported links inside any pasted text."""
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

SITES = {
    "youtube": ("youtube.com", "youtu.be"),
    "tiktok": ("tiktok.com",),
    "instagram": ("instagram.com",),
    "x": ("x.com", "twitter.com"),
    "facebook": ("facebook.com", "fb.watch"),
    "pinterest": ("pinterest.com", "pin.it"),
    "reddit": ("reddit.com", "redd.it"),
    "spotify": ("open.spotify.com", "spotify.link"),
}


@dataclass(frozen=True)
class Link:
    site: str
    url: str


def detect(url: str) -> Link | None:
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    for site, domains in SITES.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return Link(site, url)
    return None


def find_links(text: str) -> list[Link]:
    """Supported links in order, without repeats. Captions around them are ignored."""
    found: dict[str, Link] = {}
    for raw in re.findall(r"https?://[^\s<>\"']+", text):
        link = detect(raw.rstrip(".,;:!?)]}"))
        if link:
            found.setdefault(link.url, link)
    return list(found.values())
