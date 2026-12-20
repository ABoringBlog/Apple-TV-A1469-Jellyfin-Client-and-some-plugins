"""Read-only, authenticated Jellyfin-12 -> NAS mount -> ffprobe preflight.

Never creates/promotes a V2 cache, opens an audio output, starts a service,
or modifies Jellyfin/NAS media. A successful result is verified METADATA,
not permission to start audio; subsequent cache publication is a separate gate.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from jellyfin_authorized_read import JellyfinReadOnly, MetadataUnavailable
from jellyfin_identity import check_candidate
from prepare_audio import cache_name


@dataclass(frozen=True)
class MediaPreflight:
    item_id: str
    media_source_id: str
    audio_stream_index: int
    cache_key: str
    size_bytes: int
    duration_seconds: float
    audio_codec: str
    source_mtime_ns: int
    # Local-only internal path; do not log this dataclass or return over HTTP.
    source_path: Path
    authenticated_server_metadata: bool
    local_source_crosscheck: bool
    approved_to_promote_cache: bool = False


def authorized_preflight(client: JellyfinReadOnly, item_id: str,
                         media_source_id: str, audio_stream_index: int,
                         mappings: tuple[tuple[str, Path], ...]) -> MediaPreflight:
    """Require an explicit caller-provided Jellyfin API client and mount map.

    The caller must choose real IDs, not provisional/synthetic ones.
    A verified metadata result remains non-playable until a separate audited
    cache authorization/publishing stage has been completed.
    """
    if not isinstance(client, JellyfinReadOnly):
        raise ValueError("authorized API client required")
    if not isinstance(mappings, tuple) or not mappings:
        raise ValueError("explicit NAS root mapping required")
    payload = client.read_item(item_id)
    if payload.server != client.server or payload.authenticated_http is not True:
        raise MetadataUnavailable("source not authenticated to configured Jellyfin")
    sources = [s for s in payload.item.get("MediaSources", [])
               if isinstance(s, dict) and s.get("Id") == media_source_id]
    if len(sources) != 1 or type(sources[0].get("Size")) is not int:
        raise MetadataUnavailable("authenticated source size required")
    tracks = [s for s in sources[0].get("MediaStreams", [])
              if isinstance(s, dict) and s.get("Index") == audio_stream_index and s.get("Type") == "Audio"]
    if len(tracks) != 1 or any(tracks[0].get(k) is None for k in ("Codec", "Channels", "SampleRate")):
        raise ValueError("authenticated complete audio format required")
    candidate = check_candidate(payload.item, item_id, media_source_id,
                                audio_stream_index, mappings)
    return MediaPreflight(
        item_id=candidate.item_id,
        media_source_id=candidate.media_source_id,
        audio_stream_index=candidate.stream_index,
        cache_key=cache_name(candidate.item_id, candidate.media_source_id,
                             candidate.stream_index),
        size_bytes=candidate.size_bytes,
        duration_seconds=candidate.duration_seconds,
        audio_codec=candidate.codec,
        source_mtime_ns=candidate.mtime_ns,
        source_path=candidate.local_source,
        authenticated_server_metadata=True,
        local_source_crosscheck=True,
        approved_to_promote_cache=False,
    )
