"""Linux Jellyfin audio sink: same dispatch interface as NativeAudioSink,
backed by ffplay. prepare loads paused, commit starts at offset."""
import os, shutil, signal, subprocess, time

class NativeAudioError(RuntimeError):
    pass

class LinuxAudioSink:
    def __init__(self, library=None, *, output_uid=None):
        if not shutil.which("ffplay"):
            raise NativeAudioError("ffplay missing; install ffmpeg")
        self.proc = None; self.path = None; self.base = 0.0
        self.started = 0.0; self.playing = False; self._has_session = False
        self.volume = os.environ.get("ATV3_AUDIO_VOLUME", "50")

    def _spawn(self, position):
        self._kill()
        cmd = ["ffplay", "-nodisp", "-autoexit", "-loglevel", "error",
               "-volume", self.volume]
        if position > 0:
            cmd += ["-ss", str(position)]
        cmd.append(str(self.path))
        self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.base = position; self.started = time.monotonic()

    def _kill(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate(); self.proc.wait(timeout=2)
            except Exception:
                try: self.proc.kill()
                except Exception: pass
        self.proc = None

    def _position(self):
        if self.playing and self.proc and self.proc.poll() is None:
            return self.base + (time.monotonic() - self.started)
        return self.base

    def dispatch(self, action, event):
        kind = action.kind
        if kind == "prepare":
            if not action.path or action.seconds is None:
                raise NativeAudioError("missing previously validated local cache")
            self.path = action.path
            if hasattr(signal, "SIGSTOP"):
                self._spawn(action.seconds)
                self.proc.send_signal(signal.SIGSTOP)
            else:
                self._kill(); self.base = action.seconds or 0
            self.playing = False; self._has_session = True
        elif kind == "commit":
            if not self.proc or self.proc.poll() is not None:
                self._spawn(action.seconds or 0)
            elif hasattr(signal, "SIGCONT"):
                self.proc.send_signal(signal.SIGCONT)
            self.base = action.seconds or self.base
            self.started = time.monotonic()
            self.playing = not event.get("paused")
            if event.get("paused") and hasattr(signal, "SIGSTOP"):
                self.proc.send_signal(signal.SIGSTOP)
            elif event.get("paused"):
                self._kill()  # Windows: respawn on resume
        elif kind == "pause":
            self.base = self._position()
            if self.proc and self.proc.poll() is None and hasattr(signal, "SIGSTOP"):
                self.proc.send_signal(signal.SIGSTOP)
            elif self.proc:
                self._kill()
            self.playing = False
        elif kind == "resume":
            if not self.proc or self.proc.poll() is not None:
                self._spawn(self.base)
            elif hasattr(signal, "SIGCONT"):
                self.proc.send_signal(signal.SIGCONT)
            self.started = time.monotonic(); self.playing = True
        elif kind == "seek":
            was = self.playing
            self._spawn(action.seconds or 0)
            if not was and hasattr(signal, "SIGSTOP"):
                self.proc.send_signal(signal.SIGSTOP)
            elif not was:
                self._kill()  # Windows: respawn on resume, stay silent paused
                self.base = action.seconds or 0
        elif kind == "observe":
            if not self._has_session:
                raise NativeAudioError("no session")
            pos = self._position()
            return {"audio_seconds": pos, "device_seconds": time.monotonic(),
                    "video_seconds": action.seconds,
                    "drift_seconds": pos - action.seconds}
        elif kind == "stop":
            self.stop()
        elif kind in ("ignored", "cache-miss", "none"):
            return
        else:
            raise NativeAudioError("unsupported action")

    def stop(self):
        self._kill(); self.playing = False; self._has_session = False

    def tick(self):
        stopped = bool(self._has_session and (not self.proc or self.proc.poll() is not None))
        if stopped:
            self._has_session = False; self.playing = False
        return stopped

    def playing(self):
        return bool(self.playing and self.proc and self.proc.poll() is None)
