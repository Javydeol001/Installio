"""A small stand-in for Discord, following its documented rules, for tests."""
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

KEY = "fake.key.value"


class Fake:
    def __init__(self, port=0):
        self.flags, self.joined, self.key, self.n = 0, False, KEY, 1000
        self.channels, self.hooks, self.status = {}, {}, None
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def go(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                code, out = fake.answer(self.command, self.path, self.headers, body)
                data = b"" if out is None else json.dumps(out).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                if code == 429:
                    self.send_header("Retry-After", "0.2")
                self.end_headers()
                self.wfile.write(data)
            do_GET = do_POST = do_PATCH = go
        self.server = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def id(self):
        self.n += 1
        return str(self.n)

    def say(self, text, channel=None, author="owner", hook=None):
        channel = channel or next(reversed(self.channels))
        m = {"id": self.id(), "content": text, "author": {"id": author}}
        if hook:
            m["webhook_id"] = hook
        self.channels[channel]["messages"].append(m)

    def phone(self, text):
        self.say(text, author="hook", hook=next(reversed(self.hooks)))

    def answer(self, method, path, headers, body):
        url = urlsplit(path)
        p, q = url.path, parse_qs(url.query)
        if self.status:
            return self.status, {}
        if headers.get("Authorization") != "Bot " + self.key:
            return 401, {}
        data = json.loads(body) if body else {}
        if p == "/applications/@me":
            if method == "PATCH":
                assert data["flags"] & ~(1 << 13 | 1 << 15 | 1 << 19) == 0
                self.flags = data["flags"]
            return 200, {"id": "42", "name": "My bot", "flags": self.flags}
        if p == "/users/@me":
            return 200, {"id": "43"}
        if p == "/users/@me/guilds":
            return 200, [{"id": "7", "name": "My stuff"}] if self.joined else []
        if p == "/guilds/7":
            return 200, {"id": "7", "owner_id": "owner"}
        if p == "/guilds/7/channels" and method == "POST":
            assert data["permission_overwrites"][0] == {"id": "7", "type": 0, "deny": "1024", "allow": "0"}
            c = self.id()
            self.channels[c] = {"messages": []}
            return 201, {"id": c}
        m = re.fullmatch(r"/channels/(\d+)/(webhooks|messages)", p)
        if m and m[1] not in self.channels:
            return 404, {}
        if m and m[2] == "webhooks":
            assert "discord" not in data["name"].lower()
            h = self.id()
            self.hooks[h] = m[1]
            return 200, {"id": h, "token": "tok" + "x" * 65}
        if m:
            got = [x for x in self.channels[m[1]]["messages"] if int(x["id"]) > int(q["after"][0])]
            got = got[:int(q["limit"][0])][::-1]  # the oldest ones after that point, newest first
            return 200, got if self.flags & 1 << 19 else [{**x, "content": ""} for x in got]
        return 404, {}


if __name__ == "__main__":  # for trying the screen by hand: type "join" or a message
    f = Fake(int(sys.argv[1]))
    print(f.url, flush=True)
    from pathlib import Path
    import time
    box = Path(sys.argv[2])
    while True:
        if box.exists():
            text = box.read_text("utf-8").strip()
            box.unlink()
            if text == "join":
                f.joined = True
            else:
                f.phone(text)
        time.sleep(0.2)
