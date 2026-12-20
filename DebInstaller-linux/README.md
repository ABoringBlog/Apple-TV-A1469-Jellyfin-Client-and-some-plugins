# ATV3 DEB 安装程序 · Linux/Docker 版（命令行图形化 TUI）

全屏终端图形界面（边框/菜单/进度条），不要桌面 GUI。复用 Mac 版
`deb_installer.py` 核心逻辑。

## 用法

Linux 直接运行：

```sh
./run.sh                 # 界面里选择/输入 DEB 路径
./run.sh /path/app.deb   # 直接处理指定 DEB
```

Docker：把下载的 DEB 放进 `./data/`，然后：

```sh
docker compose run --rm installer
```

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
指南输入、处理导出 configured DEB）。Docker 镜像构建未验证
（开发机无 Docker），Dockerfile/docker-compose.yml 已提供，
使用前请自行 `docker compose build` 验证。
