#!/usr/bin/env python3
"""ATV3 DEB installer — Linux/Docker terminal graphical interface (TUI).

Full-screen curses UI, stdlib only, reuses deb_installer.py core:
select/type a .deb path -> identify app -> one guided field per page ->
confirm/save before next -> back/edit/resume -> process & export
*-configured.deb -> ask SSH upload+install+restart main UI (no verify).
"""
import argparse, curses, hashlib, json, os, sys, unicodedata
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import deb_installer as core

# Linux/Docker wording for the "how to obtain" guide lines
HOW_LINUX = {
 "host": "Linux：终端执行 ip -4 addr，查看局域网网卡的 inet 地址；Docker 宿主机同理（不要填容器 IP）。",
 "sshKey": "私钥一般在 ~/.ssh/（如 id_ed25519）；Docker 请把 ~/.ssh 只读挂载进容器。有口令先 ssh-add。",
 "known": "先在终端 ssh 一次 ATV 并核实指纹后接受；文件默认 ~/.ssh/known_hosts，Docker 需挂载 ~/.ssh。",
}
def guide(key):
    t, what, why, how, ex, check, kind, default, optional = core.FIELDS[key]
    return t, what, why, HOW_LINUX.get(key, how), ex, check, kind, default, optional

def dw(s):  # display width
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)
def wrap(s, width):
    lines, cur = [], ""
    for ch in s:
        if dw(cur + ch) > width and cur:
            lines.append(cur); cur = ch.lstrip()
        else: cur += ch
    if cur: lines.append(cur)
    return lines or [""]
def clip(s, width):
    out = ""
    for ch in s:
        if dw(out + ch) > width: break
        out += ch
    return out

