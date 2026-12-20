#!/usr/bin/env python3
"""ATV3 DEB Installer - Windows GUI (Tkinter, stdlib only).

选择/拖入 DEB -> 识别软件 -> 只显示相关输入项 -> 每项单独一页带指南 ->
确认保存后下一项 -> 可返回修改 -> 未完成恢复 -> 导出 configured DEB ->
询问 SSH 上传安装并重启主界面（不验证）。

Bilingual UI: use the language button at the top right to switch between
Chinese and English (all screens and every field guide), or start with
``--lang en`` / ``--lang zh``.
"""
import hashlib, json, os, re, sys, threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import deb_installer as core

STATE = Path(os.environ.get("APPDATA", Path.home())) / "ATV3DebInstaller" / "session.json"

# --------------------------------------------------------------------- i18n
STR = {
 "zh": {
  "toggle": "English",
  "start_intro": "把手动下载的 DEB 拖到这个窗口，或点「选择 DEB」。\n"
                 "安装程序会识别软件，只问它需要的信息；每项单独一页带指南，"
                 "确认保存后才进入下一项。处理后导出可直接安装的 DEB，"
                 "也可选择 SSH 上传到 ATV 安装并重启主界面。",
  "unfinished": "检测到未完成进度：%s",
  "choose_deb": "选择 DEB…", "resume": "恢复未完成进度",
  "pick_deb_title": "选择 DEB", "deb_pkg": "DEB 安装包", "all_files": "所有文件",
  "unrecognized": "无法识别", "not_deb": "这个文件不是可处理的 DEB：%s",
  "identified": "识别软件：%s", "file": "文件",
  "need_fields": "需要填写 %d 项。",
  "no_fields": "这个软件不需要额外信息，可直接导出。",
  "start_fill": "开始填写", "continue": "继续", "another_deb": "换一个 DEB",
  "what": "是什么", "why": "为什么需要", "how": "怎么获得",
  "example": "格式示例", "check": "校验",
  "choose_file": "选择文件…", "pick_file_title": "选择文件",
  "invalid": "✗ %s，请重新输入。", "empty": "（空）",
  "confirm_title": "确认保存",
  "confirm_msg": "确认保存「%s = %s」并进入下一步？",
  "next_btn": "确认保存，下一步", "back_btn": "返回修改",
  "save_exit": "保存进度并退出",
  "summary": "确认信息", "app": "软件", "edit": "修改",
  "no_extra": "无额外信息，原样导出。",
  "export_btn": "处理并导出 DEB…", "back": "返回",
  "export_title": "导出处理后的 DEB", "export_failed": "处理失败",
  "exported_title": "已导出处理后的 DEB",
  "size_config": "大小 %d 字节\n注入配置：%s", "none": "无",
  "ssh_ask": "是否直接 SSH 上传到 ATV 安装并重启主界面？选否只导出，可自己手动安装。",
  "ssh_upload_btn": "SSH 上传安装", "export_only_btn": "只导出，完成",
  "ssh_doing": "正在 SSH 上传安装…",
  "ssh_status": "上传并安装，完成后重启主界面（不做验证）。",
  "ssh_done": "已上传安装并重启主界面。", "ssh_failed": "SSH 失败：%s",
  "done": "完成", "failed": "失败", "close": "关闭",
 },
 "en": {
  "toggle": "Switch to Chinese",
  "start_intro": "Drag a DEB you downloaded manually into this window, or click "
                 "\"Choose DEB\".\nThe installer identifies the app and asks only for "
                 "the information it needs; each item gets its own page with a guide, "
                 "and you confirm and save it before moving to the next. It then "
                 "exports a ready-to-install DEB, and can optionally upload it to "
                 "the ATV over SSH, install it, and restart the main interface.",
  "unfinished": "Unfinished progress found: %s",
  "choose_deb": "Choose DEB…", "resume": "Resume unfinished progress",
  "pick_deb_title": "Choose a DEB", "deb_pkg": "DEB package", "all_files": "All files",
  "unrecognized": "Not recognized",
  "not_deb": "This file is not a DEB the installer can process: %s",
  "identified": "Identified app: %s", "file": "File",
  "need_fields": "%d item(s) to fill in.",
  "no_fields": "This app needs no extra information; you can export it directly.",
  "start_fill": "Start", "continue": "Continue", "another_deb": "Choose another DEB",
  "what": "What it is", "why": "Why it is needed", "how": "How to get it",
  "example": "Format example", "check": "Validation",
  "choose_file": "Choose file…", "pick_file_title": "Choose a file",
  "invalid": "✗ %s. Please enter it again.", "empty": "(empty)",
  "confirm_title": "Confirm and save",
  "confirm_msg": "Save \"%s = %s\" and move to the next step?",
  "next_btn": "Confirm, save, next", "back_btn": "Back / edit",
  "save_exit": "Save progress and exit",
  "summary": "Review your entries", "app": "App", "edit": "Edit",
  "no_extra": "No extra information; the DEB is exported as-is.",
  "export_btn": "Process and export DEB…", "back": "Back",
  "export_title": "Export the processed DEB", "export_failed": "Processing failed",
  "exported_title": "Processed DEB exported",
  "size_config": "Size: %d bytes\nInjected config: %s", "none": "none",
  "ssh_ask": "Upload it to the ATV over SSH now, install it, and restart the main "
             "interface? Choose export-only to install it yourself later.",
  "ssh_upload_btn": "Upload and install via SSH", "export_only_btn": "Export only, done",
  "ssh_doing": "Uploading and installing via SSH…",
  "ssh_status": "Uploading and installing, then restarting the main interface "
                "(no verification).",
  "ssh_done": "Uploaded, installed, and the main interface was restarted.",
  "ssh_failed": "SSH failed: %s",
  "done": "Done", "failed": "Failed", "close": "Close",
 },
}

