"""Explicitly loaded in-process Swift AVAudioPlayer adapter (NO auto-run).

The g3 HTTP dry-run remains default. Only explicit dependency injection with
this adapter can reach audio. One Python process loads one Swift dynamic library
and owns a SINGLE AVAudioPlayer. No ffplay, shell, Apple TV, or NAS access.
"""
from __future__ import annotations
import ctypes
from pathlib import Path

from control_protocol import Action

class NativeAudioError(RuntimeError):
    pass


class NativeAudioSink:
    def __new__(cls, library=None, *, output_uid=None):
        import os, sys
        if os.environ.get("ATV3_AUDIO_SINK") == "ffplay" or library is None or str(library).endswith((".so", "ffplay")):
            sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "linux"))
            from jellyfin_audio_sink import LinuxAudioSink
            return LinuxAudioSink(library, output_uid=output_uid)
        return super().__new__(cls)
    def __init__(self, library: Path, *, output_uid=None):
        if not isinstance(library, Path) or not library.is_absolute() or (
                library.suffix != ".dylib" or library.is_symlink()
                or not library.is_file()):
            raise ValueError("explicit absolute local Swift dylib required")
        self._native = ctypes.CDLL(str(library))
        def configure(name, argtypes, result=ctypes.c_int32):
            method = getattr(self._native, name)
            method.argtypes = argtypes
            method.restype = result
            return method
        string = ctypes.c_char_p
        number = ctypes.c_int64
        real = ctypes.c_double
        self._version = configure("atv3_v2_bridge_version", [])
        self._start = configure("atv3_v2_start",
                                [string,string,real,number,ctypes.c_float])
        self._commit = configure("atv3_v2_commit", [string,real,number,ctypes.c_int32])
        self._pause = configure("atv3_v2_pause", [string,number])
        self._resume = configure("atv3_v2_resume", [string,number])
        self._seek = configure("atv3_v2_seek", [string,real,number])
        self._heartbeat = configure("atv3_v2_heartbeat", [string,real,number])
        self._stop = configure("atv3_v2_stop", [])
        self._playing = configure("atv3_v2_playing", [])
        self._active = configure("atv3_v2_active", [])
        self._position = configure("atv3_v2_position", [], real)
        self._device_time = configure("atv3_v2_device_time", [], real)
        self._has_session = False
        self._watchdog = configure("atv3_v2_watchdog", [])
        if output_uid is not None:
            output = configure("atv3_v2_output_device", [string])
            if not isinstance(output_uid, str) or output(output_uid.encode("utf-8")) != 0:
                raise NativeAudioError("explicit physical output device rejected")
        if self._version() != 3:
            raise NativeAudioError("native bridge protocol version mismatch")
        if self._playing() or self._active():
            raise NativeAudioError("unexpected active audio player at startup")

    def dispatch(self, action: Action, event: dict):
        kind = action.kind
        session = event["session"].encode("ascii")
        seq = event["seq"]
        code = 0
        if kind == "prepare":
            if not action.path or action.seconds is None:
                raise NativeAudioError("missing previously validated local cache")
            code = self._start(session, str(action.path).encode("utf-8"),
                               action.seconds, seq, 0.50)
        elif kind == "commit":
            code = self._commit(session, action.seconds, seq, int(event["paused"]))
        elif kind == "pause":
            code = self._pause(session, seq)
        elif kind == "resume":
            code = self._resume(session, seq)
        elif kind == "seek":
            code = self._seek(session, action.seconds, seq)
        elif kind == "observe":
            code = self._heartbeat(session, action.seconds, seq)
        elif kind == "stop":
            code = self._stop()
        elif kind in ("ignored","cache-miss","none"):
            return
        else:
            raise NativeAudioError("unsupported action")
        if code != 0:
            raise NativeAudioError("native action rejected")
        if kind == "prepare": self._has_session = True
        if kind == "stop": self._has_session = False
        if kind == "observe":
            position = self._position()
            device_time = self._device_time()
            if position < 0 or device_time < 0:
                raise NativeAudioError("native session ended during observation")
            return {"audio_seconds": position, "device_seconds": device_time,
                    "video_seconds": action.seconds, "drift_seconds": position-action.seconds}

    def stop(self):
        self._has_session = False
        if self._stop() != 0:
            raise NativeAudioError("native stop failed")

    def tick(self):
        stopped = bool(self._watchdog())
        if self._has_session and not self._active(): stopped = True
        if stopped: self._has_session = False
        return stopped

    def playing(self):
        return bool(self._playing())
