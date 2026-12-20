#!/usr/bin/env python3
"""Explicit, finite one-shot ATV3 foreground UI capture from Mac.

Research tool, not ATV3 Screen Recorder app UI. Generates a uniquely named
signed armv7 dylib to avoid Objective-C runtime class collisions, injects into
the foreground AppleTV process (never BackBoard), captures at 320x180 4fps
for 2-10 seconds, retrieves raw frames with SSH, and encodes on Mac as
640x360 H.264 using VideoToolbox. Auto-stops. No permanent service.
Only run when ATV3 is idle/healthy and authorized to capture its screen.
"""
from __future__ import annotations
import os
from pathlib import Path
STATE=Path(os.environ["BRIDGE_STATE"])

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import uuid

from frame_timeline import FrameTimeline
from recording_core import BGRARecorder

ROOT=STATE/"Recorder"
SDK=Path(os.environ["SDK"])
SOURCE=Path(__file__).parent/"Capture/inprocess_finite_uikit_4fps.m"
OUTPUT=Path(os.environ["OUTPUT"])


def command(args, *, timeout=38, data=None):
    p=subprocess.run(args,input=data,capture_output=True,text=True,timeout=timeout)
    if p.returncode:
        raise RuntimeError(f"command failed ({p.returncode}): {str(args[:2])} {p.stderr[-550:]}")
    return p.stdout


def ssh(shell_code: str, *, timeout=40):
    return command(["ssh","-o","BatchMode=yes","-o","ConnectTimeout=18",
                    "-p",os.environ["ATV_PORT"],"-i",os.environ["ATV_KEY"],"-o","StrictHostKeyChecking=yes","-o",os.environ["KNOWN"],os.environ["ATV_LOGIN"],shell_code],timeout=timeout)


def active_display_layers() -> list[str]:
    """Read only; never request screen framebuffers or alter display state."""
    registry=ssh("/usr/sbin/ioreg -r -c IOMobileFramebuffer -l -w 0", timeout=40)
    anchor='"Current Display"='
    if anchor not in registry:
        raise RuntimeError("ATV3 display layer state unavailable")
    section=registry.split(anchor,1)[1].split('},"IOMFB power info"',1)[0][:2000]
    layers=re.findall(r'"(layer[0-9]+)"=',section)
    if not layers:
        raise RuntimeError("ATV3 current display has no readable layer metadata")
    return layers


def verify_gui() -> int:
    status=ssh("uptime;ps -ef | grep '[A]ppleTV.app/AppleTV'")
    m=re.search(r"load average: ([0-9.]+)",status)
    if m and float(m.group(1))>8.0:
        raise RuntimeError("ATV3 under high system load; refusing capture")
    found=re.search(r"^\s*\d+\s+(\d+)\s+",status,re.M)
    if not found:raise RuntimeError("AppleTV GUI unavailable")
    pid=int(found.group(1))
    if pid<=100 or pid==94:raise RuntimeError("unsafe process identifier")
    layers=active_display_layers()
    if "layer0" not in layers:
        raise RuntimeError(
            f"HDMI is not presenting the verified UI layer (current={layers}); "
            "screen capture skipped. Return to the ATV3 normal home menu before recording."
        )
    return pid


