#!/usr/bin/env python3
"""ATV3 DEB installer — Linux/Docker terminal graphical interface (TUI).

Full-screen curses UI, stdlib only, reuses deb_installer.py core:
select/type a .deb path -> identify app -> one guided field per page ->
confirm/save before next -> back/edit/resume -> process & export
*-configured.deb -> ask SSH upload+install+restart main UI (no verify).

Bilingual: Chinese (zh, default) and English (en). Pick with --lang en/zh,
the ATV3_INSTALLER_LANG environment variable, or switch inside the TUI
(L in menus, F2 / Ctrl-L while typing); the choice is remembered in the
session file. In English mode every screen and every field guide is English.
"""
import argparse, curses, hashlib, json, os, sys, unicodedata
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import deb_installer as core

__version__ = core.__version__

# Linux/Docker wording for the "how to obtain" guide lines
HOW_LINUX = {
 "zh": {
  "host": "Linux：终端执行 ip -4 addr，查看局域网网卡的 inet 地址；Docker 宿主机同理（不要填容器 IP）。",
  "sshKey": "私钥一般在 ~/.ssh/（如 id_ed25519）；Docker 请把 ~/.ssh 只读挂载进容器。有口令先 ssh-add。",
  "known": "先在终端 ssh 一次 ATV 并核实指纹后接受；文件默认 ~/.ssh/known_hosts，Docker 需挂载 ~/.ssh。",
 },
 "en": {
  "host": "On Linux, run ip -4 addr in a terminal and read the inet address of the LAN interface; for Docker use the host machine's address the same way (never the container IP).",
  "sshKey": "The private key is usually in ~/.ssh/ (e.g. id_ed25519); in Docker, mount ~/.ssh read-only into the container. If the key has a passphrase, run ssh-add first.",
  "known": "SSH to the Apple TV once in a terminal, verify the fingerprint, and accept it; the file defaults to ~/.ssh/known_hosts, and Docker needs ~/.ssh mounted.",
 },
}
def guide(key, lang="zh"):
    lang = core.normalize_lang(lang) or "zh"
    t, what, why, how, ex, check, kind, default, optional = core.fields_for(lang)[key]
    return (t, what, why, HOW_LINUX[lang].get(key, how),
            ex, check, kind, default, optional)

