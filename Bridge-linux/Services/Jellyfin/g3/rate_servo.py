"""Mac-local rate servo, 2% maximum, three independently verified pulses.

A fully valid signed cross-clock video observation is required each time;
the caller validates timestamp age/uncertainty. No network-controlled speed
parameter is ever accepted. Uses the raw current phase (not the median used
to decide AutoSync's 100ms seek) to measure effects during 2% playback.
"""
from dataclasses import dataclass
import math

@dataclass(frozen=True)
class RateAction:
    rate: float
    reason: str
    phase_ms: int

class RateServo:
    MAX_PULSES=3
    RATE_DELTA=0.02
    PULSE_S=14.0
    SETTLE_S=2.0
    MAX_PHASE=0.90
    # Network/video snapshots sometimes exceed the strict 200ms age gate.
    # Ignore a brief missed observation, but never run >1.75s blindly.
    # At 2% maximum this is at most 35ms of unobserved drift.
    MAX_BLIND_S=1.75

    def __init__(self):
        self.reset()

    def reset(self):
        self.state="idle"
        self.rate=1.0
        self.begin=0.0
        self.reference=0.0
        self.direction=0
        self.pulses=0
        self.prev_phase=None
        self.prev_t=None
        self.fail_count=0
        self.recoverable=False
        self.recovery_count=0
        self.recovery_last=0.0
        self.recovery_since=0.0

    @property
    def active(self):
        return self.state=="running"
    @property
    def completed(self):
        return self.state=="complete"
    @property
    def suspended(self):
        return self.state=="suspended"

    def _result(self, rate, reason, phase):
        self.rate=rate
        return RateAction(rate,reason,round(1000*phase))

    def _fail(self, phase, why):
        self.state="suspended"
        self.recoverable=(why.startswith("untrusted-") or
                          why=="missing-trusted-sample")
        self.recovery_count=0
        self.recovery_last=0.0
        self.recovery_since=self.prev_t or self.begin
        return self._result(1.0,why,phase)

    def _begin(self, phase, now):
        self.state="running"
        self.pulses+=1
        self.begin=now
        self.reference=phase
        self.direction=(1 if phase<0 else -1)
        self.prev_phase=phase
        self.prev_t=now
        self.fail_count=0
        return self._result(1.02 if phase<0 else 0.98,"start-pulse%d"%self.pulses,phase)

    def _skip_unreliable_sample(self, now, why):
        if self.state=="suspended":
            self.recovery_count=0
            self.recovery_last=0.0
        # A SINGLE late/duplicate transport sample is not evidence that the
        # ongoing 2% bounded correction failed. Never use its phase as data.
        # Keep the existing rate only while a recent trusted sample still
        # bounds the pulse; immediately return to 1x if the signal is lost.
        if self.state in ("running","settling"):
            age=now-self.prev_t if self.prev_t is not None else float("inf")
            if 0 <= age <= self.MAX_BLIND_S:
                value=self.rate if self.state=="running" else 1.0
                return self._result(value,"skip-"+why,0.0)
            return self._fail(0.0,"missing-trusted-sample")
        # Before a pulse starts, a transient invalid transport sample must
        # not suspend alignment for the lifetime of the playback session.
        if self.state=="idle":
            return self._result(1.0,"hold-"+why,0.0)
        return self._result(1.0,self.state,0.0)

    def update(self, decision, now, phase_seconds=None):
        if not math.isfinite(now):
            return self._fail(0.0,"invalid-clock")
        phase=(decision.phase_seconds if phase_seconds is None else phase_seconds)
        if (not isinstance(phase,(int,float)) or not math.isfinite(phase)
            or abs(phase)>1.5):
            return self._skip_unreliable_sample(now,"invalid-phase")
        reason=decision.reason
        # Only observations that the standard time-sync code judged
        # non-stale and coherent can drive motor output.
        trusted=reason in ("bounded","deadband","warming-up",
                           "cooldown","jitter")
        if not trusted:
            # Samples that are merely duplicated or too late are skipped.
            # Discontinuities, pauses and stalled/rate-mismatched playback
            # still halt a running burst immediately (fail closed).
            if reason in ("duplicate","stale-sample"):
                return self._skip_unreliable_sample(now,reason)
            if self.state in ("running","settling"):
                return self._fail(phase,"untrusted-"+reason)
            return self._result(1.0,"hold-"+reason,phase)
        if self.state=="suspended" and self.recoverable:
            # A single A5 main-thread stall or stale telemetry must not
            # disable A/V correction for the remaining feature-length movie.
            # Re-arm ONLY after >=6 bounded, coherent signed video/audio
            # observations spanning >=3 seconds, and only within the three
            # 2-percent correction pulses already allowed by the servo.
            stable=(trusted and decision.action=="seek" and
                    .085<abs(phase)<=self.MAX_PHASE and
                    self.pulses<self.MAX_PULSES and
                    now>=self.recovery_since+3.0)
            if stable:
                if self.recovery_last and not .35<=now-self.recovery_last<=1.5:
                    self.recovery_count=0
                self.recovery_count+=1
                self.recovery_last=now
                if self.recovery_count>=6:
                    self.state="idle"
                    self.recoverable=False
                    self.recovery_count=0
                    return self._begin(phase,now)
            else:
                self.recovery_count=0
                self.recovery_last=0.0
        if self.state in ("complete","suspended"):
            return self._result(1.0,self.state,phase)
        if self.state=="idle":
            if decision.action!="seek" or not .065<abs(phase)<=self.MAX_PHASE:
                return self._result(1.0,"warming-up",phase)
            return self._begin(phase,now)

        if self.state=="running":
            elapsed=now-self.begin
            if elapsed<0 or (self.prev_t is not None and now-self.prev_t>2.5):
                return self._fail(phase,"missing-heartbeat")
            if abs(phase)<.035 or phase*self.reference<=0:
                self.state="complete"
                return self._result(1.0,"aligned",phase)
            if elapsed>=self.PULSE_S:
                self.state="settling"
                self.begin=now
                return self._result(1.0,"pulse%d-finished"%self.pulses,phase)
            if self.prev_phase is not None and now-self.prev_t>=.45:
                movement=(phase-self.prev_phase)*self.direction
                self.fail_count=self.fail_count+1 if movement<.005 else 0
                if self.fail_count>=3:
                    return self._fail(phase,"rate-not-effective")
                self.prev_phase=phase
                self.prev_t=now
            return self._result(self.rate,"adjusting",phase)

        if self.state=="settling":
            if now-self.begin<0:
                return self._fail(phase,"clock-reversed")
            if now-self.begin<self.SETTLE_S:
                return self._result(1.0,"settling",phase)
            improvement=(phase-self.reference)*self.direction
            # Re-observe the effect after returning to 1x, and refuse to
            # start a second burst if the first did not persist.
            if improvement<.09:
                return self._fail(phase,"no-persistent-response")
            if abs(phase)<=.045:
                self.state="complete"
                return self._result(1.0,"aligned",phase)
            if phase*self.reference<=0:
                self.state="complete"
                return self._result(1.0,"crossed-target",phase)
            if self.pulses>=self.MAX_PULSES:
                return self._fail(phase,"session-burst-budget")
            if abs(phase)>self.MAX_PHASE:
                return self._fail(phase,"phase-out-of-range")
            return self._begin(phase,now)

        return self._fail(phase,"invalid-state")
