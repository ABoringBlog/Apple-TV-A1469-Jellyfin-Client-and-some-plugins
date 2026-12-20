import AppKit

// ATV3 DEB 安装程序 — native macOS GUI (Mac first).
// Flow: drag/choose DEB -> identify app -> only its fields, one page each
// with guide (what/why/how/example/validation), confirm-save before next,
// back/edit, resume unfinished -> process & export configured DEB ->
// ask SSH upload+install+restart main interface (no verification).

struct Field {
    let key, title, what, why, how, example, check, kind, def: String
    let optional: Bool
}
let FIELDS: [String: Field] = [
 "host": Field(key:"host", title:"Bridge 主机局域网地址",
   what:"运行 ATV3 Universal Bridge 的电脑在局域网中的 IPv4 地址。",
   why:"ATV 上的应用靠这个地址连接 Bridge 服务，写错就连不上。",
   how:"Mac：系统偏好设置 → 网络 → 已连接的网卡 → IP 地址；或终端执行 ipconfig getifaddr en0。",
   example:"192.168.1.15", check:"局域网 IPv4，不带端口、不用 127.0.0.1。", kind:"lan_ip", def:"", optional:false),
 "radioPort": Field(key:"radioPort", title:"电台 Bridge 端口",
   what:"Bridge 上电台服务监听的 TCP 端口。", why:"写入 Radio 的连接地址，须与 Bridge 设置一致。",
   how:"没改过 Bridge 设置就保留默认值 8100；改过请查 Bridge 设置页的电台端口。",
   example:"8100", check:"1024–65535 的整数。", kind:"port", def:"8100", optional:false),
 "musicPort": Field(key:"musicPort", title:"网易云 Bridge 端口",
   what:"Bridge 上 CloudTune/网易云服务监听的 TCP 端口。", why:"写入 CloudTune 的连接地址，须与 Bridge 设置一致。",
   how:"没改过 Bridge 设置就保留默认值 8101；改过请查 Bridge 设置页的音乐端口。",
   example:"8101", check:"1024–65535 的整数。", kind:"port", def:"8101", optional:false),
 "weatherPort": Field(key:"weatherPort", title:"天气 Bridge 端口",
   what:"Bridge 上天气服务监听的 TCP 端口。", why:"写入 Weather 的连接地址，须与 Bridge 设置一致。",
   how:"没改过 Bridge 设置就保留默认值 8099；改过请查 Bridge 设置页的天气端口。",
   example:"8099", check:"1024–65535 的整数。", kind:"port", def:"8099", optional:false),
 "server": Field(key:"server", title:"Jellyfin 服务器地址",
   what:"Jellyfin 服务器的基础地址（协议+主机+端口）。", why:"预填到 ATV 的 Jellyfin 客户端，打开即可登录。",
   how:"复制浏览器里正常打开 Jellyfin 的地址，去掉 /web 及后面的部分。",
   example:"http://192.168.1.15:8096", check:"http/https 地址，不含账号、查询串。", kind:"url", def:"", optional:false),
 "jfUser": Field(key:"jfUser", title:"Jellyfin 用户名（可空）",
   what:"在电视上观看用的 Jellyfin 账号名。", why:"预填登录账号，密码仍只在电视上输入。",
   how:"Jellyfin 控制台 → 用户，查看账号名；不想预填直接留空。",
   example:"viewer", check:"可空；非空为单行文字。", kind:"text", def:"", optional:true),
 "win": Field(key:"win", title:"Windows 发送端地址",
   what:"运行 Display 发送端的 Windows 电脑局域网 IPv4。", why:"Display 应用靠它连接发送端。",
   how:"Windows 终端输入 ipconfig，查看已连接网卡的 IPv4 地址。",
   example:"192.168.1.30", check:"局域网 IPv4，不带端口。", kind:"lan_ip", def:"", optional:false),
 "atv": Field(key:"atv", title:"Apple TV 地址",
   what:"Apple TV 在局域网中的 IPv4 地址。", why:"SSH 上传安装的目标设备。",
   how:"Apple TV 设置 → 通用 → 关于本机，查看 IP 地址。",
   example:"192.168.1.20", check:"局域网 IPv4，不带端口、不用 127.0.0.1。", kind:"lan_ip", def:"", optional:false),
 "sshUser": Field(key:"sshUser", title:"ATV SSH 用户",
   what:"登录 ATV 的 SSH 账号，安装 DEB 需要 root。", why:"决定 SSH 登录身份，权限不足无法安装。",
   how:"越狱 ATV 一般为 root；不确定可在已登录的 ATV 终端执行 whoami。",
   example:"root", check:"英文/数字/点/下划线/短横线，1–64 位。", kind:"user", def:"root", optional:false),
 "sshPort": Field(key:"sshPort", title:"ATV SSH 端口",
   what:"ATV 上 SSH 服务监听的端口。", why:"SSH 连接目标端口，写错连不上。",
   how:"没改过就保留 22；改过请查 ATV 上 SSH 服务配置的 Port。",
   example:"22", check:"1–65535 的整数。", kind:"ssh_port", def:"22", optional:false),
 "sshKey": Field(key:"sshKey", title:"ATV SSH 私钥路径",
   what:"已授权登录 ATV 的 SSH 私钥文件（不是 .pub）。", why:"用密钥免密登录 ATV 上传安装。",
   how:"Finder 按 ⌘⇧G 打开 ~/.ssh，选择已授权的私钥；有口令先在终端 ssh-add。",
   example:"~/.ssh/id_ed25519", check:"文件存在且为私钥；不粘贴密钥内容。", kind:"keyfile", def:"~/.ssh/id_ed25519", optional:false),
 "known": Field(key:"known", title:"ATV 主机记录文件",
   what:"保存已核实 ATV 主机公钥的 known_hosts 文件。", why:"避免 SSH 连到错误设备。",
   how:"先在终端 ssh 一次 ATV 并核实指纹后接受；文件默认 ~/.ssh/known_hosts。",
   example:"~/.ssh/known_hosts", check:"文件可读。", kind:"file", def:"~/.ssh/known_hosts", optional:false),
]
let SSH_FIELDS = ["atv", "sshUser", "sshPort", "sshKey", "known"]

