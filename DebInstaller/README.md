# ATV3 DEB 安装程序（Mac GUI / Linux·Docker TUI / Windows GUI）

流程：手动从 GitHub 下载 DEB（可自己安装），或把 DEB 交给本安装程序。
安装程序识别软件，只显示该软件需要的信息；每项单独一步，带指南
（是什么/为什么/怎么获得/格式示例/校验），输入并确认保存后才进入下一步，
可输入 b 返回修改、q 保存退出下次恢复。全部收集后处理 DEB 并导出
*-configured.deb，随后询问是否直接 SSH 上传：选是则上传、安装、重启
ATV 主界面（不做验证）；选否只导出。

用法（Mac）：
  双击 install.command，把 DEB 文件拖进窗口回车；或终端：
  python3 deb_installer.py ~/Downloads/xxx.deb
选项：--out 导出路径；--ssh yes/no 跳过询问；--values JSON 预填；
--yes 跳过逐项确认（自动化）；--state 会话恢复文件。

支持识别：Weather / Radio / CloudTune / Jellyfin / Clock / CloudPhotos /
ScreenRecorder / Display / Volume。未知包不注入配置，原样导出并可 SSH 安装。
无 Folia、不依赖 NAS、不内置任何私人地址/密钥；录屏 token 本地随机生成。

图形界面（Mac）：双击 ATV3 DEB Installer.app，或把 DEB 拖到程序图标/窗口里。
识别软件后只显示相关输入项，每项单独一页带指南，确认保存后进入下一项，
可返回修改，未完成自动恢复；导出 configured DEB 后询问是否 SSH 上传安装
并重启主界面（不验证）。源码 main.swift + gui_bridge.py，复用 deb_installer.py 核心。

> 本安装程序全部依靠 Muse 完成。只在 macOS 12.7 测试过，其他 macOS 版本未验证。

语言 / Language：GUI 底部「🌐 English / 🌐 中文」按钮切换中英文，选择会被记住
（首次启动跟随系统语言）；英文版所有界面文字与每项指南（是什么/为什么/怎么获得/
格式/校验）均为英文。命令行：`python3 deb_installer.py --lang en xxx.deb`，
或环境变量 `ATV3_DEB_INSTALLER_LANG=en`；桥接层 `gui_bridge.py --lang en identify|guides|export|ssh`。

English: use the "🌐 English / 🌐 中文" button at the bottom of the GUI to switch
between Chinese and English; the choice is remembered (first launch follows the
system language). In English mode every UI string and every field guide
(what / why / how to get it / format / validation) is in English. CLI:
`python3 deb_installer.py --lang en xxx.deb`, or set
`ATV3_DEB_INSTALLER_LANG=en`; bridge: `gui_bridge.py --lang en identify|guides|export|ssh`.
