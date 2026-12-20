"""On-demand signed audio cache publication; no NAS-specific credentials or paths."""
try:
 import fcntl
except ImportError:  # Windows
 class fcntl:
  LOCK_EX=1; LOCK_NB=2; LOCK_UN=8
  @staticmethod
  def flock(fd, op):
   import msvcrt
   try:
    msvcrt.locking(fd if isinstance(fd,int) else fd.fileno(), msvcrt.LK_NBLCK if op&2 else msvcrt.LK_LOCK, 1)
   except OSError:
    if op&2: raise
import os,  hashlib, hmac, json, tempfile, threading, time
from pathlib import Path
from authorized_media_preflight import authorized_preflight
from prepare_audio import prepare, cache_name
from verified_cache import _body
from verified_cache_fast import CacheVerifier

class Demand:
    def __init__(self, cache, client, authority, mappings):
        self.cache=Path(cache);self.client=client;self.authority=authority;self.mappings=mappings
        self.lock=threading.RLock();self.inflight=set();self.cooldown={}

    def missing(self,event):
        ident=(event['item'],event['source'],event['track'])
        with self.lock:
            if ident in self.inflight or self.cooldown.get(ident,0)>time.monotonic() or len(self.inflight)>=1:return
            self.inflight.add(ident)
        threading.Thread(target=self._worker,args=(ident,),daemon=True,name='portable-audio-demand').start()

    def _worker(self,ident):
        try:self.publish(*ident)
        except Exception as exc:
            # Never include media identifiers, URLs, paths or secrets.
            print('AUDIO_PREPARATION_FAILED '+type(exc).__name__,flush=True)
            with self.lock:self.cooldown[ident]=time.monotonic()+60
        finally:
            with self.lock:self.inflight.discard(ident)

    def publish(self,item,source,track):
        pre=authorized_preflight(self.client,item,source,track,self.mappings)
        key=cache_name(item,source,track)
        verifier=CacheVerifier(self.cache,self.authority)
        if verifier.cached(item,source,track):return
        fd=os.open(self.cache/'.publication.lock',os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0),0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            if verifier.cached(item,source,track):return
            final_audio=self.cache/(key+'.m4a');final_manifest=self.cache/(key+'.json')
            if final_audio.exists() or final_manifest.exists():raise FileExistsError('invalid cache must be reviewed and revoked locally')
            with tempfile.TemporaryDirectory(prefix='.verified-',dir=self.cache) as tmp:
                staging=Path(tmp)
                before=pre.source_path.stat()
                record=prepare(pre.source_path,staging,item,source,track,run=True)
                after=pre.source_path.stat()
                fp=lambda x:(x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns,x.st_ctime_ns)
                if fp(before)!=fp(after) or (after.st_size,after.st_mtime_ns)!=(pre.size_bytes,pre.source_mtime_ns):
                    raise ValueError('source changed during preparation')
                record.update(jellyfin_identity_verified=True, offline_test_only=False)
                record['authority_mac']=hmac.new(self.authority,_body(record),hashlib.sha256).hexdigest()
                m=staging/(key+'.json');a=staging/(key+'.m4a')
                with m.open('w') as f:json.dump(record,f,sort_keys=True);f.flush();os.fsync(f.fileno())
                os.link(a,final_audio)
                try:os.link(m,final_manifest)
                except BaseException:final_audio.unlink();raise
        finally:os.close(fd)