func validate(_ f: Field, _ raw: String) -> String? {
    let v = raw.trimmingCharacters(in: .whitespaces)
    if v.isEmpty { return f.optional ? nil : "不能为空" }
    switch f.kind {
    case "lan_ip":
        let parts = v.split(separator: ".")
        guard parts.count == 4, parts.allSatisfy({ Int($0) != nil && (0...255).contains(Int($0)!) })
        else { return "不是有效 IP 地址" }
        let a = Int(parts[0])!, b = Int(parts[1])!
        let priv = a == 10 || (a == 172 && (16...31).contains(b)) || (a == 192 && b == 168)
        if !priv { return "必须是局域网 IPv4（不用 127.0.0.1）" }
    case "port", "ssh_port":
        let lo = f.kind == "port" ? 1024 : 1
        guard let n = Int(v), (lo...65535).contains(n) else { return "\(lo)–65535 的整数" }
    case "url":
        if v.range(of: "^https?://[A-Za-z0-9.\\-]+(:[0-9]{1,5})?(/[A-Za-z0-9._\\-/]*)?$",
                   options: .regularExpression) == nil {
            return "形如 http://192.168.1.15:8096，不含账号/查询串" }
    case "user":
        if v.range(of: "^[A-Za-z0-9_.][A-Za-z0-9_.\\-]{0,63}$",
                   options: .regularExpression) == nil {
            return "1–64 位英文/数字/点/下划线/短横线" }
    case "keyfile", "file":
        let p = (v as NSString).expandingTildeInPath
        if !FileManager.default.fileExists(atPath: p) { return "文件不存在：\(p)" }
        if f.kind == "keyfile" && v.hasSuffix(".pub") { return "这是公钥，请选私钥文件" }
    default: break
    }
    return nil
}

