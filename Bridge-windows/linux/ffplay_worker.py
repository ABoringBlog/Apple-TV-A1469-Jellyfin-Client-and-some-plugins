#!/usr/bin/env python3
"""Linux/Windows audio worker: JSON-lines protocol compatible with the Mac
MacMusicPlayer/MacRadioPlayer workers, backed by ffplay (ffmpeg).
Actions: prepare{url,session}, commit, resume, pause, seek{position},
sync{position}, stop, status. Replies one JSON object per line."""
import json, os, shutil, signal, subprocess, sys, threading, time

class Player:
    def __init__(self):
        self.proc = None
        self.session = ""
        self.url = ""
        self.ready = False
        self.playing = False
        self.paused = True
        self.base_pos = 0.0
        self.started = 0.0
        self.lock = threading.Lock()

    def _ffplay(self):
        exe = shutil.which("ffplay")
        if not exe:
            raise RuntimeError("ffplay_missing_install_ffmpeg")
        return exe

    def _spawn(self, position=0.0):
        self._kill()
        cmd = [self._ffplay(), "-nodisp", "-autoexit", "-loglevel", "error",
               "-volume", os.environ.get("ATV3_AUDIO_VOLUME", "50")]
        if position > 0:
            cmd += ["-ss", str(position)]
        cmd.append(self.url)
        self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.base_pos = position
        self.started = time.monotonic()
        self.ready = True

    def _kill(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate(); self.proc.wait(timeout=2)
            except Exception:
                try: self.proc.kill()
                except Exception: pass
        self.proc = None

    def position(self):
        if not self.proc:
            return self.base_pos
        if self.playing and not self.paused:
            return self.base_pos + (time.monotonic() - self.started)
        return self.base_pos

    def handle(self, obj):
        action = obj.get("action")
        session = obj.get("session", self.session)
        with self.lock:
            if action == "prepare":
                self.url = obj["url"]; self.session = session
                self.playing = False; self.paused = True; self.base_pos = 0.0
                if hasattr(signal, "SIGSTOP"):
                    self._spawn(0.0)
                    if self.proc and self.proc.poll() is None:
                        self.proc.send_signal(signal.SIGSTOP)
                else:
                    self._kill()  # Windows: spawn on commit/resume instead
                    self.ready = True
                return {"ok": True, "ready": True, "session": session}
            if action == "status":
                active = bool(self.proc and self.proc.poll() is None)
                # Windows paused = killed but resumable from base_pos.
                return {"ok": True, "active": active,
                        "ready": self.ready and (active or (self.paused and bool(self.url))),
                        "playing": self.playing and active, "paused": self.paused,
                        "session": self.session, "position": self.position()}
            if session != self.session:
                return {"ok": False, "error": "stale_session"}
            if action in ("commit", "resume"):
                if not self.proc or self.proc.poll() is not None:
                    self._spawn(self.base_pos)
                elif hasattr(signal, "SIGCONT"):
                    self.proc.send_signal(signal.SIGCONT)
                self.started = time.monotonic(); self.playing = True; self.paused = False
                return {"ok": True, "session": session}
            if action == "pause":
                self.base_pos = self.position()
                if self.proc and self.proc.poll() is None and hasattr(signal, "SIGSTOP"):
                    self.proc.send_signal(signal.SIGSTOP)
                elif self.proc:
                    self._kill()  # Windows: respawn on commit/resume
                self.paused = True; self.playing = False
                return {"ok": True, "session": session}
            if action in ("seek", "sync"):
                pos = max(0.0, float(obj.get("position", 0)))
                if action == "sync" and abs(pos - self.position()) < 2.0:
                    return {"ok": True, "session": session}
                was_paused = self.paused
                self._spawn(pos)
                if was_paused and hasattr(signal, "SIGSTOP"):
                    self.proc.send_signal(signal.SIGSTOP)
                elif was_paused:
                    self._kill()
                else:
                    self.playing = True; self.paused = False
                return {"ok": True, "session": session}
            if action == "stop":
                self._kill(); self.session = ""; self.ready = False
                self.playing = False; self.paused = True; self.base_pos = 0.0
                return {"ok": True, "session": session}
            return {"ok": False, "error": "invalid_action"}

def main():
    player = Player()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            reply = player.handle(json.loads(line))
        except Exception as ex:
            reply = {"ok": False, "error": type(ex).__name__ + ":" + str(ex)[:120]}
        sys.stdout.write(json.dumps(reply) + "\n"); sys.stdout.flush()

if __name__ == "__main__":
    main()
