"""Bounded post-pause *relative* timeline restoration, no output-latency assumption.

Signed, fresh Mac-side observations establish the immediately preceding phase.
On a genuine pause/nearby seek/resume sequence, observe several fresh samples
and correct only the *change* in that phase. One seek maximum per transition.
No probe/correction during playback pause, untrusted clock, or arbitrary seek.
"""
from collections import deque
from dataclasses import dataclass
from statistics import median
import math

@dataclass(frozen=True)
class PauseCorrection:
    delta_seconds: float
    before_phase: float
    after_phase: float
    samples: int

class PauseResumeAnchor:
    PRE_HISTORY_S = 4.0
    PRE_MAX_AGE_S = 1.25
    PRE_MIN_SAMPLES = 6
    PRE_MIN_SPAN_S = 1.2
    MAX_PHASE_SPREAD_S = .165
    NEARBY_SEEK_S = 1.65
    POST_MAX_S = 4.5
    POST_MIN_SAMPLES = 6
    POST_MIN_SPAN_S = 1.3
    POST_MAX_GAP_S = 1.35
    CHANGE_DEADBAND_S = .12
    MAX_CORRECTION_S = .55

    def __init__(self):
        self.history = deque(maxlen=24)
        self.samples = deque(maxlen=12)
        self.state = 'idle'
        self.reference = None
        self.last_video = None
        self.resume_at = None
        self.last_reason = 'initial'

    def reset(self, reason='reset'):
        self.state = 'idle'
        self.reference = None
        self.last_video = None
        self.resume_at = None
        self.history.clear()
        self.samples.clear()
        self.last_reason = reason

    @staticmethod
    def _reasonable(v):
        return all(type(x) in (float,int) and math.isfinite(x) for x in v)

    def on_pause(self, now):
        # A server buffering or explicit user pause can reuse the same guard.
        if not self._reasonable((now,)):
            self.reset('invalid-pause-time')
            return False
        history=[s for s in self.history if 0<=now-s[0]<=self.PRE_HISTORY_S]
        self.history.clear()
        self.samples.clear()
        self.reference = None
        self.last_video = None
        self.resume_at = None
        self.state='idle'
        if (len(history)<self.PRE_MIN_SAMPLES or
                now-history[-1][0]>self.PRE_MAX_AGE_S or
                history[-1][0]-history[0][0]<self.PRE_MIN_SPAN_S):
            self.last_reason='insufficient-pre-pause-evidence'
            return False
        phases=[s[3] for s in history]
        center=median(phases)
        if max(abs(x-center) for x in phases) > self.MAX_PHASE_SPREAD_S:
            self.last_reason='unstable-pre-pause-phase'
            return False
        self.reference=center
        self.last_video=history[-1][1]
        self.state='paused'
        self.last_reason='anchored'
        return True

    def on_seek(self, video_seconds):
        if self.state=='paused':
            if (not self._reasonable((video_seconds,)) or self.last_video is None or
                    abs(video_seconds-self.last_video)>self.NEARBY_SEEK_S):
                self.reset('nonlocal-seek')
        elif self.state=='collecting':
            self.reset('seek-during-recovery')

    def on_resume(self, now):
        if self.state!='paused' or not self._reasonable((now,)):
            return False
        self.state='collecting'
        self.resume_at=now
        self.samples.clear()
        self.last_reason='collecting'
        return True

    @property
    def collecting(self):
        return self.state=='collecting'

    def observe(self, *, now, video, audio, phase, trusted, playing):
        if not self._reasonable((now, video, audio, phase)):
            if self.collecting:self.reset('nonfinite-recovery-sample')
            return None
        if not trusted or not playing:
            if self.collecting and (self.resume_at is not None and now-self.resume_at>self.POST_MAX_S):
                self.reset('recovery-timed-out')
            return None
        if self.collecting:
            elapsed=now-self.resume_at
            if elapsed<0 or elapsed>self.POST_MAX_S:
                self.reset('recovery-timed-out')
                return None
            if self.samples:
                prev=self.samples[-1]
                dt=now-prev[0]
                if dt<=0:
                    self.reset('time-reversed')
                    return None
                if dt < .22:
                    return None
                if (dt>self.POST_MAX_GAP_S or video<prev[1] or audio<prev[2] or
                        abs((video-prev[1])-dt)>.26 or
                        abs((audio-prev[2])-dt)>.26):
                    self.reset('post-resume-discontinuity')
                    return None
            self.samples.append((now,video,audio,phase))
            if (len(self.samples)<self.POST_MIN_SAMPLES or
                    now-self.samples[0][0]<self.POST_MIN_SPAN_S):
                return None
            phases=[x[3] for x in self.samples]
            center=median(phases)
            if max(abs(x-center) for x in phases)>self.MAX_PHASE_SPREAD_S:
                self.reset('unstable-post-resume-phase')
                return None
            delta=self.reference-center
            if abs(delta)<self.CHANGE_DEADBAND_S:
                self.reset('phase-preserved')
                return None
            if abs(delta)>self.MAX_CORRECTION_S:
                self.reset('correction-exceeds-limit')
                return None
            outcome=PauseCorrection(delta, self.reference, center, len(phases))
            self.reset('bounded-relative-correction')
            return outcome
        if self.state=='idle':
            if self.history and now-self.history[-1][0]>2.0:
                self.history.clear()
            if self.history and (video<self.history[-1][1] or audio<self.history[-1][2]):
                self.history.clear()
            self.history.append((now,video,audio,phase))
        return None
