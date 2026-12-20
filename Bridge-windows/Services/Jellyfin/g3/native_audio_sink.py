"""Explicitly loaded in-process Swift AVAudioPlayer adapter (NO auto-run).

The g3 HTTP dry-run remains default. Only explicit dependency injection with
this adapter can reach audio. One Python process loads one Swift dynamic library
and owns a SINGLE AVAudioPlayer. No ffplay, shell, Apple TV, or NAS access.
"""
from __future__ import annotations
import ctypes
import math
import os
import time
from pathlib import Path

from control_protocol import Action

class NativeAudioError(RuntimeError):
    pass


class NativeAudioSink:
    def __new__(cls, library=None, *, output_uid=None):
        import os, sys
        if os.environ.get("ATV3_AUDIO_SINK") == "ffplay" or library is None or str(library).endswith((".so", "ffplay")):
            sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "linux"))
            from jellyfin_audio_sink import LinuxAudioSink
            return LinuxAudioSink(library, output_uid=output_uid)
        return super().__new__(cls)
    def __init__(self, library: Path, *, output_uid=None):
        if not isinstance(library, Path) or not library.is_absolute() or (
                library.suffix != ".dylib" or library.is_symlink()
                or not library.is_file()):
            raise ValueError("explicit absolute local Swift dylib required")
        self._v3_telemetry = None
        if os.environ.get("ATV3_V3_TELEMETRY", "off") == "on":
            try:
                from passive_telemetry import PassiveTelemetry
                self._v3_telemetry = PassiveTelemetry(
                    Path(os.environ.get("ATV3_BRIDGE_LOG_DIR", str(Path.home()/"Library/Logs")))/"ATV3V3-ClockSamples-local.jsonl")
            except Exception:
                self._v3_telemetry = None
        self._native = ctypes.CDLL(str(library))
        def configure(name, argtypes, result=ctypes.c_int32):
            method = getattr(self._native, name)
            method.argtypes = argtypes
            method.restype = result
            return method
        string = ctypes.c_char_p
        number = ctypes.c_int64
        real = ctypes.c_double
        self._version = configure("atv3_v2_bridge_version", [])
        self._start = configure("atv3_v2_start",
                                [string,string,real,number,ctypes.c_float])
        self._commit = configure("atv3_v2_commit", [string,real,number,ctypes.c_int32])
        self._pause = configure("atv3_v2_pause", [string,number])
        self._resume = configure("atv3_v2_resume", [string,number])
        self._seek = configure("atv3_v2_seek", [string,real,number])
        self._hard_reanchor = configure("atv3_v2_reanchor", [string,real,number])
        self._heartbeat = configure("atv3_v2_heartbeat", [string,real,number])
        self._stop = configure("atv3_v2_stop", [])
        self._playing = configure("atv3_v2_playing", [])
        self._active = configure("atv3_v2_active", [])
        self._position = configure("atv3_v2_position", [], real)
        self._device_time = configure("atv3_v2_device_time", [], real)
        self._has_session = False
        self._auto = None
        self._auto_apply = False
        self._rate_servo = None
        self._rate_current = 1.0
        # Physical A6000 evidence: ±2% logical rate servo can move a
        # successfully rejoined soundtrack ~200 ms within 10 seconds.
        # Keep initial startup rate calibration; once user pause/trickplay
        # occurs, use signed bounded rejoin only until the next fresh stream.
        self._post_discontinuity_rate_lock = False
        self._seen_running_since_commit = False
        # A prepare/paused commit must be followed by the FIRST video join
        # (signed seek, then resume). Never classify that initial join as
        # user trickplay. Camera C0004/5 showed audio ~20–44ms EARLY before
        # any user pause. Apply a bounded, STARTUP-ONLY -30ms acoustic trim;
        # original +235ms physical offset is restored on user transport events.
        self._startup_join_complete = False
        self._initial_join_seek_seen = False
        self._startup_fine_active = False
        self._startup_trim_seconds = 0.030
        self._recovery_bias = None
        # Observer-only internal diagnostics. No new audio commands and no
        # change to the signed /v2/control protocol.
        self._seek_probe = None
        self._rejoin_probe = None
        from startup_rejoin import StartupRejoin
        from pause_resume_anchor import PauseResumeAnchor
        self._startup_rejoin=StartupRejoin()
        self._pause_rejoin=PauseResumeAnchor()
        from discontinuity_rejoin import DiscontinuityRejoin
        self._discontinuity=DiscontinuityRejoin()
        # One-shot passive effectiveness check after a guarded seek.
        self._post_pause_verify=None
        # After restoring pre-pause phase, subsequent rate control must
        # preserve that *relative* reference, not undo it toward logical zero.
        self._rate_phase_reference=None
        mode=os.environ.get("ATV3_V2_AUTO_SYNC","off")
        if mode not in ("off","observe","1","aggressive","rate"):
            raise NativeAudioError("invalid autosync mode")
        # Observe mode must never modify actual PCM. Historically its
        # rejoin helper could seek ~0.7s despite auto_apply=False. Production
        # can explicitly make it diagnostic-only while keeping clock samples.
        self._disable_rejoin = os.environ.get("ATV3_V2_PASSIVE_PCM","off")=="on"
        # Only when explicitly enabled: ONE trusted PCM timeline seek during
        # first playback startup. No post-pause corrections or rate control.
        self._pcm_once_enabled = os.environ.get("ATV3_V2_PCM_ONESHOT","off")=="on"
        self._pcm_once_armed = self._pcm_once_enabled
        self._pcm_once_attempted = False
        self._pcm_once_verify = None
        self._auto_apply = mode in ("1","aggressive")
        if mode in ("observe","1","aggressive","rate"):
            from auto_sync import AutoSync
            value=os.environ.get("ATV3_V2_PHYSICAL_BIAS_MS","0")
            try: bias=float(value) / 1000.0
            except (TypeError,ValueError): raise NativeAudioError("invalid physical bias")
            self._auto = AutoSync(bias_seconds=bias,aggressive=mode in ("aggressive","rate"))
            self._recovery_bias=bias
            if mode == "rate":
                from rate_servo import RateServo
                self._rate_servo = RateServo()
                # Different symbol, same native protocol-version 3. Never
                # invoke unless the operator explicitly chose rate mode.
                self._set_rate = configure("atv3_v2_set_rate",
                                           [string,ctypes.c_float])
        self._watchdog = configure("atv3_v2_watchdog", [])
        if output_uid is not None:
            output = configure("atv3_v2_output_device", [string])
            if not isinstance(output_uid, str) or output(output_uid.encode("utf-8")) != 0:
                raise NativeAudioError("explicit physical output device rejected")
        if self._version() != 3:
            raise NativeAudioError("native bridge protocol version mismatch")
        if self._playing() or self._active():
            raise NativeAudioError("unexpected active audio player at startup")

    def dispatch(self, action: Action, event: dict):
        kind = action.kind
        if kind == "prepare":
            self._pcm_once_armed=getattr(self,"_pcm_once_enabled",False)
            self._pcm_once_attempted=False
            self._pcm_once_verify=None
        elif kind == "stop":
            self._pcm_once_armed=False
            self._pcm_once_verify=None
        elif kind in ("seek","pause") and self._startup_join_complete:
            # User control wins. Never perform an unexpected later auto-seek.
            self._pcm_once_armed=False
        rate_before_transition=self._rate_current
        if kind in ("prepare","commit","stop"):
            self._post_discontinuity_rate_lock=False
            self._seen_running_since_commit=False
            self._startup_join_complete=False
            self._initial_join_seek_seen=False
            self._startup_fine_active=False
            if self._auto is not None and self._recovery_bias is not None:
                self._auto.bias=(self._recovery_bias-self._startup_trim_seconds
                                 if kind!="stop" else self._recovery_bias)
        elif self._startup_join_complete and kind in ("pause","seek"):
            if not self._post_discontinuity_rate_lock:
                print('POST_DISCONTINUITY_RATE_LOCK_ENGAGED',flush=True)
            self._post_discontinuity_rate_lock=True
            self._startup_fine_active=False
            if self._auto is not None and self._recovery_bias is not None:
                self._auto.bias=self._recovery_bias
        session = event["session"].encode("ascii")
        seq = event["seq"]
        code = 0
        if self._auto is not None and kind in ("prepare","commit","pause","resume","seek","stop"):
            self._auto.reset(full=kind in ("prepare","stop"))
            self._seek_probe = None
            self._rejoin_probe = None
        if kind in ("prepare","stop","commit"):
            self._pause_rejoin.reset('session-transition')
            self._discontinuity.reset('session-transition')
        if kind in ("prepare","commit","pause","seek","stop"):
            self._rate_phase_reference=None
        if kind in ("prepare","stop","commit","pause","resume","seek"):
            self._post_pause_verify=None
        if kind in ("prepare","stop"):
            self._startup_rejoin.reset(full=True)
        elif kind in ("pause","resume","seek"):
            self._startup_rejoin.reset()
        if getattr(self,"_rate_servo",None) is not None and kind in (
              "prepare","commit","pause","resume","seek","stop"):
            # Native MacAudioPlayerV2 explicitly sets rate=1 on stop/pause/
            # seek. The servo must never cross a signed session transition.
            self._rate_servo.reset()
            self._rate_current = 1.0
        if kind == "prepare":
            if not action.path or action.seconds is None:
                raise NativeAudioError("missing previously validated local cache")
            code = self._start(session, str(action.path).encode("utf-8"),
                               action.seconds, seq, 0.50)
        elif kind == "commit":
            code = self._commit(session, action.seconds, seq, int(event["paused"]))
        elif kind == "pause":
            code = self._pause(session, seq)
            if code == 0 and self._startup_join_complete:
                # Only a PAUSE after first video rejoin is a playback
                # discontinuity; initial buffering is still startup.
                # A signed PAUSE arms cross-clock rejoin, regardless of the
                # prior rate servo phase. Never assume a stored logical phase
                # equals physically delivered sound after native trickplay.
                self._pause_rejoin.reset('superseded-by-discontinuity-rejoin')
                # Reset startup-only larger correction limits before any
                # user pause or trickplay; post-pause remains <=950ms.
                from discontinuity_rejoin import DiscontinuityRejoin
                self._discontinuity=DiscontinuityRejoin()
                self._discontinuity.paused()
                print('DISCONTINUITY_REJOIN_ARMED',flush=True)
        elif kind == "resume":
            code = self._resume(session, seq)
            if code == 0 and not self._startup_join_complete:
                # ATV actually released native video AFTER a paused commit.
                # Unify first play and post-pause with exactly the same
                # signed phase gather -> bounded seek -> verification loop.
                self._startup_join_complete=True
                self._startup_fine_active=True
                from discontinuity_rejoin import DiscontinuityRejoin
                self._discontinuity=DiscontinuityRejoin(startup=True)
                self._discontinuity.paused()
                if not self._discontinuity.resumed(time.monotonic()):
                    raise NativeAudioError('initial join rejoin arm failed')
                print('INITIAL_JOIN_EXTENDED_BOUNDED_REJOIN_ARMED',flush=True)
            elif code == 0 and self._discontinuity.resumed(time.monotonic()):
                print('DISCONTINUITY_REJOIN_COLLECTING',flush=True)
        elif kind == "seek":
            if not self._startup_join_complete:
                # A genuine signed startup transport seek: preserve
                # the 30ms optical/acoustic trim with no new control type.
                # Near t=0 clamp rather than sending negative native time.
                adjusted=max(0.0,action.seconds-self._startup_trim_seconds)
                code=self._seek(session,adjusted,seq)
                if code==0:
                    self._initial_join_seek_seen=True
                    print('INITIAL_JOIN_SIGNED_SEEK_TRIM_MS=30',flush=True)
            else:
                code=self._seek(session,action.seconds,seq)
            if code == 0:
                self._pause_rejoin.on_seek(action.seconds)
                self._discontinuity.seek()
        elif kind == "observe":
            decision = None
            before_seek = None
            after_seek = None
            requested_seek = None
            timing = ("sample_us","offset_us","uncertainty_us")
            if self._auto is not None and all(k in event for k in timing):
                captured=time.monotonic()
                pos=self._position()
                playing=bool(self._playing())
                if playing:self._seen_running_since_commit=True
                if self._v3_telemetry is not None:
                    # Diagnostic-only: telemetry must never break native playback.
                    try:
                        self._v3_telemetry.submit(
                            mac_capture_s=captured,video_seconds=action.seconds,
                            audio_seconds=pos,atv_capture_us=event["sample_us"],
                            offset_us=event["offset_us"],
                            uncertainty_us=event["uncertainty_us"],
                            native_playing=playing)
                    except Exception:
                        pass
                # Logical sync can run only when the native session is active.
                # The signed packet's sender clock estimate is independently bounded.
                decision=self._auto.observe(video_seconds=action.seconds,
                    atv_capture_us=event["sample_us"],offset_us=event["offset_us"],
                    uncertainty_us=event["uncertainty_us"],
                    audio_seconds=pos,mac_now=captured,playing=playing)
                self._observe_seek_probe(now=captured,audio_seconds=pos,
                    video_seconds=action.seconds,decision=decision)
                self._observe_rejoin_probe(captured, decision)
                recovery=None
                sample_sec=(event["sample_us"]+event["offset_us"])/1.e6
                age=captured-sample_sec
                clock_trusted=(0<=event["uncertainty_us"]<=40000 and
                               -event["uncertainty_us"]/1.e6<=age<=.200)
                if self._discontinuity.active and not getattr(self,"_disable_rejoin",False):
                    phase_now=pos-action.seconds-max(0.0,age)-self._auto.bias
                    old_state=self._discontinuity.state
                    adjustment=self._discontinuity.observe(
                        now=captured,video=action.seconds+max(0.0,age),
                        audio=pos,phase=phase_now,
                        trusted=clock_trusted,playing=playing)
                    if adjustment is not None:
                        target=pos+adjustment.seconds
                        if 0.0<=target<1_000_000.0:
                            before_seek=pos;requested_seek=target
                            # First-start already calibrated by the native
                            # initial seek; all later corrections MUST flush
                            # compressed decoder buffers before measuring
                            # actual post-seek effectiveness.
                            hard_seek=(not self._startup_fine_active)
                            code=(self._hard_reanchor(session,target,seq)
                                  if hard_seek else self._seek(session,target,seq))
                            after_seek=self._position() if code==0 else pos
                            accepted=self._discontinuity.applied(
                                captured,actual_shift=after_seek-pos,
                                success=(code==0))
                            if code==0 and accepted:
                                if self._startup_fine_active:
                                    # C0007 physical recording: initial +10ms
                                    # later moved to -101ms while 1.02x rate
                                    # pulse continued after startup correction.
                                    # Lock rate as soon as an authenticated
                                    # initial seek succeeds, even when the
                                    # phase-only verification later exhausts
                                    # its one-shot startup budget.
                                    self._post_discontinuity_rate_lock=True
                                    print('INITIAL_JOIN_NATIVE_SEEK_RATE_LOCK',flush=True)
                                self._auto.reset(full=True)
                                self._rate_servo.reset() if self._rate_servo is not None else None
                                self._rate_phase_reference=None
                                print('DISCONTINUITY_REJOIN_SEEK_ATTEMPT=%d DELTA_MS=%d'%(
                                    adjustment.attempt,round(adjustment.seconds*1000)),flush=True)
                            elif code != 0:
                                # The hard reanchor can have stopped the native
                                # player on decoder failure. Never claim that
                                # a heartbeat makes failed hardware playback
                                # healthy; report the failure to the sender.
                                requested_seek=None
                                if hard_seek:
                                    print('DISCONTINUITY_HARD_REANCHOR_FAILED code=%d'%code,flush=True)
                                    raise NativeAudioError('hard reanchor failed')
                                code=self._heartbeat(session,action.seconds,seq)
                                print('DISCONTINUITY_REJOIN_NATIVE_SEEK_REJECTED',flush=True)
                            else:
                                print('DISCONTINUITY_REJOIN_NATIVE_SEEK_NOT_APPLIED',flush=True)
                        else:
                            self._discontinuity.reset('unsafe-target')
                            print('DISCONTINUITY_REJOIN_UNSAFE_TARGET',flush=True)
                    if old_state in ('gather','verify') and self._discontinuity.state in ('done','failed'):
                        print('DISCONTINUITY_REJOIN_RESULT='+self._discontinuity.result,flush=True)
                        if self._startup_fine_active:
                            self._startup_fine_active=False
                            if self._discontinuity.state=='done':
                                # After an actually VERIFIED initial join,
                                # do not let a 14s ±2% servo pulse undo the
                                # correction. Same rule as post-pause recovery.
                                self._post_discontinuity_rate_lock=True
                                print('INITIAL_JOIN_VERIFIED_RATE_LOCK_ENGAGED',flush=True)
                            else:
                                # Large/unverifiable first-start deficits may
                                # still use the existing bounded startup
                                # rejoin and conservative rate fallback.
                                print('INITIAL_JOIN_FINE_FALLBACK='+self._discontinuity.result,flush=True)
                if self._pause_rejoin is not None and not self._discontinuity.active:
                    phase_now=pos-action.seconds-max(0.0,age)-self._auto.bias
                    trusted=(0<=event["uncertainty_us"]<=40000 and
                             -event["uncertainty_us"]/1.e6<=age<=.200)
                    self._check_post_pause_verify(captured,phase_now,trusted and playing)
                    recovery=self._pause_rejoin.observe(
                        now=captured,video=action.seconds+max(0.0,age),
                        audio=pos,phase=phase_now,trusted=trusted,playing=playing)
                # Confirm the effect using fresh observations, never apply
                # repeated seeks if the once-only correction was ineffective.
                probe=getattr(self,"_pcm_once_verify",None)
                if probe is not None and captured-probe["at"]>=2.0 and clock_trusted and playing and decision:
                    before=probe["before"]
                    post=decision.phase_seconds
                    status="IMPROVED" if abs(post)+.12<abs(before) else "NOT_CONFIRMED"
                    print("PCM_ONESHOT_VERIFY %s before_ms=%d after_ms=%d"%(
                        status,round(before*1000),round(post*1000)),flush=True)
                    self._pcm_once_verify=None
                if requested_seek is not None:
                    # The signed synchronization packet has already consumed
                    # its native sequence in the guarded rejoin. Never send a
                    # second heartbeat or seek with the same sequence.
                    pass
                elif (getattr(self,"_pcm_once_armed",False) and
                      self._startup_join_complete and self._seen_running_since_commit and
                      self._rate_servo is None and not self._auto_apply and
                      clock_trusted and playing and decision.action=="seek" and
                      decision.reason=="bounded" and .25<=abs(decision.phase_seconds)<=.85 and
                      1.0<action.seconds):
                    # One trusted startup correction only: AVAudioPlayerNode
                    # atomically flushes queued PCM on its currentTime setter.
                    # No repeated seeks, even if physical A/V verification fails.
                    self._pcm_once_armed=False
                    self._pcm_once_attempted=True
                    correction=-decision.phase_seconds
                    target=pos+correction
                    if 0.0<target<1_000_000.0:
                        before_seek=pos
                        code=self._seek(session,target,seq)
                        if code==0:
                            requested_seek=target
                            after_seek=self._position()
                            self._pcm_once_verify={"at":captured,"before":decision.phase_seconds}
                            self._auto.reset(full=True)
                            print("PCM_ONESHOT_STARTUP_SEEK delta_ms=%d actual_ms=%d"%(
                                round(correction*1000),round((after_seek-pos)*1000)),flush=True)
                        else:
                            print("PCM_ONESHOT_NATIVE_REJECTED",flush=True)
                            code=self._heartbeat(session,action.seconds,seq)
                    else:
                        print("PCM_ONESHOT_UNSAFE_TARGET",flush=True)
                        code=self._heartbeat(session,action.seconds,seq)
                elif decision.action == "seek" and self._auto_apply:
                    before_seek=pos
                    requested_seek=decision.target_seconds
                    code=self._seek(session,decision.target_seconds,seq)
                    if code == 0:
                        after_seek=self._position()
                        self._auto.confirm(decision,captured)
                        self._seek_probe = {
                            "t": time.monotonic(), "before": before_seek,
                            "after": after_seek, "delta": decision.delta_seconds,
                            "base_phase": decision.phase_seconds, "count": 0,
                        }
                elif recovery is not None:
                    # A signed observe has ONE native sequence. Decide before
                    # calling heartbeat; never heartbeat and seek with the same seq.
                    target=pos+recovery.delta_seconds
                    if 0.0<target<1_000_000.0:
                        before_seek=pos
                        code=self._seek(session,target,seq)
                        if code==0:
                            requested_seek=target
                            after_seek=self._position()
                            self._rate_phase_reference=recovery.before_phase
                            self._post_pause_verify={
                                "at":captured,"before":recovery.before_phase,
                                "after":recovery.after_phase,"delta":recovery.delta_seconds,
                                "samples":[]}
                            self._auto.reset(full=True)
                            if self._rate_servo is not None:
                                self._rate_servo.reset()
                            print("POST_PAUSE_REJOIN_APPLIED delta_ms=%d pre_phase_ms=%d post_phase_ms=%d"%(
                                  round(1000*recovery.delta_seconds),
                                  round(1000*recovery.before_phase),
                                  round(1000*recovery.after_phase)),flush=True)
                        else:
                            print("POST_PAUSE_REJOIN_SKIPPED_NATIVE_REJECTED",flush=True)
                            # A rejected native seek did not consume the sequence;
                            # keep the authenticated soundtrack alive via heartbeat.
                            code=self._heartbeat(session,action.seconds,seq)
                    else:
                        print("POST_PAUSE_REJOIN_SKIPPED_UNSAFE_TARGET",flush=True)
                        code=self._heartbeat(session,action.seconds,seq)
                elif self._discontinuity.active or self._post_discontinuity_rate_lock:
                    # A discontinuity or a VERIFIED final join owns the
                    # playback timeline. The older startup one-shot must not
                    # race an already-aligned video/audio session.
                    code=self._heartbeat(session,action.seconds,seq)
                else:
                    # A 1.1-second startup deficit cannot be repaired promptly
                    # by the ±2% rate servo. One bounded seek based on 7 fresh
                    # signed clock observations re-establishes the true media
                    # timeline without introducing a fixed A/V bias.
                    sample_sec=(event["sample_us"]+event["offset_us"])/1.e6
                    age=captured-sample_sec
                    trusted=(0<=event["uncertainty_us"]<=40000 and
                             -event["uncertainty_us"]/1.e6<=age<=.200)
                    target=self._startup_rejoin.observe(
                        captured,action.seconds+max(0.0,age),pos,
                        self._auto.bias,trusted=trusted,playing=playing)
                    if target is not None and self._rate_servo is not None:
                        before_seek=pos;requested_seek=target
                        code=self._seek(session,target,seq)
                        if code==0:
                            after_seek=self._position()
                            self._auto.reset(full=True)
                            self._rejoin_probe = {"at": captured, "baseline": self._startup_rejoin.last_rejoin_phase, "samples": []}
                            self._rate_servo.reset()
                            if abs(self._rate_current-1.)>1.e-5:
                                self._set_rate(session,1.)
                                self._rate_current=1.
                            print("STARTUP_SYNC_REJOIN_APPLIED delta_ms=%d"%round(1000*(target-pos)),flush=True)
                        else:
                            raise NativeAudioError("bounded startup rejoin rejected")
                    else:
                        code=self._heartbeat(session,action.seconds,seq)
                if code == 0 and getattr(self,"_rate_servo",None) is not None:
                    # Signed sample from ATV video time, translated by
                    # the measured Mac clock offset. This is the precise
                    # current-phase estimate, not AutoSync's rolling median.
                    sample_sec=(event["sample_us"]+event["offset_us"])/1.e6
                    age=captured-sample_sec
                    phase_for_rate=(pos-action.seconds-max(0,age)-self._auto.bias-
                                    (self._rate_phase_reference if self._rate_phase_reference is not None else 0.0)
                                    if -event["uncertainty_us"]/1.e6<=age<=.200
                                    else float("nan"))
                    rate_action=self._rate_servo.update(
                        decision,captured,phase_seconds=phase_for_rate) if (requested_seek is None and
                          not self._pause_rejoin.collecting and
                          not self._discontinuity.active and
                          not self._post_discontinuity_rate_lock) else None
                    if rate_action is not None and abs(rate_action.rate-self._rate_current)>1.e-5:
                        rate_code=self._set_rate(session,rate_action.rate)
                        if rate_code != 0:
                            raise NativeAudioError("bounded native rate rejected")
                        self._rate_current=rate_action.rate
                        self._safe_rate_log(rate_action,captured)
            else:
                if self._auto is not None:self._auto.reset()
                code = self._heartbeat(session,action.seconds,seq)
                if getattr(self,"_rate_servo",None) is not None:
                    if abs(self._rate_current-1.0)>1.e-5:
                        if self._set_rate(session,1.0)!=0:
                            raise NativeAudioError("rate reset rejected")
                        self._rate_current=1.0
                    self._rate_servo.reset()
        elif kind == "stop":
            code = self._stop()
        elif kind in ("ignored","cache-miss","none"):
            return
        else:
            raise NativeAudioError("unsupported action")
        if code != 0:
            raise NativeAudioError("native action rejected")
        if kind == "prepare": self._has_session = True
        if kind == "stop": self._has_session = False
        if kind == "observe":
            position = self._position()
            device_time = self._device_time()
            if position < 0 or device_time < 0:
                raise NativeAudioError("native session ended during observation")
            result={"audio_seconds": position, "device_seconds": device_time,
                    "video_seconds": action.seconds, "drift_seconds": position-action.seconds}
            if self._auto is not None:
                state=decision.action if decision else "no-timestamp"
                result["auto_sync_state"] = "would-seek" if state=="seek" and not self._auto_apply else state
                if getattr(self,"_pcm_once_attempted",False) and requested_seek is not None:
                    result["auto_sync_state"]="observe"
                result["auto_sync_phase_ms"] = int(1000*decision.phase_seconds) if decision else 0
                result["auto_sync_step_ms"] = int(1000*decision.delta_seconds) if decision and decision.action=="seek" and self._auto_apply else 0
                result["auto_sync_reason"] = decision.reason if decision else "no-timestamp"
                if getattr(self,"_rate_servo",None) is not None:
                    # Preserve the existing signed receipt schema and ATV3's
                    # known status enum. Rate control is Mac-local and is
                    # never mislabeled as a completed audio seek.
                    ra=locals().get("rate_action")
                    if ra is None:
                        result["auto_sync_state"]="hold"
                        result["auto_sync_reason"]="rate-no-timestamp"
                    else:
                        result["auto_sync_state"]=(
                            "aligned" if ra.reason in ("aligned","completed")
                            else "observe" if ra.reason in ("start","adjusting")
                            else "hold")
                        result["auto_sync_reason"]="rate-"+ra.reason
                    result["auto_sync_step_ms"]=0
                if before_seek is not None and after_seek is not None:
                    result["auto_sync_requested_seek_ms"] = int(round(1000*(requested_seek-before_seek)))
                    result["auto_sync_immediate_seek_ms"] = int(round(1000*(after_seek-before_seek)))
                # Diagnostic contains NO media IDs, session IDs, credentials,
                # filenames, pairing keys, stream URLs, or upstream metadata.
                self._safe_sync_log(result)
            return result

    def _check_post_pause_verify(self,now,phase,trusted):
        probe=self._post_pause_verify
        if probe is None:return
        dt=now-probe["at"]
        if dt<0 or dt>5.0:
            print("POST_PAUSE_REJOIN_VERIFY_UNAVAILABLE",flush=True)
            self._post_pause_verify=None
            return
        if not trusted or dt<.5 or not math.isfinite(phase):return
        probe["samples"].append(phase)
        if len(probe["samples"])<5:return
        from statistics import median
        final=median(probe["samples"][-5:])
        before=probe["before"]
        correction=probe["delta"]
        change=final-probe["after"]
        passed=(change*math.copysign(1.0,correction)>=.06 and
                abs(final-before)<=.13)
        print("POST_PAUSE_REJOIN_VERIFY_%s corrected_ms=%d residual_from_pre_ms=%d"%(
            "PASS" if passed else "FAILED",round(1000*change),
            round(1000*(final-before))),flush=True)
        self._post_pause_verify=None

    @staticmethod
    def _safe_rate_log(result,now):
        path=Path(os.environ.get("ATV3_BRIDGE_LOG_DIR", str(Path.home()/"Library/Logs")))/"ATV3V2-RateSync-local.log"
        try:
            if not path.parent.is_dir() or path.parent.is_symlink():return
            flags=os.O_WRONLY|os.O_CREAT|os.O_APPEND
            if hasattr(os,"O_NOFOLLOW"):flags |= os.O_NOFOLLOW
            fd=os.open(str(path),flags,0o600)
            with os.fdopen(fd,"a",encoding="ascii") as stream:
                stream.write("t=%.3f rate=%.4f reason=%s phase_ms=%d\n" %
                      (now,result.rate,result.reason,result.phase_ms))
        except (OSError,ValueError,TypeError):
            pass

    def _observe_rejoin_probe(self, now, decision):
        """Verify sustained phase response; one-shot rejoin never retries in session."""
        probe = self._rejoin_probe
        if probe is None:
            return
        elapsed = now - probe["at"]
        if elapsed < 0 or elapsed > 5:
            print("MIDPLAY_REJOIN_VERIFY_FAILED reason=timeout", flush=True)
            self._rejoin_probe = None
            return
        if elapsed < .5 or decision.reason in ("duplicate", "stale-sample"):
            return
        if decision.action == "hold" or not math.isfinite(decision.phase_seconds):
            return
        probe["samples"].append(decision.phase_seconds)
        if len(probe["samples"]) < 3:
            return
        from statistics import median
        after = median(probe["samples"][-3:])
        before = probe["baseline"]
        passed = before is not None and math.isfinite(before) and abs(after) < abs(before) - .35
        print("MIDPLAY_REJOIN_VERIFY_%s before_ms=%d after_ms=%d" %
              ("PASS" if passed else "FAILED", round(before * 1000) if before is not None and math.isfinite(before) else 0, round(after * 1000)), flush=True)
        self._rejoin_probe = None

    def _observe_seek_probe(self, *, now, audio_seconds, video_seconds, decision):
        """Read-only next-3-samples response diagnostics for a Mac-local seek.

        Do not mistake immediate AVAudioPlayer.currentTime assignment for an
        actual sustained phase change. This also observes live seek feedback
        without changing control requests or applying any extra seeks.
        """
        record = getattr(self,"_seek_probe",None)
        if not record:
            return
        age = now-record["t"]
        if age < 0 or age > 4:
            self._seek_probe = None
            return
        if age < 0.50:
            return
        if record["count"] >= 3:
            self._seek_probe = None
            return
        record["count"] += 1
        # Cursor-relative monotonic extrapolation (independent of ATV clocks).
        native_followthrough = audio_seconds-record["after"]-age
        cross_phase_change = decision.phase_seconds-record["base_phase"]
        self._safe_seek_probe_log({
            "dt_ms": int(round(age*1000)),
            "desired_ms": int(round(record["delta"]*1000)),
            "immediate_ms": int(round((record["after"]-record["before"])*1000)),
            "cursor_followthrough_ms": int(round(native_followthrough*1000)),
            "phase_response_ms": int(round(cross_phase_change*1000)),
            "state": decision.action,
            "reason": decision.reason,
            "sample": record["count"],
        })

    @staticmethod
    def _safe_seek_probe_log(result):
        import stat
        path=Path(os.environ.get("ATV3_BRIDGE_LOG_DIR", str(Path.home()/"Library/Logs")))/"ATV3V2-SeekFeedback-local.log"
        try:
            if not path.parent.is_dir() or path.parent.is_symlink():return
            flags=os.O_WRONLY|os.O_CREAT|os.O_APPEND
            if hasattr(os,"O_NOFOLLOW"):flags |= os.O_NOFOLLOW
            fd=os.open(str(path),flags,0o600)
            with os.fdopen(fd,"a",encoding="ascii") as stream:
                line=("sample={sample} dt_ms={dt_ms} desired_ms={desired_ms} "
                      "immediate_ms={immediate_ms} cursor_followthrough_ms={cursor_followthrough_ms} "
                      "phase_response_ms={phase_response_ms} state={state} reason={reason}\n").format(**result)
                stream.write(line)
        except (OSError,ValueError,TypeError,KeyError):
            pass

    @staticmethod
    def _safe_sync_log(result):
        import stat
        folder=Path(os.environ.get("ATV3_BRIDGE_LOG_DIR", str(Path.home()/"Library/Logs")))
        path=folder/"ATV3V2-AutoSync-local.log"
        try:
            if not folder.is_dir() or folder.is_symlink():return
            flags=os.O_WRONLY|os.O_CREAT|os.O_APPEND
            if hasattr(os,"O_NOFOLLOW"):flags |= os.O_NOFOLLOW
            fd=os.open(str(path),flags,0o600)
            with os.fdopen(fd,"a",encoding="ascii") as stream:
                line=(f"t={time.monotonic():.3f} state={result['auto_sync_state']} "
                      f"reason={result['auto_sync_reason']} "
                      f"phase_ms={result['auto_sync_phase_ms']} "
                      f"step_ms={result['auto_sync_step_ms']} "
                      f"video_s={result['video_seconds']:.3f} "
                      f"audio_s={result['audio_seconds']:.3f} "
                      f"requested_ms={result.get('auto_sync_requested_seek_ms',0)} "
                      f"immediate_ms={result.get('auto_sync_immediate_seek_ms',0)}\n")
                stream.write(line)
        except (OSError,ValueError,KeyError,TypeError):
            pass

    def stop(self):
        if self._auto is not None:self._auto.reset(full=True)
        self._has_session = False
        if self._stop() != 0:
            raise NativeAudioError("native stop failed")

    def tick(self):
        stopped = bool(self._watchdog())
        if self._has_session and not self._active(): stopped = True
        if stopped: self._has_session = False
        return stopped

    def playing(self):
        return bool(self._playing())
