import os
from pathlib import Path
STATE=Path(os.environ["BRIDGE_STATE"])
#!/usr/bin/env python3
"""ATV3 Display passive dual-host incident recorder.

Mac: the observer only. ATV: reads existing /var/tmp/display_*.log and AppleTV PID.
Surface: uses a forced-command SSH key that can only export a fixed read-only
allowlist, current broker/TCP state and recent Windows network-profile events.

No app starts/stops, mouse/driver changes, firewall edits, service restarts,
polling of unrelated processes, or network configuration changes.
"""
import argparse
import base64
import collections
import datetime as dt
import json
import os
import pathlib
import re
import shlex
import signal
import subprocess
import sys
import time
import traceback

BASE = STATE/"Display"
LOGS = BASE / "logs"
INCIDENTS = BASE / "incidents"
STATE_FILE = BASE / "offsets.json"
STATUS_FILE = BASE / "status.json"
SURFACE_KEY = Path(os.environ["WINDOWS_KEY"])
ATV_KEY = Path(os.environ["ATV_KEY"])
SURFACE = os.environ["WINDOWS_LOGIN"]
ATV = os.environ["ATV_LOGIN"]
SURFACE_FILES = (
    "controller.log", "dashboard.log", "controller-health.json",
    "broker-state.json", "broker-events.jsonl", "video-monitor.jsonl",
    "lease-io.jsonl", "video-supervisor.jsonl", "cursor-guard.log",
    "video-ffmpeg-stderr.log", "video-supervisor-stderr.log",
    "cursor-guard-stderr.log", "video-config.json",
)
ATV_FILES = {
    "receiver.log": "/var/tmp/display_windows_receiver.log",
    "video.log": "/var/tmp/display_windows_video.log",
    "cursor.log": "/var/tmp/display_windows_cursor.log",
    "uncaught-exception.log": "/var/tmp/display_uncaught_exception.log",
}
IMPORTANT = re.compile(
    rb"(?i)(BROKER_CLIENT_END|BROKER_(UNAVAILABLE|PING_FAILED|HEARTBEAT_LOST)|"
    rb"SURFACE_BROKER_(UNAVAILABLE|PING_FAILED|HEARTBEAT_LOST)|"
    rb"SURFACE_CLEANUP_BEGIN|SURFACE_START_READY|RECEIVE_STALL|"
    rb"CONNECTION_INTERRUPTED|CONNECT_FAILED|STREAM_ENDED|"
    rb"UDP_CONGESTION_CIRCUIT_OPEN|RECOVERY_TRANSITION|"
    rb"FRAME_SEQUENCE_GAP|FEC_LOSS|PERMISSIONERROR|"
    rb"EXCEPTION|TRACEBACK|REJECT|CIRCUIT_OPEN|"
    rb"ENCODER_ENDED|VIDEO_TRANSPORT_END|SERVICE_STOPPED|LEASE_IO_RETRY)"
)
INCIDENT = re.compile(
    rb"(?i)(BROKER_CLIENT_END|BROKER_UNAVAILABLE|SURFACE_BROKER_UNAVAILABLE|"
    rb"HEARTBEAT_LOST|PING_FAILED|STREAM_ENDED_RECONNECT|"
    rb"PERMISSIONERROR|UDP_CONGESTION_CIRCUIT_OPEN|CIRCUIT_OPEN|"
    rb"TRACEBACK|EXCEPTION|RECOVERY_TRANSITION|ENCODER_ENDED)"
)
STOP = False

def stop_signal(sig, frame):
    global STOP
    STOP = True

def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")

def date():
    return dt.datetime.now().strftime("%Y-%m-%d")

def write_json_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(path.suffix + ".pending")
    pending.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(str(pending), str(path))

def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default

def event(kind, **kw):
    row = {"recorded_utc": now(), "kind": kind}
    row.update(kw)
    LOGS.mkdir(parents=True, exist_ok=True)
    p = LOGS / ("timeline-" + date() + ".jsonl")
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    return row