final class DropView: NSView {
    var onDrop: ((String) -> Void)?
    override init(frame: NSRect) {
        super.init(frame: frame)
        registerForDraggedTypes([.fileURL])
    }
    required init?(coder: NSCoder) { fatalError() }
    override func draggingEntered(_ s: NSDraggingInfo) -> NSDragOperation { .copy }
    override func performDragOperation(_ s: NSDraggingInfo) -> Bool {
        guard let urls = s.draggingPasteboard.readObjects(forClasses: [NSURL.self]) as? [URL],
              let first = urls.first else { return false }
        onDrop?(first.path)
        return true
    }
}

final class FlippedView: NSView {
    override var isFlipped: Bool { true }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    var window: NSWindow!
    var content: DropView!
    var stepLabel: NSTextField!
    var progress: NSProgressIndicator!
    var btnBack, btnNext, btnQuit: NSButton!
    var entry: NSTextField?
    var errLabel: NSTextField?

    var debPath: String?
    var disp = "", pkg = "", version = ""
    var fields: [String] = []
    var values: [String: String] = [:]
    var phase = "app"
    var step = -1
    var exported: String?
    let statePath = (NSHomeDirectory() as NSString).appendingPathComponent(".atv3-deb-installer-gui.json")

    func applicationDidFinishLaunching(_ n: Notification) {
        buildWindow()
        loadState()
        if CommandLine.arguments.contains("--selftest-layout"),
           let deb = CommandLine.arguments.dropFirst().first(where: { !$0.hasPrefix("-") }) {
            loadDeb(deb, resume: false); show(0)
            window.contentView?.layoutSubtreeIfNeeded()
            var views: [NSView] = []
            func walk(_ v: NSView) { views.append(v); v.subviews.forEach(walk) }
            walk(window.contentView!)
            let items = views.filter { $0 is NSTextField || $0 is NSButton }
                .map { ($0, $0.convert($0.bounds, to: nil)) }
                .filter { $0.1.height > 0 }
            var overlaps = 0
            for i in items.indices { for j in items.indices where j > i {
                if items[i].1.intersects(items[j].1) { overlaps += 1
                    print("OVERLAP", items[i].1, items[j].1) } } }
            for (v, r) in items {
                let t = (v as? NSTextField)?.stringValue ?? (v as? NSButton)?.title ?? ""
                print("FRAME", NSStringFromRect(r), String(t.prefix(30))) }
            print(overlaps == 0 ? "LAYOUT_OK" : "LAYOUT_OVERLAP_\(overlaps)")
            NSApp.terminate(nil); return
        }
        let args = CommandLine.arguments.dropFirst().filter { !$0.hasPrefix("-") }
        if let deb = args.first {
            loadDeb(deb, resume: false)
        } else if let p = debPath, FileManager.default.fileExists(atPath: p), step >= 0 {
            let a = NSAlert()
            a.messageText = "恢复未完成进度？"
            a.informativeText = "上次未完成：\((p as NSString).lastPathComponent)"
            a.addButton(withTitle: "恢复"); a.addButton(withTitle: "重新开始")
            if a.runModal() == .alertFirstButtonReturn {
                loadDeb(p, resume: true)
            } else {
                values = [:]; phase = "app"; step = -1; exported = nil; debPath = nil
                saveState(); show(-1)
            }
        } else { show(-1) }
        NSApp.activate(ignoringOtherApps: true)
    }

    func application(_ sender: NSApplication, openFile filename: String) -> Bool {
        if window == nil { return false }
        loadDeb(filename, resume: false)
        return true
    }

    // ------------------------------------------------------------ window
    func buildWindow() {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 780, height: 600),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "ATV3 DEB 安装程序"
        window.minSize = NSSize(width: 700, height: 540)
        window.center()
        let root = DropView(frame: window.contentView!.bounds)
        root.autoresizingMask = [.width, .height]
        root.onDrop = { [weak self] p in self?.loadDeb(p, resume: false) }
        window.contentView = root
        content = root

