"""Links shared from the phone. They wait in a private Discord channel until this app picks them up."""
import base64
import ctypes
import json
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

import requests

from .links import find_links

sys.path.append(str(Path(__file__).resolve().parent.parent / "vendor"))  # segno, for the QR code

DISCORD = "https://discord.com/api/v10"
CHANNEL = "send-to-pc"
# See the channel, send, read history, manage channels, manage webhooks
PERMISSIONS = 1 << 10 | 1 << 11 | 1 << 16 | 1 << 4 | 1 << 29
CAN_READ, CAN_READ_BIG = 1 << 19, 1 << 18  # the "message content" switch on the bot
SITES = {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram", "spotify": "Spotify",
         "x": "X", "facebook": "Facebook", "pinterest": "Pinterest", "reddit": "Reddit"}
QUALITIES = (720, 1080, 1440, 2160)


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _windows_lock(data: bytes, undo: bool) -> bytes:
    """Encrypt with the signed-in Windows account, so the saved keys are useless anywhere else."""
    buf = ctypes.create_string_buffer(data, len(data))
    given, got = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
    call = ctypes.windll.crypt32.CryptUnprotectData if undo else ctypes.windll.crypt32.CryptProtectData
    if not call(ctypes.byref(given), None, None, None, None, 1, ctypes.byref(got)):
        raise OSError("Windows couldn't protect the saved key.")
    try:
        return ctypes.string_at(got.data, got.size)
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(got.data)


def hide(text: str) -> str:
    return base64.b64encode(_windows_lock(text.encode(), False)).decode()


def show(text: str) -> str:
    return _windows_lock(base64.b64decode(text), True).decode()


class Refused(Exception):
    def __init__(self, status: int, wait: float = 0):
        super().__init__(f"Discord answered {status}")
        self.status, self.wait = status, wait


