"""Carriers for the crash test. They write down every submission they accept, and they are as unreliable as real systems: sometimes busy, sometimes silent after they have already accepted."""
from __future__ import annotations

import json
import random
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

ACCEPTED: list[dict] = []                                     # what underwriters would see
KEYS: dict[tuple, dict] = {}
LOCK = threading.Lock()
R = random.Random(5)
MARKETS = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
BUSY, SILENT = (float(x) for x in (sys.argv[3:5] if len(sys.argv) > 4 else (0.1, 0.1)))


class Carrier(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def reply(self, x, code=200):
        b = json.dumps(x).encode()
        try:
            self.send_response(code)
            self.send_header("content-length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        except OSError:
            pass                                               # the other side is gone

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/accepted":
            return self.reply(ACCEPTED)
        carrier, ref = u.path.split("/")[1], parse_qs(u.query)["ref"][0]
        with LOCK:
            self.reply(next((a for a in ACCEPTED if a["carrier"] == carrier and a["ref"] == ref), {}))

    def do_POST(self):
        carrier = self.path.split("/")[1]
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        key = self.headers.get("idempotency-key") if MARKETS.get(carrier) == "key" else None
        with LOCK:
            luck = R.random()
            if luck < BUSY:
                return self.reply(dict(error="busy"), 503)
            if key and (carrier, key) in KEYS:
                return self.reply(KEYS[carrier, key])
            a = dict(id=f"Q{len(ACCEPTED) + 1}", carrier=carrier, ref=body["ref"])
            ACCEPTED.append(a)
            if key:
                KEYS[carrier, key] = a
        if luck < BUSY + SILENT:
            time.sleep(1.4)                                    # accepted, but the answer comes too late
        self.reply(a)

    def address_string(self):
        return "local"

    def log_message(self, *a):
        pass


class Local(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    request_queue_size = 64


if __name__ == "__main__":
    s = Local(sys.argv[1], Carrier)
    print("ready", flush=True)
    s.serve_forever()
