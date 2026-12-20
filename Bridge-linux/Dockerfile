FROM python:3.12-slim
# ffmpeg: audio playback (ffplay) + Jellyfin cache/transcode + photo frames
# nodejs: NetEase local API; openssh-client: DEB deploy to ATV
# pulseaudio-utils/alsa-utils: host volume control when audio devices passed in
RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg nodejs npm openssh-client curl xz-utils pulseaudio-utils alsa-utils \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
WORKDIR /app
COPY . /app
RUN cd /app/Services/Node/api && npm ci --omit=dev --ignore-scripts
RUN rm -rf /app/Services/Node/api/data/* && mkdir -p /data && chmod 700 /data && chmod +x linux/*.py
ENV ATV3_BRIDGE_STATE=/data PYTHONUNBUFFERED=1
VOLUME ["/data"]
# host networking is required (LAN ATV, UDP discovery/volume OSD, audio):
# see docker-compose.yml. Config UI binds 127.0.0.1:18765 inside host net.
EXPOSE 18765 8899 8898 8099 8100 8101 18300 18790 18791 18792 18793 8910
ENTRYPOINT ["python3", "linux/supervisor.py"]