# English field guides: key -> (title, what, why, how, example, check).
# Validator / default / optional still come from core.FIELDS.
FIELDS_EN = {
 "host": ("Bridge host LAN address",
   "The LAN IPv4 address of the computer running the ATV3 Universal Bridge.",
   "Apps on the ATV use this address to reach the Bridge services; a wrong "
   "address means they cannot connect.",
   "Windows: Settings -> Network & Internet -> your connected network -> "
   "Properties, and read the IPv4 address; or run ipconfig in a terminal.",
   "192.168.1.15", "A LAN IPv4 address, no port, not 127.0.0.1."),
 "radioPort": ("Radio Bridge port",
   "The TCP port the Bridge radio service listens on.",
   "It is written into Radio's connection address and must match the Bridge settings.",
   "Keep the default 8100 if you never changed the Bridge settings; otherwise "
   "check the radio port on the Bridge settings page.",
   "8100", "An integer from 1024 to 65535."),
 "musicPort": ("NetEase Cloud Music Bridge port",
   "The TCP port the Bridge CloudTune / NetEase Cloud Music service listens on.",
   "It is written into CloudTune's connection address and must match the Bridge settings.",
   "Keep the default 8101 if you never changed the Bridge settings; otherwise "
   "check the music port on the Bridge settings page.",
   "8101", "An integer from 1024 to 65535."),
 "weatherPort": ("Weather Bridge port",
   "The TCP port the Bridge weather service listens on.",
   "It is written into Weather's connection address and must match the Bridge settings.",
   "Keep the default 8099 if you never changed the Bridge settings; otherwise "
   "check the weather port on the Bridge settings page.",
   "8099", "An integer from 1024 to 65535."),
 "server": ("Jellyfin server address",
   "The base address of your Jellyfin server (scheme + host + port).",
   "It is prefilled in the Jellyfin client on the ATV so you can sign in right away.",
   "Copy the address that opens Jellyfin in your browser and remove /web and "
   "everything after it.",
   "http://192.168.1.15:8096", "An http/https address with no credentials or query string."),
 "jfUser": ("Jellyfin username (optional)",
   "The Jellyfin account name used for watching on the TV.",
   "It prefills the sign-in account; the password is still entered only on the TV.",
   "Jellyfin dashboard -> Users, and check the account name; leave it empty if "
   "you do not want it prefilled.",
   "viewer", "May be empty; otherwise a single line of text."),
 "win": ("Windows sender address",
   "The LAN IPv4 address of the Windows computer running the Display sender.",
   "The Display app uses it to connect to the sender.",
   "Run ipconfig in a Windows terminal and read the IPv4 address of the "
   "connected network adapter.",
   "192.168.1.30", "A LAN IPv4 address, no port."),
 "atv": ("Apple TV address",
   "The LAN IPv4 address of the Apple TV.",
   "It is the target device for the SSH upload and install.",
   "On the Apple TV: Settings -> General -> About, and read the IP address.",
   "192.168.1.20", "A LAN IPv4 address, no port, not 127.0.0.1."),
 "sshUser": ("ATV SSH user",
   "The SSH account used to log in to the ATV; installing a DEB requires root.",
   "It decides the SSH login identity; without enough permission the install fails.",
   "A jailbroken ATV normally uses root; if unsure, run whoami in a terminal "
   "already logged in to the ATV.",
   "root", "Letters, digits, dots, underscores or hyphens, 1-64 characters."),
 "sshPort": ("ATV SSH port",
   "The port the SSH service on the ATV listens on.",
   "It is the SSH connection target port; a wrong port cannot connect.",
   "Keep 22 if you never changed it; otherwise check the Port setting of the "
   "SSH service on the ATV.",
   "22", "An integer from 1 to 65535."),
 "sshKey": ("ATV SSH private key path",
   "The SSH private key file already authorized to log in to the ATV (not the .pub file).",
   "It logs in to the ATV with a key, without a password, to upload and install.",
   "Pick the authorized private key in C:\\Users\\<your-username>\\.ssh; if the key "
   "has a passphrase, run ssh-add in a terminal first.",
   "~/.ssh/id_ed25519", "The file must exist and be a private key; do not paste key contents."),
 "known": ("ATV host record file",
   "The known_hosts file holding the verified ATV host public key.",
   "It prevents SSH from connecting to the wrong device.",
   "SSH to the ATV once in a terminal, verify the fingerprint, and accept it; "
   "the file is ~/.ssh/known_hosts by default.",
   "~/.ssh/known_hosts", "The file must be readable."),
}

