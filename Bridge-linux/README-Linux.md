# ATV3 Universal Bridge — Linux / Docker

**Developed and tested entirely by Muse.** / **全部由 Muse 开发测试。**

Port of the Mac 0.1.0 Bridge (Intel macOS 12.7.6 verified there). Same
protocols, config fields, DEB deploy/rollback, pairing/cache keys
(auto-generated per host). No Folia. No NAS dependency: Jellyfin server,
NetEase API, photo folder all run/are read locally. The public build
contains no private addresses, accounts or keys; pairing/cache keys are
generated on first setup and NetEase/Apple ID sign-in is done by each user.

Windows has its own release (source in `Bridge-windows/`); this package is
the Linux native + Docker build.

## Linux
```sh
./install-linux.sh        # deps + systemd user service
# or manually:
python3 linux/supervisor.py
```
Config UI (localhost only): http://127.0.0.1:18765
State: `~/.local/share/atv3-bridge` (or `$ATV3_BRIDGE_STATE`).

Recommended: a glibc distribution (Debian/Ubuntu). On Alpine/musl the
official Jellyfin Server component (glibc binary) does not run reliably
even with gcompat — use existing-server mode there, or a glibc distro /
the Docker image. In a minimal Alpine live environment, bring loopback up
first (`ip link set lo up`) or the supervisor cannot bind 127.0.0.1.

## Docker
```sh
mkdir -p data
docker compose up -d --build
```
Host networking is required (ATV on LAN, UDP). Uncomment `/dev/snd` and
media/photo/SSH-key volumes in `docker-compose.yml` for audio output,
local media and DEB deploy. Without a sound device, audio modules run but
produce no sound; volume falls back to a virtual level. The state
directory must be private (mode 700); the image and supervisor enforce
this for `/data`.

## Configuration fields
- `host` this machine's LAN IPv4; `atv` Apple TV IPv4.
- `enabled` modules: Server, Jellyfin, Radio, Weather, Music, API, Volume,
  Photos, Phone, IR, Display, Artwork, Recorder (+ Clock deploy-only).
- Jellyfin: `server` URL, `token` API key, `mapping` lines
  `server_root=mounted_root`; or Server module: `mediaRoot`, `jfPort`,
  `publishLocal=yes` after wizard + API key.
- Weather: `city`, `lat`, `lon`, `zone`.
- Photos: `photoFolder` local folder (Linux/Docker have no iCloud album
  access; empty = synthetic test pattern + tone).
- Music: enable API + Music; new users scan QR on ATV.
- Deploy: `user`/`port`/`key`/`known` = ATV SSH; deploy DEBs from the UI
  endpoints `/plan /deploy /rollback /probe` (same catalog/checksums as Mac).
- Display: `win`, `winUser`, `winKey`, `winPort` (Windows sender separate).
- Recorder: `sdk`, `out`, ATV SSH key; ffmpeg required.

## Platform differences vs Mac
- Audio output: ffplay (ALSA/PulseAudio/PipeWire on Linux) instead of
  AVAudioPlayer; pause/seek implemented via signal/respawn.
- Volume: pactl → amixer → virtual fallback.
- Photos: local folder frames via ffmpeg instead of PhotoKit.
- Jellyfin server component: official Linux amd64 tar.xz 12.4, SHA-256 pinned.

## Verification status — full-function tests by Muse (2026-12-20)

All tests below were run by Muse against a real Apple TV 3 (A1469) on
the LAN; the ATV configuration was left unchanged and test
processes/proxies were removed afterwards.

1. **Alpine Linux 3.25.1 (UTM VM on Intel Mac)** — Python 3.14, Node 26,
   ffmpeg 9.1, `npm ci` (142 packages). Supervisor saved config;
   Weather/Radio/Music/API/Volume/Photos/Artwork running. ATV reached the
   guest through spare Mac proxy ports: Weather returned live data,
   Radio health + station list, NetEase health/capabilities/search
   (fresh environment: QR sign-in pending, so no playback). Jellyfin
   Server does **not** run reliably on Alpine/musl (see above).
2. **Ubuntu 24.04 (QEMU VM on Surface, 2 GB / 4 cores)** — Node 18,
   ffmpeg 6.1, `npm ci`. All 10 modules running (Server, Jellyfin,
   Weather, Radio, API, Music, Volume, Photos, Phone, Artwork), port
   check all OK. ATV curl: Weather live data, Radio health + stations,
   Music health/capabilities/search, Photos, Volume. Jellyfin full
   chain: Server module auto-downloaded official 12.4, wizard + library
   + API key via API, ATV `/System/Info/Public` OK, Bridge 8899
   `/v2/hello` 200. Phone Companion 49152 + focus 49156 + zeroconf
   broadcast. ffplay worker prepare/commit/status/pause/resume/stop OK.
3. **Docker (Colima on Intel macOS 12.7.6, bridged LAN)** — image build
   and `docker compose up -d --build` OK. Supervisor UI 200, config
   save OK; Radio/Weather/Music/API/Volume/Photos/Artwork/Phone/Server
   running. ATV curl directly to the container: Weather live data,
   Radio health + stations, NetEase health/capabilities/search (QR
   sign-in pending), Photos health. Jellyfin Server downloaded and
   started in-container (12.4.0, `/System/Info/Public` OK; wizard not
   completed in the container run).

External dependencies / not end-to-end verified in these runs:
IR needs the matching deployed token on the ATV; Display needs the
Windows sender exporter + known_hosts; Recorder capture needs the
AppleTV SDK + signing tools; NetEase playback needs the user's QR
sign-in; in-plugin playback picture/sound on the TV was not re-pointed
to the test hosts (ATV left as-is). Other distributions/architectures
than the above are unverified.
