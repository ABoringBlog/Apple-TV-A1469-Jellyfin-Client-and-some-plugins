# ATV3 DEB Installer（Windows 图形版）

双击 `ATV3-DEB-Installer.bat` 打开图形界面，也可以把 DEB 拖到窗口里，或拖到 bat 图标上。
界面右上角有中英文切换按钮（English / Switch to Chinese），英文版所有界面和每项指南均为英文；
也可以用 `python gui_win.py --lang en` 直接以英文打开（`--lang zh` 为中文）。

流程：手动下载 DEB（可自己安装）→ 拖入/选择 DEB → 自动识别软件，只显示它需要的输入项 →
每项单独一页带指南（是什么 / 为什么需要 / 怎么获得 / 格式示例 / 校验）→
输入并确认保存后才进入下一项，可返回修改，未完成进度保存在
`%APPDATA%\ATV3DebInstaller\session.json`，下次打开可恢复 →
全部收集后处理并导出 `*-configured.deb` → 询问是否直接 SSH 上传：
选是逐项收集 ATV 地址/SSH 用户/端口/私钥/known_hosts（同样带指南），
然后上传安装并重启 ATV 主界面（不做验证）；选否只导出。

需要 Python 3（标准库 Tkinter 即可，无第三方依赖）。SSH 上传需要 Windows 自带 OpenSSH 客户端（scp/ssh）。
无 Folia、不依赖 NAS、不内置私人地址/密钥。

> 本安装程序全部依靠 Muse 完成。

---

# ATV3 DEB Installer (Windows GUI) — English

Double-click `ATV3-DEB-Installer.bat` to open the graphical interface. You can
also drag a DEB into the window, or drop it onto the bat icon.

**Language:** use the button at the top right of the window to switch between
Chinese and English. In the English version every screen and every field guide
is in English. You can also start directly in English with
`python gui_win.py --lang en` (`--lang zh` for Chinese); the chosen language
is remembered with your saved progress.

**How it works:** download a DEB manually (you may also install it yourself)
-> drag it in or choose it -> the installer identifies the app and shows only
the inputs that app needs -> each item gets its own page with a guide (what it
is / why it is needed / how to get it / format example / validation) -> you
enter a value and confirm/save it before moving to the next item; you can go
back and edit, and unfinished progress is saved in
`%APPDATA%\ATV3DebInstaller\session.json` so the next launch can resume ->
once everything is collected, the DEB is processed and exported as
`*-configured.deb` -> you are asked whether to upload it directly over SSH:
yes collects the ATV address / SSH user / port / private key / known_hosts
one item at a time (with the same guides), then uploads, installs, and
restarts the ATV main interface (no verification); no exports only.

**Requirements:** Python 3 (standard-library Tkinter only, no third-party
dependencies). SSH upload needs the OpenSSH client built into Windows
(scp/ssh). No Folia, no NAS dependency, and no private addresses or keys are
built in.

> This installer was built entirely with Muse.