def ssh(host, key, command, timeout):
    argv = [__import__("shutil").which("ssh") or "/usr/bin/ssh", "-T", "-i", str(key),
            "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
            "-o", "ConnectTimeout=6", "-o", "ServerAliveInterval=5",
            "-o", "ServerAliveCountMax=2", "-o", "LogLevel=ERROR",
            "-p",os.environ["ATV_PORT" if host==ATV else "WIN_PORT"],"-o","StrictHostKeyChecking=yes",*(["-o",os.environ["KNOWN"]] if host==ATV else []),host, command]
    t = time.monotonic()
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        raise RuntimeError("SSH_TIMEOUT after {}s".format(timeout))
    if p.returncode:
        error = p.stderr.decode("utf-8", "replace").strip()[-350:]
        raise RuntimeError("SSH_EXIT_{} {}".format(p.returncode, error))
    return p.stdout, round(time.monotonic() - t, 3)

def append_raw(host, name, data, state, marker=None):
    if not data:
        return
    folder = LOGS / host
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / ("{}-{}.log".format(name, date()))
    with p.open("ab") as f:
        if marker:
            f.write(("\n# MONITOR {} {}\n".format(now(), marker)).encode())
        f.write(data)
        f.flush()
    # Raw files preserve all received bytes, including high-frequency frame records.
    for line in data.splitlines():
        if not IMPORTANT.search(line):
            continue
        text = line.decode("utf-8", "replace")
        event("source_event", host=host, file=name, text=text[:1000])
        if INCIDENT.search(line):
            state["last_trigger"] = {
                "when": now(), "host": host, "file": name,
                "text": text[:500]
            }

def collect_surface(state):
    old = state.setdefault("surface_files", {})
    offsets = {}
    for name in SURFACE_FILES:
        x = old.get(name)
        offsets[name] = x if isinstance(x, dict) else {"offset": -1, "id": ""}
    request = {"version": 1, "offsets": offsets}
    encoded = base64.b64encode(json.dumps(request, separators=(",", ":")).encode()).decode()
    wire, latency = ssh(SURFACE, SURFACE_KEY, "MON1 " + encoded, timeout=35)
    response = json.loads(wire.decode("utf-8-sig"))
    if response.get("version") != 1 or response.get("error"):
        raise RuntimeError("EXPORTER: " + str(response.get("error", "bad response"))[:300])
    for f in response.get("files", []):
        name = f.get("name")
        if name not in SURFACE_FILES:
            continue
        if f.get("missing"):
            continue
        start = int(f["start"])
        end = int(f["end"])
        ident = str(f["id"])
        length = int(f["size"])
        data = base64.b64decode(f["data"], validate=True)
        if len(data) != end - start:
            raise RuntimeError("SURFACE_BYTE_MISMATCH " + name)
        prev = old.get(name, {})
        marker = None
        if not prev:
            marker = "BASELINE start={} size={}".format(start, length)
        elif prev.get("id") != ident or (
            prev.get("offset", 0) >= 0 and start < prev.get("offset", 0)
        ):
            marker = "FILE_ROTATED"
            event("log_rotated", host="surface", file=name)
        append_raw("surface", name, data, state, marker)
        old[name] = {"offset": end, "id": ident, "size": length}
    row = {"online": True, "latency_sec": latency,
           "remote_utc": response.get("utc"),
           "tcp": response.get("tcp", []),
           "processes": response.get("processes", []),
           "wlan": response.get("wlan", {})}
    netseen = state.setdefault("network_event_ids", [])
    for item in sorted(response.get("network_events", []), key=lambda x: x.get("record", 0)):
        event_id = item.get("record")
        if event_id in netseen:
            continue
        netseen.append(event_id)
        event("windows_network_event", **item)
    if len(netseen) > 1000:
        del netseen[:-1000]
    return row

