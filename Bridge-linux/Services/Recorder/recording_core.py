#!/usr/bin/env python3
"""ATV3 Screen Recorder: Mac-side H.264 muxer.

This is a tested downstream component, NOT a live ATV3 capture source.
Only accepts explicitly supplied BGRA 4-byte frames. Source video is
never modified. macOS VideoToolbox handles H.264 hardware encoding.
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
import time
import uuid

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"
MAX_W, MAX_H, MAX_FPS = 1920, 1080, 30
RECORD_DIR = Path(os.environ["OUTPUT"])


@dataclasses.dataclass(frozen=True)
class RecordingResult:
    path: str
    frames: int
    frame_rate: int
    duration: float
    bytes: int
    codec: str


class BGRARecorder:
    """Validated raw-frame -> H.264 recorder. Supports BGRA and NV12 input.
    Retains the historical name for compatibility with existing tests.
    """
    def __init__(self, folder: Path = RECORD_DIR, *, width: int = 960,
                 height: int = 540, fps: int = 10, bitrate: int = 3_000_000,
                 pixel_format: str = "bgra", output_width: int | None = None,
                 output_height: int | None = None):
        if not all(type(v) is int for v in (width, height, fps, bitrate)):
            raise ValueError("integer dimensions, fps and bitrate required")
        if not (160 <= width <= MAX_W and 90 <= height <= MAX_H
                and width % 2 == 0 and height % 2 == 0
                and 1 <= fps <= MAX_FPS
                and 100_000 <= bitrate <= 12_000_000):
            raise ValueError("unsupported recording profile")
        if pixel_format not in ("bgra", "nv12"):
            raise ValueError("pixel_format must be bgra or nv12")
        target_width = width if output_width is None else output_width
        target_height = height if output_height is None else output_height
        if type(target_width) is not int or type(target_height) is not int:
            raise ValueError("integer output dimensions required")
        if not (160 <= target_width <= MAX_W and 90 <= target_height <= MAX_H
                and target_width % 2 == 0 and target_height % 2 == 0
                and target_width * height == target_height * width):
            raise ValueError("output dimensions must be valid and retain aspect ratio")
        self.width, self.height = width, height
        self.output_width, self.output_height = target_width, target_height
        self.fps, self.bitrate = fps, bitrate
        self.pixel_format = pixel_format
        self.frame_bytes = (width * height * 4 if pixel_format == "bgra"
                            else width * height * 3 // 2)
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.session_id = uuid.uuid4().hex[:12]
        stem = time.strftime("ATV3-Recording-%Y%m%d-%H%M%S-") + self.session_id
        self.output = self.folder / (stem + ".mp4")
        # During recording the desktop should not show an unplayable MP4.
        # Only the verified final H.264 file is published visibly at Stop.
        self.pending = self.folder / ("." + stem + ".pending.mp4")
        if self.output.exists() or self.pending.exists():
            raise FileExistsError("recording path already exists")
        self.frames = 0
        self.finished = False
        command = [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                   "-f", "rawvideo", "-pixel_format", pixel_format,
                   "-video_size", f"{width}x{height}", "-framerate", str(fps),
                   "-i", "pipe:0"]
        if (self.output_width, self.output_height) != (width, height):
            command.extend(["-vf", f"scale={target_width}:{target_height}:flags=fast_bilinear"])
        command.extend(["-an", "-c:v", "h264_videotoolbox",
                        "-pix_fmt", "nv12", "-b:v", str(bitrate),
                        "-movflags", "+faststart", str(self.pending)])
        self.proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE, bufsize=0,
        )

    def add_frame(self, frame: bytes) -> None:
        if self.finished or self.proc.poll() is not None:
            raise RuntimeError("recording process is not active")
        if not isinstance(frame, (bytes, bytearray, memoryview)):
            raise TypeError("frame must be bytes in the declared pixel format")
        if len(frame) != self.frame_bytes:
            raise ValueError(f"expected {self.frame_bytes} {self.pixel_format} bytes, got {len(frame)}")
        assert self.proc.stdin is not None
        try:
            view = memoryview(frame)
            while len(view):
                sent = self.proc.stdin.write(view)
                if sent is None or sent <= 0:
                    raise RuntimeError("H.264 encoder made no progress")
                view = view[sent:]
        except BrokenPipeError as e:
            raise RuntimeError("H.264 encoder stopped unexpectedly") from e
        self.frames += 1

    def stop(self) -> RecordingResult:
        if self.finished:
            raise RuntimeError("session already finished")
        self.finished = True
        assert self.proc.stdin is not None
        try:
            self.proc.stdin.close()
            return_code = self.proc.wait(timeout=20)
        except Exception:
            self.proc.kill()
            self.proc.wait(timeout=5)
            if self.proc.stderr is not None:
                self.proc.stderr.close()
            self.pending.unlink(missing_ok=True)
            raise
        assert self.proc.stderr is not None
        try:
            detail = self.proc.stderr.read().decode("utf-8", "replace")[-1000:]
        finally:
            self.proc.stderr.close()
        if return_code != 0 or self.frames == 0 or not self.pending.is_file():
            self.pending.unlink(missing_ok=True)
            raise RuntimeError(f"encoder failed (code {return_code}): {detail}")
        verify = subprocess.run(
            [FFPROBE, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=codec_name,width,height,nb_frames",
             "-show_entries", "format=duration",
             "-of", "json", str(self.pending)],
            text=True, capture_output=True, timeout=20, check=True,
        )
        metadata = json.loads(verify.stdout)
        stream = metadata["streams"][0]
        duration = float(metadata["format"]["duration"])
        if (stream["codec_name"] != "h264" or
            int(stream["width"]) != self.output_width or
            int(stream["height"]) != self.output_height or
            int(stream.get("nb_frames", -1)) != self.frames or duration <= 0):
            self.pending.unlink(missing_ok=True)
            raise RuntimeError("output verification failed")
        os.replace(self.pending, self.output)
        return RecordingResult(str(self.output), self.frames, self.fps,
                               duration, self.output.stat().st_size, "h264")

    def abort(self) -> None:
        if self.finished:
            return
        self.finished = True
        self.proc.kill()
        self.proc.wait(timeout=5)
        if self.proc.stdin is not None:
            self.proc.stdin.close()
        if self.proc.stderr is not None:
            self.proc.stderr.close()
        self.pending.unlink(missing_ok=True)
