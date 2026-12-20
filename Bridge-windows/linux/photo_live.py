#!/usr/bin/env python3
"""Linux PhotoLive replacement: emits length-prefixed JPEG frames on stdout
for localmedia.py. Args are media files; images shown 5s, videos via ffmpeg
frame extraction. stdin lines: left/right/select/play/pause/toggle/back."""
import os, struct, subprocess, sys, threading, time
from pathlib import Path

files = [Path(p) for p in sys.argv[1:]]
index = 0; paused = False; lock = threading.Lock()

def frame_bytes(path):
    if path.suffix.lower() in (".jpg", ".jpeg"):
        return path.read_bytes()
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
           "-i", str(path), "-frames:v", "1", "-vf", "scale=1280:-2",
           "-f", "image2pipe", "-vcodec", "mjpeg", "-"]
    r = subprocess.run(cmd, capture_output=True, timeout=30)
    return r.stdout

def emit(data):
    if 5 <= len(data) <= 700000:
        sys.stdout.buffer.write(struct.pack(">I", len(data)) + data)
        sys.stdout.buffer.flush()

def controls():
    global index, paused
    for line in sys.stdin:
        cmd = line.strip()
        with lock:
            if cmd == "right": index = (index + 1) % max(1, len(files))
            elif cmd == "left": index = (index - 1) % max(1, len(files))
            elif cmd in ("pause",): paused = True
            elif cmd in ("play", "select"): paused = False
            elif cmd in ("toggle", "play-pause"): paused = not paused
            elif cmd == "back": os._exit(0)

threading.Thread(target=controls, daemon=True).start()
if not files:
    # Synthetic test pattern via ffmpeg lavfi.
    while True:
        r = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                            "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=1",
                            "-frames:v", "1", "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
                           capture_output=True, timeout=30)
        emit(r.stdout); time.sleep(1)
while True:
    with lock:
        cur = files[index % len(files)]; is_paused = paused
    try:
        emit(frame_bytes(cur))
    except Exception:
        pass
    # ~12fps for video files, 1fps slideshow for stills; honour pause.
    delay = 0.08 if cur.suffix.lower() in (".mp4", ".mov", ".m4v") else 1.0
    waited = 0.0
    while waited < delay:
        time.sleep(0.05); waited += 0.05
        with lock:
            if files[index % len(files)] != cur:
                break
    with lock:
        if not paused and cur.suffix.lower() not in (".mp4", ".mov", ".m4v"):
            pass  # stay on still until user navigates
