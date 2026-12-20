"""G3 authenticated CONTROL-only bridge: default OFFLINE, no audio or ATV side effects.

This module DOES NOT open a network port unless an explicit test/process calls
make_loopback_server(). Even then: 127.0.0.1 only, dry-run FSM actions only.
No audio device, ffplay, NAS requests or media URLs are used.
"""
from __future__ import annotations

from collections import OrderedDict
from hmac import compare_digest, new as hmac_new
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import secrets
import time
import threading

from control_protocol import SessionFSM

MAX_BYTES = 4096
MAX_SKEW_MS = 30000
MAX_NONCES = 4096
NONCE = re.compile(r"^[a-f0-9]{32}$")
MAC = re.compile(r"^[a-f0-9]{64}$")
SESSION = re.compile(r"^[a-f0-9]{32}$")
ID = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
EPOCH = re.compile(r"^[a-f0-9]{32}$")
COMMANDS = {"start", "commit", "pause", "resume", "seek", "sync", "stop"}


def _json_bytes(value):
    """V2 canonical ASCII JSON; positions quantized to microseconds.

    Same implementation contract as the ARMv7 sender; no exponent spelling
    differences or floating-point locale differences in HMAC input.
    """
    import math
    def encode(v):
        if v is None: return "null"
        if v is True: return "true"
        if v is False: return "false"
        if isinstance(v, str): return json.dumps(v, ensure_ascii=True)
        if type(v) is int: return str(v)
        if type(v) is float:
            if not math.isfinite(v): raise ValueError("non-finite number")
            text = format(v, ".6f").rstrip("0").rstrip(".")
            return "0" if text in ("", "-0") else text
        if isinstance(v, dict):
            return "{" + ",".join(encode(k)+":"+encode(v[k]) for k in sorted(v)) + "}"
        if isinstance(v, list): return "[" + ",".join(encode(x) for x in v) + "]"
        raise ValueError("unsupported JSON value")
    return encode(value).encode("ascii")


def _unique_object(pairs):
    value = {}
    for key, val in pairs:
        if key in value:
            raise ValueError("duplicate JSON key")
        value[key] = val
    return value


def _no_constant(_):
    raise ValueError("invalid numeric constant")


def make_envelope(key: bytes, epoch: str, event: dict, ts_ms: int,
                  nonce: str) -> bytes:
    """Test/client helper, not a pairing mechanism. Never log or return key."""
    payload = {"v": 2, "epoch": epoch, "ts_ms": ts_ms,
               "nonce": nonce, "event": event}
    digest = hmac_new(key, _json_bytes(payload), hashlib.sha256).hexdigest()
    return _json_bytes({**payload, "mac": digest})


