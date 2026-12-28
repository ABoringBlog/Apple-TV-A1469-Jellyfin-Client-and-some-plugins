#!/bin/sh
set -eu
export HOME=/data DISPLAY=:99 PULSE_SERVER=unix:/tmp/pulse-native
mkdir -p /data/chromium /data/pulse
rm -f /data/chromium/SingletonLock /data/chromium/SingletonCookie /data/chromium/SingletonSocket
rm -f /tmp/.X99-lock; Xvfb :99 -screen 0 1920x1080x24 -nolisten tcp -ac &
sleep 1
pulseaudio --daemonize=no --exit-idle-time=-1 --disallow-exit --use-pid-file=no \
  --log-level=warning -n \
  -L 'module-native-protocol-unix socket=/tmp/pulse-native auth-anonymous=1' \
  -L 'module-null-sink sink_name=icloud_audio rate=44100 channels=2' &
sleep 1
if [ -f /run/secrets/vnc-password ]; then
  x11vnc -display :99 -forever -shared -rfbport 5900 -passwdfile /run/secrets/vnc-password -quiet &
else
  x11vnc -display :99 -forever -shared -rfbport 5900 -nopw -quiet &
fi
if [ -f /run/secrets/novnc.pem ]; then
  websockify --web=/usr/share/novnc --cert=/run/secrets/novnc.pem 6080 localhost:5900 &
else
  websockify --web=/usr/share/novnc 6080 localhost:5900 &
fi
python3 /usr/local/bin/cdp_proxy.py &
exec chromium --no-sandbox --disable-dev-shm-usage --disable-extensions \
  --no-first-run --no-default-browser-check \
  --autoplay-policy=no-user-gesture-required \
  --enable-unsafe-swiftshader \
  --remote-debugging-port=9222 --remote-debugging-address=0.0.0.0 --remote-allow-origins=* \
  --disable-background-timer-throttling --disable-renderer-backgrounding \
  --disable-backgrounding-occluded-windows \
  --force-device-scale-factor=1.5 --window-size=1280,720 --window-position=0,0 \
  --kiosk --start-fullscreen --user-data-dir=/data/chromium \
  https://www.icloud.com/photos