def build_capture_source(session: str, frames_expected: int, seconds: int) -> str:
    filename=f"scr_once_{session}"
    source=SOURCE.read_text()
    if "#define SCRMAX 24" not in source:
        raise RuntimeError("known-good capture source changed")
    source=source.replace("#define SCRMAX 24",f"#define SCRMAX {frames_expected}")
    source=source.replace("SCRFiniteLiveCaptureV1",f"SCRFiniteLiveCapture_{session}")
    source=source.replace("SCRFiniteV1Entry",f"SCRFiniteEntry_{session}")
    # A native 1920x1080 UIKit screenshot may hold several megabytes of
    # temporary Objective-C/CG objects per frame. Drain them after EVERY
    # capture tick rather than relying on the outer GUI run-loop pool.
    head="- (void)tick:(NSTimer *)timer {\n (void)timer;"
    tail=" if(_frameIndex>=SCRMAX)[self finish];\n}\n- (void)finish {"
    if head not in source or tail not in source:
        raise RuntimeError("cannot install per-frame autorelease pool")
    source=source.replace(head,
          "- (void)tick:(NSTimer *)timer {\n @autoreleasepool {\n (void)timer;")
    source=source.replace(tail,
          " if(_frameIndex>=SCRMAX)[self finish];\n }\n}\n- (void)finish {")
    # Three consecutive invalid screenshots terminate the capture promptly.
    # Do not issue nine blind screenshot calls over 2 seconds on A5.
    if "NSInteger _frameIndex;" not in source or "_frameIndex=0;" not in source:
        raise RuntimeError("capture source bookkeeping changed")
    source=source.replace("NSInteger _frameIndex;",
                          "NSInteger _frameIndex;\n  NSInteger _blankFrames;")
    source=source.replace("_frameIndex=0;",
                          "_frameIndex=0;\n _blankFrames=0;")
    source=source.replace("scr_finite_v1",filename)
    source=source.replace("FINITE_UIKIT_CAPTURE_V1",f"FINITE_UIKIT_CAPTURE_{session}")
    # Stop is cooperative and observed only on the GUI capture loop. It ends
    # recording without terminating AppleTV or the background video encoder.
    stopper=f"/var/tmp/{filename}.stop"
    a_stop="""
 (void)timer;
 if(_frameIndex>=SCRMAX"""
    b_stop="""
 (void)timer;
 if(access("STOP_PATH_HERE",F_OK)==0) {
   [self finish];return;
 }
 if(_frameIndex>=SCRMAX"""
    if a_stop not in source:
        raise RuntimeError("cannot locate verified capture-loop entry")
    source=source.replace(a_stop,b_stop.replace("STOP_PATH_HERE",stopper))
    # Some ATV3 foreground contexts return a black first image. Never encode
    # a black frame; retry for at most 2 seconds, then fail closed. Total
    # lifetime also remains bounded if the UI becomes unavailable.
    blank_old = """ if(colored<200){
   [_report appendFormat:@"CAPTURE_%ld_BLANK\\n",(long)_frameIndex];
   [self finish];return;
 }"""
    blank_new = """ if(colored<200){
   [_report appendFormat:@"CAPTURE_%ld_BLACK_RETRY at %.0fms APPSTATE=%ld\\n",
       (long)_frameIndex, (CFAbsoluteTimeGetCurrent()-_begun)*1000.0,
       (long)[[UIApplication sharedApplication] applicationState]];
   if((CFAbsoluteTimeGetCurrent()-_begun)>2.0 && _frameIndex==0)
       [self finish];
   return;
 }"""
    if blank_old not in source:
        raise RuntimeError("known-good blank-frame guard changed")
    blank_new=blank_new.replace(
        "if((CFAbsoluteTimeGetCurrent()-_begun)>2.0 && _frameIndex==0)",
        "if(++_blankFrames>=3)")
    if "if(++_blankFrames>=3)" not in blank_new:
        raise RuntimeError("could not install fail-fast blank guard")
    source=source.replace(blank_old,blank_new)
    # Clear the consecutive failure count on the first actual image.
    tail_blank="\n }\n char name[140];"
    if tail_blank not in source:
        raise RuntimeError("cannot reset blank frame count")
    source=source.replace(tail_blank,
                          "\n }\n _blankFrames=0;\n char name[140];")
    source=source.replace(">10.0",f">{seconds+5}.0")
    return source



