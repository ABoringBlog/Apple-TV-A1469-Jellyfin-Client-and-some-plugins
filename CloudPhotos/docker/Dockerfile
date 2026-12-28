FROM debian:bookworm-slim
ENV DEBIAN_FRONTEND=noninteractive HOME=/data
RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium xvfb x11vnc novnc websockify pulseaudio pulseaudio-utils ffmpeg \
    fonts-noto-cjk fonts-liberation ca-certificates procps python3 openssl \
 && rm -rf /var/lib/apt/lists/* \
 && useradd -m -u 1000 abc && mkdir -p /data/chromium /data/pulse && chown -R abc:abc /data
COPY entrypoint.sh /usr/local/bin/atv3-icloud-entrypoint
COPY cdp_proxy.py /usr/local/bin/cdp_proxy.py
RUN chmod 755 /usr/local/bin/atv3-icloud-entrypoint /usr/local/bin/cdp_proxy.py && mkdir -p /tmp/.X11-unix && chmod 1777 /tmp/.X11-unix
USER abc
ENTRYPOINT ["/usr/local/bin/atv3-icloud-entrypoint"]