DISP_EN = {
 "Weather 天气": "Weather", "Radio 网络电台": "Radio",
 "CloudTune 网易云": "CloudTune (NetEase Cloud Music)",
 "Jellyfin 客户端": "Jellyfin client", "Clock 时钟": "Clock",
 "CloudPhotos 照片": "CloudPhotos", "ScreenRecorder 录屏": "ScreenRecorder",
 "Display 显示": "Display", "Volume 音量": "Volume", "未知应用": "Unknown app",
}

# Core (deb_installer.py) messages are Chinese; translate the known ones so
# the English UI never shows Chinese.
_ERR_EN = {
 "不能为空": "This field must not be empty",
 "不是有效 IP 地址": "Not a valid IP address",
 "必须是局域网 IPv4（不用 127.0.0.1）": "Must be a LAN IPv4 address (not 127.0.0.1)",
 "形如 http://192.168.1.15:8096，不含账号/查询串":
   "Use a form like http://192.168.1.15:8096, with no credentials or query string",
 "1–64 位英文/数字/点/下划线/短横线":
   "1-64 letters, digits, dots, underscores or hyphens",
 "这是公钥，请选私钥文件": "This is a public key; choose the private key file",
 "单行文字": "A single line of text",
 "不是 DEB 文件（ar 头不正确）": "Not a DEB file (bad ar header)",
 "DEB 缺少 control 信息": "The DEB is missing its control information",
}


def tr_err(msg):
    msg = str(msg)
    if msg in _ERR_EN:
        return _ERR_EN[msg]
    m = re.fullmatch(r"(\d+)–65535 的整数", msg)
    if m:
        return "An integer from %s to 65535" % m.group(1)
    if msg.startswith("文件不存在："):
        return "File does not exist: " + msg.split("：", 1)[1]
    m = re.fullmatch(r"不支持的数据压缩格式 (.+)，请换 gz/xz 的 DEB", msg)
    if m:
        return "Unsupported data compression %s; use a gz/xz DEB instead" % m.group(1)
    return msg


