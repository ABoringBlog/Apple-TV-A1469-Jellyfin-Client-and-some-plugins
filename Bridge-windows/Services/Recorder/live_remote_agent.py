#!/usr/bin/env python3
"""ATV3 foreground-process session launcher for live screen streaming.

One signed, uniquely named ARMv7 library per session. No changes to ATV3
system daemons, no backboard injection. Captures on GUI main thread and
uploads on a dedicated thread; session persists across the appliance's Menu.
"""
from __future__ import annotations
import os
from pathlib import Path
STATE=Path(os.environ["BRIDGE_STATE"])
import plistlib
from pathlib import Path
import re
import subprocess

from record_atv3_once import ROOT,SDK,ssh,command,verify_gui

SOURCE=Path(__file__).parent/"Capture/inprocess_live_stream_template.m"
ROOT_STATE=STATE/"Recorder"
TOKEN_FILE=ROOT_STATE/"control.token"
REMOTE_CONFIG_PREFIX="/var/mobile/Library/Preferences/org.atv3.scrlive."


def validate(job_id: str):
    if not re.fullmatch(r"[0-9a-f]{16}",job_id):
        raise ValueError("invalid live recording ID")


def start_agent(job_id: str) -> None:
    validate(job_id)
    pid=verify_gui()  # GPU layer0, load and GUI safety check
    work=ROOT/"build/live-sessions"/job_id
    work.mkdir(parents=True,mode=0o700,exist_ok=False)
    template=SOURCE.read_text()
    if template.count("SESSION_REPLACE") < 5:
        raise RuntimeError("native uploader source layout changed")
    source=template.replace("SESSION_REPLACE",job_id).replace("BRIDGE_IP",os.environ["BIND"])
    src=work/"live.m"
    src.write_text(source,encoding="utf-8")
    dylib=work/f"libSCRLive_{job_id}.dylib"
    command(
        ["xcrun","clang","-target","armv7-apple-ios8.0",
         "-isysroot",str(SDK),"-O1","-fno-objc-arc",
         "-Wall","-Wextra","-Wno-unused-parameter","-dynamiclib",str(src),
         "-framework","Foundation","-framework","UIKit",
         "-framework","CoreGraphics","-lobjc","-ldl","-o",str(dylib)],
         timeout=45)
    command(["codesign","--force","--sign","-","--timestamp=none",
             str(dylib)],timeout=25)
    token=TOKEN_FILE.read_text(encoding="ascii").strip()
    if len(token)<32:
        raise RuntimeError("invalid paired recording token")
    config={"host":os.environ["BIND"],"port":8910,
            "bearer_token":token,"session":job_id}
    config_file=work/"session.plist"
    config_file.write_bytes(plistlib.dumps(config))
    config_file.chmod(0o600)
    target=f"/private/var/root/libSCRLive_{job_id}.dylib"
    remote_config=f"{REMOTE_CONFIG_PREFIX}{job_id}.plist"
    command(["scp","-P",os.environ["ATV_PORT"],"-o","StrictHostKeyChecking=yes","-o",os.environ["KNOWN"],"-i",os.environ["ATV_KEY"],"-q","-o","BatchMode=yes","-o","ConnectTimeout=14",
             str(dylib),os.environ["ATV_LOGIN"]+f":{target}"],timeout=35)
    command(["scp","-P",os.environ["ATV_PORT"],"-o","StrictHostKeyChecking=yes","-o",os.environ["KNOWN"],"-i",os.environ["ATV_KEY"],"-q","-o","BatchMode=yes","-o","ConnectTimeout=14",
             str(config_file),os.environ["ATV_LOGIN"]+f":{remote_config}"],timeout=35)
    ssh(f"set -eu; chown mobile:mobile {remote_config}; "
        f"chmod 0600 {remote_config};chmod 0755 {target};"
        f"test -f {remote_config};test -x {target}",timeout=35)
    # Recheck PID immediately before injection, avoiding a stale GUI target.
    if verify_gui()!=pid:
        raise RuntimeError("AppleTV GUI PID changed before starting recording")
    outcome=ssh(f"/usr/bin/cynject {pid} {target};echo INJECT_DONE",timeout=45)
    if "INJECT_DONE" not in outcome:
        raise RuntimeError("could not start native GUI capture")
    # The native sampler's NSTimer is retained by AppleTV main runloop and
    # is independent from ScreenRecorderController's push/pop lifecycle.
    # Do not delete config before the constructor has read it.


def stop_agent(job_id: str) -> None:
    validate(job_id)
    ssh(f"touch /var/tmp/scrlive_{job_id}.stop",timeout=28)


def cleanup_agent(job_id: str) -> None:
    validate(job_id)
    # Do not retain copied bearer tokens in per-job build directories.
    # The canonical paired token is left intact for future recordings.
    local_config=ROOT/"build/live-sessions"/job_id/"session.plist"
    try:
        # Only remove this session's staging, never installed apps.
        ssh(f"rm -f /var/tmp/scrlive_{job_id}.stop "
            f"{REMOTE_CONFIG_PREFIX}{job_id}.plist "
            f"/private/var/root/libSCRLive_{job_id}.dylib",timeout=28)
    finally:
        local_config.unlink(missing_ok=True)