# ---------------------------------------------------------------- UI strings
STRINGS = {
 "zh": {
  "app_title": " ATV3 DEB 安装程序 · Linux/Docker ",
  "menu_footer": "↑/↓ 选择  Enter 确认  L 切换语言  q 退出",
  "msg_footer": "Enter 继续",
  "pick_title": "选择要处理的 DEB（手动下载的安装包）",
  "pick_note": "也可以自己安装原包；交给安装程序则会写入配置后导出。",
  "pick_manual": "手动输入 DEB 路径…",
  "pick_lang": "语言：中文 → English",
  "input_deb_title": "输入 DEB 路径",
  "input_deb_body": "输入 .deb 文件完整路径，Enter 确认，Esc 返回。",
  "input_deb_footer": "例如 /data/org.atv3.weather.deb",
  "step": "第 %d/%d 项",
  "lbl_what": "是什么：", "lbl_why": "为什么需要：", "lbl_how": "怎么获得：",
  "lbl_example": "格式示例：", "lbl_check": "校验：",
  "optional_note": "此项可留空。",
  "reenter": "，请重新输入。",
  "field_footer": "输入后 Enter → 确认保存才进入下一项；b 返回上一项，q 保存退出，F2 切换语言",
  "confirm_title": "确认保存？",
  "confirm_save": "保存「%s = %s」，进入下一项",
  "confirm_reinput": "重新输入",
  "confirm_back": "返回上一项",
  "empty": "（空）",
  "review_title": "确认全部信息（选一项可修改）",
  "review_all": "全部确认，处理并导出 DEB",
  "resume_title": "发现未完成会话",
  "resume_item": "恢复上次进度（%s）",
  "restart_item": "重新开始",
  "not_found_title": "找不到 DEB",
  "not_found_body": "文件不存在：%s",
  "invalid_title": "DEB 无效",
  "identified_title": "识别软件",
  "app_line": "软件：%s",
  "need_fields": "需要填写 %d 项%s。",
  "need_none": "，无额外信息",
  "need_guides": "，逐项带指南",
  "identified_note": "每项确认保存后才进入下一项，可返回修改，未完成可恢复。",
  "saved_title": "已保存进度",
  "saved_body": "下次打开会询问恢复。",
  "saved_ssh_body": "下次可恢复 SSH 信息。",
  "export_title": "导出处理后的 DEB",
  "export_body": "导出路径（Enter 用下面路径，可改）：",
  "export_footer": "导出后可自己手动安装，也可选择 SSH 直接上传安装",
  "processing_title": "处理中",
  "processing_body": "注入配置、重打包 DEB…",
  "exported_title": "导出完成",
  "bytes_line": "%d 字节，sha256 %s",
  "injected_line": "注入配置：%s",
  "none_word": "无",
  "ssh_ask_title": "是否直接 SSH 上传到 ATV 安装？",
  "ssh_yes": "是：上传安装并重启主界面（不做验证）",
  "ssh_no": "否：只导出，自己手动安装",
  "done_title": "完成",
  "export_only_body": "只导出，不上传：%s",
  "ssh_title": "SSH 上传安装",
  "ssh_body": "上传并安装，重启主界面…",
  "ssh_done_line": "已上传安装并重启主界面（按要求不做验证）。",
  "ssh_failed_title": "SSH 失败",
  "ssh_failed_body": "导出的 DEB 仍可手动安装：%s",
  "need_terminal": "需要终端运行 TUI；Docker 请用 docker compose run --rm installer",
  "help_desc": "ATV3 DEB 安装程序（Linux/Docker TUI）",
  "help_deb": "DEB 路径（省略则在界面里选择/输入）",
  "help_out": "导出路径",
  "help_state": "未完成会话恢复文件",
  "help_preview": "打印界面预览后退出",
  "help_lang": "界面语言 en/zh（默认取环境变量 %s，其次上次保存的语言，否则 zh；界面内按 L 或 F2 也可切换）",
 },
 "en": {
  "app_title": " ATV3 DEB Installer · Linux/Docker ",
  "menu_footer": "Up/Down select  Enter confirm  L language  q quit",
  "msg_footer": "Enter to continue",
  "pick_title": "Choose a DEB to process (manually downloaded package)",
  "pick_note": "You can also install the original package yourself; giving it to this installer writes the configuration in and exports it.",
  "pick_manual": "Type a DEB path manually…",
  "pick_lang": "Language: English → Chinese",
  "input_deb_title": "Enter DEB path",
  "input_deb_body": "Type the full path of the .deb file, Enter to confirm, Esc to go back.",
  "input_deb_footer": "For example /data/org.atv3.weather.deb",
  "step": "Step %d of %d",
  "lbl_what": "What: ", "lbl_why": "Why it is needed: ",
  "lbl_how": "How to get it: ", "lbl_example": "Format example: ",
  "lbl_check": "Validation: ",
  "optional_note": "This field may be left empty.",
  "reenter": " Please re-enter.",
  "field_footer": "Enter, then confirm/save to move on; b back, q save & quit, F2 language",
  "confirm_title": "Save this value?",
  "confirm_save": "Save \"%s = %s\" and continue",
  "confirm_reinput": "Re-enter",
  "confirm_back": "Back to previous field",
  "empty": "(empty)",
  "review_title": "Review all values (select one to edit)",
  "review_all": "All correct — process and export the DEB",
  "resume_title": "Unfinished session found",
  "resume_item": "Resume previous progress (%s)",
  "restart_item": "Start over",
  "not_found_title": "DEB not found",
  "not_found_body": "File does not exist: %s",
  "invalid_title": "Invalid DEB",
  "identified_title": "Identified app",
  "app_line": "App: %s",
  "need_fields": "%d field(s) to fill in%s.",
  "need_none": "; no extra information needed",
  "need_guides": ", each with a guide",
  "identified_note": "Each value must be confirmed/saved before the next step; you can go back to edit, and an unfinished session can be resumed.",
  "saved_title": "Progress saved",
  "saved_body": "You will be asked to resume next time you open the installer.",
  "saved_ssh_body": "The SSH information can be resumed next time.",
  "export_title": "Export the processed DEB",
  "export_body": "Export path (Enter to use the path below, or edit it):",
  "export_footer": "After exporting, install it manually or choose SSH upload",
  "processing_title": "Processing",
  "processing_body": "Injecting configuration and repacking the DEB…",
  "exported_title": "Export complete",
  "bytes_line": "%d bytes, sha256 %s",
  "injected_line": "Injected config: %s",
  "none_word": "none",
  "ssh_ask_title": "SSH-upload to the Apple TV and install now?",
  "ssh_yes": "Yes: upload, install, restart main interface (no verification)",
  "ssh_no": "No: export only, I will install it manually",
  "done_title": "Done",
  "export_only_body": "Export only, no upload: %s",
  "ssh_title": "SSH upload and install",
  "ssh_body": "Uploading and installing, restarting the main interface…",
  "ssh_done_line": "Uploaded, installed, and restarted the main interface (no verification, as requested).",
  "ssh_failed_title": "SSH failed",
  "ssh_failed_body": "The exported DEB can still be installed manually: %s",
  "need_terminal": "The TUI needs a terminal; with Docker use: docker compose run --rm installer",
  "help_desc": "ATV3 DEB installer (Linux/Docker TUI)",
  "help_deb": "DEB path (omit to choose/type it in the interface)",
  "help_out": "Export path",
  "help_state": "Unfinished-session resume file",
  "help_preview": "Print an interface preview and exit",
  "help_lang": "Interface language, en or zh (default: $%s, then the last saved language, else zh; press L or F2 inside the TUI to switch)",
 },
}