def disp_name(disp, lang):
    if lang != "en":
        return disp
    if disp in DISP_EN:
        return DISP_EN[disp]
    ascii_part = re.sub(r"[^\x00-\x7f]+", " ", disp).strip()
    return ascii_part or "Unknown app"


def field_guide(key, lang):
    """(title, what, why, how, example, check) in the requested language."""
    if lang == "en" and key in FIELDS_EN:
        return FIELDS_EN[key]
    return core.FIELDS[key][:6]


def identify(path):
    control = core.read_control(core.parse_ar(Path(path).read_bytes()))
    disp, fields, kind = core.identify(control)
    return {"disp": disp, "package": control.get("Package", ""),
            "version": control.get("Version", ""), "fields": fields, "kind": kind}


def export_deb(src, values, out):
    info = identify(src)
    config = core.build_config(info["kind"], values)
    processed = core.process_deb(Path(src).read_bytes(), config)
    Path(out).write_bytes(processed)
    return {"exported": str(out), "size": len(processed),
            "sha256": hashlib.sha256(processed).hexdigest(),
            "config": sorted(config)}


def self_test(deb, out, values_json, lang="zh"):
    values = json.loads(values_json)
    info = identify(deb)
    for k in info["fields"]:
        err = core.validate(core.FIELDS[k][6], values.get(k, ""), core.FIELDS[k][8])
        if err:
            print(json.dumps({"ok": False, "field": k,
                              "error": tr_err(err) if lang == "en" else err},
                             ensure_ascii=False)); return 2
    result = export_deb(deb, values, out)
    result.update(ok=True, lang=lang, disp=disp_name(info["disp"], lang),
                  package=info["package"], fields=info["fields"],
                  field_titles=[field_guide(k, lang)[0] for k in info["fields"]])
    print(json.dumps(result, ensure_ascii=False))
    return 0