def atv_script(state):
    chunks = [
        'printf "@@EPOCH "; date +%s',
        'printf "@@FRONTROW "; ps -A -o pid,comm | grep "/Applications/AppleTV.app/AppleTV" | head -n 1 || true'
    ]
    old = state.setdefault("atv_files", {})
    for name, path in ATV_FILES.items():
        x = old.get(name) or {}
        offset = int(x.get("offset", -1))
        inode = str(x.get("inode", "-"))
        # All paths are compile-time fixed, numeric offsets are cast to integers.
        q = shlex.quote(path)
        chunks += [
            'f={}'.format(q),
            'if [ -f "$f" ]; then',
            ' s=$(wc -c < "$f" | tr -d " "); inode_line=$(ls -i "$f"); i=${inode_line%% *};',
            ' o={}; oldid={};'.format(offset, shlex.quote(inode)),
            ' if [ "$o" -lt 0 ]; then o=$((s>262144?s-262144:0)); fi;',
            ' if [ "$oldid" != "-" ] && [ "$oldid" != "$i" ]; then o=0; fi;',
            ' if [ "$o" -gt "$s" ]; then o=0; fi;',
            ' n=$((s-o)); if [ "$n" -gt 131072 ]; then n=131072; fi;',
            ' printf "@@FILE {} %s %s %s %s\\n" "$i" "$s" "$o" "$n";'.format(name),
            ' if [ "$n" -gt 0 ]; then tail -c +$((o+1)) "$f" | head -c "$n" | base64; fi;',
            ' printf "\\n@@END\\n";',
            'else printf "@@MISSING {}\\n"; fi;'.format(name)
        ]
    return "\n".join(chunks)

def collect_atv(state):
    remote = "sh -c " + shlex.quote(atv_script(state))
    try:
        stdout, latency = ssh(ATV, ATV_KEY, remote, timeout=28)
    except RuntimeError as exc:
        if not any(reason in str(exc) for reason in (
            "banner exchange", "Connection timed out", "SSH_TIMEOUT", "Connection reset"
        )):
            raise
        time.sleep(0.7)
        stdout, latency = ssh(ATV, ATV_KEY, remote, timeout=28)
    text = stdout.decode("ascii", "replace")
    lines = text.splitlines()
    clock = None
    frontrow = None
    old = state.setdefault("atv_files", {})
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("@@EPOCH "):
            try: clock = int(line.split()[1])
            except (ValueError, IndexError): pass
        elif line.startswith("@@FRONTROW "):
            frontrow = line[len("@@FRONTROW "):][:200]
        elif line.startswith("@@FILE "):
            parts = line.split()
            if len(parts) != 6:
                raise RuntimeError("ATV_HEADER_BAD: "+line[:100])
            _, name, inode, size, start, count = parts
            if name not in ATV_FILES:
                raise RuntimeError("ATV_NAME_BAD")
            size, start, count = int(size), int(start), int(count)
            if count < 0 or count > 131072 or size < start:
                raise RuntimeError("ATV_LENGTH_INVALID")
            i += 1
            encoded = []
            while i < len(lines) and lines[i] != "@@END":
                encoded.append(lines[i])
                i += 1
            if i == len(lines):
                raise RuntimeError("ATV_INCOMPLETE_DATA: "+name)
            data = base64.b64decode("".join(encoded), validate=True)
            if len(data) != count:
                raise RuntimeError("ATV_DATA_LENGTH_BAD: "+name)
            prev = old.get(name, {})
            marker = None
            if not prev:
                marker = "BASELINE start={} size={}".format(start, size)
            elif prev.get("inode") != inode or (
                prev.get("offset", 0) >= 0 and start < prev.get("offset", 0)
            ):
                marker = "FILE_ROTATED"
                event("log_rotated", host="atv", file=name)
            append_raw("atv", name, data, state, marker)
            old[name] = {"inode": inode, "offset": start+len(data), "size": size}
        i += 1
    return {"online": True, "latency_sec": latency,
            "epoch": clock, "frontrow": frontrow}

