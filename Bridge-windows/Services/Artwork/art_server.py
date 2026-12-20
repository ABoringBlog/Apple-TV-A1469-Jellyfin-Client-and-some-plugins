#!/usr/bin/env python3
"""Private artwork content-addressed store for Jellyfin ATV3.
Never receives a Jellyfin session token, account password, or media files.
Only the paired Apple TV IP can GET/PUT images with its shared random secret.
"""
from __future__ import annotations
import argparse
import hashlib
import hmac
import json
import os
import re
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

KEY_RE = re.compile(r"^/v1/art/([0-9a-f]{64})$")
MAX_IMAGE = 8 * 1024 * 1024
MAX_DISK = 12 * 1024**3
TTL = 90 * 86400


def looks_like_image(blob: bytes) -> bool:
    return (
        len(blob) >= 32
        and len(blob) <= MAX_IMAGE
        and (blob.startswith(b"\xff\xd8\xff")
             or blob.startswith(b"\x89PNG\r\n\x1a\n")
             or blob.startswith((b"GIF87a", b"GIF89a"))
             or (blob[:4] == b"RIFF" and blob[8:12] == b"WEBP"))
    )


class ArtStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.path, 0o700)
        self.lock = Lock()
        self.requests = 0
        self.hits = 0
        self.writes = 0

    def locate(self, digest: str) -> Path:
        return self.path / digest[:2] / digest

    def get(self, digest: str):
        path = self.locate(digest)
        try:
            info = path.stat()
            if info.st_size > MAX_IMAGE or time.time() - info.st_mtime > TTL:
                return None
            data = path.read_bytes()
            if looks_like_image(data):
                return data
        except (OSError, ValueError):
            pass
        return None

    def put(self, digest: str, data: bytes):
        if not looks_like_image(data):
            return False
        path = self.locate(digest)
        with self.lock:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            tmp_path = None
            try:
                with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
                    tmp_path = Path(temp.name)
                    os.fchmod(temp.fileno(), 0o600)
                    temp.write(data)
                os.replace(tmp_path, path)
                self.writes += 1
                return True
            finally:
                if tmp_path:
                    tmp_path.unlink(missing_ok=True)

    def compact(self):
        files = []
        total = 0
        for path in self.path.glob("[0-9a-f][0-9a-f]/*"):
            try:
                st = path.stat()
                if not path.is_file() or len(path.name) != 64:
                    continue
                if time.time() - st.st_mtime > TTL:
                    path.unlink(missing_ok=True)
                else:
                    total += st.st_size
                    files.append((st.st_mtime, path, st.st_size))
            except OSError:
                pass
        if total > MAX_DISK:
            for _, path, size in sorted(files):
                if total <= MAX_DISK:
                    break
                try:
                    path.unlink()
                    total -= size
                except OSError:
                    pass
        return {"bytes": total, "files": len(files)}


def make_handler(store: ArtStore, secret: str, trusted_ip: str):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            # Do not log secrets, URL parameters, HTTP headers, or artwork hashes.
            return

        def respond(self, status, payload=b"", content_type="application/octet-stream"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "private, max-age=60")
            self.end_headers()
            if payload:
                self.wfile.write(payload)

        def authorized(self):
            incoming = self.headers.get("X-JF-Art-Key", "")
            if self.client_address[0] != trusted_ip or not hmac.compare_digest(incoming, secret):
                self.respond(403)
                return False
            return True

        def do_GET(self):
            if not self.authorized():
                return
            if self.path == "/health":
                data = json.dumps({"ok": True, "hits": store.hits,
                                   "requests": store.requests,
                                   "writes": store.writes}).encode()
                self.respond(200, data, "application/json")
                return
            found = KEY_RE.fullmatch(self.path)
            if not found:
                self.respond(404)
                return
            store.requests += 1
            data = store.get(found.group(1))
            if data is None:
                self.respond(404)
            else:
                store.hits += 1
                self.respond(200, data, "application/octet-stream")

        def do_PUT(self):
            if not self.authorized():
                return
            found = KEY_RE.fullmatch(self.path)
            if not found:
                self.respond(404)
                return
            try:
                size = int(self.headers.get("Content-Length", "-1"))
            except ValueError:
                size = -1
            if size < 32 or size > MAX_IMAGE:
                self.respond(413)
                return
            data = self.rfile.read(size)
            if not store.put(found.group(1), data):
                self.respond(415)
                return
            self.respond(204)

    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True)
    parser.add_argument("--trusted-ip", required=True)
    parser.add_argument("--port", type=int, default=49268)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    args = parser.parse_args()
    stat = args.key_file.stat()
    import sys
    if sys.platform != 'win32' and stat.st_mode & 0o077:
        raise SystemExit("Key file must not be accessible by group/others")
    secret = args.key_file.read_text().strip()
    if not re.fullmatch(r"[0-9a-f]{64}", secret):
        raise SystemExit("Invalid cache pairing key")
    store = ArtStore(args.cache)
    store.compact()
    server = ThreadingHTTPServer((args.host, args.port),
                                 make_handler(store, secret, args.trusted_ip))
    server.daemon_threads = True
    print(f"Jellyfin artwork cache listening {args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