class AuthenticatedControl:
    def __init__(self, key: bytes, cache_dir: Path, *,
                 epoch: str | None = None, wall_ms=None, monotonic=None,
                 sink=None, manifest_key=None, on_cache_miss=None, on_prepared=None, on_stopped=None):
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("need an independent >=32-byte pairing key")
        if sink is not None and (not isinstance(manifest_key, bytes) or len(manifest_key) < 32):
            raise ValueError("native dispatch requires independent cache authority key")
        self.sink = sink
        self.on_cache_miss = on_cache_miss
        self.on_prepared = on_prepared
        self.on_stopped = on_stopped
        self._lock = threading.RLock()
        self.closed = False
        self._key = key
        self.epoch = epoch or secrets.token_hex(16)
        if not EPOCH.fullmatch(self.epoch):
            raise ValueError("invalid per-process epoch")
        self.wall_ms = wall_ms or (lambda: int(time.time() * 1000))
        self.monotonic = monotonic or time.monotonic
        self.fsm = SessionFSM(cache_dir, now=self.monotonic, manifest_key=manifest_key)
        self.nonces = OrderedDict()

    def _valid_event(self, e):
        if not isinstance(e, dict):
            return False
        kind = e.get("type")
        allowed = {"type", "session", "seq"}
        if kind in ("start", "warm"):
            allowed |= {"item", "source", "track"}
            if kind == "start": allowed.add("seconds")
        elif kind == "commit":
            allowed |= {"seconds", "paused"}
            if type(e.get("paused")) is not bool: return False
        elif kind == "sync":
            allowed.add("seconds")
            timing = {"sample_us", "offset_us", "uncertainty_us"}
            found = timing & set(e)
            if found:
                if found != timing: return False
                allowed |= timing
                # Signed ATV->Mac monotonic timestamp and NTP-style clock bound.
                if (any(type(e.get(k)) is not int for k in timing) or
                    not 0 <= e["sample_us"] <= 2**53-1 or
                    abs(e["offset_us"]) > 3_000_000_000_000_000 or
                    not 0 <= e["uncertainty_us"] <= 1_000_000):
                    return False
        elif kind == "seek":
            allowed.add("seconds")
        elif kind not in COMMANDS:
            return False
        if set(e) != allowed:
            return False
        if not isinstance(e["session"], str) or not SESSION.fullmatch(e["session"]):
            return False
        seq = e["seq"]
        if type(seq) is not int or not 0 <= seq <= 2**53 - 1:
            return False
        if kind in ("start", "warm"):
            if any(not isinstance(e[k], str) or not ID.fullmatch(e[k])
                   for k in ("item", "source")):
                return False
            if type(e["track"]) is not int or not 0 <= e["track"] <= 10000:
                return False
        if kind in ("start", "commit", "seek", "sync"):
            sec = e["seconds"]
            if type(sec) not in (int, float) or not 0 <= sec < 10**7:
                return False
        return True

    def abort(self):
        with self._lock:
            session = self.fsm.active
            self.fsm.abort()
            if self.sink is not None:
                self.sink.stop()
            if session and self.on_stopped:
                try: self.on_stopped(session)
                except Exception: pass

    def close(self):
        with self._lock:
            self.closed = True
            self.abort()

    def tick(self):
        # Native watchdog runs even if another request is checking a cache.
        try:
            with self._lock:
                native_stopped = self.sink.tick() if self.sink is not None else False
                session = self.fsm.active
                if native_stopped:
                    self.fsm.abort()
                    if session and self.on_stopped:
                        try: self.on_stopped(session)
                        except Exception: pass
                    return "stop"
                action = self.fsm.watchdog()
                if action.kind == "stop" and self.sink is not None:
                    self.sink.stop()
                if action.kind == "stop" and session and self.on_stopped:
                    try: self.on_stopped(session)
                    except Exception: pass
                return action.kind
        except Exception:
            self.close()
            raise

    def handle(self, raw: bytes) -> dict:
        with self._lock:
            if self.closed:
                return {"ok": False, "error": "closed"}
            try:
                result = self._handle(raw)
                if not result["ok"]:
                    self.abort()
                return result
            except Exception:
                self.close()
                return {"ok": False, "error": "native-or-control-failure"}

    def _handle(self, raw: bytes) -> dict:
        self.tick()
        if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BYTES:
            return {"ok": False, "error": "invalid-request"}
        try:
            parsed = json.loads(raw.decode("utf-8"),
                                object_pairs_hook=_unique_object,
                                parse_constant=_no_constant)
            if not isinstance(parsed, dict) or set(parsed) != {
                "v", "epoch", "ts_ms", "nonce", "event", "mac"
            }:
                raise ValueError("fields")
            v, ep, timestamp, nonce, mac = (
                parsed["v"], parsed["epoch"], parsed["ts_ms"],
                parsed["nonce"], parsed["mac"])
            if type(v) is not int or v != 2 or not isinstance(ep, str) or (
                not EPOCH.fullmatch(ep)) or not isinstance(nonce, str) or (
                not NONCE.fullmatch(nonce)) or type(timestamp) is not int or (
                not isinstance(mac, str)) or not MAC.fullmatch(mac):
                raise ValueError("envelope")
            unsigned = {k: parsed[k] for k in ("v", "epoch", "ts_ms", "nonce", "event")}
            expected = hmac_new(self._key, _json_bytes(unsigned),
                                hashlib.sha256).hexdigest()
            if not compare_digest(expected, mac):
                raise ValueError("hmac")
            # Native V2 Start may arrive after a slow Wi-Fi exchange and
            # verified-cache preparation. Permit a bounded 4.5s signed start
            # only; frequent sync/pause/resume/seek/stop keep their strict 1s.
            # HMAC and single-use nonces are checked before this exception.
            event_kind=(parsed["event"].get("type")
                        if isinstance(parsed["event"],dict) else None)
            # During a held startup, prepare->commit may encounter a short
            # HTTP/server scheduling stall while the ATV buffers video. This
            # one bounded, signed handoff may be delayed up to 2.5s without
            # moving video or audible output; all in-play controls keep 1s.
            maximum_skew=(4500 if event_kind in ("start", "warm") else
                          2500 if event_kind == "commit" else 1000) if self.sink is not None else MAX_SKEW_MS
            if ep != self.epoch:
                raise ValueError("expired epoch")
            stale_sync = abs(self.wall_ms() - timestamp) > maximum_skew and event_kind == "sync"
            if abs(self.wall_ms() - timestamp) > maximum_skew and not stale_sync:
                if event_kind in COMMANDS:
                    print('CONTROL_REJECT_TIMESTAMP_EXPIRED_KIND='+event_kind,flush=True)
                raise ValueError("expired timestamp")
            if not self._valid_event(parsed["event"]):
                raise ValueError("event")
            now = self.monotonic()
            while self.nonces and next(iter(self.nonces.values())) < now - 90:
                self.nonces.popitem(last=False)
            if nonce in self.nonces:
                raise ValueError("replay")
            # Never evict a still-valid nonce under load: fail closed instead.
            if len(self.nonces) >= MAX_NONCES:
                raise ValueError("replay window saturated")
            self.nonces[nonce] = now
            if stale_sync:
                reply = {"ok": True, "kind": "stale-sync",
                         "epoch": self.epoch, "nonce": nonce}
                reply["mac"] = hmac_new(self._key, _json_bytes(reply),
                                        hashlib.sha256).hexdigest()
                return reply
            # Signed pre-playback cache barrier: no native sink or FSM action.
            # The video is not started until a verified local audio cache exists.
            # Never expose Mac/NAS paths or Jellyfin tokens in the response.
            if event_kind == "warm":
                e=parsed["event"]
                state=self.fsm.warm_probe(e["item"],e["source"],e["track"])
                # Status-only diagnostic: never log item IDs, paths, nonces or keys.
                print("G3_WARM_GATE_STATUS="+state,flush=True)
                # A present but not-yet-digested file is NOT a missing cache.
                # Return the existing authenticated cache-miss protocol kind
                # (ATV keeps polling), but never launch NAS demand preparation
                # for a file merely being checked in the background.
                if state == "missing" and self.on_cache_miss:
                    try: self.on_cache_miss(e)
                    except Exception: pass
                result={"ok":True,"kind":"ready" if state=="ready" else "cache-miss",
                        "epoch":self.epoch,"nonce":nonce}
                result["mac"]=hmac_new(self._key,_json_bytes(result),hashlib.sha256).hexdigest()
                return result
            action = self.fsm.apply(parsed["event"])
            observation = self.sink.dispatch(action, parsed["event"]) if self.sink is not None else None
            # Cache-miss is authenticated and returns immediately; the bounded
            # background NAS extraction must never block the HTTP handler.
            if action.kind == "cache-miss" and self.on_cache_miss:
                try: self.on_cache_miss(parsed["event"])
                except Exception: pass
            if action.kind == "prepare" and self.on_prepared:
                try: self.on_prepared(parsed["event"])
                except Exception: pass
            if parsed["event"].get("type") == "stop" and self.on_stopped:
                try: self.on_stopped(parsed["event"]["session"])
                except Exception: pass
            # A successful dispatch still is not a user listening confirmation.
            result = {"ok": True, "kind": action.kind, "epoch": self.epoch, "nonce": nonce}
            if observation is not None:
                result["observation"] = observation
            # Refresh monotonic clock offset via existing authenticated control
            # receipts. This rescues sessions where initial hello RTT was slow.
            # MAC signature below covers this field; never trust unsigned time.
            if action.kind in ("prepare", "commit", "observe"):
                result["mac_mono_us"] = time.monotonic_ns() // 1000
            result["mac"] = hmac_new(self._key, _json_bytes(result), hashlib.sha256).hexdigest()
            return result
        except (ValueError, KeyError, TypeError, UnicodeError,
                OverflowError, OSError, RecursionError):
            return {"ok": False, "error": "invalid-request"}

    def state(self):
        return {"active": self.fsm.active is not None,
                "logical_only": self.sink is None, "epoch": self.epoch}