def dw(s):  # display width
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)
def _char_wrap(s, width):
    lines, cur = [], ""
    for ch in s:
        if dw(cur + ch) > width and cur:
            lines.append(cur); cur = ch.lstrip()
        else: cur += ch
    if cur: lines.append(cur)
    return lines or [""]
def wrap(s, width):
    """Word-aware wrap for (mostly ASCII) English; character wrap for CJK."""
    if dw(s) <= width: return [s]
    asciiish = sum(1 for c in s if ord(c) < 128) / max(1, len(s))
    if asciiish < 0.7 or " " not in s:
        return _char_wrap(s, width)
    lines, cur = [], ""
    for word in s.split(" "):
        if not word: continue
        if dw(word) > width:  # long path/URL: hard-split it
            if cur: lines.append(cur); cur = ""
            parts = _char_wrap(word, width)
            lines.extend(parts[:-1]); cur = parts[-1]
        elif not cur:
            cur = word
        elif dw(cur) + 1 + dw(word) <= width:
            cur += " " + word
        else:
            lines.append(cur); cur = word
    if cur: lines.append(cur)
    return lines or [""]
def clip(s, width):
    out = ""
    for ch in s:
        if dw(out + ch) > width: break
        out += ch
    return out

LANG_SWITCH = "__lang_switch__"  # text_input sentinel: user asked to switch

