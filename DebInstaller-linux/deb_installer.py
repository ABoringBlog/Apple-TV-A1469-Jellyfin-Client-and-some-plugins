#!/usr/bin/env python3
"""ATV3 DEB installer (Mac first; stdlib only, portable core for Docker/Linux/Windows).

Flow: user downloads a .deb manually (may install it themselves), or gives it to
this installer. The installer identifies the app from the DEB control data,
shows only the fields that app needs -- one field per step, each with a guide
(what / why / how to obtain / format example / validation). A value must be
entered and confirmed/saved before the next step; steps can be revisited and
an unfinished session can be resumed. After all fields are collected the DEB
is processed (config files injected into data.tar), the processed DEB is
exported, and the user is asked whether to SSH-upload it directly: yes =
upload + install + restart the ATV main interface, no verification; no =
export only.

Interface language: Chinese (zh, default) or English (en), selected with
--lang, the ATV3_INSTALLER_LANG environment variable, or (in the TUI) the
in-app language switch. Every guide and message exists in both languages.

No Folia. No NAS dependency. No private data is baked in: every value comes
from the user in this session; pairing/token keys are generated locally.
"""
import argparse, hashlib, io, ipaddress, json, os, plistlib, re, secrets
import subprocess, sys, tarfile, time
from pathlib import Path

__version__ = "0.2.0"
PREF = "/var/mobile/Library/Preferences/"
LANG_ENV = "ATV3_INSTALLER_LANG"
LANGS = ("zh", "en")

def normalize_lang(value):
    """'en', 'en_US', 'English' -> 'en'; 'zh', 'zh-CN', '中文' -> 'zh'; else None."""
    if not value:
        return None
    v = str(value).strip().lower().replace("-", "_")
    if v.startswith("en") or v == "english":
        return "en"
    if v.startswith("zh") or v in ("中文", "chinese"):
        return "zh"
    return None

def resolve_lang(explicit=None):
    """--lang beats $ATV3_INSTALLER_LANG beats the zh default.

    Raises ValueError (bilingual message) on an unrecognized value.
    """
    for candidate in (explicit, os.environ.get(LANG_ENV)):
        if candidate:
            lang = normalize_lang(candidate)
            if lang is None:
                raise ValueError(
                    "不支持的语言 %r，请用 en 或 zh / "
                    "Unsupported language %r, use en or zh" % (candidate, candidate))
            return lang
    return "zh"

def _lang(lang):
    """Normalize an optional lang argument (None -> env/default)."""
    return normalize_lang(lang) or resolve_lang()

def tr(lang, zh, en):
    return en if _lang(lang) == "en" else zh

