#!/usr/bin/env python3
"""Prepare an audio-only, bitstream-copied AAC cache on an authorized local mount.

Only valid for an already-stereo AAC track at 44.1 or 48kHz. No loudness
normalization, decoder, player, network server, or ATV connection is used.
Do not supply synthetic item/media-source IDs for a production ATV session.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from prepare_audio import validate_source, cache_name, probe

def prepare_copy(source:Path, dest:Path, item:str, media_source:str,
                 index:int, *, ffmpeg:str="/usr/local/bin/ffmpeg", allow_existing:bool=False):
    original, source_meta, audio = validate_source(source, index)
    if not (audio.get("codec_name") == "aac" and
            audio.get("channels") == 2 and
            str(audio.get("sample_rate")) in ("44100", "48000")):
        raise ValueError("copy is permitted only for 44.1/48kHz stereo AAC")
    key = cache_name(item, media_source, index)
    if dest.is_symlink():
        raise ValueError("cache directory cannot be a symlink")
    dest.mkdir(parents=True,exist_ok=True,mode=0o700)
    target = dest / (key+".m4a")
    manifest = dest / (key+".json")
    if target.exists() or manifest.exists():
        if allow_existing and target.is_file() and manifest.is_file():
            return json.loads(manifest.read_text())
        raise FileExistsError("cache exists; refuse unreviewed overwrite")
    fd, name = tempfile.mkstemp(prefix=".atv3-copy-",suffix=".m4a",dir=dest)
    os.close(fd)
    temp = Path(name)
    try:
        cmd=[ffmpeg,"-nostdin","-hide_banner","-loglevel","error",
             "-i",str(source),"-map",f"0:{index}","-vn","-sn","-dn",
             "-map_metadata","-1","-map_chapters","-1",
             "-c:a","copy","-movflags","+faststart","-f","mp4","-y",str(temp)]
        subprocess.run(cmd,check=True,stderr=subprocess.PIPE,
                       stdout=subprocess.DEVNULL,timeout=600)
        output=probe(temp)
        channels=output.get("streams",[])
        if len(channels)!=1 or channels[0].get("codec_type")!="audio" or channels[0].get("codec_name")!="aac":
            raise ValueError("output is not audio-only AAC")
        if channels[0].get("channels")!=2 or channels[0].get("sample_rate")!=audio.get("sample_rate"):
            raise ValueError("output channel/sample rate changed")
        before=float(source_meta["format"]["duration"])
        after=float(output["format"]["duration"])
        if not 0<after or abs(before-after)>2:
            raise ValueError("audio duration mismatch")
        # Test-source cache keys must not be used to claim genuine Jellyfin IDs.
        record=dict(version=2,state="ready",cache_key=key,file=target.name,
                    item_id=item,media_source_id=media_source,audio_stream_index=index,
                    source_size_bytes=original.st_size,source_mtime_ns=original.st_mtime_ns,
                    input_audio_codec="aac",audio_policy="lossless-aac-frame-copy",
                    format="AAC stereo "+str(audio["sample_rate"])+"Hz",
                    duration_seconds=after,sha256=hashlib.sha256(temp.read_bytes()).hexdigest(),
                    jellyfin_identity_verified=False, offline_test_only=True)
        os.chmod(temp,0o600)
        os.replace(temp,target)
        try:
            with tempfile.NamedTemporaryFile(mode="w",prefix=".atv3-",
                 suffix=".json",dir=dest,delete=False) as handle:
                json.dump(record,handle,indent=2,sort_keys=True)
                handle.write("\n")
                stage=Path(handle.name)
            os.chmod(stage,0o600)
            os.replace(stage,manifest)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return record
    finally:
        temp.unlink(missing_ok=True)

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source",type=Path,required=True)
    ap.add_argument("--cache-dir",type=Path,required=True)
    ap.add_argument("--item-id",required=True)
    ap.add_argument("--media-source-id",required=True)
    ap.add_argument("--audio-index",type=int,required=True)
    args=ap.parse_args()
    d=prepare_copy(args.source,args.cache_dir,args.item_id,
                   args.media_source_id,args.audio_index)
    print(json.dumps({k:d[k] for k in ("cache_key","format","duration_seconds",
                        "audio_policy","sha256","jellyfin_identity_verified")},indent=2))
