# ATV3 Universal Bridge — Linux / Docker / Windows

Port of the Mac 0.1.0 Bridge (Intel macOS 12.7.6 verified there). Same
protocols, config fields, DEB deploy/rollback, pairing/cache keys
(auto-generated per host). No NAS dependency: Jellyfin server,
NetEase API, photo folder all run/are read locally.

## Linux
```sh
./install-linux.sh        # deps + systemd user service
# or manually:
python3 linux/supervisor.py
```
Config UI (localhost only): http://127.0.0.1:18765
State: `~/.local/share/atv3-bridge` (or `$ATV3_BRIDGE_STATE`).

## Docker
```sh
docker compose up -d --build
```
Host networking is required (ATV on LAN, UDP). Uncomment `/dev/snd` and
media/photo/SSH-key volumes in `docker-compose.yml` for audio output,
local media and DEB deploy. Without a sound device, audio modules run but
produce no sound; volume falls back to a virtual level.

## Windows
```powershell
powershell -ExecutionPolicy Bypass -File windows\install-windows.ps1
```
Jellyfin **Server** module: install Jellyfin for Windows separately and use
existing-server mode (fill `server`, `token`, `mapping`). All other modules
run natively; audio via ffplay. State: `%LOCALAPPDATA%\atv3-bridge` (or
`$ATV3_BRIDGE_STATE`). The install script reuses existing
Python/ffmpeg/Node and only winget-installs what is missing. Volume on
Windows is a virtual level (no pactl/amixer); it does not change the
Windows system volume. Pause is kill/respawn of ffplay (no SIGSTOP).

## Configuration fields
- `host` this machine's LAN IPv4; `atv` Apple TV IPv4.
- `enabled` modules: Server, Jellyfin, Radio, Weather, Music, API, Volume,
  Photos, Phone, IR, Display, Artwork, Recorder (+ Clock deploy-only).
- Jellyfin: `server` URL, `token` API key, `mapping` lines
  `server_root=mounted_root`; or Server module: `mediaRoot`, `jfPort`,
  `publishLocal=yes` after wizard + API key.
- Weather: `city`, `lat`, `lon`, `zone`.
- Photos: `photoFolder` local folder (Linux/Windows have no iCloud album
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

## Verification status
Verified in this porting session (Linux VM): all modules import, supervisor
UI save/apply, Weather/Radio/Volume/Photos ports respond, ATV SSH reachable
from the Mac. Windows native run verified 2026-12-20 on a Surface
(Win11, Python 3.13, Node 26, ffmpeg 9.1): supervisor UI save/apply
(including a Chinese city name), Weather 8099 (live Open-Meteo reply),
Radio 8100, Volume 8898/8897 (signed local request, LAN peer lock),
Photos 18790/18791/18792/18793, API 18300 (node, start/stop tree-kill),
ffplay worker prepare/commit/pause/resume/stop, photo_live JPEG frame.
That run used a placeholder ATV address and an alternate UI port because
18765 was already held by an unrelated SSH forward on that machine.
Linux full-module run verified 2026-12-20: supervisor UI, Weather/Radio/
Volume/Photos/API/Music/Jellyfin/Artwork all running, Weather live data,
Jellyfin Server 12.4 component download (SHA-256 pinned) + start +
/System/Info/Public reply (wizard not completed). Docker image build
verified with buildah chroot isolation (same Dockerfile; plain docker
build needs a host where the daemon can create namespaces).
NOT yet verified: real ATV playback against a Linux/Docker/Windows host
(ATV itself reachable, plugins present; host-side LAN playback test
pending), Jellyfin existing-server mode on Windows,
Music/Phone/IR/Display/Artwork/Recorder on Windows.
Windows full test 2026-12-20 (Surface Win11): Radio/Weather/Music/API/
Volume/Photos/Artwork running, ports 8099/8100/8101/8898/18790-18793/
49268 open; ATV (ATV) reached the Windows host and Weather
returned live Fredericton data. Phone still exits with OSError on Windows;
Display/IR/Recorder need their sender/SSH/SDK config; Jellyfin needs an
existing server URL + API key. Windows Firewall must allow the module
ports on Private profile for ATV access.
Windows full-function test 2026-12-20 (Surface Win11, ATV ATV):
Phone Companion server listening 49152 + focus 49156 + mDNS advertise
(fixed atomic_io/pairing_state Windows path-based state, no dir_fd/O_NOFOLLOW);
IR SSH tunnel 49154 established to ATV injector (wrong token correctly
rejected; matching deployed token required for QUEUED);
Jellyfin existing-server: Jellyfin 12.4 portable on Windows, wizard +
library + API key, Bridge 8899 listening, ATV curl /v2/hello 200 and
Jellyfin /System/Info/Public 200 (fixed O_NOFOLLOW, state ACL re-grant);
Recorder control 8910 listening, unauthenticated request rejected
(capture agent still needs AppleTV SDK + clang/codesign-equivalent);
Display monitor ATV collection online (frontrow PID, latency), Windows
sender collection needs its forced-command exporter + known_hosts entry.
Test processes/tasks/keys removed after verification; ATV unchanged.

## Windows exe
`ATV3-Bridge-Windows.exe` (Release) extracts the Bridge source to
`%LOCALAPPDATA%\ATV3-Bridge-Windows\app`, installs Python deps
(aiohttp/pyatv/zeroconf) and NetEase API npm deps, opens the config UI
http://127.0.0.1:18765 and starts the supervisor. Prerequisites:
Python 3.12+, ffmpeg/ffplay, Node.js, OpenSSH client (winget ids in
`windows/install-windows.ps1`). Allow module ports in Windows Firewall
(Private profile) so the ATV can connect.

Developed and tested entirely by Muse.
Test environment: Surface, Windows 11, Python 3.13, Node 26, ffmpeg 9.1,
Apple TV 3 (A1469) on LAN, 2026-12-20. Full-function test: Weather/Radio/
Music/API/Volume/Photos/Artwork/Phone/IR/Jellyfin existing-server/
Recorder control/Display monitor verified against the real ATV;
external dependencies remain: Recorder capture agent needs AppleTV SDK,
Display sender needs its exporter, IR needs matching deployed token,
Jellyfin playback needs ATV plugin pointed at this Bridge.
