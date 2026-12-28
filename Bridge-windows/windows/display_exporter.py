#!/usr/bin/env python3
"""ATV3 Display Windows sender exporter (read-only, forced-command).

Invoked only through an SSH forced command on the Windows sender host.
The Bridge Display monitor sends:  MON1 <base64 JSON {"version":1,
"offsets":{name:{"offset":int,"id":str}}}>  and expects one JSON object
on stdout: {"version":1,"utc":...,"files":[...],"tcp":[],"processes":[],
"wlan":{},"network_events":[]}.

Only the fixed allowlist below is ever read, from one configured sender
directory (env ATV3_DISPLAY_SENDER_DIR, else display_exporter.json beside
this script: {"sender_dir": "..."}, else %LOCALAPPDATA%\\ATV3Bridge\\
DisplaySender). No writes, no app start/stop, no network changes.
"""
import base64
import csv
import datetime as dt
import io
import json
import os
import subprocess
import sys
from pathlib import Path

ALLOWLIST = (
    "controller.log", "dashboard.log", "controller-health.json",
    "broker-state.json", "broker-events.jsonl", "video-monitor.jsonl",
    "lease-io.jsonl", "video-supervisor.jsonl", "cursor-guard.log",
    "video-ffmpeg-stderr.log", "video-supervisor-stderr.log",
    "cursor-guard-stderr.log", "video-config.json",
)
MAX_CHUNK = 131072
BASELINE_TAIL = 262144


def sender_dir():
    env = os.environ.get("ATV3_DISPLAY_SENDER_DIR")
    if env:
        return Path(env)
    cfg = Path(__file__).with_name("display_exporter.json")
    try:
        return Path(json.loads(cfg.read_text(encoding="utf-8-sig"))["sender_dir"])
    except Exception:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(base) / "ATV3Bridge" / "DisplaySender"


def file_entry(root, name, req):
    path = root / name
    try:
        st = path.stat()
    except OSError:
        return {"name": name, "missing": True}
    ident = "{}-{}".format(st.st_ino, int(st.st_ctime))
    size = st.st_size
    offset = -1
    if isinstance(req, dict):
        try:
            offset = int(req.get("offset", -1))
        except (TypeError, ValueError):
            offset = -1
        if str(req.get("id", "")) not in ("", ident):
            offset = 0
    if offset < 0:
        start = max(0, size - BASELINE_TAIL)
    elif offset > size:
        start = 0
    else:
        start = offset
    end = min(size, start + MAX_CHUNK)
    try:
        with path.open("rb") as f:
            f.seek(start)
            data = f.read(end - start)
    except OSError:
        return {"name": name, "missing": True}
    end = start + len(data)
    return {"name": name, "start": start, "end": end, "id": ident,
            "size": size, "data": base64.b64encode(data).decode()}


def processes():
    try:
        out = subprocess.run(
            ["tasklist", "/fo", "csv", "/nh"], capture_output=True,
            text=True, timeout=10).stdout
    except Exception:
        return []
    rows = []
    for row in csv.reader(io.StringIO(out)):
        if len(row) >= 2 and any(k in row[0].lower() for k in
                                 ("broker", "ffmpeg", "display", "cursor")):
            rows.append({"name": row[0], "pid": row[1]})
    return rows[:50]


def wlan():
    try:
        out = subprocess.run(
            ["netsh", "wlan", "show", "interfaces"], capture_output=True,
            text=True, timeout=10).stdout
    except Exception:
        return {}
    info = {}
    for line in out.splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key in ("ssid", "signal", "state", "radio type", "channel"):
            info[key.replace(" ", "_")] = value
    return info


def main():
    cmd = os.environ.get("SSH_ORIGINAL_COMMAND", "")
    if not cmd and len(sys.argv) > 1:
        cmd = " ".join(sys.argv[1:])
    parts = cmd.split(None, 1)
    if len(parts) != 2 or parts[0] != "MON1":
        print(json.dumps({"version": 1, "error": "expected MON1 request"}))
        return 1
    try:
        request = json.loads(base64.b64decode(parts[1], validate=True))
        if request.get("version") != 1:
            raise ValueError("bad version")
        offsets = request.get("offsets") or {}
    except Exception as exc:
        print(json.dumps({"version": 1, "error": "bad request: %s" % exc}))
        return 1
    root = sender_dir()
    response = {
        "version": 1,
        "utc": dt.datetime.now(dt.timezone.utc).isoformat(
            timespec="milliseconds"),
        "files": [file_entry(root, name, offsets.get(name))
                  for name in ALLOWLIST],
        "tcp": [],
        "processes": processes(),
        "wlan": wlan(),
        "network_events": [],
    }
    sys.stdout.write(json.dumps(response) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