# ---------------------------------------------------------------- field guides
# key: (title, what, why, how, example, check, validator, default, optional)
FIELDS = {
 "host": ("Bridge 主机局域网地址",
   "运行 ATV3 Universal Bridge 的电脑在局域网中的 IPv4 地址。",
   "ATV 上的应用靠这个地址连接 Bridge 服务，写错就连不上。",
   "Mac：系统偏好设置 → 网络 → 已连接的网卡 → IP 地址；或终端执行 ipconfig getifaddr en0。",
   "192.168.1.15", "局域网 IPv4，不带端口、不用 127.0.0.1。", "lan_ip", "", False),
 "radioPort": ("电台 Bridge 端口",
   "Bridge 上电台服务监听的 TCP 端口。",
   "写入 Radio 的连接地址，须与 Bridge 设置一致。",
   "没改过 Bridge 设置就保留默认值 8100；改过请查 Bridge 设置页的电台端口。",
   "8100", "1024–65535 的整数。", "port", "8100", False),
 "musicPort": ("网易云 Bridge 端口",
   "Bridge 上 CloudTune/网易云服务监听的 TCP 端口。",
   "写入 CloudTune 的连接地址，须与 Bridge 设置一致。",
   "没改过 Bridge 设置就保留默认值 8101；改过请查 Bridge 设置页的音乐端口。",
   "8101", "1024–65535 的整数。", "port", "8101", False),
 "weatherPort": ("天气 Bridge 端口",
   "Bridge 上天气服务监听的 TCP 端口。",
   "写入 Weather 的连接地址，须与 Bridge 设置一致。",
   "没改过 Bridge 设置就保留默认值 8099；改过请查 Bridge 设置页的天气端口。",
   "8099", "1024–65535 的整数。", "port", "8099", False),
 "server": ("Jellyfin 服务器地址",
   "Jellyfin 服务器的基础地址（协议+主机+端口）。",
   "预填到 ATV 的 Jellyfin 客户端，打开即可登录。",
   "复制浏览器里正常打开 Jellyfin 的地址，去掉 /web 及后面的部分。",
   "http://192.168.1.15:8096", "http/https 地址，不含账号、查询串。", "url", "", False),
 "jfUser": ("Jellyfin 用户名（可空）",
   "在电视上观看用的 Jellyfin 账号名。",
   "预填登录账号，密码仍只在电视上输入。",
   "Jellyfin 控制台 → 用户，查看账号名；不想预填直接留空。",
   "viewer", "可空；非空为单行文字。", "text", "", True),
 "win": ("Windows 发送端地址",
   "运行 Display 发送端的 Windows 电脑局域网 IPv4。",
   "Display 应用靠它连接发送端。",
   "Windows 终端输入 ipconfig，查看已连接网卡的 IPv4 地址。",
   "192.168.1.30", "局域网 IPv4，不带端口。", "lan_ip", "", False),
 "atv": ("Apple TV 地址",
   "Apple TV 在局域网中的 IPv4 地址。",
   "SSH 上传安装的目标设备。",
   "Apple TV 设置 → 通用 → 关于本机，查看 IP 地址。",
   "192.168.1.20", "局域网 IPv4，不带端口、不用 127.0.0.1。", "lan_ip", "", False),
 "sshUser": ("ATV SSH 用户",
   "登录 ATV 的 SSH 账号，安装 DEB 需要 root。",
   "决定 SSH 登录身份，权限不足无法安装。",
   "越狱 ATV 一般为 root；不确定可在已登录的 ATV 终端执行 whoami。",
   "root", "英文/数字/点/下划线/短横线，1–64 位。", "user", "root", False),
 "sshPort": ("ATV SSH 端口",
   "ATV 上 SSH 服务监听的端口。",
   "SSH 连接目标端口，写错连不上。",
   "没改过就保留 22；改过请查 ATV 上 SSH 服务配置的 Port。",
   "22", "1–65535 的整数。", "ssh_port", "22", False),
 "sshKey": ("ATV SSH 私钥路径",
   "已授权登录 ATV 的 SSH 私钥文件（不是 .pub）。",
   "用密钥免密登录 ATV 上传安装。",
   "Finder 按 ⌘⇧G 打开 ~/.ssh，选择已授权的私钥；有口令先在终端 ssh-add。",
   "~/.ssh/id_ed25519", "文件存在且为私钥；不粘贴密钥内容。", "keyfile", "~/.ssh/id_ed25519", False),
 "known": ("ATV 主机记录文件",
   "保存已核实 ATV 主机公钥的 known_hosts 文件。",
   "避免 SSH 连到错误设备。",
   "先在终端 ssh 一次 ATV 并核实指纹后接受；文件默认 ~/.ssh/known_hosts。",
   "~/.ssh/known_hosts", "文件可读。", "file", "~/.ssh/known_hosts", False),
}