        let title = label("ATV3 DEB 安装程序", size: 22, bold: true)
        title.frame = NSRect(x: 28, y: 548, width: 420, height: 30)
        title.autoresizingMask = [.minYMargin]
        root.addSubview(title)
        stepLabel = label("", size: 12, color: .secondaryLabelColor)
        stepLabel.alignment = .right
        stepLabel.frame = NSRect(x: 470, y: 554, width: 282, height: 20)
        stepLabel.autoresizingMask = [.minYMargin, .minXMargin]
        root.addSubview(stepLabel)
        progress = NSProgressIndicator(frame: NSRect(x: 28, y: 532, width: 724, height: 8))
        progress.isIndeterminate = false
        progress.autoresizingMask = [.width, .minYMargin]
        root.addSubview(progress)

        btnBack = button("← 返回", #selector(goBack))
        btnBack.frame = NSRect(x: 28, y: 20, width: 110, height: 32)
        btnQuit = button("保存并退出", #selector(saveQuit))
        btnQuit.frame = NSRect(x: 148, y: 20, width: 130, height: 32)
        btnNext = button("确认保存，下一步 →", #selector(goNext))
        btnNext.frame = NSRect(x: 552, y: 20, width: 200, height: 32)
        btnNext.autoresizingMask = [.minXMargin]
        btnNext.keyEquivalent = "\r"
        [btnBack, btnQuit, btnNext].forEach { root.addSubview($0) }
        window.makeKeyAndOrderFront(nil)
    }

    func label(_ text: String, size: CGFloat = 14, bold: Bool = false,
               color: NSColor = .labelColor) -> NSTextField {
        let l = NSTextField(wrappingLabelWithString: text)
        l.font = bold ? .boldSystemFont(ofSize: size) : .systemFont(ofSize: size)
        l.textColor = color
        l.isSelectable = true
        return l
    }
    func button(_ text: String, _ action: Selector) -> NSButton {
        let b = NSButton(title: text, target: self, action: action)
        b.bezelStyle = .rounded
        return b
    }
    var pageViews: [NSView] = []
    func clearPage() { pageViews.forEach { $0.removeFromSuperview() }; pageViews = []; entry = nil }
    func add(_ v: NSView) { content.addSubview(v); pageViews.append(v) }
    // y cursor from top of card area (below progress, above nav)
    func text(_ s: String, y: CGFloat, h: CGFloat, size: CGFloat = 14,
              bold: Bool = false, color: NSColor = .labelColor) {
        let l = label(s, size: size, bold: bold, color: color)
        l.frame = NSRect(x: 54, y: y, width: 672, height: h)
        l.autoresizingMask = [.width, .minYMargin]
        add(l)
    }

    // ------------------------------------------------------------ state
    func loadState() {
        guard let d = try? Data(contentsOf: URL(fileURLWithPath: statePath)),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return }
        debPath = o["deb_path"] as? String
        values = o["values"] as? [String: String] ?? [:]
        phase = o["phase"] as? String ?? "app"
        step = o["step"] as? Int ?? -1
        exported = o["exported"] as? String
    }
    func saveState() {
        let o: [String: Any] = ["deb_path": debPath ?? NSNull(), "values": values,
                                "phase": phase, "step": step, "exported": exported ?? NSNull()]
        if let d = try? JSONSerialization.data(withJSONObject: o, options: [.prettyPrinted]) {
            try? d.write(to: URL(fileURLWithPath: statePath))
        }
    }

    // ------------------------------------------------------------ bridge
    func bridge(_ args: [String]) throws -> [String: Any] {
        let res = Bundle.main.resourcePath ?? FileManager.default.currentDirectoryPath
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        p.arguments = [(res as NSString).appendingPathComponent("gui_bridge.py")] + args
        let out = Pipe(); p.standardOutput = out; p.standardError = out
        try p.run(); p.waitUntilExit()
        let data = out.fileHandleForReading.readDataToEndOfFile()
        if p.terminationStatus != 0 {
            throw NSError(domain: "bridge", code: Int(p.terminationStatus),
                          userInfo: [NSLocalizedDescriptionKey: String(data: data, encoding: .utf8) ?? "失败"])
        }
        let lines = String(data: data, encoding: .utf8)!.split(separator: "\n")
        return (try? JSONSerialization.jsonObject(with: Data(lines.last!.utf8))) as? [String: Any] ?? [:]
    }
    func valuesFile() -> String {
        let p = NSTemporaryDirectory() + "atv3-deb-values.json"
        let d = try! JSONSerialization.data(withJSONObject: values)
        try! d.write(to: URL(fileURLWithPath: p))
        return p
    }

    // ------------------------------------------------------------ pages
    func loadDeb(_ path: String, resume: Bool) {
        guard FileManager.default.fileExists(atPath: path) else {
            alert("文件不存在", path); return
        }
        if !resume && path != debPath { values = [:]; phase = "app"; exported = nil }
        debPath = path
        do {
            let r = try bridge(["identify", path])
            disp = r["disp"] as? String ?? "未知应用"
            pkg = r["package"] as? String ?? ""
            version = r["version"] as? String ?? ""
            if phase == "app" { fields = r["fields"] as? [String] ?? [] }
        } catch { alert("无法识别 DEB", error.localizedDescription); return }
        if resume && phase == "ssh" {
            fields = SSH_FIELDS
            show(min(max(step, 0), fields.count))
        } else if resume && step >= 0 {
            show(min(step, fields.count + (exported != nil ? 1 : 0)))
        } else { show(-1) }
    }

    func show(_ s: Int) {
        step = s
        clearPage()
        let total = fields.count + 2
        progress.maxValue = Double(total)
        progress.doubleValue = Double(max(0, s + 1))
        if s == -1 { stepLabel.stringValue = "第 1 步 · 选择 DEB"; pagePick() }
        else if s < fields.count {
            stepLabel.stringValue = "第 \(s + 2) / \(total + 1) 步 · \(FIELDS[fields[s]]!.title)"
            pageField(FIELDS[fields[s]]!)
        } else if s == fields.count { stepLabel.stringValue = "确认并导出"; pageConfirm() }
        else { stepLabel.stringValue = "完成"; pageDone() }
        saveState()
    }

    func pagePick() {
        text("选择手动下载的 DEB", y: 486, h: 26, size: 17, bold: true)
        text("把 DEB 文件拖进这个窗口，或拖到程序图标上，也可以点按钮选择。程序会识别软件，只让你填写这个软件需要的信息。",
             y: 446, h: 40, color: .secondaryLabelColor)
        let zone = NSBox(frame: NSRect(x: 54, y: 300, width: 672, height: 120))
        zone.boxType = .custom; zone.borderColor = .systemBlue; zone.borderWidth = 2
        zone.fillColor = NSColor.systemBlue.withAlphaComponent(0.07)
        zone.cornerRadius = 12; zone.title = ""
        zone.autoresizingMask = [.width, .minYMargin]
        add(zone)
        text("⬇  DEB 文件", y: 372, h: 28, size: 18, bold: true, color: .systemBlue)
        text(debPath ?? "尚未选择", y: 322, h: 44, size: 12, color: .secondaryLabelColor)
        let choose = button("选择 DEB 文件…", #selector(chooseDeb))
        choose.frame = NSRect(x: 324, y: 252, width: 170, height: 34)
        choose.autoresizingMask = [.minXMargin, .maxXMargin, .minYMargin]
        add(choose)
        if !disp.isEmpty {
            text("识别软件：\(disp)（Package=\(pkg)，Version=\(version)）\n需要填写 \(fields.count) 项\(fields.isEmpty ? "，无额外信息，可直接导出" : "")。",
                 y: 190, h: 48, color: .secondaryLabelColor)
        }
        btnBack.isEnabled = false
        btnNext.title = "开始填写 →"
        btnNext.isEnabled = !disp.isEmpty
    }

    func pageField(_ f: Field) {
        // Scrollable adaptive layout: guide text takes its full intrinsic
        // height, entry/error sit below it in the stack — nothing overlaps
        // regardless of guide length or window size.
        let scroll = NSScrollView(frame: NSRect(x: 28, y: 64, width: 724, height: 456))
        scroll.hasVerticalScroller = true
        scroll.hasHorizontalScroller = false
        scroll.autohidesScrollers = true
        scroll.drawsBackground = false
        scroll.borderType = .noBorder
        scroll.autoresizingMask = [.width, .height]
        let doc = FlippedView(frame: NSRect(x: 0, y: 0, width: 724, height: 456))
        doc.translatesAutoresizingMaskIntoConstraints = false
        scroll.documentView = doc
        add(scroll)

        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 8
        stack.translatesAutoresizingMaskIntoConstraints = false
        doc.addSubview(stack)
        NSLayoutConstraint.activate([
            doc.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            doc.heightAnchor.constraint(greaterThanOrEqualTo: scroll.contentView.heightAnchor),
            stack.topAnchor.constraint(equalTo: doc.topAnchor, constant: 6),
            stack.leadingAnchor.constraint(equalTo: doc.leadingAnchor, constant: 26),
            stack.trailingAnchor.constraint(equalTo: doc.trailingAnchor, constant: -26),
            stack.bottomAnchor.constraint(equalTo: doc.bottomAnchor, constant: -6),
        ])
        func row(_ v: NSView) {
            stack.addArrangedSubview(v)
            v.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
        }
        func guideLabel(_ text: String, size: CGFloat, bold: Bool = false,
                        color: NSColor = .labelColor) -> NSTextField {
            let l = label(text, size: size, bold: bold, color: color)
            l.lineBreakMode = .byWordWrapping
            l.preferredMaxLayoutWidth = 672
            l.setContentCompressionResistancePriority(.required, for: .vertical)
            return l
        }
        row(guideLabel(f.title, size: 17, bold: true))
        for (h, body) in [("是什么", f.what), ("为什么需要", f.why),
                          ("怎么获得", f.how),
                          ("格式示例", "\(f.example)　·　校验：\(f.check)")] {
            row(guideLabel(h, size: 13, bold: true, color: .systemBlue))
            row(guideLabel(body, size: 13))
        }
        let e = NSTextField()
        e.font = .systemFont(ofSize: 15)
        e.stringValue = values[f.key] ?? f.def
        e.heightAnchor.constraint(equalToConstant: 34).isActive = true
        if f.kind == "keyfile" || f.kind == "file" {
            let b = button("选择文件…", #selector(chooseFile))
            b.widthAnchor.constraint(equalToConstant: 120).isActive = true
            b.heightAnchor.constraint(equalToConstant: 34).isActive = true
            let hstack = NSStackView(views: [e, b])
            hstack.orientation = .horizontal
            hstack.spacing = 12
            row(hstack)
        } else {
            row(e)
        }
        entry = e
        errLabel = guideLabel("", size: 13, color: .systemRed)
        row(errLabel!)
        window.makeFirstResponder(e)
        btnBack.isEnabled = true
        btnNext.isEnabled = true
        btnNext.title = step == fields.count - 1 ? "确认保存，完成填写 →" : "确认保存，下一步 →"
    }

    func pageConfirm() {
        if phase == "ssh" {
            text("确认 SSH 上传安装", y: 488, h: 26, size: 17, bold: true)
            text("将把导出的 DEB 上传到 ATV，安装并重启主界面（不做验证）。",
                 y: 452, h: 24, color: .secondaryLabelColor)
        } else {
            text("确认信息并导出", y: 488, h: 26, size: 17, bold: true)
            text("识别软件：\(disp)。点「修改」可返回改任意一项。",
                 y: 452, h: 24, color: .secondaryLabelColor)
        }
        var y: CGFloat = 410
        for (i, key) in fields.enumerated() {
            text(FIELDS[key]!.title, y: y, h: 22, size: 13, color: .secondaryLabelColor)
            let v = label(values[key]?.isEmpty == false ? values[key]! : "（空）", size: 14)
            v.frame = NSRect(x: 300, y: y, width: 320, height: 22)
            v.autoresizingMask = [.width, .minYMargin]
            add(v)
            let b = button("修改", #selector(editField(_:)))
            b.tag = i
            b.frame = NSRect(x: 646, y: y - 4, width: 80, height: 28)
            b.autoresizingMask = [.minXMargin, .minYMargin]
            add(b)
            y -= 40
        }
        if fields.isEmpty {
            text("这个软件不需要额外信息，可直接导出。", y: 400, h: 24, color: .secondaryLabelColor)
        }
        btnBack.isEnabled = true
        btnNext.isEnabled = true
        btnNext.title = phase == "ssh" ? "SSH 上传安装并重启主界面" : "处理并导出 DEB →"
    }

    func pageDone() {
        text("导出完成 ✓", y: 488, h: 28, size: 18, bold: true)
        text("处理后的 DEB：\n\(exported ?? "")", y: 420, h: 56)
        text("可以直接自己手动安装这个 DEB；也可以现在 SSH 上传到 ATV 自动安装并重启主界面（不做验证）。",
             y: 372, h: 44, color: .secondaryLabelColor)
        let only = button("只导出，完成", #selector(finish))
        only.frame = NSRect(x: 214, y: 300, width: 160, height: 36)
        add(only)
        let ssh = button("SSH 上传安装 →", #selector(startSSH))
        ssh.frame = NSRect(x: 394, y: 300, width: 180, height: 36)
        add(ssh)
        btnBack.isEnabled = true
        btnNext.isEnabled = false
        btnNext.title = "完成"
    }

    // ------------------------------------------------------------ actions
    @objc func chooseDeb() {
        let p = NSOpenPanel()
        p.allowedFileTypes = ["deb"]
        p.allowsMultipleSelection = false
        if p.runModal() == .OK, let u = p.url { loadDeb(u.path, resume: false) }
    }
    @objc func chooseFile() {
        let p = NSOpenPanel()
        p.directoryURL = URL(fileURLWithPath: NSHomeDirectory() + "/.ssh")
        p.showsHiddenFiles = true
        if p.runModal() == .OK, let u = p.url { entry?.stringValue = u.path }
    }
    @objc func editField(_ sender: NSButton) { show(sender.tag) }
    @objc func goBack() { if step > -1 { show(step - 1) } }
    @objc func saveQuit() { saveState(); NSApp.terminate(nil) }
    @objc func finish() {
        try? FileManager.default.removeItem(atPath: statePath)
        NSApp.terminate(nil)
    }
    @objc func startSSH() {
        phase = "ssh"; fields = SSH_FIELDS; show(0)
    }
    @objc func goNext() {
        if step == -1 {
            guard !disp.isEmpty else { alert("先选择 DEB", "请先选择一个 DEB 文件。"); return }
            phase = "app"
            if let p = debPath { loadDeb(p, resume: false) }
            show(0)
            return
        }
        if step < fields.count {
            let f = FIELDS[fields[step]]!
            let v = (entry?.stringValue ?? "").trimmingCharacters(in: .whitespaces)
            if let err = validate(f, v) {
                errLabel?.stringValue = "✗ \(err)，请修正后再确认保存。"
                return
            }
            values[f.key] = v
            saveState()
            show(step + 1)
            return
        }
        if step == fields.count {
            phase == "ssh" ? doSSH() : exportDeb()
        }
    }
    func exportDeb() {
        guard let src = debPath else { return }
        let panel = NSSavePanel()
        panel.allowedFileTypes = ["deb"]
        panel.directoryURL = URL(fileURLWithPath: (src as NSString).deletingLastPathComponent)
        panel.nameFieldStringValue =
            ((src as NSString).lastPathComponent as NSString).deletingPathExtension + "-configured.deb"
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let r = try bridge(["export", src, valuesFile(), url.path])
            exported = r["exported"] as? String ?? url.path
            show(fields.count + 1)
        } catch { alert("处理失败", error.localizedDescription) }
    }
    func doSSH() {
        guard let deb = exported else { return }
        btnNext.isEnabled = false; btnNext.title = "上传安装中…"
        btnBack.isEnabled = false
        DispatchQueue.global().async {
            do {
                _ = try self.bridge(["ssh", deb, self.valuesFile()])
                DispatchQueue.main.async {
                    self.alert("完成", "已上传安装并重启主界面（不做验证）。")
                    self.finish()
                }
            } catch {
                DispatchQueue.main.async {
                    self.alert("SSH 安装失败", error.localizedDescription)
                    self.show(self.fields.count)
                }
            }
        }
    }
    func alert(_ title: String, _ msg: String) {
        let a = NSAlert(); a.messageText = title; a.informativeText = msg
        a.addButton(withTitle: "好"); a.runModal()
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
