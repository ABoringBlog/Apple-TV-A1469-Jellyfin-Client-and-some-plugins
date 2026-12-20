#!/usr/bin/env python3
"""Mac-resident, stop-controlled ATV3 screen capture session.

Receives one BGRA capture source at 320x180, 1fps; VideoToolbox encodes
to 640x360 H.264 while data arrives. No system audio in this version.
An individual capture is NOT bounded to a two-second timer: it ends on
the user's Stop request or a safety error (source death, low disk, etc).

This class does not contact/inject ATV3 itself. That side is managed by
a separate, finite-start background helper and tested independently.
"""
from __future__ import annotations
import os
from pathlib import Path
STATE=Path(os.environ["BRIDGE_STATE"])
import dataclasses
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
import uuid
from typing import Callable

from recording_core import BGRARecorder
from frame_timeline import FrameTimeline


class LiveCaptureSession:
    """Exactly one active capture, independent of the ATV3 appliance UI."""

    def __init__(self, output: Path | None = None, *,
                 start_agent: Callable[[str], None] | None = None,
                 stop_agent: Callable[[str], None] | None = None,
                 cleanup_agent: Callable[[str], None] | None = None,
                 free_floor_bytes: int = 2_000_000_000,
                 idle_timeout_s: float = 25.0,
                 max_session_s: int | None = None):
        self.output=Path(output or (Path(os.environ["OUTPUT"])))
        self.output.mkdir(parents=True,exist_ok=True)
        self.start_agent=start_agent
        self.stop_agent=stop_agent
        self.cleanup_agent=cleanup_agent
        self.free_floor_bytes=free_floor_bytes
        self.idle_timeout_s=idle_timeout_s
        self.max_session_s=max_session_s
        self.lock=threading.RLock()
        self.job_id: str | None=None
        self.state="idle"
        self.started_at: float | None=None
        self.last_frame_at: float | None=None
        self.stop_at: float | None=None
        self.finished_at: float | None=None
        self.error: str | None=None
        self.result_path: str | None=None
        self.frames=0
        self.recorder: BGRARecorder | None=None
        self.timeline: FrameTimeline | None=None
        self.was_active=False

    def status(self) -> dict:
        with self.lock:
            now=time.time()
            age=round(now-self.last_frame_at,1) if self.last_frame_at else None
            return {
                "job_id":self.job_id, "state":self.state,
                "last_frame_age_s":age,
                "source_stalled":self.state=="running" and age is not None and age>=6.0,
                "video_seconds":self.frames,
                "mode":"continuous", "started_at":self.started_at,
                "finished_at":self.finished_at, "frames":self.frames,
                "seconds":None, "result_path":self.result_path,
                "error":self.error,
                "elapsed_s":round(time.time()-self.started_at,1)
                   if self.started_at and self.state in ("starting","running","stopping")
                   else None,
            }

    def start(self) -> dict:
        with self.lock:
            if self.state in ("starting","running","stopping"):
                raise RuntimeError("another recording is already active")
            if shutil.disk_usage(self.output).free < self.free_floor_bytes:
                raise RuntimeError("not enough free disk space to begin recording")
            ident=uuid.uuid4().hex[:16]
            self.job_id=ident
            self.started_at=time.time()
            self.finished_at=None
            self.last_frame_at=None
            self.stop_at=None
            self.error=None
            self.result_path=None
            self.frames=0
            self.was_active=False
            self.recorder=BGRARecorder(
                self.output,width=320,height=180,fps=1,bitrate=750_000,
                pixel_format="bgra",output_width=640,output_height=360)
            # No fixed-duration stop: normal recording runs until the
            # user's Stop request. Encoder guards still protect against
            # disk exhaustion and source/network failures.
            self.timeline=FrameTimeline(self.recorder,max_seconds=86400*365,
                                        max_gap_seconds=4)
            self.state="starting"
        if self.start_agent is not None:
            threading.Thread(target=self._start_remote,args=(ident,),
                             name="ATV3LiveCaptureStart",daemon=True).start()
        return self.status()

    def _start_remote(self, ident: str) -> None:
        try:
            self.start_agent(ident)
        except Exception as e:
            self.fail(ident,f"capture agent startup failed: {type(e).__name__}: {str(e)[:180]}")

    def _check_session(self, ident: str):
        if not isinstance(ident,str) or self.job_id is None or ident!=self.job_id:
            raise ValueError("invalid capture session")

    def accept_frame(self,ident: str,pts_ms: int,data: bytes) -> dict:
        with self.lock:
            self._check_session(ident)
            if self.state not in ("starting","running","stopping"):
                raise ValueError("capture is no longer accepting frames")
            if self.timeline is None:
                raise RuntimeError("recording encoder missing")
            if len(data)!=320*180*4:
                raise ValueError("incorrect frame byte count")
            if shutil.disk_usage(self.output).free<self.free_floor_bytes:
                self._finish_locked(failure="recording stopped: insufficient free disk space")
                raise RuntimeError("disk space guard")
            try:
                ans=self.timeline.push(data,pts_ms)
            except ValueError:
                raise
            except Exception:
                self._finish_locked(failure="VideoToolbox encoder failed")
                raise
            self.frames=self.timeline.encoder.frames
            self.last_frame_at=time.time()
            self.was_active=True
            if self.state=="starting":self.state="running"
            # Response to the next real upload carries the STOP instruction.
            # This avoids relying on an SSH handshake under ATV3 load.
            return dict(ans, stop_requested=(self.state=="stopping"))

    def accept_repeat(self,ident: str,pts_ms: int) -> dict:
        with self.lock:
            self._check_session(ident)
            if self.state not in ("running","stopping") or not self.timeline:
                raise ValueError("no preceding capture frame")
            try:
                ans=self.timeline.repeat(pts_ms)
            except ValueError:
                raise
            except Exception:
                self._finish_locked(failure="VideoToolbox encoder failed")
                raise
            self.frames=self.timeline.encoder.frames
            self.last_frame_at=time.time()
            return dict(ans, stop_requested=(self.state=="stopping"))

    def stop(self,ident: str) -> dict:
        with self.lock:
            self._check_session(ident)
            if self.state not in ("starting","running","stopping"):
                return self.status()
            if self.state!="stopping":
                self.state="stopping"
                self.stop_at=time.time()
                if self.stop_agent is not None:
                    threading.Thread(target=self._stop_remote,args=(ident,),
                                     name="ATV3LiveCaptureStop",daemon=True).start()
        return self.status()

    def _stop_remote(self,ident: str) -> None:
        # Normal stop travels on the authenticated frame upload response.
        # Give that channel three seconds to deliver the native stop and END,
        # then use the legacy SSH stop marker ONLY as a fallback.
        time.sleep(3.0)
        with self.lock:
            if self.job_id != ident or self.state != "stopping":
                return
        try:
            self.stop_agent(ident)
        except Exception as e:
            # The session still has a bounded stop-timeout fallback. A brief
            # SSH outage must not destroy frames already recorded on the Mac.
            with self.lock:
                if self.job_id == ident and self.state == "stopping":
                    self.error = f"stop delivery delayed: {type(e).__name__}"

    def completed_by_agent(self,ident: str, end_reason: str) -> dict:
        with self.lock:
            self._check_session(ident)
            if self.state not in ("running","stopping","starting"):
                return self.status()
            if self.state == "stopping" and end_reason == "user-stop":
                self._finish_locked()
            else:
                self._finish_locked(failure=(
                    f"Unconfirmed native end ({end_reason[:48]}); partial MP4 saved"
                ))
            return self.status()

    def _finish_locked(self,failure: str | None=None):
        recorder=self.recorder
        self.recorder=None
        self.timeline=None
        self.finished_at=time.time()
        if recorder is None or recorder.frames < 1:
            self.state="failed"
            self.error=failure or "no usable screen frames received"
            if recorder:recorder.abort()
            self.result_path=None
        else:
            try:
                result=recorder.stop()
                self.result_path=result.path
                self.frames=result.frames
                self.state="completed" if failure is None else "failed"
                self.error=failure
            except Exception as e:
                self.state="failed"
                self.error=f"MP4 finalization failed: {type(e).__name__}"
                self.result_path=None
        if self.cleanup_agent and self.job_id:
            threading.Thread(target=self._cleanup_remote,args=(self.job_id,),
                daemon=True,name="ATV3LiveCaptureCleanup").start()

    def _cleanup_remote(self,ident: str):
        try:
            self.cleanup_agent(ident)
        except Exception:
            # Cleanup failure is not a reason to discard a valid recording.
            pass

    def fail(self,ident: str,reason: str):
        with self.lock:
            if self.job_id==ident and self.state in ("starting","running","stopping"):
                self._finish_locked(failure=reason[:250])

    def reap(self,now: float | None=None):
        with self.lock:
            instant=now or time.time()
            if self.state not in ("starting","running","stopping"):
                return
            if self.max_session_s is not None and self.started_at and instant-self.started_at>self.max_session_s:
                self._finish_locked(failure="configured capture duration limit")
            elif self.state=="starting" and self.started_at and instant-self.started_at>70:
                self._finish_locked(failure="no video frames after starting")
            elif self.state in ("running","stopping") and self.last_frame_at and instant-self.last_frame_at>self.idle_timeout_s:
                self._finish_locked(failure="capture source disconnected")
            elif self.state=="stopping" and self.stop_at and instant-self.stop_at>12:
                # Never report a normal Stop completion when the native agent
                # did not send /v1/live/end. Publish salvageable frames on
                # Desktop but mark them explicitly as PARTIAL/FAILED.
                self._finish_locked(
                    failure="Stop not confirmed by ATV3; partial MP4 saved")

    def close(self):
        with self.lock:
            if self.state in ("starting","running","stopping"):
                self._finish_locked(failure="capture controller shutdown")
