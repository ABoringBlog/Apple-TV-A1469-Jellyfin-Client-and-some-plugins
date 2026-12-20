"""V2 per-app playback control FSM. No sockets, processes, or audio calls.

Only a manifest-verified, pre-cached audio file can be started. Progress
messages NEVER create playback or trigger a seek, and any missed heartbeat
fails closed. A production network handler must authenticate the sender first.
"""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import time

ID = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
SHORT_ID = re.compile(r"^[A-Za-z0-9_-]{8,128}$")

@dataclass(frozen=True)
class Action:
    kind: str
    path: str | None = None
    seconds: float | None = None
    note: str = ""

class SessionFSM:
    def __init__(self, cache_dir: Path, now=time.monotonic, manifest_key=None):
        self.manifest_key = manifest_key
        self.cache_dir = cache_dir
        self.now = now
        self.active = None
        self.highest = -1
        self.last_heartbeat = None
        # Extended watchdog applies ONLY after a signed pause/paused commit.
        # Normal actively playing sessions still expire in five seconds.
        self.authenticated_paused = False
        self.tombstones = set()
        self.clock_observations = []
        from verified_cache_fast import CacheVerifier
        self.cache_verifier = CacheVerifier(self.cache_dir, self.manifest_key)

    def _cached(self,item,source,track):
        # Still a fully verified file identity; memo hits are guarded by fresh
        # authority HMAC and inode stat fingerprints on every access.
        return self.cache_verifier.cached(item,source,track)

    def warm_probe(self,item,source,track):
        # Full 150-270MB SHA256 runs in a background worker, not within the
        # single-threaded authenticated HTTP control response.
        return self.cache_verifier.warm_probe(item,source,track)

    def apply(self, event: dict) -> Action:
        if not isinstance(event, dict):
            raise ValueError("message not a dict")
        if "url" in event or "authorization" in event or "token" in event:
            raise ValueError("V2 must never accept upstream stream URLs or tokens")
        kind = event.get("type")
        sid = event.get("session")
        seq = event.get("seq")
        if kind not in {"start","commit","pause","resume","seek","sync","stop"}:
            raise ValueError("invalid command")
        if not isinstance(sid,str) or not SHORT_ID.fullmatch(sid):
            raise ValueError("invalid session")
        if type(seq) is not int or seq < 0 or seq > 2**53-1:
            raise ValueError("invalid sequence number")
        if sid in self.tombstones:
            return Action("ignored",note="stopped session")
        if kind=="start":
            if self.active is not None:
                return Action("ignored",note="one active player: explicit stop required")
            seconds=event.get("seconds")
            if type(seconds) not in (int,float) or not 0 <= seconds < 10**7:
                raise ValueError("invalid position")
            file=self._cached(event.get("item"),event.get("source"),event.get("track"))
            if file is None:
                return Action("cache-miss",note="fail closed: do not fetch video during playback")
            self.committed=False
            self.authenticated_paused=False
            self.prepared_at=self.now()
            self.active=sid
            self.highest=seq
            self.last_heartbeat=self.now()
            return Action("prepare",path=file,seconds=float(seconds))
        if sid!=self.active or seq<=self.highest:
            return Action("ignored",note="stale session or sequence")
        self.highest=seq
        if kind=="stop":
            self.active=None
            self.last_heartbeat=None
            self.authenticated_paused=False
            self.tombstones.add(sid)
            return Action("stop")
        if kind=="commit":
            if self.committed:
                raise ValueError("duplicate commit")
            seconds=event.get("seconds")
            if type(seconds) not in (int,float) or not 0 <= seconds < 10**7 or type(event.get("paused")) is not bool:
                raise ValueError("invalid commit")
            self.committed=True
            self.authenticated_paused=bool(event["paused"])
            self.last_heartbeat=self.now()
            return Action("commit",seconds=float(seconds))
        if kind=="resume" and not self.committed:
            raise ValueError("resume before mute confirmation")
        if kind=="sync":
            seconds=event.get("seconds")
            if type(seconds) not in (float,int) or not 0 <= seconds < 10**7:
                raise ValueError("invalid video position")
            self.last_heartbeat=self.now()
            self.clock_observations.append((self.last_heartbeat,float(seconds)))
            if len(self.clock_observations)>64:self.clock_observations.pop(0)
            return Action("observe",seconds=float(seconds),note="never seek on sync")
        if kind=="pause":
            self.authenticated_paused=True
            self.last_heartbeat=self.now()
            return Action("pause")
        if kind=="resume":
            self.authenticated_paused=False
            self.last_heartbeat=self.now()
            return Action("resume")
        if kind=="seek":
            seconds=event.get("seconds")
            if type(seconds) not in (int,float) or not 0 <= seconds < 10**7:
                raise ValueError("invalid seek position")
            self.last_heartbeat=self.now()
            return Action("seek",seconds=float(seconds))
        raise ValueError("unsupported")

    def watchdog(self, timeout_seconds=5) -> Action:
        # A signed pause must keep the soundtrack silent while the native ATV
        # video re-buffers. The Mac may miss several periodic syncs during a
        # 7-15s A5 native decoder stall. Bound it to 45s, not indefinitely;
        # without signed pause, the original five-second watchdog is intact.
        limit = 45 if self.authenticated_paused and getattr(self,"committed",False) else timeout_seconds
        if self.active and self.last_heartbeat is not None and (self.now()-self.last_heartbeat>limit or (not self.committed and self.now()-self.prepared_at>timeout_seconds)):
            sid=self.active
            self.active=None
            self.last_heartbeat=None
            self.authenticated_paused=False
            self.tombstones.add(sid)
            return Action("stop",note="heartbeat timeout: no audio while video may have exited")
        return Action("none")

    def abort(self):
        """Stop and retire the active session after transport/native failure."""
        if self.active is not None:
            self.tombstones.add(self.active)
        self.active = None
        self.last_heartbeat = None
        self.authenticated_paused = False
