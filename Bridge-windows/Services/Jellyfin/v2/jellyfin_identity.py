"""Read-only Jellyfin metadata -> NAS mount -> ffprobe cross-check.

OFFLINE CANDIDATE ONLY: this cannot prove the JSON came from an authenticated
Jellyfin server; it never upgrades cache manifests or handles credentials.
Production verification also needs a live authenticated Jellyfin API response.
"""
from __future__ import annotations
from pathlib import Path, PurePosixPath
from dataclasses import dataclass
import re
from prepare_audio import probe

ID = re.compile(r"^[A-Za-z0-9_-]{16,128}$")


@dataclass(frozen=True)
class Candidate:
    item_id: str
    media_source_id: str
    stream_index: int
    local_source: Path
    size_bytes: int
    mtime_ns: int
    codec: str
    duration_seconds: float
    offline_crosscheck_passed: bool = True
    jellyfin_identity_verified: bool = False


def map_server_path(server_path: str, mappings: tuple[tuple[str, Path], ...]):
    """Map a server absolute *file* path via explicit allowlisted media roots."""
    if not isinstance(server_path, str) or not server_path.startswith("/"):
        raise ValueError("server file path must be absolute POSIX")
    # Prevent traversal even when PurePosixPath would normalize components.
    if any(part in ("..", ".") for part in server_path.split("/")):
        raise ValueError("path contains traversal or dot segment")
    server = PurePosixPath(server_path)
    for remote_root, mounted_root in mappings:
        if not isinstance(remote_root, str) or not remote_root.startswith("/"):
            raise ValueError("invalid server root")
        if any(part in ("..", ".") for part in remote_root.split("/")):
            raise ValueError("invalid root traversal")
        prefix = PurePosixPath(remote_root)
        try:
            suffix = server.relative_to(prefix)
        except ValueError:
            continue
        if not suffix.parts:
            raise ValueError("media root is not a file")
        local_root = mounted_root.resolve(strict=True)
        local = local_root.joinpath(*suffix.parts)
        actual = local.resolve(strict=True)
        if not actual.is_relative_to(local_root):
            raise ValueError("resolved path escaped mounted media root")
        # Refuse symlinks anywhere below the selected local media root.
        for parent in (local, *local.parents):
            if parent == local_root:
                break
            if parent.is_symlink():
                raise ValueError("symlink in local media path")
        if not actual.is_file():
            raise ValueError("mapped path not a regular file")
        return actual
    raise ValueError("no approved mount mapping for source")


def check_candidate(item: dict, item_id: str, media_source_id: str, index: int,
                    mappings: tuple[tuple[str, Path], ...]) -> Candidate:
    """Validate internal consistency; DOES NOT authorize identity verification."""
    if (not isinstance(item_id, str) or not isinstance(media_source_id, str) or
            not ID.fullmatch(item_id) or not ID.fullmatch(media_source_id)):
        raise ValueError("invalid Jellyfin identifiers")
    if type(index) is not int or not 0 <= index <= 10000:
        raise ValueError("invalid absolute audio stream index")
    if not isinstance(item, dict) or item.get("Id") != item_id:
        raise ValueError("Item.Id mismatch")
    sources = item.get("MediaSources")
    if not isinstance(sources, list):
        raise ValueError("missing MediaSources")
    matches = [s for s in sources
               if isinstance(s, dict) and s.get("Id") == media_source_id]
    if len(matches) != 1:
        raise ValueError("MediaSources.Id missing or ambiguous")
    source = matches[0]
    streams = source.get("MediaStreams")
    if not isinstance(streams, list):
        raise ValueError("missing MediaStreams")
    selected = [s for s in streams if isinstance(s, dict)
                and s.get("Index") == index and s.get("Type") == "Audio"]
    if len(selected) != 1:
        raise ValueError("selected absolute audio index not found")
    local = map_server_path(source.get("Path"), mappings)
    metadata = probe(local)
    audio = [s for s in metadata.get("streams", [])
             if s.get("index") == index and s.get("codec_type") == "audio"]
    if len(audio) != 1:
        raise ValueError("selected stream not audio in original file")
    api_track = selected[0]
    codec = audio[0].get("codec_name")
    if not isinstance(codec, str) or not codec:
        raise ValueError("unknown codec")
    if api_track.get("Codec") is not None and str(api_track["Codec"]).lower() != codec.lower():
        raise ValueError("Jellyfin track codec disagrees with local ffprobe")
    for field, ff_field in (("Channels", "channels"), ("SampleRate", "sample_rate")):
        if api_track.get(field) is not None and int(api_track[field]) != int(audio[0][ff_field]):
            raise ValueError("Jellyfin audio format disagrees with source")
    duration = float(metadata["format"]["duration"])
    if not 0 < duration:
        raise ValueError("source has no positive duration")
    stat = local.stat()
    size = source.get("Size")
    if size is not None and int(size) != stat.st_size:
        raise ValueError("Jellyfin source size disagrees with local source")
    # This object is ONLY an offline crosscheck, not an authenticated assertion.
    return Candidate(item_id, media_source_id, index, local, stat.st_size,
                     stat.st_mtime_ns, codec, duration)
