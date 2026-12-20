FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends openssh-client \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY deb_installer.py deb_installer_tui.py ./
# 界面语言默认中文；英文版设 ATV3_INSTALLER_LANG=en（或运行时加 --lang en）
# Interface language defaults to Chinese; for English set
# ATV3_INSTALLER_LANG=en (or pass --lang en at run time).
ENV TERM=xterm-256color ATV3_DEB_INSTALLER_STATE=/data/.atv3-deb-installer-session.json ATV3_INSTALLER_LANG=zh
VOLUME ["/data"]
ENTRYPOINT ["python3", "deb_installer_tui.py"]
