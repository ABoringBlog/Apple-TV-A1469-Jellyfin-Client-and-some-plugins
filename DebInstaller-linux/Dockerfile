FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends openssh-client \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY deb_installer.py deb_installer_tui.py ./
ENV TERM=xterm-256color ATV3_DEB_INSTALLER_STATE=/data/.atv3-deb-installer-session.json
VOLUME ["/data"]
ENTRYPOINT ["python3", "deb_installer_tui.py"]
