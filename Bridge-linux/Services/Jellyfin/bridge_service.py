#!/usr/bin/env python3
"""Portable V2 Mac Audio bridge; all endpoint and media configuration is user supplied."""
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
import argparse,  getpass, json, os, signal, sys, threading
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT/'g3'),str(ROOT/'v2')]
from portable_config import initialize, private_dir, read_private, validate_config
from portable_demand import Demand
from native_audio_sink import NativeAudioSink
from g3_authenticated_control import AuthenticatedControl, _make_server
from jellyfin_authorized_read import JellyfinReadOnly

def main():
    os.umask(0o077)
    arg=argparse.ArgumentParser()
    arg.add_argument('--state',type=Path,required=True)
    arg.add_argument('--initialize',action='store_true')
    arg.add_argument('--host');arg.add_argument('--atv');arg.add_argument('--server');arg.add_argument('--map',nargs=2,action='append',metavar=('SERVER_ROOT','MOUNTED_ROOT'))
    arg.add_argument('--output-uid');arg.add_argument('--library',type=Path,default=None)
    arg.add_argument('--check',action='store_true')
    a=arg.parse_args()
    if a.initialize:
        token=getpass.getpass('Jellyfin access token (never echoed): ')
        initialize(a.state,a.host,a.atv,a.server,token,[dict(server_root=x,mounted_root=y) for x,y in (a.map or [])],a.output_uid)
        print('Private pairing and bridge config created. Transfer only the two device plists over trusted SSH.')
        return
    state=private_dir(a.state)
    cfg=read_private(state/'config.json')
    host,sender,pair,auth,mappings=validate_config(cfg)
    client=JellyfinReadOnly(cfg['token'],server=cfg['server'])
    if a.check:
        print('Config valid; live media and bridge playback have not been tested.')
        return
    cache=private_dir(state/'Cache')
    lock=os.open(state/'service.lock',os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0),0o600)
    fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
    os.environ.setdefault('ATV3_BRIDGE_LOG_DIR',str(private_dir(state/'Logs')))
    sink=NativeAudioSink(a.library,output_uid=cfg.get('output_uid'))
    demand=Demand(cache,client,auth,mappings)
    control=AuthenticatedControl(pair,cache,sink=sink,manifest_key=auth,on_cache_miss=demand.missing)
    # Allow the paired device to ask for an initial authenticated cache warm;
    # video still cannot start until the authorized, signed cache exists and
    # the prepare/commit protocol succeeds. Do not bypass either gate.
    server=None
    try:
        server=_make_server(control,host,8899,sender)
        def stop(_sig,_frame):threading.Thread(target=server.shutdown,daemon=True).start()
        signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
        server.serve_forever(poll_interval=.1)
    finally:
        control.close()
        if server:server.server_close()
        os.close(lock)
if __name__=='__main__':
    try:main()
    except Exception as e:print('BRIDGE_SETUP_FAILED '+type(e).__name__,file=sys.stderr);sys.exit(1)