class TUI:
    def __init__(self, scr, state_path, lang=None):
        self.scr = scr; self.state_path = Path(state_path)
        # precedence: explicit --lang/env (passed in) > saved > zh
        self.lang = core.normalize_lang(lang) or \
            core.normalize_lang(self.load_state().get("lang")) or "zh"
        curses.curs_set(0); scr.keypad(True)
        if curses.has_colors():
            curses.start_color(); curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_CYAN, -1)
            curses.init_pair(2, curses.COLOR_GREEN, -1)
            curses.init_pair(3, curses.COLOR_YELLOW, -1)
            curses.init_pair(4, curses.COLOR_RED, -1)
    def t(self, key, *args):
        text = STRINGS[self.lang][key]
        return text % args if args else text
    def toggle_lang(self):
        self.lang = "en" if self.lang == "zh" else "zh"
        state = self.load_state(); state["lang"] = self.lang
        try: self.save_state(state)
        except Exception: pass  # language still switches for this session
    # ---- drawing primitives
    def frame(self, title, step=""):
        scr = self.scr; scr.erase()
        h, w = scr.getmaxyx()
        scr.box()
        scr.addstr(0, 2, clip(self.t("app_title"), w - 4),
                   curses.color_pair(1) | curses.A_BOLD)
        scr.addstr(1, 2, clip(title, w - 4), curses.A_BOLD)
        if step: scr.addstr(1, max(2, w - 2 - dw(step)), clip(step, w - 4),
                             curses.color_pair(3))
        scr.hline(2, 1, curses.ACS_HLINE, w - 2)
        return h, w
    def body(self, lines, y=3):
        h, w = self.scr.getmaxyx()
        for line in lines:
            if y >= h - 2: break
            text, attr = line if isinstance(line, tuple) else (line, 0)
            for part in wrap(text, w - 4):
                if y >= h - 2: break
                self.scr.addstr(y, 2, part, attr); y += 1
        return y
    def footer(self, text):
        h, w = self.scr.getmaxyx()
        self.scr.hline(h - 2, 1, curses.ACS_HLINE, w - 2)
        self.scr.addstr(h - 1, 2, clip(text, w - 4), curses.A_DIM)
    def progress(self, done, total, y=None):
        h, w = self.scr.getmaxyx(); y = y or h - 3
        bar_w = max(10, w - 20); filled = int(bar_w * done / max(1, total))
        self.scr.addstr(y, 2, "[%s%s] %d/%d" % ("█" * filled, "░" * (bar_w - filled),
                                                  done, total), curses.color_pair(2))
    @staticmethod
    def _resolve(value):
        """Menu/message text may be a callable so a language switch re-renders it."""
        return value() if callable(value) else value
    def menu(self, title, items, step="", note=None):
        """items: list of labels (or callable returning them);
        returns index or -1 (q/Esc). L switches language in place."""
        sel = 0
        while True:
            labels = self._resolve(items)
            sel = min(sel, len(labels) - 1)
            h, w = self.frame(self._resolve(title), self._resolve(step))
            y = 3
            if note: y = self.body(self._resolve(note), y) + 1
            for i, label in enumerate(labels):
                if y >= h - 3: break
                attr = curses.A_REVERSE | curses.A_BOLD if i == sel else 0
                self.scr.addstr(y, 2, clip(("▶ " if i == sel else "  ") + label, w - 4), attr)
                y += 1
            self.footer(self.t("menu_footer"))
            self.scr.refresh(); key = self.scr.getch()
            if key in (curses.KEY_UP, ord('k')): sel = (sel - 1) % len(labels)
            elif key in (curses.KEY_DOWN, ord('j')): sel = (sel + 1) % len(labels)
            elif key in (10, 13, curses.KEY_ENTER): return sel
            elif key in (ord('l'), ord('L')): self.toggle_lang()
            elif key in (ord('q'), 27): return -1
    def text_input(self, y, initial=""):
        """Inline editable input at row y; returns str, None (Esc), or
        (LANG_SWITCH, current_text) when F2/Ctrl-L asks to switch language."""
        scr = self.scr; h, w = scr.getmaxyx()
        buf = list(initial); pos = len(buf); curses.curs_set(1)
        while True:
            scr.move(y, 2); scr.clrtoeol(); scr.box()
            scr.addstr(y, 2, "> " + clip("".join(buf), w - 8), curses.A_BOLD)
            scr.move(y, min(w - 2, 4 + dw("".join(buf[:pos]))))
            scr.refresh(); key = scr.get_wch()
            if key in ("\n", "\r"): curses.curs_set(0); return "".join(buf)
            if key == "\x1b": curses.curs_set(0); return None
            if key in ("\x0c", curses.KEY_F2):
                curses.curs_set(0); return (LANG_SWITCH, "".join(buf))
            if key in ("\x7f", "\b", curses.KEY_BACKSPACE):
                if pos: buf.pop(pos - 1); pos -= 1
            elif key == curses.KEY_DC:
                if pos < len(buf): buf.pop(pos)
            elif key == curses.KEY_LEFT: pos = max(0, pos - 1)
            elif key == curses.KEY_RIGHT: pos = min(len(buf), pos + 1)
            elif key == curses.KEY_HOME: pos = 0
            elif key == curses.KEY_END: pos = len(buf)
            elif isinstance(key, str) and key.isprintable():
                buf.insert(pos, key); pos += 1
    def message(self, title, lines, footer=None):
        while True:
            self.frame(self._resolve(title))
            self.body(self._resolve(lines))
            self.footer(self._resolve(footer) if footer else self.t("msg_footer"))
            self.scr.refresh(); key = self.scr.getch()
            if key in (ord('l'), ord('L')):
                self.toggle_lang(); continue
            if key in (10, 13, curses.KEY_ENTER, ord('q'), 27): return
    # ---- session / resume
    def load_state(self):
        try: return json.loads(self.state_path.read_text())
        except Exception: return {}
    def save_state(self, data):
        data = dict(data); data["lang"] = self.lang
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
        os.replace(tmp, self.state_path)
    # ---- pages
    def pick_deb(self, preset=None):
        if preset: return Path(preset).expanduser()
        cands = []
        for d in (Path.cwd(), Path.home() / "Downloads", Path("/data"), Path("/work")):
            if d.is_dir():
                cands += sorted(str(p) for p in d.glob("*.deb"))
        cands = list(dict.fromkeys(cands))[:12]
        while True:
            i = self.menu(lambda: self.t("pick_title"),
                          lambda: cands + [self.t("pick_manual"),
                                           self.t("pick_lang")],
                          note=lambda: [self.t("pick_note")])
            if i < 0: return None
            if i < len(cands): return Path(cands[i])
            if i == len(cands) + 1:
                self.toggle_lang(); continue
            initial = ""
            while True:
                self.frame(self.t("input_deb_title"))
                y = self.body([self.t("input_deb_body"), ""])
                self.footer(self.t("input_deb_footer"))
                raw = self.text_input(y + 1, initial)
                if isinstance(raw, tuple):
                    initial = raw[1]; self.toggle_lang(); continue
                break
            if raw and raw.strip(): return Path(raw.strip()).expanduser()
    def field_page(self, key, current, idx, total):
        """Returns ('ok', value) / ('back', current) / ('quit', current)."""
        value, error = current or guide(key, self.lang)[7], ""
        while True:
            title, what, why, how, ex, check, kind, default, optional = \
                guide(key, self.lang)
            self.frame(title, self.t("step", idx + 1, total))
            lines = [(self.t("lbl_what") + what, 0),
                     (self.t("lbl_why") + why, 0),
                     (self.t("lbl_how") + how, curses.color_pair(1)),
                     (self.t("lbl_example") + ex, 0),
                     (self.t("lbl_check") + check, 0)]
            if optional: lines.append((self.t("optional_note"), curses.A_DIM))
            if error: lines.append(("✗ " + error, curses.color_pair(4) | curses.A_BOLD))
            y = self.body(lines) + 1
            self.progress(idx, total)
            self.footer(self.t("field_footer"))
            raw = self.text_input(y, value)
            if isinstance(raw, tuple):  # F2/Ctrl-L: switch, keep typed text
                value = raw[1]; error = ""; self.toggle_lang(); continue
            if raw is None: return "back", current
            raw = raw.strip()
            if raw.lower() == "b": return "back", current
            if raw.lower() == "q": return "quit", current
            err = core.validate(kind, raw, optional, self.lang)
            if err: error = err + self.t("reenter"); value = raw; continue
            error = ""
            i = self.menu(
                lambda: self.t("confirm_title"),
                lambda: [self.t("confirm_save",
                                guide(key, self.lang)[0],
                                raw or self.t("empty")),
                         self.t("confirm_reinput"), self.t("confirm_back")],
                step=lambda: self.t("step", idx + 1, total))
            if i == 0: return "ok", raw
            if i == 2 or i < 0: return "back", current
            value = raw
    def collect(self, fields, values, on_save):
        i = 0
        while i < len(fields):
            status, value = self.field_page(fields[i], values.get(fields[i], ""), i, len(fields))
            if status == "quit": on_save(); return False
            if status == "back": i = max(0, i - 1); continue
            values[fields[i]] = value; on_save(); i += 1
        return True
    def review(self, fields, values):
        """Review page; Enter on a row jumps back to edit it. True=proceed."""
        while True:
            def items():
                rows = ["%s = %s" % (guide(k, self.lang)[0],
                                     values.get(k) or self.t("empty"))
                        for k in fields]
                return rows + [self.t("review_all")]
            i = self.menu(lambda: self.t("review_title"), items)
            if i < 0: return False
            if i == len(fields): return True
            status, value = self.field_page(fields[i], values.get(fields[i], ""), i, len(fields))
            if status == "ok": values[fields[i]] = value
    def run(self, preset_deb=None, preset_out=None):
        state = self.load_state(); values = dict(state.get("values", {}))
        if state.get("deb") and values and not preset_deb:
            i = self.menu(lambda: self.t("resume_title"),
                          lambda: [self.t("resume_item", Path(state["deb"]).name),
                                   self.t("restart_item")])
            if i == 1: values, state = {}, {}
            elif i < 0: return 0
            else: preset_deb = state["deb"]
        src = self.pick_deb(preset_deb)
        if src is None: return 0
        if not src.is_file():
            self.message(lambda: self.t("not_found_title"),
                         lambda: [self.t("not_found_body", src)]); return 2
        try:
            data = src.read_bytes()
            control = core.read_control(core.parse_ar(data, self.lang), self.lang)
        except Exception as e:
            self.message(lambda: self.t("invalid_title"), [str(e)]); return 2
        disp, fields, kind = core.identify(control, self.lang)
        def save(): self.save_state({"deb": str(src), "values": values})
        def identified_lines():
            # re-identify so the app name follows a language switch
            name = core.identify(control, self.lang)[0]
            return [(self.t("app_line", name), curses.A_BOLD),
                    "Package: %s" % control.get("Package", "?"),
                    "Version: %s" % control.get("Version", "?"),
                    self.t("need_fields", len(fields),
                           self.t("need_none") if not fields
                           else self.t("need_guides")),
                    self.t("identified_note")]
        self.message(lambda: self.t("identified_title"), identified_lines)
        if fields:
            if not self.collect(fields, values, save):
                self.message(lambda: self.t("saved_title"),
                             lambda: [self.t("saved_body")]); return 0
            if not self.review(fields, values):
                save(); return 0
        save()
        # export path page
        default_out = preset_out or str(src.with_name(src.stem + "-configured.deb"))
        initial = default_out
        while True:
            self.frame(self.t("export_title"))
            y = self.body([self.t("export_body"), ""])
            self.footer(self.t("export_footer"))
            raw = self.text_input(y + 1, initial)
            if isinstance(raw, tuple):
                initial = raw[1]; self.toggle_lang(); continue
            break
        out = Path((raw or default_out).strip()).expanduser()
        self.frame(self.t("processing_title"))
        self.body([self.t("processing_body")]); self.progress(1, 2)
        self.scr.refresh()
        config = core.build_config(kind, values)
        processed = core.process_deb(data, config, self.lang)
        out.parent.mkdir(parents=True, exist_ok=True); out.write_bytes(processed)
        self.frame(self.t("exported_title")); self.progress(2, 2)
        self.body([("✓ %s" % out, curses.color_pair(2) | curses.A_BOLD),
                   self.t("bytes_line", len(processed),
                          hashlib.sha256(processed).hexdigest()[:16]),
                   self.t("injected_line",
                          ", ".join(sorted(config)) or self.t("none_word"))])
        self.footer(self.t("msg_footer")); self.scr.refresh(); self.scr.getch()
        i = self.menu(lambda: self.t("ssh_ask_title"),
                      lambda: [self.t("ssh_yes"), self.t("ssh_no")])
        if i != 0:
            self.message(lambda: self.t("done_title"),
                         lambda: [self.t("export_only_body", out)]); return 0
        if not self.collect(core.SSH_FIELDS, values, save):
            self.message(lambda: self.t("saved_title"),
                         lambda: [self.t("saved_ssh_body")]); return 0
        save(); log = []
        self.frame(self.t("ssh_title")); self.body([self.t("ssh_body")])
        self.scr.refresh()
        try:
            core.ssh_install(out, values, say=log.append, lang=self.lang)
            self.message(lambda: self.t("done_title"),
                         log + [self.t("ssh_done_line")])
            return 0
        except Exception as e:
            self.message(lambda: self.t("ssh_failed_title"),
                         log + [str(e), self.t("ssh_failed_body", out)])
            return 1