def make_loopback_server(control: AuthenticatedControl, port: int = 0):
    return _make_server(control, "127.0.0.1", port, "127.0.0.1")

def _make_server(control, host, port, sender):
    """Explicit, CONTROL-ONLY local test server. No public bind/launchagent."""
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(1.0)

        def handle_one_request(self):
            self._replied = False
            try:
                super().handle_one_request()
            finally:
                if not self._replied:
                    control.abort()

        def handle(self):
            try:
                super().handle()
            except Exception:
                control.abort()
                self.close_connection = True

        def do_GET(self):
            prefix = "/v2/hello?nonce="
            if self.path.startswith(prefix) and NONCE.fullmatch(self.path[len(prefix):]):
                reply = {"v": 2, "epoch": control.epoch, "nonce": self.path[len(prefix):],
                         "ts_ms": control.wall_ms(), "mac_mono_us": time.monotonic_ns() // 1000,
                         "logical_only": control.sink is None, "handoff": "prepare-commit-1"}
                reply["mac"] = hmac_new(control._key, _json_bytes(reply), hashlib.sha256).hexdigest()
                return self.reply(200, reply)
            if self.path != "/v2/hello":
                return self.reply(404, {"error": "not-found"})
            self.reply(200, {"v": 2, "epoch": control.epoch,
                             "logical_only": control.sink is None})

        def send_error(self, code, message=None, explain=None):
            control.abort()
            return self.reply(code, {"ok": False, "error": "invalid-request"})

        def do_POST(self):
            if self.path != "/v2/control":
                control.abort()
                return self.reply(404, {"error": "not-found"})
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or self.headers.get("Transfer-Encoding") is not None:
                control.abort()
                return self.reply(400, {"ok": False, "error": "invalid-request"})
            length = lengths[0]
            if len(length) > 4 or not length.isascii() or (
                not length.isdigit()) or not 0 < int(length) <= MAX_BYTES:
                control.abort()
                return self.reply(400, {"ok": False, "error": "invalid-request"})
            result = control.handle(self.rfile.read(int(length)))
            self.reply(200 if result["ok"] else 403, result)

        def reply(self, status, obj):
            self._replied = True
            body = _json_bytes(obj)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format, *_args):
            # Never emit request payload, signing data, media IDs or tokens.
            pass

    class LocalOnly(HTTPServer):
        allow_reuse_address = True

        def verify_request(self, request, address):
            return address[0] == sender

        def __init__(self, *args):
            self._stop_watch = threading.Event()
            self._watch = None
            super().__init__(*args)
            def watch():
                while not self._stop_watch.wait(0.1):
                    try:
                        control.tick()
                    except Exception as exc:
                        print('G3_WATCHDOG_ERROR_TYPE='+type(exc).__name__,flush=True)
                        return
            self._watch = threading.Thread(target=watch, name="v2-watchdog", daemon=True)
            self._watch.start()

        def server_close(self):
            self._stop_watch.set()
            try:
                control.close()
            finally:
                super().server_close()
                if self._watch is not None: self._watch.join(timeout=2)


    return LocalOnly((host, port), Handler)
