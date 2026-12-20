#!/bin/sh
# Linux 直接运行（需 python3，标准库即可）
# Run directly on Linux (needs python3, standard library only).
# 语言 / Language: ./run.sh --lang en|zh，或环境变量 ATV3_INSTALLER_LANG=en，
# 界面内按 L（菜单）或 F2（输入时）也可切换。
# Language: ./run.sh --lang en|zh, or ATV3_INSTALLER_LANG=en; inside the TUI
# press L in menus or F2 while typing to switch.
exec python3 "$(dirname "$0")/deb_installer_tui.py" "$@"
