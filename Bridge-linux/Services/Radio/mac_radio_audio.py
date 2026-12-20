"""Mac-only live-stream playback for ATV3 Internet Radio.

Radio catalogs resolve the station UUID. The Mac never accepts a stream URL
from the ATV. The AVCocoa worker handles the actual continuous network stream.
This service is independent from Jellyfin and NetEase audio sinks.
"""
import atexit
import ipaddress
import json
import os
import queue
import re
import socket
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path

WORKER = [__import__("sys").executable, str(Path(__file__).resolve().parents[2]/"linux"/"ffplay_worker.py")]
VALID_ID = re.compile(r"^[a-zA-Z0-9_-]{3,128}$")

def validate_provider_stream(source):
    if not isinstance(source, str) or len(source) > 4096:
        raise ValueError("invalid_station_source")
    parts = urllib.parse.urlsplit(source)
    if parts.scheme not in ("https", "http") or not parts.hostname or parts.username or parts.password:
        raise ValueError("invalid_station_source")
    if parts.port is not None and not 1 <= parts.port <= 65535:
        raise ValueError("invalid_station_port")
    # Never ask the AV player to connect to loopback, private, link-local or
    # multicast IPs, including when a provider URL embeds an address directly.
    addresses = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
    if not addresses or any(not ipaddress.ip_address(a[4][0].split("%", 1)[0]).is_global for a in addresses):
        raise ValueError("non_public_station_address")
    return source

class MacRadioAudio:
    def __init__(self, resolve_station):
        self.resolve_station = resolve_station
        self.lock = threading.RLock()
        self.proc = None
        self._replies = queue.Queue()
        self.session = ""
        self.paused = True
        self.last_seen = 0.
        atexit.register(self.close)
        threading.Thread(target=self._watchdog, name="atv3-radio-mac-audio-watchdog", daemon=True).start()

    def _request(self, obj, timeout=4):
        if not self.proc or self.proc.poll() is not None:
            if not Path(WORKER[1]).is_file():
                raise RuntimeError("missing_radio_player")
            self.proc = subprocess.Popen(WORKER, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
            self._replies = queue.Queue()
            proc, replies = self.proc, self._replies
            def _pump():  # select() cannot wait on pipes under Windows
                try:
                    for raw in iter(proc.stdout.readline, b""):
                        replies.put(raw)
                except Exception:
                    pass
                replies.put(b"")
            threading.Thread(target=_pump, daemon=True).start()
        self.proc.stdin.write((json.dumps(obj, separators=(",", ":")) + "\n").encode())
        self.proc.stdin.flush()
        try:
            line = self._replies.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError("mac_radio_player_no_reply")
        if not line:
            raise RuntimeError("mac_radio_player_exited")
        return json.loads(line.decode())

    def prepare(self, station_uuid, session):
        if not isinstance(station_uuid, str) or not VALID_ID.fullmatch(station_uuid):
            return {"ok": False, "error": "invalid_station_id"}
        if not isinstance(session, str) or not session.isdigit() or len(session) > 24:
            return {"ok": False, "error": "invalid_session"}
        with self.lock:
            try:
                station = self.resolve_station(station_uuid)
                if not isinstance(station, dict) or station.get("stationuuid") != station_uuid:
                    raise ValueError("station_not_found")
                source = validate_provider_stream(station.get("url_resolved"))
                self.session = ""
                self.paused = True
                resp = self._request({"action": "prepare", "session": session, "url": source})
                if not resp.get("ok"):
                    raise RuntimeError("radio_prepare_failed")
                for _ in range(70):
                    state = self._request({"action": "status"})
                    if state.get("session") == session and state.get("ready"):
                        committed = self._request({"action": "commit", "session": session})
                        if not committed.get("ok"):
                            raise RuntimeError("radio_commit_failed")
                        self.session = session
                        self.paused = False
                        self.last_seen = time.monotonic()
                        return {"ok": True, "ready": True, "output": "mac", "session": session}
                    if state.get("error"):
                        break
                    time.sleep(0.15)
                self._request({"action": "stop", "session": session})
                return {"ok": False, "error": "mac_radio_stream_not_ready"}
            except Exception as ex:
                # Prepare failure must always leave the original ATV radio audible.
                try:
                    self._request({"action": "stop", "session": session})
                except Exception:
                    pass
                return {"ok": False, "error": type(ex).__name__}

    def control(self, action, session):
        if action not in ("pause", "resume", "stop", "status"):
            return {"ok": False, "error": "invalid_audio_action"}
        with self.lock:
            if not self.session or self.session != session:
                return {"ok": False, "error": "stale_session"}
            try:
                reply = self._request({"action": "status" if action == "status" else action, "session": session})
                if reply.get("ok"):
                    self.last_seen = time.monotonic()
                    if action == "resume": self.paused = False
                    if action in ("stop", "pause"): self.paused = True
                    if action == "stop": self.session = ""
                if action == "status":
                    return {
                        "ok": bool(reply.get("ok")),
                        "ready": bool(reply.get("ready")),
                        "playing": bool(reply.get("playing")),
                        "paused": bool(reply.get("paused")),
                        "active": bool(reply.get("active")),
                        "session": session,
                    }
                return {"ok": bool(reply.get("ok")), "session": session, "action": action}
            except Exception as ex:
                return {"ok": False, "error": type(ex).__name__}

    def status(self):
        with self.lock:
            try:
                reply = self._request({"action": "status"})
                return {k:reply.get(k) for k in ("ok","active","ready","paused","playing","session")}
            except Exception:
                return {"ok": False, "active": False}

    def _watchdog(self):
        while True:
            time.sleep(4)
            with self.lock:
                if self.session and time.monotonic()-self.last_seen > 24:
                    try:self._request({"action": "stop", "session": self.session})
                    except Exception:pass
                    self.session = ""
                    self.paused = True

    def close(self):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                try:self.proc.wait(timeout=2)
                except subprocess.TimeoutExpired:self.proc.kill()
            self.proc = None