class Inbox:
    """Stages: off (no key), invite (the bot is in no server yet), on (picking up links)."""

    def __init__(self, home: Path, jobs, api: str = DISCORD, every: float = 4):
        self.file, self.jobs, self.api, self.every = home / "phone.json", jobs, api, every
        self.lock, self.wake = threading.RLock(), threading.Event()
        self.problem, self.online = None, False
        self.s = {"folder": "", "res": 1080, "audio": False, "count": 0}
        self.token = self.hook = None
        if self.file.exists():
            try:
                self.s.update(json.loads(self.file.read_text("utf-8")))
                self.token = show(self.s["token"]) if self.s.get("token") else None
                self.hook = show(self.s["hook"]) if self.s.get("hook") else None
            except (ValueError, OSError):
                self.token = self.hook = None
                self.problem = "The saved key couldn't be opened. Paste it again."

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _save(self):
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, indent=1), "utf-8")
        tmp.replace(self.file)

    def _ask(self, method: str, path: str, token: str | None = None, **more):
        r = requests.request(method, self.api + path, timeout=15, allow_redirects=False, headers={
            "Authorization": f"Bot {token or self.token}",
            "User-Agent": "DiscordBot (https://localhost, 1.0)"}, **more)
        if r.status_code == 429:
            raise Refused(429, float(r.headers.get("Retry-After") or 5))
        if not r.ok:
            raise Refused(r.status_code)
        return r.json() if r.content else None

    # --- called by the page ---
    def state(self) -> dict:
        with self.lock:
            self._follow()
            stage = "off" if not self.token else "on" if self.s.get("channel") and self.hook else "invite"
            keep = ("bot", "server", "folder", "res", "audio", "count", "last_at", "last_text")
            out = {k: self.s.get(k) for k in keep}
            out.update(stage=stage, problem=self.problem, online=self.online, folders=list((self.jobs.folders() or {}).values()))
            return out

    def _follow(self):
        """Keep saving to the chosen folder after it's renamed."""
        folder, id = self.jobs.follow(self.s["folder"], self.s.get("folder_id"))
        if (folder, id) != (self.s["folder"], self.s.get("folder_id")):
            self.s.update(folder=folder, folder_id=id)
            self._save()

    def connect(self, key: str) -> dict:
        key = key.strip().removeprefix("Bot ").strip().strip('"')
        if key.count(".") != 2 or not key.isascii() or any(c.isspace() for c in key):
            raise ValueError("That doesn't look like a bot key. Copy the long one from the Bot page.")
        try:
            about = self._ask("GET", "/applications/@me", key)
            if not about.get("flags", 0) & (CAN_READ | CAN_READ_BIG):
                self._ask("PATCH", "/applications/@me", key, json={"flags": about.get("flags", 0) | CAN_READ})
            me = self._ask("GET", "/users/@me", key)
        except Refused as err:
            raise ValueError("Discord didn't accept that key. Press Reset Token and copy the new one."
                             if err.status == 401 else "Discord is busy. Try again in a minute.") from err
        except requests.RequestException as err:
            raise ValueError("Couldn't reach Discord. Check your internet connection.") from err
        with self.lock:
            if self.s.get("app") != about["id"]:
                self._forget()
            self.token = key
            self.s.update(token=hide(key), app=about["id"], me=me["id"], bot=about["name"])
            self.problem = None
            self._save()
        self.wake.set()
        return self.state()

    def _forget(self):
        self.token = self.hook = None
        self.online = False
        for k in ("token", "hook", "hook_id", "app", "me", "bot", "server", "guild", "owner", "channel",
                  "after", "last_at", "last_text"):
            self.s.pop(k, None)
        self.s["count"] = 0

    def disconnect(self) -> dict:
        """Forget the keys here. The Discord channel is left alone."""
        with self.lock:
            self._forget()
            self.problem = None
            self._save()
        return self.state()

    def settings(self, folder: str, res: int, audio: bool) -> dict:
        now = self.jobs.folders() or {}
        if folder and folder not in now.values() or res not in QUALITIES:
            raise ValueError("Unknown choice")
        with self.lock:
            self.s.update(folder=folder, folder_id=next((i for i, n in now.items() if n == folder), None), res=res, audio=bool(audio))
            self._save()
        return self.state()

    def invite(self) -> str:
        if not self.s.get("app"):
            raise ValueError("Paste the bot key first.")
        return (f"https://discord.com/oauth2/authorize?client_id={int(self.s['app'])}"
                f"&scope=bot&permissions={PERMISSIONS}")

    def address(self) -> dict:
        """The secret address the phone sends to, as text and as a QR code."""
        if not self.hook:
            raise ValueError("Finish the Discord step first.")
        import segno
        return {"url": self.hook, "qr": segno.make(self.hook, error="m").svg_data_uri(
            scale=1, border=3, light="#fff", omitsize=True)}

    # --- working in the background ---
    def _loop(self):
        while True:
            wait = self.every
            if self.token:
                token = self.token
                try:
                    if self.state()["stage"] == "invite":
                        self._join()
                    if self.state()["stage"] == "on":
                        self._collect()
                    self._now(token, None, True)
                except Refused as err:
                    wait = max(wait, err.wait, 15 if err.status >= 500 else 0)
                    self._refused(token, err)
                except requests.RequestException:
                    wait = 10
                    self._now(token, "No connection to Discord right now. Trying again.", False)
                except Exception as err:  # never let one odd message stop the inbox
                    print("inbox:", type(err).__name__)
                    self._now(token, "Something went wrong picking up links. Trying again.", False)
            self.wake.wait(wait)
            self.wake.clear()

    def _now(self, token, problem, online):
        with self.lock:
            if self.token == token:
                self.problem, self.online = problem, online

    def _refused(self, token, err):
        if err.status == 429:
            return
        with self.lock:
            if self.token != token:
                return
            self.online = False
            if err.status == 401:
                self._forget()
                self.problem = "The bot key stopped working. Paste a new one."
                self._save()
            elif err.status == 404 and self.s.get("channel"):
                for k in ("channel", "hook", "hook_id", "after"):
                    self.s.pop(k, None)
                self.hook = None
                self._save()
                self.problem = "The Discord channel was deleted, so a new one is being made. Set the phone up again."
            elif err.status == 403:
                self.problem = "The bot isn't allowed to do that. Add it to your server again and leave every box ticked."
            else:
                self.problem = "Discord is having trouble. Trying again."

    def _join(self):
        """Once the bot is in a server: make the private channel and the phone's address."""
        servers = self._ask("GET", "/users/@me/guilds")
        if not servers:
            return
        guild, token = servers[0]["id"], self.token
        owner = self._ask("GET", f"/guilds/{guild}")["owner_id"]
        see = 1 << 10 | 1 << 11 | 1 << 16
        made = self._ask("POST", f"/guilds/{guild}/channels", json={
            "name": CHANNEL, "type": 0, "topic": "Links shared from the phone wait here for the PC.",
            "permission_overwrites": [
                {"id": guild, "type": 0, "deny": str(1 << 10), "allow": "0"},
                {"id": self.s["me"], "type": 1, "allow": str(see | 1 << 29), "deny": "0"}]})
        hook = self._ask("POST", f"/channels/{made['id']}/webhooks", json={"name": "Phone"})
        url = f"https://discord.com/api/webhooks/{hook['id']}/{hook['token']}"
        with self.lock:
            if self.token != token:
                return
            self.hook = url
            self.s.update(guild=guild, server=servers[0]["name"], owner=owner, channel=made["id"],
                          hook=hide(url), hook_id=hook["id"], after="0")
            self._save()

    def _collect(self):
        while True:
            token, channel = self.token, self.s["channel"]
            got = self._ask("GET", f"/channels/{channel}/messages",
                            params={"after": self.s["after"], "limit": 100})
            for m in sorted(got, key=lambda m: int(m["id"])):
                with self.lock:
                    if self.token != token or self.s.get("channel") != channel:
                        return
                    mine = m.get("webhook_id") == self.s["hook_id"] or (
                        not m.get("webhook_id") and m["author"]["id"] == self.s["owner"])
                    if mine:
                        self._take(m.get("content") or "")
                    self.s["after"] = m["id"]  # after adding, so a crash repeats a link and never loses one
                    self._save()
            if len(got) < 100:
                return

    def _take(self, text: str):
        self._follow()
        links = find_links(text)
        sound = text.strip().lower().startswith("audio")
        for link in links:
            only = sound or link.site == "spotify"
            self.jobs.add(url=link.url, site=link.site, title=f"{SITES[link.site]} link",
                          res=None if only else self.s["res"], audio=only or self.s["audio"],
                          folder=self.s["folder"], phone=True)
        self.s["count"] += len(links)
        self.s["last_at"] = time.time()
        self.s["last_text"] = SITES[links[0].site] if links else "no-link"
