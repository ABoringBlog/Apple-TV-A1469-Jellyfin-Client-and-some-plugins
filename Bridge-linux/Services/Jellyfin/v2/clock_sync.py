"""Measurement only: never seeks, starts, resumes, or assumes acoustic latency."""
from dataclasses import dataclass
import math
@dataclass(frozen=True)
class Calibration:
    server_offset_ms: float
    round_trip_ms: float
    uncertainty_ms: float

def calibrate(sent_ms,received_ms,server_reply_ms):
    if any(type(x) not in (float,int) or not math.isfinite(x) for x in (sent_ms,received_ms,server_reply_ms)):
        raise ValueError('invalid clock sample')
    rtt=received_ms-sent_ms
    if not 0<=rtt<=1000:raise ValueError('clock sample too old')
    return Calibration(server_reply_ms-(sent_ms+received_ms)/2,rtt,rtt/2)

def drift(audio_seconds,video_seconds,video_age_ms,*,paused):
    if any(type(x) not in (float,int) or not math.isfinite(x) for x in (audio_seconds,video_seconds,video_age_ms)) or not 0<=video_age_ms<=1000:
        raise ValueError('stale timeline observation')
    predicted=video_seconds+(0 if paused else video_age_ms/1000)
    return {'drift_seconds':audio_seconds-predicted,'correction_applied':False,
            'acoustic_latency_measured':False}