class TUI:
    def __init__(self, scr, state_path):
        self.scr = scr; self.state_path = Path(state_path)
        curses.curs_set(0); scr.keypad(True)
        if curses.has_colors():
            curses.start_color(); curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_CYAN, -1)
            curses.init_pair(2, curses.COLOR_GREEN, -1)
            curses.init_pair(3, curses.COLOR_YELLOW, -1)
            curses.init_pair(4, curses.COLOR_RED, -1)
    # ---- drawing primitives
    def frame(self, title, step=""):
        scr = self.scr; scr.erase()
        h, w = scr.getmaxyx()
        scr.box()
        scr.addstr(0, 2, clip(" ATV3 DEB 安装程序 · Linux/Docker ", w - 4),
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
    def menu(self, title, items, step="", note=None):
        """items: list of labels; returns index or -1 (q/Esc)."""
        sel = 0
        while True:
            h, w = self.frame(title, step)
            y = 3
            if note: y = self.body(note, y) + 1
            for i, label in enumerate(items):
                if y >= h - 3: break
                attr = curses.A_REVERSE | curses.A_BOLD if i == sel else 0
                self.scr.addstr(y, 2, clip(("▶ " if i == sel else "  ") + label, w - 4), attr)
                y += 1
            self.footer("↑/↓ 选择  Enter 确认  q 退出")
            self.scr.refresh(); key = self.scr.getch()
            if key in (curses.KEY_UP, ord('k')): sel = (sel - 1) % len(items)
            elif key in (curses.KEY_DOWN, ord('j')): sel = (sel + 1) % len(items)
            elif key in (10, 13, curses.KEY_ENTER): return sel
            elif key in (ord('q'), 27): return -1
    def text_input(self, y, initial=""):
        """Inline editable input at row y; returns str or None (Esc)."""
        scr = self.scr; h, w = scr.getmaxyx()
        buf = list(initial); pos = len(buf); curses.curs_set(1)
        while True:
            scr.move(y, 2); scr.clrtoeol(); scr.box()
            scr.addstr(y, 2, "> " + clip("".join(buf), w - 8), curses.A_BOLD)
            scr.move(y, min(w - 2, 4 + dw("".join(buf[:pos]))))
            scr.refresh(); key = scr.get_wch()
            if key in ("\n", "\r"): curses.curs_set(0); return "".join(buf)
            if key == "\x1b": curses.curs_set(0); return None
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
    def message(self, title, lines, footer="Enter 继续"):
        self.frame(title); self.body(lines); self.footer(footer)
        self.scr.refresh()
        while self.scr.getch() not in (10, 13, curses.KEY_ENTER, ord('q'), 27): pass
    # ---- session / resume
    def load_state(self):
        try: return json.loads(self.state_path.read_text())
        except Exception: return {}
    def save_state(self, data):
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
        items = cands + ["手动输入 DEB 路径…"]
        while True:
            i = self.menu("选择要处理的 DEB（手动下载的安装包）", items,
                          note=["也可以自己安装原包；交给安装程序则会写入配置后导出。"])
            if i < 0: return None
            if i < len(cands): return Path(cands[i])
            self.frame("输入 DEB 路径")
            y = self.body(["输入 .deb 文件完整路径，Enter 确认，Esc 返回。", ""])
            self.footer("例如 /data/org.atv3.weather.deb")
            raw = self.text_input(y + 1)
            if raw and raw.strip(): return Path(raw.strip()).expanduser()
    def field_page(self, key, current, idx, total):
        """Returns ('ok', value) / ('back', current) / ('quit', current)."""
        title, what, why, how, ex, check, kind, default, optional = guide(key)
        value, error = current or default, ""
        while True:
            self.frame(title, "第 %d/%d 项" % (idx + 1, total))
            lines = [("是什么：" + what, 0), ("为什么需要：" + why, 0),
                     ("怎么获得：" + how, curses.color_pair(1)),
                     ("格式示例：" + ex, 0), ("校验：" + check, 0)]
            if optional: lines.append(("此项可留空。", curses.A_DIM))
            if error: lines.append(("✗ " + error, curses.color_pair(4) | curses.A_BOLD))
            y = self.body(lines) + 1
            self.progress(idx, total)
            self.footer("输入后 Enter → 确认保存才进入下一项；输入 b 返回上一项，q 保存退出")
            raw = self.text_input(y, value)
            if raw is None: return "back", current
            raw = raw.strip()
            if raw.lower() == "b": return "back", current
            if raw.lower() == "q": return "quit", current
            err = core.validate(kind, raw, optional)
            if err: error = err + "，请重新输入。"; value = raw; continue
            i = self.menu("确认保存？", ["保存「%s = %s」，进入下一项" % (title, raw or "（空）"),
                                          "重新输入", "返回上一项"],
                          step="第 %d/%d 项" % (idx + 1, total))
            if i == 0: return "ok", raw
            if i == 2 or i < 0: return "back", current
            value, error = raw, ""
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
            items = ["%s = %s" % (guide(k)[0], values.get(k) or "（空）") for k in fields]
            items.append("全部确认，处理并导出 DEB")
            i = self.menu("确认全部信息（选一项可修改）", items)
            if i < 0: return False
            if i == len(fields): return True
            status, value = self.field_page(fields[i], values.get(fields[i], ""), i, len(fields))
            if status == "ok": values[fields[i]] = value
    def run(self, preset_deb=None, preset_out=None):
        state = self.load_state(); values = dict(state.get("values", {}))
        if state.get("deb") and values and not preset_deb:
            i = self.menu("发现未完成会话", ["恢复上次进度（%s）" % Path(state["deb"]).name,
                                              "重新开始"])
            if i == 1: values, state = {}, {}
            elif i < 0: return 0
            else: preset_deb = state["deb"]
        src = self.pick_deb(preset_deb)
        if src is None: return 0
        if not src.is_file():
            self.message("找不到 DEB", ["文件不存在：%s" % src]); return 2
        try:
            data = src.read_bytes(); control = core.read_control(core.parse_ar(data))
        except Exception as e:
            self.message("DEB 无效", [str(e)]); return 2
        disp, fields, kind = core.identify(control)
        def save(): self.save_state({"deb": str(src), "values": values})
        self.message("识别软件", [
            ("软件：%s" % disp, curses.A_BOLD),
            "Package：%s" % control.get("Package", "?"),
            "Version：%s" % control.get("Version", "?"),
            "需要填写 %d 项%s。" % (len(fields), "，无额外信息" if not fields else "，逐项带指南"),
            "每项确认保存后才进入下一项，可返回修改，未完成可恢复。"])
        if fields:
            if not self.collect(fields, values, save):
                self.message("已保存进度", ["下次打开会询问恢复。"]); return 0
            if not self.review(fields, values):
                save(); return 0
        save()
        # export path page
        default_out = preset_out or str(src.with_name(src.stem + "-configured.deb"))
        self.frame("导出处理后的 DEB")
        y = self.body(["导出路径（Enter 用下面路径，可改）：", ""])
        self.footer("导出后可自己手动安装，也可选择 SSH 直接上传安装")
        raw = self.text_input(y + 1, default_out)
        out = Path((raw or default_out).strip()).expanduser()
        self.frame("处理中"); self.body(["注入配置、重打包 DEB…"]); self.progress(1, 2)
        self.scr.refresh()
        config = core.build_config(kind, values)
        processed = core.process_deb(data, config)
        out.parent.mkdir(parents=True, exist_ok=True); out.write_bytes(processed)
        self.frame("导出完成"); self.progress(2, 2)
        self.body([("✓ %s" % out, curses.color_pair(2) | curses.A_BOLD),
                   "%d 字节，sha256 %s" % (len(processed),
                                            hashlib.sha256(processed).hexdigest()[:16]),
                   "注入配置：%s" % (", ".join(sorted(config)) or "无")])
        self.footer("Enter 继续"); self.scr.refresh(); self.scr.getch()
        i = self.menu("是否直接 SSH 上传到 ATV 安装？",
                      ["是：上传安装并重启主界面（不做验证）", "否：只导出，自己手动安装"])
        if i != 0:
            self.message("完成", ["只导出，不上传：%s" % out]); return 0
        if not self.collect(core.SSH_FIELDS, values, save):
            self.message("已保存进度", ["下次可恢复 SSH 信息。"]); return 0
        save(); log = []
        self.frame("SSH 上传安装"); self.body(["上传并安装，重启主界面…"]); self.scr.refresh()
        try:
            core.ssh_install(out, values, say=log.append)
            self.message("完成", log + ["已上传安装并重启主界面（按要求不做验证）。"])
            return 0
        except Exception as e:
            self.message("SSH 失败", log + [str(e), "导出的 DEB 仍可手动安装：%s" % out])
            return 1

def preview():
    """Text snapshot of the TUI layout (for headless validation)."""
    print("┌─ ATV3 DEB 安装程序 · Linux/Docker ─────────────┐")
    print("│ Bridge 主机局域网地址                第 1/2 项 │")
    print("│ 是什么：运行 Bridge 的电脑局域网 IPv4          │")
    print("│ 怎么获得：ip -4 addr 查看 inet 地址            │")
    print("│ > 192.168.2.15                                 │")
    print("│ [████░░░░░░░░] 1/2                             │")
    print("│ Enter 确认保存 · b 返回 · q 保存退出           │")
    print("└────────────────────────────────────────────────┘")

def main(argv=None):
    ap = argparse.ArgumentParser(description="ATV3 DEB 安装程序（Linux/Docker TUI）")
    ap.add_argument("deb", nargs="?", help="DEB 路径（省略则在界面里选择/输入）")
    ap.add_argument("--out", help="导出路径")
    ap.add_argument("--state", default=os.environ.get(
        "ATV3_DEB_INSTALLER_STATE",
        str(Path.home() / ".local/state/atv3-deb-installer/session.json")))
    ap.add_argument("--preview", action="store_true", help="打印界面预览后退出")
    a = ap.parse_args(argv)
    if a.preview: preview(); return 0
    if not sys.stdin.isatty():
        print("需要终端运行 TUI；Docker 请用 docker compose run --rm installer"); return 2
    return curses.wrapper(lambda scr: TUI(scr, a.state).run(a.deb, a.out))

if __name__ == "__main__":
    sys.exit(main())