FIELDS_EN = {
 "host": ("Bridge host LAN address",
   "The LAN IPv4 address of the computer running the ATV3 Universal Bridge.",
   "Apps on the Apple TV connect to the Bridge at this address; a wrong address means no connection.",
   "Mac: System Settings → Network → the connected interface → IP address; or run ipconfig getifaddr en0 in Terminal.",
   "192.168.1.15", "LAN IPv4, no port, not 127.0.0.1.", "lan_ip", "", False),
 "radioPort": ("Radio Bridge port",
   "The TCP port the Radio service on the Bridge listens on.",
   "Written into Radio's connection address; it must match the Bridge setting.",
   "If you never changed the Bridge settings, keep the default 8100; otherwise check the Radio port on the Bridge settings page.",
   "8100", "An integer from 1024 to 65535.", "port", "8100", False),
 "musicPort": ("NetEase Cloud Music Bridge port",
   "The TCP port the CloudTune / NetEase Cloud Music service on the Bridge listens on.",
   "Written into CloudTune's connection address; it must match the Bridge setting.",
   "If you never changed the Bridge settings, keep the default 8101; otherwise check the music port on the Bridge settings page.",
   "8101", "An integer from 1024 to 65535.", "port", "8101", False),
 "weatherPort": ("Weather Bridge port",
   "The TCP port the Weather service on the Bridge listens on.",
   "Written into Weather's connection address; it must match the Bridge setting.",
   "If you never changed the Bridge settings, keep the default 8099; otherwise check the Weather port on the Bridge settings page.",
   "8099", "An integer from 1024 to 65535.", "port", "8099", False),
 "server": ("Jellyfin server address",
   "The base address of the Jellyfin server (scheme + host + port).",
   "Pre-filled into the Jellyfin client on the Apple TV so it opens ready to sign in.",
   "Copy the address that opens Jellyfin in your browser, removing /web and everything after it.",
   "http://192.168.1.15:8096", "An http/https address with no credentials or query string.", "url", "", False),
 "jfUser": ("Jellyfin username (optional)",
   "The Jellyfin account name used for watching on the TV.",
   "Pre-fills the sign-in account; the password is still entered only on the TV.",
   "Check the account name under Jellyfin Dashboard → Users; leave it empty if you do not want it pre-filled.",
   "viewer", "May be empty; otherwise a single line of text.", "text", "", True),
 "win": ("Windows sender address",
   "The LAN IPv4 address of the Windows PC running the Display sender.",
   "The Display app connects to the sender at this address.",
   "In a Windows terminal, run ipconfig and read the IPv4 address of the connected adapter.",
   "192.168.1.30", "LAN IPv4, no port.", "lan_ip", "", False),
 "atv": ("Apple TV address",
   "The LAN IPv4 address of the Apple TV.",
   "The target device for the SSH upload and install.",
   "On the Apple TV, open Settings → General → About and check the IP address.",
   "192.168.1.20", "LAN IPv4, no port, not 127.0.0.1.", "lan_ip", "", False),
 "sshUser": ("Apple TV SSH user",
   "The SSH account for signing in to the Apple TV; installing a DEB requires root.",
   "Determines the SSH login identity; insufficient privileges cannot install.",
   "A jailbroken Apple TV normally uses root; if unsure, run whoami in a signed-in Apple TV terminal.",
   "root", "Letters, digits, dot, underscore or hyphen, 1–64 characters.", "user", "root", False),
 "sshPort": ("Apple TV SSH port",
   "The port the SSH service on the Apple TV listens on.",
   "The SSH connection target port; a wrong port cannot connect.",
   "Keep 22 if unchanged; otherwise check the Port value in the SSH service configuration on the Apple TV.",
   "22", "An integer from 1 to 65535.", "ssh_port", "22", False),
 "sshKey": ("Apple TV SSH private key path",
   "The SSH private key file already authorized to sign in to the Apple TV (not the .pub file).",
   "Signs in to the Apple TV without a password to upload and install.",
   "In Finder press Cmd+Shift+G, open ~/.ssh, and choose the authorized private key; if it has a passphrase, run ssh-add in Terminal first.",
   "~/.ssh/id_ed25519", "The file exists and is a private key; do not paste key contents.", "keyfile", "~/.ssh/id_ed25519", False),
 "known": ("Apple TV host record file",
   "The known_hosts file holding the verified Apple TV host public key.",
   "Prevents SSH from connecting to the wrong device.",
   "SSH to the Apple TV once in Terminal, verify the fingerprint, and accept it; the file defaults to ~/.ssh/known_hosts.",
   "~/.ssh/known_hosts", "The file is readable.", "file", "~/.ssh/known_hosts", False),
}

def fields_for(lang=None):
    return FIELDS_EN if _lang(lang) == "en" else FIELDS