def preview(lang="zh"):
    """Text snapshot of the TUI layout (for headless validation)."""
    if core.normalize_lang(lang) == "en":
        print("┌─ ATV3 DEB Installer · Linux/Docker ────────────┐")
        print("│ Bridge host LAN address            Step 1 of 2 │")
        print("│ What: LAN IPv4 of the Bridge computer          │")
        print("│ How to get it: run ip -4 addr, read inet addr  │")
        print("│ > 192.168.2.15                                 │")
        print("│ [████░░░░░░░░] 1/2                             │")
        print("│ Enter confirm/save · b back · q save & quit    │")
        print("└────────────────────────────────────────────────┘")
    else:
        print("┌─ ATV3 DEB 安装程序 · Linux/Docker ─────────────┐")
        print("│ Bridge 主机局域网地址                第 1/2 项 │")
        print("│ 是什么：运行 Bridge 的电脑局域网 IPv4          │")
        print("│ 怎么获得：ip -4 addr 查看 inet 地址            │")
        print("│ > 192.168.2.15                                 │")
        print("│ [████░░░░░░░░] 1/2                             │")
        print("│ Enter 确认保存 · b 返回 · q 保存退出           │")
        print("└────────────────────────────────────────────────┘")

def main(argv=None):
    # localize --help itself: --lang beats the environment variable
    try:
        lang = core.resolve_lang(core._scan_lang(argv))
        explicit = core._scan_lang(argv) is not None or \
            bool(os.environ.get(core.LANG_ENV))
    except ValueError as e:
        print(e); return 2
    s = STRINGS[lang]
    ap = argparse.ArgumentParser(description=s["help_desc"])
    ap.add_argument("deb", nargs="?", help=s["help_deb"])
    ap.add_argument("--out", help=s["help_out"])
    ap.add_argument("--state", default=os.environ.get(
        "ATV3_DEB_INSTALLER_STATE",
        str(Path.home() / ".local/state/atv3-deb-installer/session.json")),
        help=s["help_state"])
    ap.add_argument("--preview", action="store_true", help=s["help_preview"])
    ap.add_argument("--lang", choices=list(core.LANGS), default=None,
                    help=s["help_lang"] % core.LANG_ENV)
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    # no --lang/env: pass None so the TUI falls back to the saved language
    lang = core.resolve_lang(a.lang) if explicit else None
    if a.preview:
        if lang is None:  # fall back to the saved language, like the TUI
            try:
                lang = core.normalize_lang(
                    json.loads(Path(a.state).read_text()).get("lang"))
            except Exception:
                lang = None
        preview(lang or "zh"); return 0
    if not sys.stdin.isatty():
        print(STRINGS[lang or "zh"]["need_terminal"]); return 2
    return curses.wrapper(lambda scr: TUI(scr, a.state, lang).run(a.deb, a.out))

if __name__ == "__main__":
    sys.exit(main())
