#!/usr/bin/env python3
"""Authenticated ATV3 capture job control on Mac.

Not deployed as LaunchAgent yet. Defaults to loopback only. The allowed
commands and duration are fixed, no user-provided shell command.
GET  /v1/control/status
POST /v1/control/start  {"seconds": 2}
POST /v1/control/stop   {"job_id": "..."}
Stop means request safe bounded completion, not immediate recording stop.
"""
from __future__ import annotations
import os
from pathlib import Path
STATE=Path(os.environ["BRIDGE_STATE"])
import argparse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import hmac
import json
from pathlib import Path
import secrets

from capture_supervisor import CaptureSupervisor
from live_capture_session import LiveCaptureSession


def handler_for(manager: CaptureSupervisor, token: str,
                live: LiveCaptureSession | None = None):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "ATV3CaptureControl/0.1"

        def log_message(self, fmt, *args):
            return

        def answer(self, status: int, payload: dict):
            encoded = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(encoded)

        def dispatch(self, method):
            if not hmac.compare_digest(self.headers.get("Authorization", ""),
                                       "Bearer " + token):
                self.answer(401, {"error": "unauthorized"})
                return
            path = self.path.split("?", 1)[0]
            if method == "GET":
                if path == "/v1/control/status":
                    current = live.status() if live else None
                    if current and current["state"] != "idle":
                        self.answer(200,current)
                    else:
                        self.answer(200,manager.status())
                else:
                    self.answer(404, {"error": "not found"})
                return
            live_paths = ("/v1/live/frame", "/v1/live/repeat", "/v1/live/end")
            if path not in ("/v1/control/start", "/v1/control/stop") + live_paths:
                self.answer(404, {"error": "not found"})
                return
            if path in live_paths and live is None:
                self.answer(404, {"error": "live receiver disabled"})
                return
            size = self.headers.get("Content-Length", "")
            if not size.isascii() or not size.isdecimal():
                self.close_connection = True
                self.answer(411, {"error": "Content-Length required"})
                return
            n = int(size)
            limit = 320*180*4 if path == "/v1/live/frame" else 2048
            if n > limit:
                self.close_connection = True
                self.answer(413, {"error": "request too large"})
                return
            self.connection.settimeout(10)
            data = self.rfile.read(n)
            if len(data) != n:
                self.close_connection = True
                self.answer(400, {"error": "incomplete body"})
                return
            try:
                if path in live_paths:
                    assert live is not None
                    ident=self.headers.get("X-ATV3-Session", "")
                    if len(ident)!=16 or any(c not in "0123456789abcdef" for c in ident):
                        raise ValueError("invalid live session")
                    if path == "/v1/live/end":
                        if n:raise ValueError("end body must be empty")
                        reason=self.headers.get("X-ATV3-End-Reason", "")
                        if reason not in ("user-stop","upload-failure",
                                          "capture-failure","unknown"):
                            raise ValueError("invalid native end reason")
                        status=live.completed_by_agent(ident,reason)
                    else:
                        pts=self.headers.get("X-ATV3-PTS-Ms", "")
                        if len(pts)>19 or not pts.isascii() or not pts.isdecimal():
                            raise ValueError("invalid monotonic frame timestamp")
                        timestamp=int(pts)
                        if path=="/v1/live/frame":
                            status=live.accept_frame(ident,timestamp,data)
                        else:
                            if n:raise ValueError("repeat body must be empty")
                            status=live.accept_repeat(ident,timestamp)
                else:
                    req = json.loads(data)
                    if not isinstance(req, dict):
                        raise ValueError("JSON object expected")
                    if path.endswith("/start"):
                        if req.get("mode") == "continuous":
                            if live is None:
                                raise ValueError("live recording not installed")
                            if manager.status().get("state") in ("starting","running","stopping"):
                                raise RuntimeError("another capture is active")
                            status=live.start()
                        else:
                            if live and live.status()["state"] in ("starting","running","stopping"):
                                raise RuntimeError("another capture is active")
                            status = manager.start(req.get("seconds"))
                    else:
                        ident = req.get("job_id")
                        if not isinstance(ident, str) or len(ident) != 16:
                            raise ValueError("invalid job id")
                        if live and live.status()["job_id"] == ident:
                            status=live.stop(ident)
                        else:
                            status=manager.stop(ident)
                self.answer(200, status)
            except (ValueError, TypeError, json.JSONDecodeError):
                self.answer(400, {"error": "invalid capture request"})
            except RuntimeError:
                self.answer(409, {"error": "another capture is already running"})
            except Exception:
                self.answer(500, {"error": "capture controller failure"})

        def do_GET(self):
            self.dispatch("GET")
        def do_POST(self):
            self.dispatch("POST")
    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8910)
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--enable-live", action="store_true",
                        help="enable verified persistent ATV3 GUI streamer")
    args = parser.parse_args()
    if not args.token_file.exists():
        args.token_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        args.token_file.write_text(secrets.token_urlsafe(32), encoding="ascii")
        args.token_file.chmod(0o600)
    token = args.token_file.read_text("ascii").strip()
    if len(token) < 24:
        raise SystemExit("weak control bearer token")
    manager = CaptureSupervisor()
    if args.enable_live:
        from live_remote_agent import start_agent,stop_agent,cleanup_agent
        live = LiveCaptureSession(
            start_agent=start_agent,stop_agent=stop_agent,
            cleanup_agent=cleanup_agent)
    else:
        live = None
    server = ThreadingHTTPServer((args.host, args.port), handler_for(manager, token, live))
    watchdog=__import__("threading").Event()
    def reap_live():
        while not watchdog.wait(3.0):
            if live:live.reap()
    worker=__import__("threading").Thread(target=reap_live,daemon=True)
    worker.start()
    server.daemon_threads = True
    print("CAPTURE_CONTROL_LISTENING", args.host, args.port, flush=True)
    try:
        server.serve_forever()
    finally:
        watchdog.set()
        worker.join(timeout=4)
        if live:live.close()
        manager.close()
        server.server_close()


if __name__ == "__main__":
    main()
