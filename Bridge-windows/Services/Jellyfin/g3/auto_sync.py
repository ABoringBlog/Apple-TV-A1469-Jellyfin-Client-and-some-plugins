"""A/V media timeline auto-alignment; does not measure acoustic/display latency.

Pure and deterministic. Receives authenticated, fresh cross-clock observations.
Corrects only a bounded current-movie audio position, never video/system audio.
"""
from collections import deque
from dataclasses import dataclass
from statistics import median
import math

@dataclass(frozen=True)
class Decision:
    action: str
    reason: str
    phase_seconds: float = 0.0
    target_seconds: float = 0.0
    delta_seconds: float = 0.0

class AutoSync:
    def __init__(self, *, bias_seconds=0.0, aggressive=False):
        if type(bias_seconds) not in (float, int) or not math.isfinite(bias_seconds) or abs(bias_seconds)>2:
            raise ValueError("invalid output bias")
        self.bias=float(bias_seconds)
        if type(aggressive) is not bool:raise ValueError("invalid profile")
        self.aggressive=aggressive
        self.required=3 if aggressive else 4
        self.deadband=.035 if aggressive else .065
        self.max_step=.100 if aggressive else .050
        self.cooldown=1.5 if aggressive else 3.0
        self.max_budget=1.200 if aggressive else .400
        self.settle=1.25 if aggressive else 2.0
        self.reset(full=True)

    def reset(self, *, full=False):
        self.phases=deque(maxlen=6)
        self.previous=None
        # Never let a reset erase evidence that the previous audio seek was
        # ineffective. Only a brand-new signed playback session can re-arm it.
        if full:
            self.budget_used=0.0
            self.last_seek_at=None
            self.pending_seek=None
            self.suspended=False
        elif getattr(self,"pending_seek",None) is not None:
            self.pending_seek=None
            self.suspended=True

    def observe(self, *, video_seconds, atv_capture_us, offset_us,
                uncertainty_us, audio_seconds, mac_now, playing):
        v=(video_seconds,atv_capture_us,offset_us,uncertainty_us,audio_seconds,mac_now)
        if any(type(x) not in (float,int) or not math.isfinite(x) for x in v):
            self.reset()
            return Decision("hold","invalid")
        if not playing:
            self.reset()
            return Decision("hold","paused")
        if (video_seconds<0 or audio_seconds<0 or uncertainty_us<0 or
                uncertainty_us>40000 or abs(offset_us)>3_000_000_000_000_000):
            self.reset()
            return Decision("hold","untrusted-clock")
        age=mac_now-(atv_capture_us+offset_us)/1_000_000
        if age < -uncertainty_us/1_000_000 or age > .200:
            self.reset()
            return Decision("hold","stale-sample")
        video_now=video_seconds+max(0.0,age)
        phase=audio_seconds-video_now-self.bias
        if abs(phase)>1.5 or video_now<self.settle or audio_seconds<1.0:
            self.reset()
            return Decision("hold","start-or-discontinuity",phase)
        if self.previous is not None:
            pv,pa,pt=self.previous
            elapsed=mac_now-pt
            dv=video_now-pv
            da=audio_seconds-pa
            if elapsed<.4:
                return Decision("observe","duplicate",phase)
            if (elapsed>2.5 or dv<-.025 or da<-.025 or
                    abs(dv-elapsed)>.13 or abs(da-elapsed)>.13 or abs(dv-da)>.13):
                self.reset()
                self.previous=(video_now,audio_seconds,mac_now)
                return Decision("hold","stalled-or-rate-mismatch",phase)
        self.previous=(video_now,audio_seconds,mac_now)
        if self.suspended:
            return Decision("hold","seek-not-effective",phase)
        pending=self.pending_seek
        if pending is not None:
            dt=mac_now-pending["at"]
            if dt < 0:
                self.pending_seek=None
                self.suspended=True
                return Decision("hold","post-seek-clock-backwards",phase)
            # Only compare fresh, plausibly coherent measurements AFTER the seek;
            # one post-seek sample is too jittery to establish improvement.
            if dt >= .60 and abs(phase-pending["baseline"]) < .35:
                pending["samples"].append(phase)
            if len(pending["samples"]) >= 2:
                measured=median(pending["samples"][-2:])
                response=(measured-pending["baseline"])*math.copysign(1.0,pending["delta"])
                expected=min(.060,abs(pending["delta"])*.50)
                self.pending_seek=None
                self.phases.clear()
                if response < expected:
                    self.suspended=True
                    return Decision("hold","seek-not-effective",measured)
                return Decision("observe","seek-verified",measured)
            if dt >= 3.0:
                self.pending_seek=None
                self.suspended=True
                return Decision("hold","seek-unverified",phase)
            return Decision("observe","await-seek-feedback",phase)
        self.phases.append(phase)
        if len(self.phases)<self.required:
            return Decision("observe","warming-up",phase)
        center=median(self.phases)
        if max(abs(x-center) for x in self.phases)>.070:
            return Decision("hold","jitter",center)
        if abs(center)<=self.deadband:
            return Decision("aligned","deadband",center)
        if self.last_seek_at is not None and mac_now-self.last_seek_at<self.cooldown:
            return Decision("observe","cooldown",center)
        remaining=self.max_budget-self.budget_used
        if remaining<.005:
            return Decision("hold","seek-budget",center)
        delta=-math.copysign(min(abs(center),self.max_step,remaining),center)
        target=audio_seconds+delta
        if target<0 or target>1_000_000:
            return Decision("hold","unsafe-target",center)
        return Decision("seek","bounded",center,target,delta)

    def confirm(self,decision,mac_now):
        if decision.action!="seek" or not math.isfinite(mac_now):
            raise ValueError("seek unconfirmed")
        self.budget_used+=abs(decision.delta_seconds)
        self.last_seek_at=mac_now
        self.reset()
        self.pending_seek={"at":mac_now,"baseline":decision.phase_seconds,
                           "delta":decision.delta_seconds,"samples":[]}