def validate(kind, v, optional=False, lang=None):
    v = (v or "").strip()
    if not v:
        return None if optional else tr(lang, "不能为空", "Must not be empty")
    if kind == "lan_ip":
        try: ip = ipaddress.ip_address(v)
        except ValueError: return tr(lang, "不是有效 IP 地址", "Not a valid IP address")
        if ip.version != 4 or ip.is_loopback or not ip.is_private:
            return tr(lang, "必须是局域网 IPv4（不用 127.0.0.1）",
                      "Must be a LAN IPv4 address (not 127.0.0.1)")
    elif kind in ("port", "ssh_port"):
        lo = 1024 if kind == "port" else 1
        if not v.isdigit() or not (lo <= int(v) <= 65535):
            return tr(lang, "%d–65535 的整数" % lo,
                      "An integer from %d to 65535" % lo)
    elif kind == "url":
        if not re.fullmatch(r"https?://[A-Za-z0-9.\-]+(:\d{1,5})?(/[A-Za-z0-9._\-/]*)?", v):
            return tr(lang, "形如 http://192.168.1.15:8096，不含账号/查询串",
                      "Like http://192.168.1.15:8096, with no credentials or query string")
    elif kind == "user":
        if not re.fullmatch(r"[A-Za-z0-9_.][A-Za-z0-9_.\-]{0,63}", v):
            return tr(lang, "1–64 位英文/数字/点/下划线/短横线",
                      "1–64 letters, digits, dots, underscores or hyphens")
    elif kind in ("keyfile", "file"):
        p = Path(v).expanduser()
        if not p.is_file():
            return tr(lang, "文件不存在：%s" % p, "File does not exist: %s" % p)
        if kind == "keyfile" and v.endswith(".pub"):
            return tr(lang, "这是公钥，请选私钥文件",
                      "That is a public key; choose the private key file")
    elif kind == "text":
        if any(ord(c) < 32 for c in v):
            return tr(lang, "单行文字", "A single line of text")
    return None

# ---------------------------------------------------------------- app registry
# package-name substring -> (display, [field keys], config builder name)
APPS = [
 ("org.atv3.weather",        "Weather 天气",        ["host", "weatherPort"], "weather"),
 ("org.atv3.internetradio",  "Radio 网络电台",      ["host", "radioPort"],   "radio"),
 ("org.atv3.cloudtune",      "CloudTune 网易云",    ["host", "musicPort"],   "music"),
 ("org.jellyfin.atv3",       "Jellyfin 客户端",     ["host", "server", "jfUser"], "jellyfin"),
 ("org.atv3.clock",          "Clock 时钟",          [],                      "none"),
 ("org.atv3.cloudphotos",    "CloudPhotos 照片",    ["host"],                "universal"),
 ("org.atv3.screenrecorder", "ScreenRecorder 录屏", ["host"],                "recorder"),
 ("org.atv3.display",        "Display 显示",        ["host", "win"],         "display"),
 ("org.atv3.volume",         "Volume 音量",         ["host"],                "universal"),
]
APP_NAMES_EN = {
 "org.atv3.weather":        "Weather",
 "org.atv3.internetradio":  "Radio (Internet Radio)",
 "org.atv3.cloudtune":      "CloudTune (NetEase Cloud Music)",
 "org.jellyfin.atv3":       "Jellyfin Client",
 "org.atv3.clock":          "Clock",
 "org.atv3.cloudphotos":    "CloudPhotos",
 "org.atv3.screenrecorder": "ScreenRecorder",
 "org.atv3.display":        "Display",
 "org.atv3.volume":         "Volume",
}
SSH_FIELDS = ["atv", "sshUser", "sshPort", "sshKey", "known"]

def build_config(kind, v):
    """Return {absolute_path_in_deb: bytes} config files to inject."""
    host = v.get("host", "")
    if kind == "weather":
        return {"/var/root/.atv3-weather-bridge-url":
                ("http://%s:%s/v1/weather\n" % (host, v["weatherPort"])).encode()}
    if kind == "radio":
        return {"/var/root/.atv3-radio-bridge-url":
                ("http://%s:%s\n" % (host, v["radioPort"])).encode()}
    if kind == "music":
        return {"/var/root/.atv3-cloudtune-bridge-url":
                ("http://%s:%s\n" % (host, v["musicPort"])).encode()}
    if kind == "jellyfin":
        out = {PREF + "org.jellyfin.atv3.bridge.plist":
               plistlib.dumps({"AudioBridgeURL": "http://%s:8899" % host})}
        cfg = {"server": v["server"], "allowHTTP": v["server"].startswith("http://")}
        if v.get("jfUser"): cfg["username"] = v["jfUser"]
        out[PREF + "org.jellyfin.atv3.plist"] = plistlib.dumps({"ServerConfiguration": cfg})
        return out
    if kind == "universal":
        return {PREF + "org.atv3.universal.plist": plistlib.dumps({"MacHost": host})}
    if kind == "display":
        return {PREF + "org.atv3.universal.plist":
                plistlib.dumps({"MacHost": host, "WindowsHost": v["win"]})}
    if kind == "recorder":
        return {PREF + "org.atv3.screenrecorder.control.plist": plistlib.dumps(
            {"host": host, "port": 8910, "bearer_token": secrets.token_hex(32)})}
    return {}

