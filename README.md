# Apple TV 3 Modernization

[English-only README](README_EN.md)

Independent open-source applications for **jailbroken Apple TV 3 (A1469 / AppleTV3,2)**. Each app is independently installable, has its own version and release, and shares the same voluntary [GitHub Sponsors](https://github.com/sponsors/ABoringBlog) entry point.

面向已越狱 Apple TV 3 的独立开源应用集合。各应用分别构建、安装与发布，共享自愿赞助入口。

## Available applications / 已发布应用

| App | Description / 功能 | Release |
| --- | --- | --- |
| **[RetroReel3](#retroreel3-jellyfin-client)** | Independent, unofficial native client for Jellyfin / 非官方 Jellyfin 原生客户端 | [v0.5.101-public1](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/v0.5.102-public1) |
| **[Clock](Clock/)** | Native standalone clock / 原生独立时钟 | [clock-v0.1.5](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/clock-v0.1.5) |
| **[Weather](Weather/)** | Native weather, English + 中文; requires Mac ATV3Bridge 24/7 / 原生天气，依赖 Mac 24 小时桥接 | [weather-v1.0.0-public2](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/weather-v1.0.0-public2) |
| **[Radio](Radio/)** | Native Internet Radio, English + 中文; requires Mac ATV3Bridge Radio / 原生网络电台，依赖 Mac Bridge | [radio-v0.3.1-public2](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/radio-v0.3.1-public2) |
| **[CloudTune / 云律音乐](CloudTune/)** | Independent music client, English + 中文; phone-input search in 1.1 / 独立音乐客户端，1.1 已接入手机输入搜索 | [cloudtune-v1.1.0-public2](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/cloudtune-v1.1.0-public2) |
| **[Folia for Apple TV 3 / Folia Mac 桥接](Folia/)** | Unofficial Apple TV 3 Folia receiver. **Requires a separate modified Folia app running on an awake Mac**, not a standalone ATV music app / 需要 Mac Bridge | [Source preview](Folia/) |
| **[Phone Remote & Text Input](PhoneRemoteInput/)** | iPhone Control Center Remote + keyboard input for ATV3 / iPhone 控制中心遥控器 + 手机文字输入 | [phone-remote-input-v1.0.0-public1](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/phone-remote-input-v1.0.0-public1) |
| **[ATV3 DEB Installer](DebInstaller/)** | DEB 配置安装程序 / DEB configurator & installer (Mac GUI / Linux-Docker TUI / Windows GUI, English + 中文; Mac only tested on macOS 12.7) | [deb-installer-v0.2.0-mac](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/deb-installer-v0.2.0-mac) |
| **[ATV3 Universal Bridge](#atv3-universal-bridge--通用桥接)** | Configurable Mac bridge for ATV3 apps (Jellyfin audio, Weather, Radio, CloudTune, CloudPhotos, remote, volume, screen recorder) / ATV3 应用通用可配置桥接 | [bridge-v0.1.0-intel](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/bridge-v0.1.0-intel) |

**All apps are free and do not require sponsorship. / 所有应用免费，赞助完全自愿。**

> **Weather architecture note / Weather 架构说明：** the current Weather app requires a Mac running ATV3Bridge continuously (24/7) for fresh live data. / 当前 Weather 需要一台 Mac 24 小时运行 ATV3Bridge 才能持续获取实时天气。

> **Radio architecture note / Radio 架构说明：** the current Radio app requires a Mac running ATV3Bridge Radio continuously for directory/search/favorites/recent data. / 当前 Radio 需要一台 Mac 持续运行 ATV3Bridge Radio 才能正常浏览、搜索、收藏和读取最近播放。

> **CloudTune architecture note / 云律音乐架构说明：** CloudTune 1.1 requires a Mac running CloudTune Bridge continuously and a compatible local upstream API. iPhone Remote keyboard/search integration uses the separate Phone Remote & Text Input module. / CloudTune 1.1 需要 Mac 持续运行 CloudTune Bridge 和兼容的本地 API；iPhone 遥控和文字输入由独立 Phone Remote & Text Input 模块提供。

> **Phone Remote & Text Input note / 手机遥控与输入说明：** the module emulates a modern Companion Link target on the Mac and relays verified input to the ATV3 through a loopback-only MobileSubstrate injector plus an SSH tunnel. / 该模块由 Mac 提供 Companion Link，并通过仅回环监听的 ATV3 MobileSubstrate injector 与 SSH tunnel 转发遥控和文字输入；核心遥控与文字输入链路均已真机验证。

---

## ATV3 DEB Installer / DEB 安装程序

> **本安装程序全部依靠 Muse 完成。只在 macOS 12.7 测试过，其他 macOS 版本未验证。**

手动从 GitHub 下载 DEB 后，你可以自己安装，也可以把 DEB 上传到安装程序。安装程序会根据 DEB 识别软件，只显示该软件需要的输入项；每一项单独填写并带指南（是什么、为什么需要、怎么获得、格式示例、校验规则），输入并确认保存后才进入下一项，可返回修改，未完成可恢复。全部收集后处理 DEB 并导出 `*-configured.deb`，随后询问是否直接 SSH 上传：选是则上传、安装并重启 ATV 主界面（不做验证）；选否只导出。

版本（全部支持中英文切换 / all with English + Chinese language switching）：Mac 图形界面（[DMG 下载 / DMG](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/deb-installer-v0.2.0-mac)，源码 [DebInstaller/](DebInstaller/)）、Linux/Docker 命令行图形化界面 TUI（[下载 / Download](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/deb-installer-v0.2.0-linux)，源码 [DebInstaller-linux/](DebInstaller-linux/)）、Windows 图形界面（[下载 / Download](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/deb-installer-v0.2.0-windows)，源码 [DebInstaller-windows/](DebInstaller-windows/)）。

> **English:** Download a DEB manually from GitHub and either install it yourself or give it to this installer. The installer identifies the app from the DEB, shows only the fields that app needs — one field per step, each with a guide (what it is, why it is needed, how to get it, format example, validation rules). Confirm and save each value before moving to the next; you can go back and edit, and an unfinished session can be resumed. After all fields are collected it processes the DEB and exports a configured DEB, then asks whether to SSH-upload it directly: yes = upload, install and restart the ATV main interface (no verification); no = export only. **All three installers were built entirely by Muse. The Mac version was only tested on macOS 12.7.**

---

## ATV3 Universal Bridge / 通用桥接

**Mac 版已发布：** [ATV3 Universal Bridge 0.1.0 Intel DMG](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/bridge-v0.1.0-intel)。统一可配置 Bridge，整合 Jellyfin 音频、Weather、Radio、CloudTune/网易云、CloudPhotos/iCloud、iPhone 遥控、音量、录屏等服务；配对/缓存密钥首次设置自动生成，公开版不含私人地址、账号或密钥。**只在 Intel macOS 12.7.6 测试过，其他 macOS 与 Apple Silicon 未验证。**

**Windows 版已发布：** [ATV3 Bridge Windows exe](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/bridge-v0.2.0-windows)（源码 Bridge-windows/）。全部由 Muse 开发测试。测试环境：Surface Windows 11、Python 3.13、Node 26、ffmpeg 9.1、Apple TV 3 (A1469) 局域网真机，2026-12-20 全功能测试。**Linux/Docker 版已发布：** [ATV3 Bridge Linux/Docker 源码](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/bridge-v0.2.0-linux-docker)（源码 Bridge-linux/）。全部由 Muse 开发测试。测试环境：Alpine Linux 3.25.1（UTM）、Ubuntu 24.04（QEMU）、Docker（Colima，Intel macOS 12.7.6 桥接局域网），Apple TV 3 (A1469) 真机，2026-12-20 全功能测试。注意：Jellyfin Server 官方组件在 Alpine/musl 上不可靠，建议 glibc 发行版（Debian/Ubuntu）或 Docker。

> **English:** The Mac build is released as the [ATV3 Universal Bridge 0.1.0 Intel DMG](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/bridge-v0.1.0-intel): one configurable bridge for Jellyfin audio, Weather, Radio, CloudTune, CloudPhotos/iCloud, iPhone Remote, volume and screen recording, with per-user keys generated on first setup and no private addresses, accounts or keys in the public build. **Only tested on Intel macOS 12.7.6; other macOS versions and Apple Silicon are unverified.** Windows build released: [ATV3 Bridge Windows exe](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/bridge-v0.2.0-windows) (source in Bridge-windows/), developed and tested entirely by Muse on Surface Windows 11 / Python 3.13 / Node 26 / ffmpeg 9.1 with a real Apple TV 3 (A1469) on LAN, 2026-12-20. Linux/Docker released: [ATV3 Bridge Linux/Docker source](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/bridge-v0.2.0-linux-docker) (source in Bridge-linux/), developed and tested entirely by Muse on Alpine Linux 3.25.1 (UTM), Ubuntu 24.04 (QEMU) and Docker (Colima on Intel macOS 12.7.6, bridged LAN) with a real Apple TV 3 (A1469), 2026-12-20 full-function tests. Note: the official Jellyfin Server component is unreliable on Alpine/musl; use a glibc distribution (Debian/Ubuntu) or Docker.

---

## RetroReel3 (Jellyfin client)

**Current ATV3 Jellyfin release: v0.5.102-public1.** **Four Library covers per row / 每行四个 Library**, with corresponding native focus and navigation. Includes newer development UI and playback lifecycle fixes; long-run stability is not certified. **Audio is output by a separate Mac ATV3 Audio Bridge**, while video and UI run on ATV3. The DEB alone is not a complete playback setup: media with a selected audio track may not start at all until a compatible paired Mac bridge verifies its audio cache. / 仅安装 DEB 并非完整播放方案；带音轨的媒体需要兼容、已配对的 Mac 桥接服务完成音频缓存验证才可能开始播放。 Private bridge services and pairing credentials are not included. See [release notes / 发布说明](docs/jellyfin-v0.5.102-public1.md).

![RetroReel3 original app icon (own design, not the Jellyfin logo)](Branding/RetroReel3Icon.png)

**An unofficial native Jellyfin client for jailbroken Apple TV 3 (A1469).**

**适用于已越狱 Apple TV 3（A1469）的独立第三方 Jellyfin 原生客户端。**

*Independent community project; not affiliated with or endorsed by Jellyfin or Apple.*

Native Jellyfin appliance for jailbroken **Apple TV 3 (A1469 / AppleTV3,2)**. Not an AirPlay receiver, browser wrapper, or tvOS application.

适用于已越狱 **Apple TV 3（A1469 / AppleTV3,2）** 的原生 Jellyfin 客户端，不依赖 AirPlay 或网页封装。

### Compatibility / 兼容性

- Tested hardware and firmware: **AppleTV3,2 / A1469, Apple TV Software 7.9, build 12H1006 (iOS 8.4.4)**.
- The native playback baseline was tested on physical hardware. The private 0.5.101 user interface was verified on physical hardware; the privacy-neutral public build has passed offline tests but has not undergone an independent physical-device acceptance test.
- Other models, firmware builds and jailbreak environments are not validated.

已在上述设备型号和系统版本完成原生播放基础版真机验证。当前品牌版本已完成构建和离线测试；不保证其他型号或固件兼容。

### Install / 安装

Download the `.deb` file and `SHA256SUMS` from the [RetroReel3 v0.5.102 Release](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases/tag/v0.5.102-public1). On your Mac/Linux computer, verify the SHA256 listed in `SHA256SUMS`, then run:

从 RetroReel3 v0.5.102 Release 下载 `.deb` 和 `SHA256SUMS`，先校验哈希，再在 Mac/Linux 终端执行：

```sh
scp org.jellyfin.atv3_0.5.101-public1_iphoneos-arm.deb root@APPLE_TV_IP:/var/root/
ssh root@APPLE_TV_IP 'dpkg -i /var/root/org.jellyfin.atv3_0.5.101-public1_iphoneos-arm.deb && launchctl stop com.apple.frontrow && launchctl start com.apple.frontrow'
```

Replace `APPLE_TV_IP` with the target Apple TV's local address. Requires jailbreak, root SSH and `dpkg`. Restart only the FrontRow host, not the entire device.

把 `APPLE_TV_IP` 换成 Apple TV 的局域网地址。需要已越狱、SSH root 权限及 `dpkg`。只重启 FrontRow，不重启整机。

> The legacy Apple TV 3 curl/SSL stack may not connect to modern GitHub HTTPS. Download on a computer and transfer by SCP instead.
>
> ATV3 内置的旧版 curl/SSL 可能无法连接 GitHub HTTPS，建议电脑下载后通过 SCP 传入。

**Upgrade safety / 升级兼容：** Package ID (org.jellyfin.atv3), internal bundle path, principal class and saved session keys remain unchanged for existing installations. The current release updates the libraries UI and configurable bridge endpoint. / 本版本升级 Libraries 界面及可配置 Bridge 地址，包标识和路径不变。

### Features / 功能

- Jellyfin server login and media-library navigation / 登录、浏览电影与电视剧
- Native Apple TV player with DirectPlay, DirectStream/remux and server transcoding / 原生播放及三种播放协商
- Playback controls, progress reporting and resume / 播放控制、进度上报、断点续播
- Audio track selection and server-rendered subtitles / 音轨切换与服务器字幕处理

The current client may require server video transcoding when subtitles are selected. See [playback architecture](docs/playback-architecture.md) and [subtitle architecture](docs/subtitle-architecture.md).

当前选择字幕时可能需要服务器烧录字幕，详见播放与字幕架构说明。

### Build / 编译

Requires macOS, Xcode Command Line Tools, a compatible Theos/iPhoneOS SDK and Python 3.

```sh
make shell
Scripts/package.sh build/iPhoneOS11.4.sdk-ios8.0/Jellyfin.frappliance build/package-local
JF_PACKAGE=build/package-local/org.jellyfin.atv3_0.5.101-public1_iphoneos-arm.deb make test-offline test-asan
```

Use a fresh output directory for each `Scripts/package.sh` invocation. The project has no dependency on redistributing Apple system binaries or proprietary SDKs.

`Scripts/package.sh` 每次应指定不存在的新输出目录。不要将 Apple 系统二进制或专有 SDK 上传到公开仓库。

### Optional developer probes / 可选开发诊断

The legacy network/presentation probes are **disabled unless explicitly enabled**. They do not contain a personal LAN address. The public binary uses a loopback-only URL for diagnostic probes. Developers who need remote probe traffic must modify and rebuild the diagnostic origin. The standalone synthetic probe server is not distributed in this release. Normal Jellyfin playback does not use this setting.

开发诊断探针默认不启动；要运行专门的实验，需自行指定诊断服务器地址。普通播放不需要此配置。

### License and third-party rights / 许可证与第三方权利

The original RetroReel3 and Clock source code and project documentation authored by ABoringBlog are released under the [PolyForm Noncommercial 1.0.0](LICENSE). Commercial use outside the permitted purposes requires separate permission from the copyright holder. Third-party assets, logos, trademarks, Apple system frameworks and the Jellyfin name or logo are not relicensed by this repository. This is an independent community client, not an official Jellyfin project. Check the rights to any included third-party graphics before reuse or redistribution.

ABoringBlog 原创的 RetroReel3、Clock 源码及项目文档采用 [PolyForm Noncommercial 1.0.0](LICENSE)。超出许可证允许用途的商业使用须另行取得版权方授权。该授权不涵盖第三方素材、商标、Apple 系统框架及 Jellyfin 名称/标志。本项目为独立社区客户端，并非 Jellyfin 官方项目。复用或重新分发第三方图像前请确认授权。

### Project notes / 项目文档

The historical [PROGRESS.md](PROGRESS.md) and [docs](docs/) record development stages; older passages may describe pre-device prototypes and should not be interpreted as the current release status. See the [Releases](https://github.com/ABoringBlog/Apple-TV-A1469-Jellyfin-Client-and-some-plugins/releases) page for published versions.

历史开发记录可能描述早期尚未真机验证的状态，请以最新 Release 为准。
