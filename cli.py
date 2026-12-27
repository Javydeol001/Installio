"""Try the engine without the window: python cli.py --help"""
import argparse
import sys
from pathlib import Path

from engine import audio, downloader
from engine.links import find_links

sys.stdout.reconfigure(encoding="utf-8")
p = argparse.ArgumentParser()
s = p.add_subparsers(dest="cmd", required=True)
d = s.add_parser("get")
d.add_argument("text")
d.add_argument("--mode", default="both", choices=["video", "audio", "both"])
d.add_argument("--res", type=int, default=1080)
d.add_argument("--format", default="wav", choices=["wav", "mp3"])
d.add_argument("--to", default="downloads")
i = s.add_parser("info")
i.add_argument("url")
v = s.add_parser("split")
v.add_argument("file", type=Path)
c = s.add_parser("change")
c.add_argument("file", type=Path)
c.add_argument("out", type=Path)
c.add_argument("--tempo", type=float, default=1)
c.add_argument("--pitch", type=float, default=0)
a = p.parse_args()

if a.cmd == "get":
    links = find_links(a.text)
    if not links:
        sys.exit("No supported link found.")
    failed = False
    for link in links:
        try:
            for f in downloader.download(link.url, a.to, a.mode, a.res, a.format, h264=True):
                print("saved", f)
        except downloader.NeedsCheck as n:
            failed = True
            print(n)
            for m in n.matches:
                print(f"  {m.score:.2f} {m.title} - {', '.join(m.artists)} {m.url}")
        except Exception as e:
            failed = True
            print(f"failed {link.site}: {e}")
    sys.exit(failed)
elif a.cmd == "info":
    print(downloader.probe(a.url))
elif a.cmd == "split":
    print(audio.split(a.file))
else:
    print(audio.change(a.file, a.out, a.tempo, a.pitch))