def main():
    parser=argparse.ArgumentParser(description="Capture a brief ATV3 GUI MP4 on Mac")
    parser.add_argument("--seconds",type=int,default=3,
                        help="2 seconds only, 4fps, 320x180 until further stability tests")
    parser.add_argument("--stop-file",type=Path,default=None,
                        help="private Mac supervisor stop flag (optional)")
    opts=parser.parse_args()
    if opts.stop_file is not None:
        allowed=(STATE/"Recorder/CaptureJobs").resolve()
        target=opts.stop_file.resolve()
        if target.parent != allowed or not re.fullmatch(r"[0-9a-f]{16}\.stop",target.name):
            parser.error("stop flag must be inside the private capture job directory")
    if type(opts.seconds) is not int or opts.seconds!=2:
        parser.error("--seconds must be exactly 2 while 10-second captures are unstable")
    verify_gui()
    frames_expected=opts.seconds*4
    session=uuid.uuid4().hex[:12]
    work=ROOT/"build/one-shot"/session
    work.mkdir(parents=True,exist_ok=False,mode=0o700)
    filename=f"scr_once_{session}"
    libname=f"lib{filename}.dylib"
    source=build_capture_source(session,frames_expected,opts.seconds)
    stopper=f"/var/tmp/{filename}.stop"
    src=work/"capture.m"
    src.write_text(source)
    binary=work/libname
    args=["xcrun","clang","-target","armv7-apple-ios8.0",
          "-isysroot",str(SDK),"-O1","-fno-objc-arc","-Wall",
          "-Wno-unused-parameter","-dynamiclib",str(src),
          "-framework","Foundation","-framework","UIKit",
          "-framework","CoreGraphics","-lobjc","-ldl","-o",str(binary)]
    print("BUILDING_CAPTURE_AGENT",session,flush=True)
    command(args,timeout=45)
    command(["codesign","--force","--sign","-","--timestamp=none",str(binary)],timeout=25)
    remote_dylib=f"/private/var/root/{libname}"
    remote_prefix=f"/var/tmp/{filename}"
    OUTPUT.mkdir(parents=True,exist_ok=True)
    injected=False
    try:
        pid=verify_gui()
        command(["scp","-P",os.environ["ATV_PORT"],"-o","StrictHostKeyChecking=yes","-o",os.environ["KNOWN"],"-i",os.environ["ATV_KEY"],"-q","-o","BatchMode=yes","-o","ConnectTimeout=17",
                 str(binary),os.environ["ATV_LOGIN"]+f":{remote_dylib}"],timeout=38)
        # Never use this mechanism to inject into BackBoard/system daemons.
        result=ssh(f"test -x {remote_dylib} && /usr/bin/cynject {pid} {remote_dylib} && echo CAPTURE_STARTED")
        if "CAPTURE_STARTED" not in result:
            raise RuntimeError("the one-shot capture could not be started")
        injected=True
        print("CAPTURING",{"seconds":opts.seconds,"fps":4,"dimensions":"320x180"},flush=True)
        deadline=time.monotonic()+opts.seconds+3.0
        requested_stop=False
        while time.monotonic()<deadline:
            if opts.stop_file is not None and opts.stop_file.exists():
                ssh(f"touch {stopper}",timeout=30)
                requested_stop=True
                # Leave time for the next 250ms capture tick to write END.
                time.sleep(.85)
                break
            time.sleep(.15)
        report=ssh(f"cat {remote_prefix}_report.log")
        match=re.search(r"END FRAMES=(\d+)",report)
        frames_actual=int(match.group(1)) if match else 0
        if (frames_actual<1 or frames_actual>frames_expected
            or (not requested_stop and frames_actual!=frames_expected)):
            raise RuntimeError("capture incomplete; check GUI foreground state or black frame retries")
        if "BLACK_RETRY" in report:
            print("BLACK_FRAME_RETRIES",report.count("BLACK_RETRY"),flush=True)
        if verify_gui()!=pid:
            raise RuntimeError("AppleTV GUI restarted during capture")
        p_times=[int(x) for x in re.findall(r"PTS_MS=(\d+)",report)]
        if len(p_times)!=frames_actual:
            raise RuntimeError("mismatched frame timestamp count")
        if any(not 180 <= b-a <= 330 for a,b in zip(p_times,p_times[1:])):
            raise RuntimeError("capture experienced large timing jitter")
        remote_pattern=os.environ["ATV_LOGIN"]+f":{remote_prefix}_*.bgra"
        command(["scp","-P",os.environ["ATV_PORT"],"-o","StrictHostKeyChecking=yes","-o",os.environ["KNOWN"],"-i",os.environ["ATV_KEY"],"-q","-o","BatchMode=yes","-o","ConnectTimeout=17",
                 remote_pattern,str(work)],timeout=75)
        files=[work/f"{filename}_{i:02d}.bgra" for i in range(frames_actual)]
        if not all(p.is_file() and p.stat().st_size==320*180*4 for p in files):
            raise RuntimeError("incomplete or invalid transferred frames")
        recorder=BGRARecorder(OUTPUT,width=320,height=180,output_width=640,
                             output_height=360,fps=4,bitrate=1_700_000)
        timeline=FrameTimeline(recorder,max_seconds=opts.seconds+1)
        previous_hash=None
        distinct=0
        try:
            for n,f in enumerate(files):
                data=f.read_bytes()
                digest=hashlib.sha256(data).digest()
                if digest!=previous_hash:
                    timeline.push(data,p_times[n])
                    distinct+=1
                else:
                    timeline.repeat(p_times[n])
                previous_hash=digest
            result=recorder.stop()
        except BaseException:
            recorder.abort()
            raise
        if result.frames!=frames_actual or abs(result.duration-(frames_actual/4))>.1:
            raise RuntimeError("unexpected encoded duration or frame count")
        evidence={"recorded_by":"ATV3 foreground one-shot recorder",
                  "capture_dimensions":"320x180","output_dimensions":"640x360",
                  "fps":4,"frames":result.frames,"duration":result.duration,
                  "stopped_early":requested_stop,
                  "distinct_frame_states":distinct,
                  "full_HDMI_compositor_coverage_unverified":True,
                  "app_source_audio_captured":False,
                  "path":result.path,
                  "sha256":hashlib.sha256(Path(result.path).read_bytes()).hexdigest()}
        (work/"evidence.json").write_text(json.dumps(evidence,indent=2))
        print("REAL_ATV3_ONE_SHOT_MP4_SUCCESS",json.dumps(evidence),flush=True)
        for f in files:
            f.unlink()
        return 0
    finally:
        if injected:
            # Always permit the finite capture to stop itself before cleanup.
            try:
                ssh(f"rm -f {remote_prefix}_*.bgra {stopper} {remote_dylib}",timeout=28)
            except Exception:
                print("ATV_TEMP_CLEANUP_DEFERRED",flush=True)


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print("RECORDER_PRECHECK_OR_CAPTURE_FAILED:", str(exc), flush=True)
        raise SystemExit(2)
