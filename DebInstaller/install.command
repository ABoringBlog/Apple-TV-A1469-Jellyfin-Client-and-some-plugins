#!/bin/sh
cd "$(dirname "$0")"
printf '把下载好的 DEB 文件拖到这里后回车: '
read deb
eval deb="$deb"
exec python3 deb_installer.py "$deb"
