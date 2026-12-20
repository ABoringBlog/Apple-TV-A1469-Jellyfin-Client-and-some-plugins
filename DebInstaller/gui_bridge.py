#!/usr/bin/env python3
"""Bridge between the native GUI and deb_installer core (JSON in/out).

Language: --lang zh|en anywhere on the command line, or the environment
variable ATV3_DEB_INSTALLER_LANG. identify/guides return the field guides
(title/what/why/how/example/check) in the selected language.
"""
import hashlib, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import deb_installer as core

def main():
    args = []
    lang = core.env_lang()
    it = iter(sys.argv[1:])
    for a in it:
        if a == "--lang":
            lang = core.normalize_lang(next(it, "")) or lang
        elif a.startswith("--lang="):
            lang = core.normalize_lang(a.split("=", 1)[1]) or lang
        else:
            args.append(a)
    core.set_lang(lang or "zh")
    cmd = args[0] if args else ""
    if cmd == "identify":
        src = Path(args[1]).expanduser()
        control = core.read_control(core.parse_ar(src.read_bytes()))
        disp, fields, kind = core.identify(control)
        print(json.dumps({"disp": disp, "package": control.get("Package", ""),
                          "version": control.get("Version", ""),
                          "fields": fields, "kind": kind, "lang": core.LANG,
                          "guides": {k: core.field_guide(k) for k in fields},
                          "ssh_guides": {k: core.field_guide(k)
                                         for k in core.SSH_FIELDS}},
                         ensure_ascii=False))
    elif cmd == "guides":
        keys = args[1:] or list(core.fields_for())
        print(json.dumps({"lang": core.LANG,
                          "guides": {k: core.field_guide(k) for k in keys}},
                         ensure_ascii=False))
    elif cmd == "export":
        src, values_file, out = args[1], args[2], args[3]
        values = json.loads(Path(values_file).read_text())
        control = core.read_control(core.parse_ar(Path(src).read_bytes()))
        disp, fields, kind = core.identify(control)
        config = core.build_config(kind, values)
        processed = core.process_deb(Path(src).read_bytes(), config)
        Path(out).write_bytes(processed)
        print(json.dumps({"exported": out, "size": len(processed),
                          "sha256": hashlib.sha256(processed).hexdigest(),
                          "config": sorted(config)}, ensure_ascii=False))
    elif cmd == "ssh":
        deb, values_file = args[1], args[2]
        values = json.loads(Path(values_file).read_text())
        core.ssh_install(deb, values)
        print(json.dumps({"ok": True}))
    else:
        raise SystemExit(core.t("未知命令 ", "unknown command ") + cmd)

if __name__ == "__main__":
    main()
