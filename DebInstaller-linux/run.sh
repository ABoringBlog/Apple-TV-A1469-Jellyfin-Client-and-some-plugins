#!/bin/sh
# Linux 直接运行（需 python3，标准库即可）
exec python3 "$(dirname "$0")/deb_installer_tui.py" "$@"
