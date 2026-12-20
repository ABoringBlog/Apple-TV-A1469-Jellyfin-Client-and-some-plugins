"""Local cache authority. Only fresh authenticated preparation can publish.

No token/boolean/manifest JSON supplied by an HTTP client authorizes playback.
Independent local HMAC key is never shared with the ATV control sender.
"""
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
from pathlib import Path
import hashlib
import hmac
import json
import os
import tempfile
from authorized_media_preflight import authorized_preflight
from prepare_aac_copy import prepare_copy


def _body(record):
    return json.dumps({k:v for k,v in record.items() if k != 'authority_mac'},
                      sort_keys=True,separators=(',', ':'),allow_nan=False).encode()

def verify_manifest(record, key):
    if not isinstance(record,dict) or not isinstance(key,bytes) or len(key)<32:
        return False
    signature=record.get('authority_mac')
    return (isinstance(signature,str) and len(signature)==64 and
            hmac.compare_digest(signature,hmac.new(key,_body(record),hashlib.sha256).hexdigest()))

def publish_authenticated(client,item,source,track,mappings,destination,key):
    """Fresh API/ffprobe → AAC copy → source recheck → manifest commit.

    No promote-existing flag: provisional caches cannot be relabeled. Only
    stereo AAC copy is supported here; other codecs fail closed.
    """
    if not isinstance(key,bytes) or len(key)<32:
        raise ValueError('independent local authority key required')
    destination=Path(destination)
    if not destination.is_absolute() or destination.is_symlink():
        raise ValueError('private absolute cache directory required')
    destination.mkdir(mode=0o700,parents=True,exist_ok=True)
    if hasattr(os,'getuid') and (destination.stat().st_uid!=os.getuid() or destination.stat().st_mode & 0o077):
        raise ValueError('cache directory must be private')
    lock=os.open(destination/'.publication.lock',os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0),0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        pre=authorized_preflight(client,item,source,track,mappings)
        before=pre.source_path.stat()
        with tempfile.TemporaryDirectory(prefix='.verified-',dir=destination) as temp:
            staged=Path(temp)
            record=prepare_copy(pre.source_path,staged,item,source,track)
            after=pre.source_path.stat()
            identity=lambda s:(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
            if identity(before)!=identity(after) or (pre.size_bytes,pre.source_mtime_ns)!=(after.st_size,after.st_mtime_ns):
                raise ValueError('source changed during preparation')
            record.update(jellyfin_identity_verified=True,offline_test_only=False)
            record['authority_mac']=hmac.new(key,_body(record),hashlib.sha256).hexdigest()
            manifest=staged/(pre.cache_key+'.json')
            with manifest.open('w') as f:
                json.dump(record,f,sort_keys=True);f.write('\n');f.flush();os.fsync(f.fileno())
            audio=staged/(pre.cache_key+'.m4a')
            final_audio=destination/audio.name;final_manifest=destination/manifest.name
            if final_audio.exists() or final_manifest.exists():
                raise FileExistsError('explicit revoke required; never overwrite published cache')
            # link is exclusive; manifest is the last publication marker.
            os.link(audio,final_audio)
            try:
                os.link(manifest,final_manifest)
            except BaseException:
                final_audio.unlink()
                raise
            return {'cache_key':pre.cache_key,'published':True}
    finally:
        os.close(lock)

def revoke(destination,key):
    """Remove authorization marker only; keep audio for recovery. Stop service first."""
    import re
    if not isinstance(key,str) or not re.fullmatch('[a-f0-9]{64}',key):
        raise ValueError('invalid cache identity')
    (Path(destination)/(key+'.json')).unlink(missing_ok=True)
