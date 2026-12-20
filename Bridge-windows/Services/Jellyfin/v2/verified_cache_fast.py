"""Verified AAC cache admission with nonblocking warm digest checks.

No media modification, no network or tokens. All cache hits re-validate
authority HMAC and inode fingerprints; full SHA256 only happens off-thread
on signed warm, or once when a legacy synchronous caller requires it.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import stat
import threading

from prepare_audio import cache_name
from verified_cache import verify_manifest


def fingerprint(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns,
            st.st_ctime_ns, st.st_mode, st.st_nlink)


def read_manifest(path):
    fd=os.open(path,os.O_RDONLY | getattr(os,"O_NOFOLLOW",0))
    try:
        before=os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or not 0<before.st_size<=65536:
            return None
        with os.fdopen(os.dup(fd),"rb") as handle:
            raw=handle.read(65537)
        after=os.fstat(fd)
        if len(raw)!=before.st_size or fingerprint(before)!=fingerprint(after):
            return None
        return json.loads(raw),fingerprint(after)
    finally:
        os.close(fd)


class CacheVerifier:
    def __init__(self, cache_dir, authority):
        self.dir=Path(cache_dir)
        self.authority=authority
        self.lock=threading.RLock()
        self.verified={}
        self.pending=set()

    def descriptor(self,item,source,track):
        # Pure validated input. No filesystem path is network-supplied.
        from control_protocol import ID
        if (not isinstance(item,str) or not ID.fullmatch(item) or
            not isinstance(source,str) or not ID.fullmatch(source) or
            type(track) is not int or not 0<=track<=10000):
            raise ValueError("bad media identity")
        key=cache_name(item,source,track)
        m=self.dir/(key+".json")
        a=self.dir/(key+".m4a")
        if self.dir.is_symlink():
            return None
        try:
            info=read_manifest(m)
            if info is None:return None
            record,mfp=info
            if self.authority is not None and not verify_manifest(record,self.authority):
                return None
            if (record.get("state")!="ready" or record.get("cache_key")!=key or
                record.get("jellyfin_identity_verified") is not True or
                record.get("offline_test_only") is not False or
                record.get("item_id")!=item or record.get("media_source_id")!=source or
                record.get("audio_stream_index")!=track or record.get("file")!=a.name):
                return None
            digest=record.get("sha256")
            if (not isinstance(digest,str) or len(digest)!=64 or
                any(c not in "0123456789abcdef" for c in digest)):
                return None
            astat=a.lstat()
            if (not stat.S_ISREG(astat.st_mode) or astat.st_nlink!=1 or
                astat.st_size<100):
                return None
            return key,a,digest,(mfp,fingerprint(astat))
        except (OSError, ValueError, TypeError, KeyError):
            return None

    def _memo_hit(self,descriptor):
        key,path,digest,fp=descriptor
        with self.lock:
            return self.verified.get(key)==(digest,fp)

    def cached(self,item,source,track):
        desc=self.descriptor(item,source,track)
        if desc is None:return None
        key,path,expected,fp=desc
        if self._memo_hit(desc):
            return str(path)
        with self.lock:
            self.verified.pop(key,None)
        # Check bytes via a non-following fd; do not hold the verifier lock
        # during 150-270MB streaming, or warm status will block behind hashing.
        try:
            fd=os.open(path,os.O_RDONLY | getattr(os,"O_NOFOLLOW",0))
            try:
                before=os.fstat(fd)
                if not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or fingerprint(before)!=fp[1]:
                    return None
                digest=hashlib.sha256()
                with os.fdopen(os.dup(fd),"rb") as handle:
                    for chunk in iter(lambda:handle.read(1024*1024),b""):
                        digest.update(chunk)
                after=os.fstat(fd)
                if digest.hexdigest()!=expected or fingerprint(after)!=fp[1]:
                    return None
            finally:os.close(fd)
            if self.descriptor(item,source,track)!=desc:
                return None
            with self.lock:
                self.verified[key]=(expected,fp)
                if len(self.verified)>256:
                    self.verified.pop(next(iter(self.verified)))
            return str(path)
        except (OSError,ValueError):
            return None

    def warm_probe(self,item,source,track):
        """Return ready, checking, or missing; never hash on HTTP thread."""
        desc=self.descriptor(item,source,track)
        if desc is None:return "missing"
        key=desc[0]
        with self.lock:
            if self.verified.get(key)==(desc[2],desc[3]):
                return "ready"
            self.verified.pop(key,None)
            if key in self.pending or len(self.pending)>=2:
                return "checking"
            self.pending.add(key)
        def verify():
            try:self.cached(item,source,track)
            except Exception:pass # Fail closed; negative results cannot admit audio.
            finally:
                with self.lock:self.pending.discard(key)
        threading.Thread(target=verify,name="verified-aac-sha256",daemon=True).start()
        return "checking"
