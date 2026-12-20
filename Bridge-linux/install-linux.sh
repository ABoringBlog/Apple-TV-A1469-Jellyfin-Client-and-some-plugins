#!/bin/sh
# ATV3 Universal Bridge — Linux install (Debian/Ubuntu; other distros: install
# python3 ffmpeg nodejs openssh-client curl xz-utils, then run supervisor).
set -eu
cd "$(dirname "$0")"
if command -v apt-get >/dev/null; then
  sudo apt-get update
  sudo apt-get install -y python3 ffmpeg nodejs openssh-client curl xz-utils pulseaudio-utils alsa-utils python3-pip
fi
python3 -m pip install --user -r requirements.txt 2>/dev/null || python3 -m pip install --user --break-system-packages -r requirements.txt
(cd Services/Node/api && npm ci --omit=dev 2>/dev/null || npm install --omit=dev)
mkdir -p "$HOME/.local/share/atv3-bridge" "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/atv3-bridge.service" <<EOF
[Unit]
Description=ATV3 Universal Bridge
After=network-online.target
[Service]
WorkingDirectory=$PWD
ExecStart=/usr/bin/python3 $PWD/linux/supervisor.py
Restart=on-failure
[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload || true
systemctl --user enable --now atv3-bridge.service || \
  echo "systemd user service unavailable; run: python3 linux/supervisor.py"
echo "Config UI: http://127.0.0.1:18765"
