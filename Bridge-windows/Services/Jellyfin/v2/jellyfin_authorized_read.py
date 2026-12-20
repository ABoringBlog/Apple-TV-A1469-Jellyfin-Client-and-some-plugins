"""Read-only Jellyfin 12 metadata retrieval with explicit caller-supplied auth.

No discovery, no login, no token storage, no default network call, no writes.
This client only requests one known Item ID from an explicitly allowed Jellyfin
host. It never prints the token, Authorization header or full metadata.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
import urllib.error
import urllib.parse
import urllib.request

ITEM_ID = re.compile(r"^[A-Fa-f0-9]{32}$")
TOKEN = re.compile(r"^[A-Za-z0-9_-]{16,512}$")
MAX_METADATA = 1_048_576
DEFAULT_SERVER = None


class MetadataUnavailable(RuntimeError):
    """Sanitized errors: never include credentials, media paths or response body."""


@dataclass(frozen=True)
class AuthorizedItem:
    item: dict
    server: str
    authenticated_http: bool


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        raise MetadataUnavailable("unexpected redirect refused")


class JellyfinReadOnly:
    def __init__(self, token: str, *,
                 server: str = DEFAULT_SERVER, opener=None):
        # Never interpolate quotes, commas, escapes or whitespace into a header.
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            raise ValueError("valid authorized session token required")
        if not isinstance(server, str) or not server: raise ValueError("Jellyfin endpoint required")
        parsed = urllib.parse.urlsplit(server)
        # Endpoint is explicitly configured by this local user. Never follow redirects.
        import ipaddress
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or any(x in (".","..") for x in parsed.path.split("/"))
                or "%" in parsed.path):
            raise ValueError("invalid configured Jellyfin endpoint")
        if parsed.scheme == "http":
            try: addr=ipaddress.ip_address(parsed.hostname)
            except ValueError: raise ValueError("use HTTPS or a private IPv4 address for LAN HTTP") from None
            if not (addr.is_private or addr.is_loopback):
                raise ValueError("LAN HTTP must use a private address")
        self._token = token
        self.server = server.rstrip("/")
        self._opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)

    def read_item(self, item_id: str, *, user_id: str | None = None) -> AuthorizedItem:
        if not isinstance(item_id, str) or not ITEM_ID.fullmatch(item_id):
            raise ValueError("invalid item ID")
        if user_id is not None and (not isinstance(user_id, str) or
                                    not ITEM_ID.fullmatch(user_id)):
            raise ValueError("invalid user ID")
        # Jellyfin 12 defaults: legacy X-Emby-Token is NOT enabled.
        # MediaBrowser Authorization is supported by Jellyfin 12 API.
        authorization = (
            'MediaBrowser Client="ATV3AudioV2",Device="MacBridge",'
            'DeviceId="atv3-v2-local-metadata",Version="2",'
            f'Token="{self._token}"'
        )
        # Jellyfin 12.0.0 API-key authentication: GET /Items/{id} yields
        # 400 without a user context, while the filtered /Items query is
        # authorized and includes source/stream data when fields is requested.
        params = {"ids": item_id.lower(), "fields": "MediaSources,Path", "limit": 1}
        if user_id is not None:
            params["userId"] = user_id.lower()
        query = urllib.parse.urlencode(params)
        req = urllib.request.Request(
            f"{self.server}/Items?{query}",
            method="GET",
            headers={"Authorization": authorization, "Accept": "application/json",
                     "Cache-Control": "no-store", "Connection": "close"})
        try:
            with self._opener.open(req, timeout=7) as response:
                if response.getcode() != 200:
                    raise MetadataUnavailable("Jellyfin returned non-200 response")
                raw = response.read(MAX_METADATA + 1)
        except (urllib.error.URLError, OSError, TimeoutError,
                MetadataUnavailable) as exc:
            raise MetadataUnavailable("authenticated Jellyfin Item read failed") from None
        if not 0 < len(raw) <= MAX_METADATA:
            raise MetadataUnavailable("invalid metadata size")
        try:
            payload = json.loads(raw)
            matches = payload["Items"]
            if not isinstance(matches, list) or len(matches) != 1:
                raise ValueError("missing or ambiguous Item")
            item = matches[0]
        except (ValueError, TypeError, KeyError, UnicodeError):
            raise MetadataUnavailable("malformed Jellyfin metadata") from None
        if (not isinstance(item, dict) or
                str(item.get("Id", "")).lower() != item_id.lower() or
                not isinstance(item.get("MediaSources"), list) or
                len(item["MediaSources"]) < 1):
            raise MetadataUnavailable("Jellyfin Item/MediaSources invalid")
        # The structured result never triggers cache promotion on its own.
        return AuthorizedItem(item=item, server=self.server, authenticated_http=True)

    def search_movies(self, search_term: str, *, limit: int = 5,
                      user_id: str | None = None) -> tuple[tuple[str, str], ...]:
        """Return just validated (item ID, name); no paths, tokens or streams."""
        if not isinstance(search_term, str) or (
                not 1 <= len(search_term) <= 100) or any(
                ord(ch) < 32 for ch in search_term):
            raise ValueError("invalid search term")
        if type(limit) is not int or not 1 <= limit <= 10:
            raise ValueError("invalid search limit")
        if user_id is not None and (not isinstance(user_id, str)
                                    or not ITEM_ID.fullmatch(user_id)):
            raise ValueError("invalid user ID")
        parameters = {
            "searchTerm": search_term, "includeItemTypes": "Movie",
            "recursive": "true", "limit": str(limit)
        }
        if user_id is not None:
            parameters["userId"] = user_id.lower()
        query = urllib.parse.urlencode(parameters)
        auth = (
            'MediaBrowser Client="ATV3AudioV2",Device="MacBridge",'
            'DeviceId="atv3-v2-local-metadata",Version="2",'
            f'Token="{self._token}"'
        )
        request = urllib.request.Request(
            f"{self.server}/Items?{query}", method="GET",
            headers={"Authorization": auth, "Accept": "application/json",
                     "Cache-Control": "no-store", "Connection": "close"})
        try:
            with self._opener.open(request, timeout=7) as response:
                if response.getcode() != 200:
                    raise MetadataUnavailable("Jellyfin returned non-200 response")
                raw = response.read(MAX_METADATA + 1)
        except (urllib.error.URLError, OSError, TimeoutError,
                MetadataUnavailable):
            raise MetadataUnavailable("authenticated Jellyfin search failed") from None
        if not 0 < len(raw) <= MAX_METADATA:
            raise MetadataUnavailable("invalid search metadata size")
        try:
            result = json.loads(raw)
            items = result["Items"]
            if not isinstance(items, list) or len(items) > limit:
                raise ValueError("invalid movie list")
            output = []
            for entry in items:
                item_id, name = entry["Id"], entry["Name"]
                if not isinstance(item_id, str) or not ITEM_ID.fullmatch(item_id):
                    raise ValueError("invalid returned item ID")
                if not isinstance(name, str) or not 1 <= len(name) <= 200:
                    raise ValueError("invalid returned movie title")
                output.append((item_id.lower(), name))
            return tuple(output)
        except (ValueError, TypeError, KeyError, UnicodeError):
            raise MetadataUnavailable("malformed Jellyfin search result") from None
