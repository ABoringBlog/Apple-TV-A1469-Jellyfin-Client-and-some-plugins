import os
from pathlib import Path
STATE=Path(os.environ["BRIDGE_STATE"])
"""Private Mac playback sink for the *installed* NetEaseMusic ATV3 app.

Does not touch the Jellyfin V2 authenticated audio service or its cache.
The remote API never accepts arbitrary URLs or paths: it resolves song IDs
through the already-authorized provider session on the Mac.
"""
import atexit
import hashlib
import ipaddress
import json
import os
import queue
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = STATE/"Music"/"Audio"
WORKER = [__import__("sys").executable, str(Path(__file__).resolve().parents[2]/"linux"/"ffplay_worker.py")]
MAX_SOURCE_BYTES = 90 * 1024 * 1024

class MacMusicAudio:
    def __init__(self, resolve_song):
        self.resolve_song = resolve_song
        self.lock = threading.RLock()
        self.proc = None
        self._replies = queue.Queue()
        self.session = ""
        self.playing = False
        self.last_seen = 0
        ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(ROOT, 0o700)
        atexit.register(self.close)
        threading.Thread(target=self._watchdog, name="netease-mac-audio-watchdog", daemon=True).start()

    @staticmethod
    def _safe_url(url):
        parts = urllib.parse.urlsplit(url or "")
        if parts.scheme not in ("https", "http") or not parts.hostname or parts.username or parts.password:
            raise ValueError("invalid_provider_audio_url")
        if parts.port not in (None, 80, 443):
            raise ValueError("invalid_provider_audio_port")
        for info in socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)):
            if not ipaddress.ip_address(info[4][0].split("%", 1)[0]).is_global:
                raise ValueError("private_provider_audio_address")
        return url

    def _stream_url(self, sid, quality):
        # The Mac resolves the song ID using its own authorized provider session.
        # No downloaded song file, ffmpeg conversion or persistent audio cache.
        result = self.resolve_song(sid, quality)
        if not result.get("ok"):
            raise ValueError("provider_unavailable_or_not_authorized")
        url = self._safe_url(result.get("url_resolved"))
        hostname = (urllib.parse.urlsplit(url).hostname or "").lower()
        # Trusted provider CDN, not an ATV-controlled arbitrary URL.
        # Unsupported provider hosts fall back to the ATV's native audio.
        if not (hostname == "music.126.net" or hostname.endswith(".music.126.net")):
            raise ValueError("unsupported_provider_cdn")
        return url

    def _request(self, command, timeout=3.0):
        if not self.proc or self.proc.poll() is not None:
            if not Path(WORKER[1]).is_file():
                raise RuntimeError("missing_mac_player")
            self.proc = subprocess.Popen(WORKER, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, bufsize=0)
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
        data = (json.dumps(command, separators=(",", ":")) + "\n").encode()
        self.proc.stdin.write(data)
        self.proc.stdin.flush()
        try:
            line = self._replies.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError("mac_player_timeout")
        if not line:
            raise RuntimeError("mac_player_exited")
        reply = json.loads(line.decode("utf-8"))
        if not isinstance(reply, dict):
            raise RuntimeError("invalid_mac_player_reply")
        return reply

    def prepare(self, sid, quality, session):
        if not sid.isdigit() or not 0 < len(sid) <= 24 or not session.isdigit() or len(session) > 24:
            return {"ok": False, "error": "invalid_audio_request"}
        with self.lock:
            try:
                self.session = ""
                self.playing = False
                stream = self._stream_url(sid, quality)
                reply = self._request({"action": "prepare", "url": stream, "session": session})
                if not reply.get("ok"):
                    return {"ok": False, "error": "mac_player_prepare_failed"}
                for _ in range(90):
                    current = self._request({"action": "status"})
                    if current.get("ready") and current.get("ok") and current.get("session") == session:
                        self.session = session
                        self.last_seen = time.monotonic()
                        return {"ok": True, "ready": True, "output": "mac", "streaming": True, "session": session}
                    if current.get("error"):
                        break
                    time.sleep(0.15)
                try:
                    self._request({"action": "stop", "session": session})
                except Exception:
                    pass
                return {"ok": False, "error": "mac_stream_not_ready"}
            except Exception as ex:
                try:
                    self._request({"action": "stop", "session": session})
                except Exception:
                    pass
                return {"ok": False, "error": type(ex).__name__}

    def control(self, action, session, position=0.0):
        if action not in ("resume", "pause", "seek", "sync", "stop"):
            return {"ok": False, "error": "invalid_action"}
        with self.lock:
            if not session or session != self.session:
                return {"ok": False, "error": "stale_or_inactive_session"}
            try:
                result = self._request({"action": action, "session": session, "position": max(0., min(86400., float(position)))})
                if result.get("ok"):
                    self.last_seen = time.monotonic()
                    if action == "resume":
                        self.playing = True
                    elif action in ("pause", "stop"):
                        self.playing = False
                    if action == "stop":
                        self.session = ""
                return {"ok": bool(result.get("ok")), "action": action, "session": session}
            except Exception as ex:
                return {"ok": False, "error": type(ex).__name__}

    def status(self):
        with self.lock:
            try:
                info = self._request({"action": "status"})
                info.pop("error", None)
                return info
            except Exception:
                return {"ok": False, "active": False}

    def _watchdog(self):
        while True:
            time.sleep(3)
            with self.lock:
                if self.session and self.playing and time.monotonic() - self.last_seen > 18:
                    try:
                        self._request({"action": "stop", "session": self.session})
                    except Exception:
                        pass
                    self.session = ""
                    self.playing = False

    def close(self):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            self.proc = None