def status_change(old, new):
    if old != new:
        event("status_change", before=old, after=new)

def incident_snapshot(state, surface, atv):
    trigger = state.pop("last_trigger", None)
    if not trigger:
        return
    timestamp = time.time()
    if timestamp - float(state.get("last_incident_epoch", 0)) < 45:
        return
    state["last_incident_epoch"] = timestamp
    folder = INCIDENTS / dt.datetime.now().strftime("%Y%m%dT%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    data = {"trigger": trigger, "surface": surface, "atv": atv,
            "at_utc": now(), "note": "Observed failure; not automatic root-cause proof"}
    write_json_atomic(folder/"incident.json", data)
    for host in ("surface", "atv"):
        for f in (LOGS/host).glob("*-{}.log".format(date())):
            try:
                with f.open("rb") as src:
                    src.seek(max(0, src.seek(0, os.SEEK_END) - 65536))
                    tail = src.read()
                (folder / (host+"_"+f.name)).write_bytes(tail)
            except OSError:
                pass
    event("incident_bundle", path=str(folder), trigger=trigger)

def run_cycle(state):
    last = state.get("last_status", {})
    current = {"utc": now(), "surface": {"online": False},
               "atv": {"online": False}}
    for name, fn in (("surface", collect_surface), ("atv", collect_atv)):
        try:
            current[name] = fn(state)
        except Exception as exc:
            current[name] = {"online": False, "error": str(exc)[:350]}
            key = name + "_previous_error"
            if state.get(key) != str(exc):
                event("collection_failure", host=name, error=str(exc)[:350])
            state[key] = str(exc)
        else:
            if state.pop(name + "_previous_error", None):
                event("collection_recovered", host=name)
    compact = {
        "surface_online": current["surface"].get("online"),
        "atv_online": current["atv"].get("online"),
        "wlan_status": current["surface"].get("wlan", {}).get("status"),
        "tcp": current["surface"].get("tcp"),
        "frontrow": current["atv"].get("frontrow")
    }
    status_change(last, compact)
    state["last_status"] = compact
    write_json_atomic(STATUS_FILE, current)
    event("poll", surface=current["surface"].get("online"),
          atv=current["atv"].get("online"),
          surface_sec=current["surface"].get("latency_sec"),
          atv_sec=current["atv"].get("latency_sec"))
    incident_snapshot(state, current["surface"], current["atv"])
    write_json_atomic(STATE_FILE, state)
    return current

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--interval", type=float, default=8.0)
    args = parser.parse_args()
    if args.status:
        print(json.dumps(load_json(STATUS_FILE, {"status":"not-running"}),
                         ensure_ascii=False, indent=2))
        return
    if args.interval < 3.0:
        parser.error("interval must be at least 3 seconds")
    LOGS.mkdir(parents=True, exist_ok=True)
    INCIDENTS.mkdir(parents=True, exist_ok=True)
    for folder in (BASE, LOGS, INCIDENTS):
        os.chmod(str(folder), 0o700)
    signal.signal(signal.SIGINT, stop_signal)
    signal.signal(signal.SIGTERM, stop_signal)
    state = load_json(STATE_FILE, {})
    event("monitor_start", pid=os.getpid(), version=1)
    while not STOP:
        begin = time.monotonic()
        try:
            result = run_cycle(state)
            if args.once:
                print(json.dumps(result, ensure_ascii=False, indent=2))
                break
        except Exception as exc:
            event("monitor_internal_failure", error=repr(exc),
                  traceback=traceback.format_exc()[-2000:])
            if args.once:
                raise
        remaining = max(0.0, args.interval - (time.monotonic()-begin))
        while remaining > 0 and not STOP:
            time.sleep(min(0.5, remaining))
            remaining = max(0.0, args.interval - (time.monotonic()-begin))
    event("monitor_stopped", pid=os.getpid())

if __name__ == "__main__":
    main()
