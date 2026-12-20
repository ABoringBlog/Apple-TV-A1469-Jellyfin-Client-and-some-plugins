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
import json,sys,os,struct,hashlib,subprocess,tempfile,shutil,time
from pathlib import Path
L=Path(__file__).resolve().parent/'Services/Local'
sources={
 'Jellyfin':('https://repo.jellyfin.org/files/server/linux/latest-stable/amd64/jellyfin_12.4-amd64.tar.xz','29831bfda5699018d1d3058085c6b837fb31da34b5eab3c98259aa12da80375f')}
def quiet(*a):
 subprocess.run(a,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def ensure(d,name):
 import sys
 if sys.platform=='win32':raise RuntimeError('Windows: install Jellyfin server separately and use existing-server mode (server/token/mapping), or run Server module in Docker/WSL')
 url,digest=sources[name];root=d/'Components';root.mkdir(mode=0o700,parents=True,exist_ok=True)
 rev='12.4'
 dest=root/(name+'-'+rev)
 with (root/(name+'.lock')).open('a') as lock:
  fcntl.flock(lock, fcntl.LOCK_EX)
  if dest.is_dir():return dest
  with tempfile.TemporaryDirectory(dir=root) as t:
   t=Path(t);src=root/url.split('/')[-1];temp=t/'jellyfin'
   if not src.exists():
    quiet('curl','-fsSL','--proto','=https','--proto-redir','=https','--retry','2','--max-time','600','-o',str(t/'source.tar.xz'),url)
    src=t/'source.tar.xz'
   if hashlib.sha256(src.read_bytes()).hexdigest()!=digest:raise RuntimeError('component checksum failed')
   import tarfile
   with tarfile.open(src) as tf:
    for m in tf.getmembers():
     if m.name.startswith('/') or '..' in Path(m.name).parts:raise RuntimeError('unsafe archive')
    tf.extractall(t)
   if not (temp/'jellyfin').is_file():raise RuntimeError('jellyfin binary missing')
   temp.rename(dest)
 return dest
def server(d,c):
 b=ensure(d,'Jellyfin');base=d/'MediaServer'
 for n in ('data','config','cache','logs','home'):(base/n).mkdir(parents=True,exist_ok=True,mode=0o700)
 # Never expose an unfinished wizard on the LAN.
 network=base/'config/network.xml'
 port=int(c.get('jfPort') or '18096')
 if not 1024<=port<=65535:raise ValueError()
 if not network.exists() or (base/'managed').exists():
  addr='127.0.0.1'
  if (base/'config/system.xml').exists() and '<IsStartupWizardCompleted>true</IsStartupWizardCompleted>' in (base/'config/system.xml').read_text(encoding='utf-8',errors='replace') and c.get('publishLocal')=='yes':
   addr=c['host']
  if addr!='127.0.0.1' and not c.get('token'):raise ValueError('API key required')
  network.write_text('<NetworkConfiguration><InternalHttpPort>'+str(port)+'</InternalHttpPort><PublicHttpPort>'+str(port)+'</PublicHttpPort><EnableIPv4>true</EnableIPv4><EnableIPv6>false</EnableIPv6><EnableRemoteAccess>false</EnableRemoteAccess><EnableUPnP>false</EnableUPnP><AutoDiscovery>false</AutoDiscovery><LocalNetworkAddresses><string>'+addr+'</string></LocalNetworkAddresses></NetworkConfiguration>')
  (base/'managed').touch()
 os.environ['HOME']=str(base/'home')
 os.environ['PATH']=str(b)+os.pathsep+os.environ['PATH']
 exe=str(b/'jellyfin')
 os.execv(exe,[exe,'--datadir',str(base/'data'),'--configdir',str(base/'config'),'--cachedir',str(base/'cache'),'--logdir',str(base/'logs'),'--webdir',str(b/'jellyfin-web'),'--ffmpeg',shutil.which('ffmpeg') or 'ffmpeg','--nonetchange'])