# ---------------------------------------------------------------- DEB handling
def parse_ar(data, lang=None):
    if data[:8] != b"!<arch>\n":
        raise ValueError(tr(lang, "不是 DEB 文件（ar 头不正确）",
                            "Not a DEB file (bad ar header)"))
    members, off = [], 8
    while off + 60 <= len(data):
        hdr = data[off:off+60]
        name = hdr[0:16].decode(errors="replace").strip().rstrip("/")
        size = int(hdr[48:58].decode().strip())
        members.append((name, data[off+60:off+60+size]))
        off += 60 + size + (size & 1)
    return members

def write_ar(members):
    out = io.BytesIO(); out.write(b"!<arch>\n")
    for name, blob in members:
        hdr = ("%-16s%-12d%-6d%-6d%-8o%-10d`\n" %
               (name + "/", 0, 0, 0, 0o100644, len(blob))).encode()
        out.write(hdr); out.write(blob)
        if len(blob) & 1: out.write(b"\n")
    return out.getvalue()

def read_control(members, lang=None):
    for name, blob in members:
        if name.startswith("control.tar"):
            with tarfile.open(fileobj=io.BytesIO(blob)) as tf:
                for m in tf.getmembers():
                    if m.name.rstrip("/").endswith("control"):
                        text = tf.extractfile(m).read().decode(errors="replace")
                        return dict(re.findall(r"^([\w-]+):\s*(.*)$", text, re.M))
    raise ValueError(tr(lang, "DEB 缺少 control 信息",
                        "DEB is missing its control information"))

def identify(control, lang=None):
    pkg = control.get("Package", "")
    for sub, disp, fields, kind in APPS:
        if sub in pkg:
            if _lang(lang) == "en":
                disp = APP_NAMES_EN.get(sub, disp)
            return disp, fields, kind
    return (control.get("Name") or pkg or
            tr(lang, "未知应用", "Unknown app")), [], "none"

def process_deb(src_bytes, config_files, lang=None):
    """Inject config files into data.tar.*, return new DEB bytes."""
    members = parse_ar(src_bytes, lang)
    out = []
    for name, blob in members:
        if name.startswith("data.tar") and config_files:
            mode = {"data.tar.gz": "w:gz", "data.tar.xz": "w:xz",
                    "data.tar.bz2": "w:bz2", "data.tar": "w"}.get(name)
            if mode is None:
                raise ValueError(tr(
                    lang,
                    "不支持的数据压缩格式 %s，请换 gz/xz 的 DEB" % name,
                    "Unsupported data compression %s; use a gz/xz DEB" % name))
            buf = io.BytesIO()
            with tarfile.open(fileobj=io.BytesIO(blob)) as tf_in, \
                 tarfile.open(fileobj=buf, mode=mode) as tf_out:
                skip = {p.lstrip("/") for p in config_files}
                for m in tf_in.getmembers():
                    if m.name.lstrip("./") in skip: continue
                    tf_out.addfile(m, tf_in.extractfile(m) if m.isfile() else None)
                for path, content in config_files.items():
                    ti = tarfile.TarInfo("." + path)
                    ti.size = len(content); ti.mode = 0o644
                    ti.mtime = int(time.time()); ti.uname = ti.gname = "root"
                    ti.uid = ti.gid = 0
                    tf_out.addfile(ti, io.BytesIO(content))
            blob = buf.getvalue()
        out.append((name, blob))
    return write_ar(out)

# ---------------------------------------------------------------- wizard
class Session:
    def __init__(self, state_path):
        self.path = Path(state_path)
        self.data = json.loads(self.path.read_text()) if self.path.exists() else {}
    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1))
        os.replace(tmp, self.path)

