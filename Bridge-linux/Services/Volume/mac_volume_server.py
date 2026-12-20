import os
from pathlib import Path
STATE=Path(os.environ["BRIDGE_STATE"])
#!/usr/bin/env python3
"""Separate authenticated Apple TV 3 -> Mac volume control; does not touch G3 audio.

LAN port 8898, peer locked to ATV3. Signed increments only, never accepts a
client-selected absolute value, output path or arbitrary shell command.
"""
import argparse
import secrets
import socket
import hashlib
import hmac
import json
import re
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAIRING = STATE/"pair.key"
V2_PATH = Path(__file__).parent
ALLOWED_PEER = os.environ["DEVICE"]
SERVER_IP = os.environ["BIND"]
PORT = 8898
LOCAL_PORT = 8897
ATV_VOLUME_OSD_PORT = 49270
HEX32 = re.compile(r"^[a-f0-9]{32}$")
HEX64 = re.compile(r"^[a-f0-9]{64}$")


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def sign(key, message):
    return hmac.new(key, canonical(message), hashlib.sha256).hexdigest()


def load_key():
    # Use the existing separately audited private pairing, never create a new
    # unauthenticated LAN volume endpoint.
    sys.path.insert(0, str(V2_PATH))
    key=bytes.fromhex(PAIRING.read_text(encoding='utf-8').strip())
    return key


def send_atv_volume_osd(key,percent):
    # Signed, data-only UDP for lowtide HUD. Failure must never undo a Mac
    # volume adjustment, affect G3 playback or leak pairing credentials.
    if type(percent) is not int or not 0<=percent<=100:raise ValueError("bad percent")
    payload={"v":1,"nonce":secrets.token_hex(16),"percent":percent,"ts_ms":int(time.time()*1000)}
    payload["mac"]=sign(key,payload)
    packet=canonical(payload)
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        return sock.sendto(packet,(ALLOWED_PEER,ATV_VOLUME_OSD_PORT))==len(packet)


class SystemVolume:
    """Default macOS output volume, same current Built-in Output used by G3."""
    _virtual = 50
    def get(self):
        import shutil as _sh
        if _sh.which("pactl"):
            r = subprocess.run(["pactl","get-sink-volume","@DEFAULT_SINK@"],
                               capture_output=True, text=True, timeout=2)
            m = re.search(r"(\d+)%", r.stdout)
            if m: return max(0, min(100, int(m.group(1))))
        if _sh.which("amixer"):
            r = subprocess.run(["amixer","get","Master"], capture_output=True, text=True, timeout=2)
            m = re.search(r"\[(\d+)%\]", r.stdout)
            if m: return max(0, min(100, int(m.group(1))))
        return SystemVolume._virtual
    def adjust(self, delta):
        import shutil as _sh
        before = self.get(); target = max(0, min(100, before + delta))
        if _sh.which("pactl"):
            subprocess.run(["pactl","set-sink-volume","@DEFAULT_SINK@",str(target)+"%"],
                           capture_output=True, timeout=2)
        elif _sh.which("amixer"):
            subprocess.run(["amixer","set","Master",str(target)+"%"], capture_output=True, timeout=2)
        else:
            SystemVolume._virtual = target
        return self.get()


class VolumeService:
    def __init__(self, key, backend, notifier=None):
        if len(key) != 32:
            raise ValueError("32-byte shared key required")
        self.key = key
        self.backend = backend
        self.notifier = notifier
        self.lock = threading.Lock()
        self.nonces = OrderedDict()

    def handle(self, body, peer):
        if peer not in (ALLOWED_PEER,"127.0.0.1"):
            return 403, {"error": "unauthorized-peer"}
        if not 1 <= len(body) <= 512:
            return 400, {"error": "invalid-size"}
        try:
            # Refuse duplicate JSON keys, floats, arbitrary fields, spoofed MAC.
            def unique(items):
                obj = {}
                for k, v in items:
                    if k in obj:
                        raise ValueError("duplicate key")
                    obj[k] = v
                return obj

            doc = json.loads(body, object_pairs_hook=unique)
            if not isinstance(doc, dict) or set(doc) != {"v", "nonce", "ts_ms", "step", "mac"}:
                raise ValueError("invalid fields")
            if type(doc["v"]) is not int or doc["v"] != 1 or type(doc["step"]) is not int or doc["step"] not in (-5, 5):
                raise ValueError("bad command")
            if type(doc["ts_ms"]) is not int or abs(time.time() * 1000 - doc["ts_ms"]) > 10000:
                raise ValueError("stale")
            nonce, token = doc["nonce"], doc["mac"]
            if not isinstance(nonce, str) or not HEX32.fullmatch(nonce):
                raise ValueError("nonce")
            if not isinstance(token, str) or not HEX64.fullmatch(token):
                raise ValueError("mac")
            signed = {k: doc[k] for k in ("v", "nonce", "ts_ms", "step")}
            if not hmac.compare_digest(sign(self.key, signed), token):
                raise ValueError("signature")
            with self.lock:
                now = time.monotonic()
                while self.nonces and next(iter(self.nonces.values())) < now - 30:
                    self.nonces.popitem(last=False)
                if nonce in self.nonces or len(self.nonces) >= 1024:
                    raise ValueError("replay")
                self.nonces[nonce] = now
                percent = self.backend.adjust(doc["step"])
                if self.notifier is not None:
                    try:self.notifier(self.key,percent)
                    except Exception:pass  # Local Mac volume success is independent of HUD availability.
            reply = {"v": 1, "nonce": nonce, "percent": percent}
            reply["mac"] = sign(self.key, reply)
            return 200, reply
        except (ValueError, TypeError, KeyError, UnicodeError):
            return 403, {"error": "invalid-request"}
        except Exception:
            # Do not report success if audio route is locked/non-writable.
            return 503, {"error": "audio-output-unavailable"}


def serve(service, host=SERVER_IP, port=PORT):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/v1/volume":
                return self.reply(404, {"error": "not-found"})
            if self.client_address[0] != ("127.0.0.1" if self.server.server_address[0]=="127.0.0.1" else ALLOWED_PEER):
                return self.reply(403, {"error": "unauthorized-peer"})
            length = self.headers.get("Content-Length", "")
            if not length.isascii() or not length.isdecimal() or len(length) > 3 or not 1 <= int(length) <= 512:
                return self.reply(400, {"error": "invalid-size"})
            status, response = service.handle(self.rfile.read(int(length)), self.client_address[0])
            return self.reply(status, response)

        def reply(self, status, response):
            payload = canonical(response)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    class _S(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = os.name != "nt"  # Windows SO_REUSEADDR steals live ports
    server = _S((host, port), Handler)
    local = _S(("127.0.0.1", LOCAL_PORT), Handler)
    server.daemon_threads = True
    local.daemon_threads = True
    thread = threading.Thread(target=local.serve_forever,daemon=True)
    try:
        thread.start()
        print("ATV3_MAC_VOLUME_READY host={} port={} local=127.0.0.1:{}".format(host, port, LOCAL_PORT), flush=True)
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
        local.shutdown()
        local.server_close()
        thread.join(timeout=2)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--lan", action="store_true")
    args = p.parse_args()
    if not args.lan:
        raise SystemExit("Explicit --lan required; no automatic networking")
    serve(VolumeService(load_key(), SystemVolume(), notifier=send_atv_volume_osd))


if __name__ == "__main__":
    main()