class App:
    def __init__(self, root, initial_deb=None, smoke=False, lang="zh",
                 lang_explicit=False):
        import tkinter as tk
        from tkinter import ttk, filedialog, messagebox
        self.tk, self.ttk, self.filedialog, self.messagebox = tk, ttk, filedialog, messagebox
        self.root = root
        self.lang = lang if lang in STR else "zh"
        self.lang_explicit = lang_explicit
        root.title("ATV3 DEB Installer")
        root.geometry("760x560")
        root.minsize(640, 480)
        self.deb = None; self.info = None; self.values = {}
        self.fields = []; self.index = 0; self.phase = "app"  # app | ssh
        self.exported = None
        self.page = ("start",)      # current page, for language re-render
        self._entry_var = None      # live entry on a field page
        self._draft = None          # (key, unsaved text) kept across a switch
        top = ttk.Frame(root, padding=(20, 10, 20, 0))
        top.pack(fill="x")
        self.lang_btn = ttk.Button(top, text=self.t("toggle"),
                                   command=self.toggle_lang)
        self.lang_btn.pack(side="right")
        self.frame = ttk.Frame(root, padding=20)
        self.frame.pack(fill="both", expand=True)
        self._enable_drop()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        if initial_deb:
            self.load_deb(initial_deb)
        else:
            self.show_start()
        if smoke:
            root.after(2500, root.destroy)

    def t(self, key):
        return STR[self.lang][key]

    def toggle_lang(self):
        if self.page[0] == "field" and self._entry_var is not None:
            self._draft = (self.fields[self.index], self._entry_var.get())
        self.lang = "en" if self.lang == "zh" else "zh"
        self.lang_explicit = True
        self.lang_btn.configure(text=self.t("toggle"))
        if self.deb:
            self.save_state()
        self.render_page()

    def render_page(self):
        name = self.page[0]
        if name == "start":
            self.show_start()
        elif name == "identified":
            self.show_identified()
        elif name == "field":
            self.show_field()
        elif name == "summary":
            self.show_summary()
        elif name == "exported":
            self.show_exported(self.page[1])
        elif name == "ssh_done":
            self._ssh_done(self.page[1], self.page[2], render_only=True)
        elif name == "ssh_doing":
            self._show_ssh_doing()

    # ---- drag & drop via WM_DROPFILES ----
    def _enable_drop(self):
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes
            self.root.update_idletasks()
            shell32 = ctypes.windll.shell32
            user32 = ctypes.windll.user32
            hwnd = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            shell32.DragAcceptFiles(hwnd, True)
            WM_DROPFILES = 0x0233
            WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, wintypes.HWND, wintypes.UINT,
                                         wintypes.WPARAM, wintypes.LPARAM)
            user32.GetWindowLongPtrW.restype = ctypes.c_longlong
            user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.SetWindowLongPtrW.restype = ctypes.c_longlong
            user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, WNDPROC]
            user32.CallWindowProcW.restype = ctypes.c_longlong
            user32.CallWindowProcW.argtypes = [ctypes.c_longlong, wintypes.HWND,
                                               wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            self._old_proc = user32.GetWindowLongPtrW(hwnd, -4)

            def proc(h, msg, wp, lp):
                if msg == WM_DROPFILES:
                    count = shell32.DragQueryFileW(wp, 0xFFFFFFFF, None, 0)
                    if count:
                        buf = ctypes.create_unicode_buffer(1024)
                        shell32.DragQueryFileW(wp, 0, buf, 1024)
                        self.root.after(0, lambda p=buf.value: self.load_deb(p))
                    shell32.DragFinish(wp)
                    return 0
                return user32.CallWindowProcW(self._old_proc, h, msg, wp, lp)

            self._proc = WNDPROC(proc)
            user32.SetWindowLongPtrW(hwnd, -4, self._proc)
        except Exception:
            pass  # drag is bonus; 选择文件始终可用

    # ---- helpers ----
    def clear(self):
        self._entry_var = None
        for w in self.frame.winfo_children():
            w.destroy()

    def label(self, text, size=11, bold=False, wrap=700, pady=4):
        lab = self.ttk.Label(self.frame, text=text, wraplength=wrap, justify="left",
                             font=("Microsoft YaHei UI", size, "bold" if bold else "normal"))
        lab.pack(anchor="w", pady=pady)
        return lab

    def buttons(self, items):
        row = self.ttk.Frame(self.frame)
        row.pack(side="bottom", fill="x", pady=12)
        for text, cmd in items:
            self.ttk.Button(row, text=text, command=cmd).pack(side="right", padx=6)
        return row

    def save_state(self):
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(
            {"deb": self.deb, "values": self.values, "phase": self.phase,
             "index": self.index, "exported": self.exported, "lang": self.lang},
            ensure_ascii=False, indent=1), encoding="utf-8")

    def load_state(self):
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:
            return None

    def on_close(self):
        if self.deb:
            self.save_state()
        self.root.destroy()

    def err_text(self, e):
        return tr_err(e) if self.lang == "en" else str(e)

    # ---- pages ----
    def show_start(self):
        self.page = ("start",)
        st = self.load_state()
        if (st and not self.lang_explicit and st.get("lang") in STR
                and st["lang"] != self.lang):
            self.lang = st["lang"]
            self.lang_btn.configure(text=self.t("toggle"))
        self.clear()
        self.label("ATV3 DEB Installer", 20, True, pady=10)
        self.label(self.t("start_intro"), 11, pady=8)
        items = [(self.t("choose_deb"), self.pick_deb)]
        if st and st.get("deb") and Path(st["deb"]).is_file():
            self.label(self.t("unfinished") % Path(st["deb"]).name, 11, pady=8)
            items.insert(0, (self.t("resume"), lambda: self.resume(st)))
        self.buttons(items)

    def pick_deb(self):
        path = self.filedialog.askopenfilename(
            title=self.t("pick_deb_title"),
            filetypes=[(self.t("deb_pkg"), "*.deb"), (self.t("all_files"), "*.*")])
        if path:
            self.load_deb(path)

    def resume(self, st):
        self.values = st.get("values", {})
        self.phase = st.get("phase", "app")
        self.exported = st.get("exported")
        if st.get("lang") in STR:
            self.lang = st["lang"]
            self.lang_btn.configure(text=self.t("toggle"))
        self.load_deb(st["deb"], keep_values=True)
        self.index = min(st.get("index", 0), max(0, len(self.fields) - 1))
        if self.fields:
            self.show_field()
        else:
            self.show_summary()

    def load_deb(self, path, keep_values=False):
        try:
            info = identify(path)
        except Exception as e:
            self.messagebox.showerror(self.t("unrecognized"),
                                      self.t("not_deb") % self.err_text(e))
            self.show_start(); return
        self.deb, self.info = str(path), info
        if not keep_values:
            self.values, self.phase, self.exported = {}, "app", None
        self.fields = list(info["fields"]) if self.phase == "app" else list(core.SSH_FIELDS)
        self.index = 0
        self._draft = None
        self.save_state()
        self.show_identified()

    def show_identified(self):
        self.page = ("identified",)
        info = self.info
        self.clear()
        self.label(self.t("identified") % disp_name(info["disp"], self.lang),
                   16, True, pady=8)
        self.label("Package: %s\nVersion: %s\n%s: %s" %
                   (info["package"], info["version"], self.t("file"),
                    Path(self.deb).name))
        self.label(self.t("need_fields") % len(self.fields) if self.fields
                   else self.t("no_fields"), 11, pady=8)
        self.buttons([(self.t("start_fill") if self.fields else self.t("continue"),
                       self.show_field if self.fields else self.show_summary),
                      (self.t("another_deb"), self.show_start)])

    def show_field(self):
        self.page = ("field",)
        key = self.fields[self.index]
        title, what, why, how, example, check = field_guide(key, self.lang)
        kind, default, optional = core.FIELDS[key][6:9]
        self.clear()
        self.label("%s (%d/%d)" % (title, self.index + 1, len(self.fields)),
                   16, True, pady=8)
        self.label("%s: %s" % (self.t("what"), what))
        self.label("%s: %s" % (self.t("why"), why))
        self.label("%s: %s" % (self.t("how"), how))
        self.label("%s: %s" % (self.t("example"), example))
        self.label("%s: %s" % (self.t("check"), check))
        initial = self.values.get(key, "") or default
        if self._draft and self._draft[0] == key:
            initial = self._draft[1]
        var = self.tk.StringVar(value=initial)
        self._entry_var = var
        entry = self.ttk.Entry(self.frame, textvariable=var, font=("Microsoft YaHei UI", 12))
        entry.pack(fill="x", pady=12)
        entry.focus_set()
        if kind in ("keyfile", "file"):
            self.ttk.Button(self.frame, text=self.t("choose_file"),
                            command=lambda: self._pick_file(var)).pack(anchor="w")
        err = self.label("", 11)
        err.configure(foreground="#c00000")

        def confirm():
            value = var.get().strip()
            e = core.validate(kind, value, optional)
            if e:
                err.configure(text=self.t("invalid") % self.err_text(e)); return
            if not self.messagebox.askyesno(
                    self.t("confirm_title"),
                    self.t("confirm_msg") % (title, value or self.t("empty"))):
                return
            self.values[key] = value
            self._draft = None
            self.index += 1
            self.save_state()
            if self.index < len(self.fields):
                self.show_field()
            elif self.phase == "ssh":
                self.do_ssh()
            else:
                self.show_summary()

        def back():
            self._draft = None
            if self.index > 0:
                self.index -= 1; self.show_field()
            elif self.phase == "ssh":
                self.show_exported()
            else:
                self.load_deb(self.deb, keep_values=True)

        entry.bind("<Return>", lambda _e: confirm())
        self.buttons([(self.t("next_btn"), confirm), (self.t("back_btn"), back),
                      (self.t("save_exit"), self.on_close)])

    def _pick_file(self, var):
        path = self.filedialog.askopenfilename(title=self.t("pick_file_title"))
        if path:
            var.set(path)

    def show_summary(self):
        self.page = ("summary",)
        self.clear()
        self.label(self.t("summary"), 16, True, pady=8)
        self.label("%s: %s (%s %s)" % (self.t("app"),
                                       disp_name(self.info["disp"], self.lang),
                                       self.info["package"], self.info["version"]))
        for i, key in enumerate(self.info["fields"]):
            row = self.ttk.Frame(self.frame); row.pack(fill="x", pady=3)
            self.ttk.Label(row, text="%s = %s" % (field_guide(key, self.lang)[0],
                                                  self.values.get(key, "")
                                                  or self.t("empty")),
                           font=("Microsoft YaHei UI", 11)).pack(side="left")
            self.ttk.Button(row, text=self.t("edit"),
                            command=lambda i=i: self._edit(i)).pack(side="right")
        if not self.info["fields"]:
            self.label(self.t("no_extra"))
        self.buttons([(self.t("export_btn"), self.do_export),
                      (self.t("back"), self.show_start)])

    def _edit(self, i):
        self.phase = "app"; self.fields = list(self.info["fields"]); self.index = i
        self.show_field()

    def do_export(self):
        src = Path(self.deb)
        out = self.filedialog.asksaveasfilename(
            title=self.t("export_title"), initialfile=src.stem + "-configured.deb",
            defaultextension=".deb", filetypes=[(self.t("deb_pkg"), "*.deb")])
        if not out:
            return
        try:
            result = export_deb(self.deb, self.values, out)
        except Exception as e:
            self.messagebox.showerror(self.t("export_failed"), self.err_text(e)); return
        self.exported = result["exported"]
        self.save_state()
        self.show_exported(result)

    def show_exported(self, result=None):
        self.page = ("exported", result)
        self.clear()
        self.label(self.t("exported_title"), 16, True, pady=8)
        self.label(self.exported or "")
        if result:
            self.label(self.t("size_config") %
                       (result["size"], ", ".join(result["config"]) or self.t("none")))
        self.label(self.t("ssh_ask"), 11, pady=8)
        self.buttons([(self.t("ssh_upload_btn"), self.start_ssh),
                      (self.t("export_only_btn"), self.finish)])

    def start_ssh(self):
        self.phase = "ssh"; self.fields = list(core.SSH_FIELDS); self.index = 0
        self.save_state(); self.show_field()

    def _show_ssh_doing(self):
        self.page = ("ssh_doing",)
        self.clear()
        self.label(self.t("ssh_doing"), 16, True, pady=8)
        self.label(self.t("ssh_status"))

    def do_ssh(self):
        self._show_ssh_doing()

        def work():
            try:
                core.ssh_install(self.exported, self.values, say=lambda *_: None)
                self.root.after(0, lambda: self._ssh_done(True, None))
            except Exception as e:
                self.root.after(0, lambda e=e: self._ssh_done(False, str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _ssh_done(self, ok, err, render_only=False):
        self.page = ("ssh_done", ok, err)
        self.clear()
        self.label(self.t("done") if ok else self.t("failed"), 16, True, pady=8)
        self.label(self.t("ssh_done") if ok else self.t("ssh_failed") % self.err_text(err))
        self.buttons([(self.t("close"), self.finish if ok else self.on_close)])

    def finish(self):
        try:
            STATE.unlink()
        except Exception:
            pass
        self.root.destroy()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    lang, lang_explicit = "zh", False
    if "--lang" in argv:
        i = argv.index("--lang")
        if i + 1 < len(argv) and argv[i + 1] in STR:
            lang, lang_explicit = argv[i + 1], True
        del argv[i:i + 2]
    if argv and argv[0] == "--self-test":
        return self_test(argv[1], argv[2], argv[3], lang)
    import tkinter as tk
    smoke = "--smoke" in argv
    deb = next((a for a in argv if a.lower().endswith(".deb")), None)
    root = tk.Tk()
    App(root, initial_deb=deb, smoke=smoke, lang=lang, lang_explicit=lang_explicit)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
