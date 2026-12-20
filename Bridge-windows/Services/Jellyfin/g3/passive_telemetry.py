"""Bounded nonblocking numeric-only V3 telemetry writer (experimental)."""
import json,os,queue,threading,math
from pathlib import Path
FIELDS=('mac_capture_s','video_seconds','audio_seconds','atv_capture_us','offset_us','uncertainty_us','native_playing')
class PassiveTelemetry:
    def __init__(self,path,max_pending=256,max_bytes=2_000_000):
        self.path=Path(path);self.max_bytes=max_bytes
        self.q=queue.Queue(maxsize=max_pending);self.dropped=0
        self.worker=threading.Thread(target=self._run,daemon=True,name='v3-passive-telemetry')
        self.worker.start()
    def submit(self,**data):
        # Never enqueue identities, credentials, file paths, titles, or URLs.
        try:
            record={k:data[k] for k in FIELDS}
            if any(type(v) not in (int,float,bool) or not math.isfinite(v) for v in record.values()):return False
            self.q.put_nowait(record);return True
        except (KeyError,queue.Full,ValueError,TypeError):
            self.dropped+=1;return False
    def _run(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        while True:
            item=self.q.get()
            try:
                if item is None:return
                payload=json.dumps(item,allow_nan=False,separators=(',',':'))+'\n'
                if self.path.exists() and self.path.stat().st_size+len(payload)>self.max_bytes:
                    rotated=self.path.with_suffix(self.path.suffix+'.1')
                    os.replace(self.path,rotated)
                flags=os.O_WRONLY|os.O_CREAT|os.O_APPEND|getattr(os,"O_NOFOLLOW",0)
                fd=os.open(str(self.path),flags,0o600)
                with os.fdopen(fd,'a',encoding='utf8') as f:f.write(payload)
            except (OSError,ValueError):
                self.dropped+=1
            finally:self.q.task_done()
    def flush_for_tests(self):self.q.join()