def ask_field(key, current, ask=input, say=print, lang=None):
    lang = _lang(lang)
    title, what, why, how, example, check, kind, default, optional = fields_for(lang)[key]
    while True:
        say("\n=== %s ===" % title)
        if lang == "en":
            say("What: %s\nWhy it is needed: %s\nHow to get it: %s\n"
                "Format example: %s\nValidation: %s"
                % (what, why, how, example, check))
            prompt = ("Enter %s%s (Enter for %s, b for previous step, "
                      "q to save and quit): "
                      % (title, ", may be empty" if optional else "",
                         (current or default) or "none"))
        else:
            say("是什么：%s\n为什么需要：%s\n怎么获得：%s\n格式示例：%s\n校验：%s"
                % (what, why, how, example, check))
            prompt = ("输入%s%s（回车用 %s，输入 b 返回上一步，q 保存退出）: "
                      % (title, "，可留空" if optional else "",
                         (current or default) or "无"))
        raw = ask(prompt).strip()
        if raw.lower() in ("b", "q"): return raw.lower(), current
        value = raw if raw else (current or default)
        err = validate(kind, value, optional, lang)
        if err:
            say(tr(lang, "✗ %s，请重新输入。" % err,
                   "✗ %s. Please re-enter." % err)); continue
        if lang == "en":
            confirm = ask("Save \"%s = %s\"? (y save and continue / "
                          "n re-enter / b back) "
                          % (title, value or "(empty)")).strip().lower()
        else:
            confirm = ask("确认保存「%s = %s」？(y 保存进入下一步 / n 重新输入 / b 返回) "
                          % (title, value or "（空）")).strip().lower()
        if confirm == "y": return "ok", value
        if confirm == "b": return "b", current

def collect(fields, values, ask=input, say=print, lang=None):
    """One field per step; confirm/save before next; back/edit; resumable."""
    i = 0
    while i < len(fields):
        status, value = ask_field(fields[i], values.get(fields[i], ""), ask, say, lang)
        if status == "q": return False
        if status == "b":
            i = max(0, i - 1); continue
        values[fields[i]] = value
        i += 1
    return True

def ssh_install(deb_path, v, say=print, lang=None):
    remote = "/tmp/" + Path(deb_path).name
    base = ["-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "IdentitiesOnly=yes",
            "-o", "UserKnownHostsFile=%s" % Path(v["known"]).expanduser(),
            "-i", str(Path(v["sshKey"]).expanduser()), "-P", v["sshPort"]]
    target = "%s@%s" % (v["sshUser"], v["atv"])
    say(tr(lang, "上传 %s → %s:%s" % (deb_path, target, remote),
           "Uploading %s → %s:%s" % (deb_path, target, remote)))
    subprocess.run(["scp"] + base + [str(deb_path), "%s:%s" % (target, remote)], check=True)
    ssh_base = base[:-2] + ["-p", v["sshPort"]]
    cmd = ("dpkg -i %s; rm -f %s; "
           "killall AppleTV 2>/dev/null; killall Lowtide 2>/dev/null; true" % (remote, remote))
    say(tr(lang, "SSH 安装并重启主界面…",
           "Installing over SSH and restarting the main interface…"))
    subprocess.run(["ssh", "-T"] + ssh_base + [target, cmd], check=True)
    say(tr(lang, "已上传安装并重启主界面（按要求不做验证）。",
           "Uploaded, installed, and restarted the main interface "
           "(no verification, as requested)."))

def _scan_lang(argv):
    """Find --lang in argv before argparse, so --help itself is localized."""
    argv = list(sys.argv[1:] if argv is None else argv)
    for i, arg in enumerate(argv):
        if arg == "--lang" and i + 1 < len(argv):
            return argv[i + 1]
        if arg.startswith("--lang="):
            return arg.split("=", 1)[1]
    return None

