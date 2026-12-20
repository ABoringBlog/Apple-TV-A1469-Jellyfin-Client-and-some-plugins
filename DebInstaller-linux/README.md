# ATV3 DEB 安装程序 · Linux/Docker 版（命令行图形化 TUI）

全屏终端图形界面（边框/菜单/进度条），不要桌面 GUI。复用 Mac 版
`deb_installer.py` 核心逻辑。界面双语：中文（默认）/ English。

## 用法

Linux 直接运行：

```sh
./run.sh                 # 界面里选择/输入 DEB 路径
./run.sh /path/app.deb   # 直接处理指定 DEB
./run.sh --lang en       # 英文版界面
```

Docker：把下载的 DEB 放进 `./data/`，然后：

```sh
docker compose run --rm installer
ATV3_INSTALLER_LANG=en docker compose run --rm installer   # 英文版
```

## 语言切换

优先级：`--lang en|zh` > 环境变量 `ATV3_INSTALLER_LANG=en|zh` >
上次在界面里保存的语言 > 中文。界面内也可随时切换：菜单页按 `L`，
输入页按 `F2`（或 `Ctrl-L`），选择 DEB 的菜单里也有语言项；切换后
当前页立即以新语言重绘，已输入的内容不丢，语言选择会记入会话文件。
英文版所有界面与每一项的指南（是什么/为什么/怎么获得/格式示例/
校验）均为英文。

## 流程

1. 选择或输入手动下载的 DEB 路径（也可自己安装原包，不必用本程序）。
2. 按 DEB control 识别软件，只显示该软件需要的输入项。
3. 每项单独一页带指南（是什么/为什么/怎么获得/格式示例/校验），
   输入后确认保存才进入下一项；`b` 返回修改，`q` 保存退出、
   下次打开恢复未完成会话；确认页可跳回任意项修改。
4. 全部收集后处理 DEB，导出 `*-configured.deb`。
5. 询问是否直接 SSH 上传：是则逐项收集 ATV/SSH 信息后上传安装并
   重启主界面（不做验证）；否则只导出，自己手动安装。

无 Folia、不依赖 NAS、不内置私人地址/密钥，token 本地随机生成。

## 说明

本程序全部依靠 Muse 完成。

Linux TUI 已在本机 Linux 终端实测全流程（识别 Weather DEB、逐项
指南输入、处理导出 configured DEB）；英文版已用 pty 脚本实测渲染
与 Weather DEB 英文模式导出（注入的 Bridge 地址内容正确）。
Docker 镜像构建未验证（开发机无 Docker），Dockerfile/
docker-compose.yml 已提供，使用前请自行 `docker compose build` 验证。

---

# ATV3 DEB Installer · Linux/Docker Edition (terminal graphical TUI)

A full-screen terminal graphical interface (borders, menus, progress
bar) — no desktop GUI. It reuses the Mac edition's `deb_installer.py`
core logic. The interface is bilingual: Chinese (default) / English.

## Usage

Run directly on Linux:

```sh
./run.sh                 # choose/type the DEB path in the interface
./run.sh /path/app.deb   # process a specific DEB right away
./run.sh --lang en       # English interface
```

Docker: put the downloaded DEB into `./data/`, then:

```sh
docker compose run --rm installer
ATV3_INSTALLER_LANG=en docker compose run --rm installer   # English
```

## Language switching

Precedence: `--lang en|zh` > the `ATV3_INSTALLER_LANG=en|zh`
environment variable > the language last saved in the interface >
Chinese. You can also switch at any time inside the TUI: press `L`
in menus, `F2` (or `Ctrl-L`) while typing, or use the language entry
in the DEB-picker menu. The current page redraws immediately in the
new language, text you already typed is kept, and the choice is
remembered in the session file. In the English edition every screen
and every field guide (what / why it is needed / how to get it /
format example / validation) is in English.

## Flow

1. Choose or type the path of a manually downloaded DEB (you may also
   install the original package yourself, without this program).
2. The app is identified from the DEB control data, and only the
   fields that app needs are shown.
3. Each field gets its own guided page (what / why / how to obtain /
   format example / validation); a value must be confirmed and saved
   before the next step. `b` goes back to edit, `q` saves and quits
   so an unfinished session can be resumed next time, and the review
   page can jump back to any field.
4. Once everything is collected the DEB is processed and exported as
   `*-configured.deb`.
5. You are asked whether to SSH-upload it directly: yes collects the
   Apple TV / SSH details one by one, uploads, installs, and restarts
   the main interface (no verification); no exports only, for manual
   installation.

No Folia, no NAS dependency, no built-in private addresses or keys;
tokens are generated locally at random.

## Notes

This program was built entirely by Muse.

The Linux TUI has been exercised end to end in a local Linux
terminal (identifying a Weather DEB, guided per-field entry,
processing and exporting the configured DEB); the English edition
has been verified with a pty script for rendering and for exporting
a Weather DEB in English mode (the injected Bridge address content
is correct). The Docker image build is unverified (no Docker on the
development machine); the Dockerfile and docker-compose.yml are
provided — please verify with `docker compose build` before use.
