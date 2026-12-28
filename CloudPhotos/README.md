# CloudPhotos (iCloud Photos for Apple TV 3)

Streams iCloud Photos from a Chromium browser running in Docker to the
Apple TV 3, controlled with the ATV remote. Opening the ATV app wakes the
container (unpause/start, wait for CDP); closing it stops host audio
immediately and pauses the container after a short grace period. The
Docker VM may stay running; the container is the suspend unit because cold
VM start is too slow for app open.

> **Verification status:** published at the maintainer's direction without
> final TV acceptance. The container lifecycle, CDP control, frame/video
> streaming and audio relay were verified at service level on the
> maintainer's Mac; end-to-end picture/remote behaviour on a real ATV after
> a fresh Apple Account login has **not** been re-verified for this public
> packaging. Treat it as experimental.

## Layout

- `docker/` — generic Chromium container (Dockerfile, entrypoint, CDP
  proxy, `compose.example.yaml`).
- `native/` — host-side lifecycle/control/video/audio services
  (`server.py`, `direct.py`, `video.py`, `audio_relay.py`).

## Configuration

All addresses and secret locations are configurable; nothing private is
baked in. Generate your own keys on first setup and keep them in `state/`
(git-ignored):

| Variable | Default | Purpose |
|---|---|---|
| `ATV_PHOTOS_BIND` | `0.0.0.0` | Bind address for native services |
| `ATV_PHOTOS_ALLOWED` | `127.0.0.1` | Comma-separated client IPs allowed (add your ATV and host IPs) |
| `ATV_PHOTOS_SECRET_FILE` | `state/photos.key` | Pairing key file (generate locally) |
| `ATV_PHOTOS_CDP` | `http://127.0.0.1:39222` | Chromium DevTools endpoint |
| `ATV_PHOTOS_HEALTH` | `http://127.0.0.1:18793/health` | Lifecycle health URL |
| `ATV_PHOTOS_DOCKER` | `docker` | Docker CLI path |
| `ATV_PHOTOS_STATE_DIR` | `state` | Local state directory |

Ports: 18790 control/screenshot, 18791 HLS video, 18792 direct H.264,
18793 lifecycle, 18794 capture ingest, 39222 CDP proxy, 39301 noVNC.

## Login

The browser profile, VNC password, TLS key, pairing key and Apple Account
login state are per-user local state and must never be committed. First
login and 2FA are done by the user through the local noVNC page; no Apple
ID password is collected by the Bridge.