def main(argv=None):
    try:
        lang = resolve_lang(_scan_lang(argv))
    except ValueError as e:
        print(e); return 2
    ap = argparse.ArgumentParser(
        description=tr(lang, "ATV3 DEB 安装程序", "ATV3 DEB installer"))
    ap.add_argument("deb", help=tr(lang, "手动下载的 DEB 文件路径",
                                   "Path to the manually downloaded DEB file"))
    ap.add_argument("--out", help=tr(
        lang, "导出处理后 DEB 的路径（默认同目录 *-configured.deb）",
        "Where to export the processed DEB (default: *-configured.deb beside it)"))
    ap.add_argument("--state", default=str(Path.home() / ".atv3-deb-installer.json"),
                    help=tr(lang, "未完成会话恢复文件",
                            "Unfinished-session resume file"))
    ap.add_argument("--values", help=tr(
        lang, "JSON 文件预填字段（自动化/测试用，仍逐项确认除非 --yes）",
        "JSON file pre-filling fields (automation/testing; still confirmed "
        "one by one unless --yes)"))
    ap.add_argument("--yes", action="store_true", help=tr(
        lang, "跳过逐项确认（自动化测试）",
        "Skip per-field confirmation (automation/testing)"))
    ap.add_argument("--ssh", choices=["ask", "yes", "no"], default="ask",
                    help=tr(lang, "处理后是否 SSH 上传安装",
                            "Whether to SSH-upload and install after processing"))
    ap.add_argument("--lang", choices=list(LANGS), default=None, help=tr(
        lang, "界面语言 en/zh（默认取环境变量 %s，否则 zh）" % LANG_ENV,
        "Interface language, en or zh (default: $%s, else zh)" % LANG_ENV))
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    lang = resolve_lang(a.lang)

    src = Path(a.deb).expanduser()
    if not src.is_file():
        print(tr(lang, "DEB 不存在：%s" % src, "DEB does not exist: %s" % src))
        return 2
    data = src.read_bytes()
    control = read_control(parse_ar(data, lang), lang)
    disp, fields, kind = identify(control, lang)
    print(tr(lang,
             "识别软件：%s（Package=%s Version=%s）" %
             (disp, control.get("Package"), control.get("Version")),
             "Identified app: %s (Package=%s Version=%s)" %
             (disp, control.get("Package"), control.get("Version"))))
    print(tr(lang,
             "需要填写 %d 项%s。" % (len(fields), "，无额外信息" if not fields else ""),
             "%d field(s) to fill in%s." %
             (len(fields), "; no extra information needed" if not fields else "")))

    sess = Session(a.state)
    values = dict(sess.data.get("values", {}))
    if a.values: values.update(json.loads(Path(a.values).read_text()))
    fields_map = fields_for(lang)
    if a.yes:
        for k in fields:
            values.setdefault(k, fields_map[k][7])
            err = validate(fields_map[k][6], values[k], fields_map[k][8], lang)
            if err:
                print(tr(lang, "字段 %s 无效：%s" % (k, err),
                         "Field %s is invalid: %s" % (k, err))); return 2
    else:
        if not collect(fields, values, lang=lang):
            sess.data["values"] = values; sess.data["lang"] = lang; sess.save()
            print(tr(lang, "已保存进度，下次运行同一 DEB 可恢复。",
                     "Progress saved; run the same DEB again to resume."))
            return 0
    sess.data["values"] = values; sess.data["lang"] = lang; sess.save()

    config = build_config(kind, values)
    processed = process_deb(data, config, lang)
    out = Path(a.out).expanduser() if a.out else \
        src.with_name(src.stem + "-configured.deb")
    out.write_bytes(processed)
    print(tr(lang,
             "已导出处理后的 DEB：%s（%d 字节，sha256 %s）" %
             (out, len(processed), hashlib.sha256(processed).hexdigest()[:16]),
             "Exported processed DEB: %s (%d bytes, sha256 %s)" %
             (out, len(processed), hashlib.sha256(processed).hexdigest()[:16])))
    if config:
        print(tr(lang, "注入配置：%s" % ", ".join(sorted(config)),
                 "Injected config: %s" % ", ".join(sorted(config))))

    do_ssh = a.ssh == "yes" or (a.ssh == "ask" and
             input(tr(lang,
                      "是否直接 SSH 上传到 ATV 安装并重启主界面？(y/n) ",
                      "SSH-upload to the Apple TV, install, and restart the "
                      "main interface now? (y/n) ")).strip().lower() == "y")
    if not do_ssh:
        print(tr(lang, "只导出，不上传。可自己手动安装导出的 DEB。",
                 "Export only, no upload. You can install the exported DEB "
                 "yourself."))
        return 0
    if a.yes:
        for k in SSH_FIELDS:
            values.setdefault(k, fields_map[k][7])
            err = validate(fields_map[k][6], values[k], fields_map[k][8], lang)
            if err:
                print(tr(lang, "SSH 字段 %s 无效：%s" % (k, err),
                         "SSH field %s is invalid: %s" % (k, err))); return 2
    else:
        if not collect(SSH_FIELDS, values, lang=lang):
            sess.data["values"] = values; sess.data["lang"] = lang; sess.save()
            print(tr(lang, "已保存进度，下次可恢复 SSH 信息。",
                     "Progress saved; the SSH information can be resumed "
                     "next time."))
            return 0
    sess.data["values"] = values; sess.data["lang"] = lang; sess.save()
    ssh_install(out, values, lang=lang)
    return 0

if __name__ == "__main__":
    sys.exit(main())
