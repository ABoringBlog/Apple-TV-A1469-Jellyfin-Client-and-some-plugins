#!/usr/bin/env python3
"""Process supervisor for bounded ATV3 capture jobs.

This is a Mac-side control plane. Its default worker is the fixed
record_atv3_once.py, never client-supplied shell code or a custom path.
No HTTP server or TV screen capture is started by importing this module.
"""
from __future__ import annotations
import os
from pathlib import Path
STATE=Path(os.environ["BRIDGE_STATE"])
import dataclasses
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid
from typing import Callable

APP_ROOT = Path(__file__).resolve().parent
PRIVATE_STATE = STATE/"Recorder/CaptureJobs"
ALLOWED_SECONDS = range(2, 3)


@dataclasses.dataclass
class CaptureJob:
    job_id: str
    seconds: int
    state: str
    started_at: float
    finished_at: float | None = None
    exit_code: int | None = None
    result_path: str | None = None
    error: str | None = None


class CaptureSupervisor:
    def __init__(self, directory: Path = PRIVATE_STATE,
                 command_builder: Callable[[int], list[str]] | None = None):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.directory.chmod(0o700)
        self.lock = threading.RLock()
        self.job: CaptureJob | None = None
        self.proc: subprocess.Popen | None = None
        self.stop_requested = False
        self._builder = command_builder

    def _view_locked(self) -> dict:
        return dataclasses.asdict(self.job) if self.job else {
            "state": "idle", "job_id": None,
        }

    def status(self) -> dict:
        with self.lock:
            return self._view_locked()

    def start(self, seconds: int) -> dict:
        if type(seconds) is not int or seconds not in ALLOWED_SECONDS:
            raise ValueError("capture seconds must be exactly 2 until ATV3 stability is verified")
        with self.lock:
            if self.proc is not None or (self.job is not None and
                                         self.job.state in ("starting", "running", "stopping")):
                raise RuntimeError("a screen capture is already running")
            job_id = uuid.uuid4().hex[:16]
            job = CaptureJob(job_id, seconds, "starting", time.time())
            self.job = job
            self.stop_requested = False
            logpath = self.directory / (job_id + ".log")
            # test override accepted only as a Python constructor dependency,
            # never from an HTTP request
            command = (self._builder(seconds) if self._builder else
                       [sys.executable, "oneshot",
                        "--seconds", str(seconds),
                        "--stop-file", str(self.directory / (job_id + ".stop"))])
            if not isinstance(command, list) or not command or not all(
                isinstance(arg, str) for arg in command
            ):
                job.state = "failed"
                job.error = "invalid worker configuration"
                return self._view_locked()
            try:
                fd = os.open(logpath, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as log:
                    self.proc = subprocess.Popen(
                        command, stdin=subprocess.DEVNULL, stdout=log,
                        stderr=subprocess.STDOUT, cwd=APP_ROOT,
                        start_new_session=True,
                    )
            except OSError:
                job.state = "failed"
                job.error = "unable to start capture worker"
                return self._view_locked()
            job.state = "running"
            proc = self.proc
            watcher = threading.Thread(
                target=self._monitor, args=(job_id, proc, logpath),
                name="ATV3CaptureJobMonitor", daemon=True,
            )
            watcher.start()
            return self._view_locked()

    def stop(self, job_id: str) -> dict:
        with self.lock:
            if self.job is None or self.job.job_id != job_id:
                raise ValueError("unknown capture job")
            if self.job.state not in ("starting", "running", "stopping"):
                return self._view_locked()
            # Send an on-disk stop request. The real worker propagates it to
            # its ephemeral GUI capture loop, then finalizes the frames already
            # captured; only the verified MP4 marks completion.
            flag = self.directory / (job_id + ".stop")
            if not flag.exists():
                fd = os.open(flag, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                os.close(fd)
            self.stop_requested = True
            self.job.state = "stopping"
            return self._view_locked()

    def _monitor(self, job_id: str, proc: subprocess.Popen, logpath: Path):
        try:
            exit_code = proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=7)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=7)
            exit_code = -1
        result_path = None
        error = None
        if exit_code == 0:
            try:
                for line in logpath.read_text(encoding="utf-8", errors="replace").splitlines():
                    if line.startswith("REAL_ATV3_ONE_SHOT_MP4_SUCCESS "):
                        result_path = json.loads(line.split(" ", 1)[1]).get("path")
                if not result_path or not Path(result_path).is_file() or not result_path.endswith(".mp4"):
                    exit_code = -2
                    error = "worker did not produce a verifiable MP4"
                else:
                    probe = subprocess.run(
                        ["ffprobe", "-v", "error",
                         "-select_streams", "v:0",
                         "-show_entries", "stream=codec_name,width,height,nb_frames",
                         "-show_entries", "format=duration",
                         "-of", "json", result_path],
                        capture_output=True, text=True, timeout=15, check=True,
                    )
                    metadata = json.loads(probe.stdout)
                    stream = metadata["streams"][0]
                    if (stream.get("codec_name") != "h264"
                        or int(stream.get("width", 0)) < 320
                        or int(stream.get("height", 0)) < 180
                        or int(stream.get("nb_frames", 0)) < 1
                        or float(metadata["format"]["duration"]) <= 0):
                        exit_code = -2
                        error = "worker video verification failed"
            except (OSError, ValueError, TypeError, KeyError,
                    IndexError, subprocess.CalledProcessError,
                    subprocess.TimeoutExpired):
                exit_code = -2
                error = "unable to verify worker output"
        else:
            try:
                lines = logpath.read_text(encoding="utf-8", errors="replace").splitlines()
                error = next((x[:350] for x in reversed(lines)
                              if "FAILED" in x or "Error" in x), None)
            except OSError:
                pass
            if not error:
                error = f"capture worker exited with code {exit_code}"
        # Each stop marker is an ephemeral control signal, not persisted state.
        (self.directory / (job_id + ".stop")).unlink(missing_ok=True)
        with self.lock:
            if self.job is not None and self.job.job_id == job_id:
                self.job.finished_at = time.time()
                self.job.exit_code = exit_code
                self.job.result_path = result_path
                self.job.error = error
                self.job.state = "completed" if exit_code == 0 else "failed"
                self.proc = None

    def close(self):
        # Does not abruptly terminate a bounded capture from another service.
        return
