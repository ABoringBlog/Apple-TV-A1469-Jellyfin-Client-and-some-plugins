"""Earlier startup rejoin, based only on fresh signed clock samples.

Compared with the earlier V2 gate, a brief missing/stale observation does not erase previous fresh evidence.
It never uses an untrusted sample in the correction estimate.
"""
from collections import deque
from statistics import median
import math

class StartupRejoin:
    MIN_SAMPLES=7
    MIN_SPAN=2.0
    MAX_TRUSTED_GAP=1.4
    MAX_TOTAL_WINDOW=6.0

    def __init__(self):
        self.used=False
        self.last_rejoin_phase=None
        self.samples=deque(maxlen=12)

    def reset(self, *, full=False):
        self.samples.clear()
        if full:
            self.used=False
            self.last_rejoin_phase=None

    def observe(self,now,video_now,audio_now,bias,*,trusted,playing):
        if self.used:return None
        vals=(now,video_now,audio_now,bias)
        if (not playing or any(type(x) not in (int,float) or not math.isfinite(x) for x in vals)):
            self.samples.clear();return None
        if not trusted:
            # Skip an untrusted sample; never treat it as valid evidence.
            # Clear evidence once the last signed, fresh observation is too old.
            if self.samples and (now < self.samples[-1][0] or now-self.samples[-1][0]>self.MAX_TRUSTED_GAP):
                self.samples.clear()
            return None
        if video_now<2 or audio_now<1:
            self.samples.clear();return None
        phase=audio_now-video_now-bias
        if not (-1.45<=phase<=-.55):
            self.samples.clear();return None
        if self.samples:
            then,v,a,_=self.samples[-1]
            elapsed=now-then
            if elapsed<.22 and elapsed>=0:return None
            if (elapsed<0 or elapsed>self.MAX_TRUSTED_GAP or
                video_now<v or audio_now<a or
                abs((video_now-v)-elapsed)>.28 or
                abs((audio_now-a)-elapsed)>.28):
                self.samples.clear()
        self.samples.append((now,video_now,audio_now,phase))
        if len(self.samples)<self.MIN_SAMPLES or now-self.samples[0][0]<self.MIN_SPAN:
            return None
        if now-self.samples[0][0]>self.MAX_TOTAL_WINDOW:
            self.samples.clear();return None
        phases=[x[3] for x in self.samples]
        center=median(phases)
        if max(abs(p-center) for p in phases)>.17:
            self.samples.clear();return None
        self.used=True
        self.last_rejoin_phase=center
        return video_now+bias
