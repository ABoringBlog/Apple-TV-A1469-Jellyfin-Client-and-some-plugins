"""Bounded recovery after a signed pause/seek/resume transition.

This is intentionally a pure state machine: no sockets, audio IO, or file paths.
Only fresh, authenticated cross-clock video observations may request an adjustment.
It is DISARMED throughout uninterrupted playback and initial playback startup.
"""
from collections import deque
from dataclasses import dataclass
from statistics import median
import math

@dataclass(frozen=True)
class RejoinAdjustment:
    seconds: float
    before_phase: float
    attempt: int

class DiscontinuityRejoin:
    REQUIRED = 6
    MIN_SPAN_S = 1.25
    MAX_SPAN_S = 6.0
    MAX_GAP_S = 1.4
    MAX_SPREAD_S = .165
    MAX_TRACK_SKEW_S = .23
    MAX_FIRST_STEP_S = .55
    MAX_TOTAL_STEP_S = .95
    MAX_ATTEMPTS = 2
    MAX_MISMATCH_S = 1.10
    ALIGNED_S = .085
    CORRECT_S = .125
    MIN_EFFECT_S = .075
    TIMEOUT_S = 12.0

    def __init__(self, *, startup=False):
        # An ATV3 first-start can release video while the native audio
        # clock is >1s behind, as demonstrated by camera C0006. This is
        # never a reason to relax seek limits for user pause/trickplay.
        # Only the initial authenticated video join receives the larger
        # correction budget, and still must prove >=7 coherent signed samples.
        self.startup = bool(startup)
        if self.startup:
            self.REQUIRED=7
            self.MIN_SPAN_S=2.0
            self.TIMEOUT_S=15.0
            self.MAX_MISMATCH_S=2.25
            self.MAX_ALLOWED_PHASE_S=2.45
            self.MAX_FIRST_STEP_S=2.05
            self.MAX_TOTAL_STEP_S=2.05
            self.MAX_ATTEMPTS=1
        else:
            self.MAX_ALLOWED_PHASE_S=1.5
        self.state = 'idle'
        self.samples = deque(maxlen=12)
        self.at = None
        self.before_phase = None
        self.last_correction = None
        self.attempts = 0
        self.budget = 0.0
        self.result = 'none'

    @property
    def active(self):
        return self.state in ('paused','gather','pending','verify')

    def reset(self, result='reset'):
        self.state = 'idle'
        self.samples.clear()
        self.at = None
        self.before_phase = None
        self.last_correction = None
        self.attempts = 0
        self.budget = 0.0
        self.result = result

    def paused(self):
        self.reset('paused')
        self.state = 'paused'

    def seek(self):
        # New signed video discontinuity invalidates previous recovery evidence.
        if self.active:
            self.samples.clear()
            self.state = 'paused'
            self.result = 'seek-while-held'

    def resumed(self, now):
        if self.state != 'paused' or not math.isfinite(now):
            return False
        self.state = 'gather'
        self.at = now
        self.samples.clear()
        self.result = 'gather'
        return True

    def _terminate(self, result):
        self.state = 'done' if result == 'aligned' else 'failed'
        self.samples.clear()
        self.result = result

    def _valid(self, now, video, audio, phase, trusted, playing):
        if not trusted or not playing:return False
        if any(type(v) not in (float,int) or not math.isfinite(v)
               for v in (now,video,audio,phase)):return False
        if video < 0 or audio < 0 or abs(phase)>self.MAX_ALLOWED_PHASE_S:return False
        return True

    def observe(self, *, now, video, audio, phase, trusted, playing):
        if self.state not in ('gather','verify'):
            return None
        if self.at is None or now-self.at > self.TIMEOUT_S or now < self.at:
            self._terminate('timeout')
            return None
        if not self._valid(now,video,audio,phase,trusted,playing):
            # Untrusted cross-clock packets are never used for adjustment.
            return None
        if self.samples:
            prev=self.samples[-1]
            dt=now-prev[0]
            if dt < .23:
                return None
            dv=video-prev[1];da=audio-prev[2]
            if dt > self.MAX_GAP_S or dv < 0 or da < 0 or \
                    abs(dv-dt)>self.MAX_TRACK_SKEW_S or \
                    abs(da-dt)>self.MAX_TRACK_SKEW_S or abs(dv-da)>.17:
                self.samples.clear()
                self.result='unstable-playhead'
        self.samples.append((now,video,audio,phase))
        if len(self.samples)<self.REQUIRED or \
                now-self.samples[0][0]<self.MIN_SPAN_S:
            return None
        center=median(x[3] for x in self.samples)
        if max(abs(x[3]-center) for x in self.samples)>self.MAX_SPREAD_S:
            self.samples.clear()
            self.result='unstable-phase'
            return None
        if self.state == 'verify':
            if self.before_phase is None or self.last_correction is None:
                self._terminate('invalid-verification-state')
                return None
            improvement=abs(self.before_phase)-abs(center)
            if abs(center)<=self.ALIGNED_S:
                self._terminate('aligned')
                return None
            if improvement<self.MIN_EFFECT_S:
                self._terminate('seek-not-effective')
                return None
            # The last correction has a verified positive response, but
            # its magnitude may have been limited by native audio buffering.
            self.state='gather';self.samples.clear()
            self.result='partial-effect'
            if self.attempts>=self.MAX_ATTEMPTS or self.budget>=self.MAX_TOTAL_STEP_S:
                self._terminate('budget-exhausted')
                return None
            # This same fresh sample may be considered in a subsequent gather;
            # never issue a second seek without independent later samples.
            return None
        if abs(center)<=self.ALIGNED_S:
            self._terminate('aligned')
            return None
        if abs(center)<self.CORRECT_S:
            self._terminate('minor-residual')
            return None
        if abs(center)>self.MAX_MISMATCH_S:
            self._terminate('phase-out-of-range')
            return None
        if self.attempts>=self.MAX_ATTEMPTS:
            self._terminate('budget-exhausted')
            return None
        remaining=self.MAX_TOTAL_STEP_S-self.budget
        if remaining < .10:
            self._terminate('budget-exhausted')
            return None
        delta=-math.copysign(min(abs(center),self.MAX_FIRST_STEP_S,remaining),center)
        self.state='pending'
        self.before_phase=center
        self.last_correction=delta
        self.result='pending-seek'
        return RejoinAdjustment(delta,center,self.attempts+1)

    def applied(self, now, *, actual_shift, success):
        if self.state!='pending':raise ValueError('seek not pending')
        if not success or not math.isfinite(actual_shift) or \
                abs(actual_shift-self.last_correction)>.09:
            self._terminate('native-seek-rejected')
            return False
        self.attempts+=1
        self.budget+=abs(self.last_correction)
        self.state='verify'
        self.at=now
        self.samples.clear()
        self.result='verifying'
        return True
