#!/usr/bin/env python3
"""Prepare an AUDIO-ONLY Jellyfin companion asset from a locally accessible video.

Not a playback service. No network listening, no playback, no audio device access.
Manually run OUTSIDE a real ATV3 playback session, preferably on NAS. Never
automatically decode a second copy of the video while a film is playing.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ID = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
FFMPEG_TIMEOUT = 6 * 3600

def probe(path: Path) -> dict:
    cp = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration:stream=index,codec_type,codec_name,start_time,channels,sample_rate",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=45, check=True,
    )
    return json.loads(cp.stdout)

def validate_source(path: Path, stream_index: int):
    if path.is_symlink() or not path.is_file():
        raise ValueError("source must be a regular non-symlink local file")
    if stream_index < 0 or stream_index > 10000:
        raise ValueError("invalid stream index")
    stat = path.stat()
    if stat.st_size < 100:
        raise ValueError("source file too small")
    inf = probe(path)
    tracks = [s for s in inf["streams"] if s.get("index") == stream_index and s.get("codec_type") == "audio"]
    if len(tracks) != 1:
        raise ValueError("requested absolute audio stream index not found")
    return stat, inf, tracks[0]

def cache_name(item: str, source: str, stream_index: int):
    if not ID.fullmatch(item) or not ID.fullmatch(source):
        raise ValueError("invalid Jellyfin IDs")
    # Exposes no movie title or filesystem path.
    key = hashlib.sha256(f"{item}|{source}|{stream_index}|v2".encode()).hexdigest()
    return key

def prepare(source: Path, cache_dir: Path, item: str, media_source: str, stream_index: int,
            *, run: bool, ffmpeg: str = "ffmpeg") -> dict:
    stat, info, audio = validate_source(source, stream_index)
    name = cache_name(item, media_source, stream_index)
    result = {
        "version": 2,
        "cache_key": name,
        "file": name + ".m4a",
        "item_id": item,
        "media_source_id": media_source,
        "audio_stream_index": stream_index,
        "source_size_bytes": stat.st_size,
        "source_mtime_ns": stat.st_mtime_ns,
        "input_audio_codec": audio.get("codec_name", "unknown"),
        "format": "AAC-LC, 48000 Hz, 2 channels, 192 kbps",
        "loudness_target": "-20 LUFS integrated, true peak <= -2 dBTP (single-pass approximate)",
        "state": "not_prepared",
    }
    if not run:
        return result
    if cache_dir.is_symlink():
        raise ValueError("cache dir cannot be a symlink")
    cache_dir.mkdir(parents=True, exist_ok=True)
    dest = cache_dir / result["file"]
    manifest = cache_dir / (name + ".json")
    if dest.exists() or manifest.exists():
        raise FileExistsError("cache key exists: refuse unreviewed overwrite")

    # The output is AUDIO ONLY. Video, subtitles and attachments are not decoded
    # or packaged. 2 threads limit additional CPU demand during preparation.
    fd, temp = tempfile.mkstemp(prefix=".atv3-v2-", suffix=".m4a", dir=cache_dir)
    os.close(fd)
    part = Path(temp)
    cmd = [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error",
        "-threads", "2", "-i", str(source),
        "-map", f"0:{stream_index}", "-vn", "-sn", "-dn",
        "-map_metadata", "-1", "-map_chapters", "-1",
        "-af", "loudnorm=I=-20:TP=-2:LRA=11",
        "-ac", "2", "-ar", "48000", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", "-threads", "2", "-f", "mp4", "-y", str(part),
    ]
    try:
        subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.PIPE, timeout=FFMPEG_TIMEOUT, check=True)
        check = probe(part)
        streams = [x for x in check.get("streams", []) if x.get("codec_type") == "audio"]
        if len(check.get("streams", [])) != 1 or len(streams) != 1:
            raise RuntimeError("cache output has non-audio stream(s)")
        s = streams[0]
        if s.get("codec_name") != "aac" or s.get("channels") != 2 or str(s.get("sample_rate")) != "48000":
            raise RuntimeError("cache audio format validation failed")
        result["duration_seconds"] = float(check["format"]["duration"])
        if result["duration_seconds"] <= 0:
            raise RuntimeError("invalid output duration")
        if float(info["format"].get("duration", 0)) > 0:
            input_duration = float(info["format"]["duration"])
            if abs(input_duration - result["duration_seconds"]) > max(2.0, input_duration * 0.005):
                raise RuntimeError("cache duration diverges from video timeline")
        result["sha256"] = hashlib.sha256(part.read_bytes()).hexdigest()
        result["state"] = "ready"
        # Publish file first and JSON last so the Mac will never see a
        # partially created asset as playable.
        os.replace(part, dest)
        try:
            with tempfile.NamedTemporaryFile(mode="w", prefix=".atv3-manifest-",
                                            suffix=".json", dir=cache_dir, delete=False) as f:
                json.dump(result, f, indent=2, sort_keys=True)
                f.write("\n")
                tmp_manifest = Path(f.name)
            os.replace(tmp_manifest, manifest)
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
        return result
    finally:
        part.unlink(missing_ok=True)

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, required=True)
    ap.add_argument("--item", required=True)
    ap.add_argument("--media-source", required=True)
    ap.add_argument("--audio-stream-index", type=int, required=True)
    ap.add_argument("--cache-dir", type=Path, required=True)
    ap.add_argument("--prepare", action="store_true",
                    help="actually process local audio; default only validates/proposes")
    opts = ap.parse_args()
    out = prepare(opts.source, opts.cache_dir, opts.item, opts.media_source,
                  opts.audio_stream_index, run=opts.prepare)
    # This output omits actual local movie pathname and network credentials.
    print(json.dumps(out, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()
