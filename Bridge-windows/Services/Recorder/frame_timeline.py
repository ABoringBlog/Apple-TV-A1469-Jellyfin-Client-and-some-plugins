"""Bounded timestamp-to-CFR frame timeline for the Mac recording receiver.

All timing is relative to a capture source's first monotonic timestamp.
Repeated timestamps/frames inside the same output slot are dropped; small
gaps duplicate the preceding frame. A large gap fails closed instead of
generating unbounded data or silently shifting the recording clock.
"""
from __future__ import annotations
import os
from pathlib import Path
STATE=Path(os.environ["BRIDGE_STATE"])


class FrameTimeline:
    def __init__(self, encoder, *, max_seconds: int = 900, max_gap_seconds: int = 2):
        self.encoder = encoder
        self.fps = encoder.fps
        self.max_output_frames = max_seconds * self.fps
        self.max_gap_frames = max_gap_seconds * self.fps
        self.start_pts_ms: int | None = None
        self.last_pts_ms: int | None = None
        self.last_slot = -1
        self.last_frame: bytes | None = None
        self.mode: str | None = None
        self.dropped = 0
        self.duplicated = 0

    def push(self, data: bytes, pts_ms: int | None) -> dict:
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("raw frame expected")
        if len(data) != self.encoder.frame_bytes:
            raise ValueError(f"expected {self.encoder.frame_bytes} bytes, got {len(data)}")
        if pts_ms is not None and (type(pts_ms) is not int or pts_ms < 0 or pts_ms > 2**63 - 1):
            raise ValueError("invalid monotonic capture timestamp")
        mode = "timestamp" if pts_ms is not None else "legacy"
        if self.mode is not None and mode != self.mode:
            raise ValueError("cannot switch timestamp mode during recording")
        if pts_ms is None:
            if self.encoder.frames >= self.max_output_frames:
                raise ValueError("maximum recording duration reached")
            self.encoder.add_frame(data)
            self.mode = mode
            return self._report(True, 0)
        if self.start_pts_ms is None:
            slot = 0
        else:
            assert self.last_pts_ms is not None
            if pts_ms < self.last_pts_ms:
                raise ValueError("non-monotonic capture timestamp")
            elapsed_ms = pts_ms - self.start_pts_ms
            slot = (elapsed_ms * self.fps + 500) // 1000
        if slot < self.last_slot:
            raise ValueError("capture timestamp moved backwards")
        if slot == self.last_slot:
            self.last_pts_ms = pts_ms
            self.dropped += 1
            return self._report(False, 0)
        needed = slot - self.last_slot
        gap = needed - 1
        if gap > self.max_gap_frames:
            raise ValueError("capture gap exceeds permitted continuity window")
        if self.encoder.frames + gap + 1 > self.max_output_frames:
            raise ValueError("maximum recording duration reached")
        if gap:
            if self.last_frame is None:
                raise RuntimeError("no preceding frame for gap fill")
            for _ in range(gap):
                self.encoder.add_frame(self.last_frame)
            self.duplicated += gap
        self.encoder.add_frame(data)
        self.last_frame = bytes(data)
        self.last_slot = slot
        self.last_pts_ms = pts_ms
        if self.start_pts_ms is None:
            self.start_pts_ms = pts_ms
        self.mode = mode
        return self._report(True, gap)

    def repeat(self, pts_ms: int) -> dict:
        """Advance the output clock without receiving another raw frame.

        Only valid after a real timestamped frame. Duplicates the last image
        locally, avoiding a full BGRA/NV12 retransmission over the network.
        """
        if type(pts_ms) is not int or not 0 <= pts_ms <= 2**63 - 1:
            raise ValueError("invalid monotonic capture timestamp")
        if self.mode != "timestamp" or self.last_frame is None:
            raise ValueError("repeat requires a preceding timestamped frame")
        assert self.last_pts_ms is not None and self.start_pts_ms is not None
        if pts_ms < self.last_pts_ms:
            raise ValueError("non-monotonic capture timestamp")
        slot = ((pts_ms - self.start_pts_ms) * self.fps + 500) // 1000
        if slot < self.last_slot:
            raise ValueError("capture timestamp moved backwards")
        if slot == self.last_slot:
            self.last_pts_ms = pts_ms
            self.dropped += 1
            return self._report(False, 0)
        needed = slot - self.last_slot
        if needed - 1 > self.max_gap_frames:
            raise ValueError("capture gap exceeds permitted continuity window")
        if self.encoder.frames + needed > self.max_output_frames:
            raise ValueError("maximum recording duration reached")
        for _ in range(needed):
            self.encoder.add_frame(self.last_frame)
        self.duplicated += needed
        self.last_pts_ms = pts_ms
        self.last_slot = slot
        return self._report(True, needed)

    def _report(self, accepted: bool, gap: int) -> dict:
        return {
            "frames": self.encoder.frames,
            "accepted": accepted,
            "gap_filled": gap,
            "duplicated_total": self.duplicated,
            "dropped_total": self.dropped,
        }
