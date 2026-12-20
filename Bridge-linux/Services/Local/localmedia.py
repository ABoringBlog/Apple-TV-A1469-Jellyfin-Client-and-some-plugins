import re,os,sys,time,json,subprocess,threading,struct,signal,shutil,tempfile,hmac,secrets,socket,urllib.parse,queue
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
class _Server(ThreadingHTTPServer):
 daemon_threads=True
 allow_reuse_address=sys.platform!='win32'  # SO_REUSEADDR steals live ports on Windows
L=Path(__file__).resolve().parent
class LocalStream:
 def __init__(self,mode,host,peer,state,source):
  self.mode=mode;self.host=host;self.peer=peer;self.state=Path(state);self.source=source
  self.video,self.control,self.lifecycle=(18792,18790,18793)
  self.active=False;self.stop=False;self.generation=0;self.worker=None;self.packets=0;self.sent=0;self.position=0;self.controlled=0
  self.services=[];self.key=''
  if mode=='Photos':self.key=(self.state/'photos.key').read_text(encoding='utf-8').strip()
 def action(self,cmd):
  if self.mode=='Photos' and cmd in ('left','right','up','down','back','select','play','pause','toggle','play-pause'):
   if cmd=='back':self.active=False
   elif self.worker and self.worker.poll() is None:
    self.worker.stdin.write((cmd+'\n').encode());self.worker.stdin.flush()
   else:return False
   self.controlled+=1;return True
  return False
 def serve(self):
  bridge=self
  class Handler(BaseHTTPRequestHandler):
   def log_message(self,*args):pass
   def reply(self,n,val):
    b=json.dumps(val).encode();self.send_response(n);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
   def do_GET(self):
    if self.client_address[0] not in (bridge.peer,bridge.host,'127.0.0.1'):return self.reply(403,{})
    path=urllib.parse.urlsplit(self.path).path
    if path=='/health':return self.reply(200,dict(ok=True,active=bridge.active,ready=bridge.packets>0,frames=bridge.packets))
    if bridge.key and not hmac.compare_digest(self.headers.get('X-ATV-Photos-Key',''),bridge.key):return self.reply(403,{})
    if path=='/start':bridge.active=True
    elif path in ('/suspend','/stop'):bridge.active=False
    elif path in ('/control','/v1/photos/nav') and self.command=='POST':
     n=int(self.headers.get('Content-Length','0'))
     if not 0<n<=512:return self.reply(400,{})
     try:b=json.loads(self.rfile.read(n))
     except ValueError:return self.reply(400,{})
     cmd=b.get('command',b.get('action',''))
     if not bridge.action(cmd):return self.reply(409,{'ok':False})
     return self.reply(200,dict(ok=True,tier=bridge.mode.lower(),mode='exit' if cmd=='back' else bridge.mode.lower()))
    else:return self.reply(404,{})
    self.reply(200,dict(ok=True,active=bridge.active))
   do_POST=do_GET
  for port in (self.lifecycle,self.control):
   h=_Server((self.host,port),Handler);self.services.append(h)
   threading.Thread(target=h.serve_forever,daemon=True).start()
  server=socket.socket();server.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);server.bind((self.host,self.video));server.listen(2);server.settimeout(.5);self.server=server
  threading.Thread(target=self.loop,daemon=True).start()
 def loop(self):
  while not self.stop:
   try:c,addr=self.server.accept()
   except socket.timeout:continue
   except OSError:return
   with c:
    if addr[0]!=self.peer:continue
    c.settimeout(3)
    for _ in range(50):
     if self.active or self.stop:break
     time.sleep(.1)
    if not self.active:continue
    try:self.stream(c)
    except (OSError,ValueError,struct.error) as e:print('STREAM_END',type(e).__name__,flush=True)
 def stream(self,c):
  generation=self.generation
  cmd=[sys.executable,str(L.parents[1]/'linux'/'photo_live.py')]+list(map(str,self.source))
  w=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE);self.worker=w
  enc=w
  c.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
  c.sendall(b'FV01')
  # Reader thread + queue: select() cannot wait on pipes under Windows.
  frames=queue.Queue(maxsize=8)
  def _pump():
   try:
    while True:
     h=enc.stdout.read(4)
     if len(h)!=4:break
     n=struct.unpack('>I',h)[0]
     if not 5<=n<=700000:break
     frame=enc.stdout.read(n)
     if len(frame)!=n:break
     frames.put((n,frame))
   except Exception:pass
   frames.put(None)
  threading.Thread(target=_pump,daemon=True).start()
  try:
   seq=0;deadline=time.monotonic()+42
   while self.active and not self.stop and generation==self.generation:
    try:item=frames.get(timeout=1)
    except queue.Empty:
     if time.monotonic()>deadline:break
     continue
    if item is None:break
    deadline=time.monotonic()+42
    n,frame=item
    c.sendall(struct.pack('>IIQ',n,seq,int(time.time()*1000))+frame)
    self.packets+=1;seq+=1
  finally:
   for p in [w]:
    if p.poll()==None:p.terminate()
    try:p.wait(6 if p is w else 2)
    except subprocess.TimeoutExpired:p.kill();p.wait()
   self.worker=None
 def close(self):
  self.stop=True;self.active=False;getattr(self,"server",None) and self.server.close()
  for h in self.services:h.shutdown();h.server_close()
  if self.worker and self.worker.poll() is None:self.worker.terminate()

class HLS(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def do_GET(self):
  if self.client_address[0] not in (host,peer,'127.0.0.1'):return self.send_error(403)
  name=urllib.parse.urlsplit(self.path).path.lstrip('/')
  if name in ('health','v1/video/start','v1/video/stop','v1/video/status'):
   if name!='health' and not hmac.compare_digest(self.headers.get('X-ATV-Photos-Key',''),svc.key):return self.send_error(403)
   data=json.dumps(dict(ok=True,ready=(stream/'stream.m3u8').is_file(),mode='local',active=svc.active,frames=svc.packets,controls=svc.controlled)).encode()
   mime='application/json'
  elif re.fullmatch(r'stream(?:\.m3u8|[0-9]+\.ts)',name) and (stream/name).is_file():
   data=(stream/name).read_bytes();mime='application/vnd.apple.mpegurl' if name.endswith('m3u8') else 'video/mp2t'
  else:return self.send_error(404)
  self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)));self.end_headers()
  if self.command!='HEAD':self.wfile.write(data)
 do_POST=do_GET
 do_HEAD=do_GET

def run(mode,cfg,state):
 global svc,host,peer,stream
 host=cfg['host'];peer=cfg['atv'];stream=L/'hls'
 if mode=='Photos':
  folder=cfg.get('photoFolder','').strip()
  if cfg.get('album','').strip() and not folder:
   raise RuntimeError('Linux: set photoFolder to a local folder (no iCloud album access)')
  if folder:
   stream=state/'Photos'/'Inactive'
   media=sorted(p for p in Path(folder).expanduser().iterdir() if p.suffix.lower() in ('.mov','.mp4','.m4v','.jpg','.png','.heic','.jpeg','.tif','.tiff') and p.is_file() and not p.is_symlink())
   if not media: raise RuntimeError('No local media')
  else:media=[L/'Test.mp4',L/'Test.png']
 svc=LocalStream(mode,host,peer,state,media)
 if mode=='Photos':
  fallback=_Server((host,18791),HLS)
  threading.Thread(target=fallback.serve_forever,daemon=True).start()
 def stop(*args):raise SystemExit(0)
 signal.signal(signal.SIGTERM,stop)
 try:
  svc.serve()
  while True:time.sleep(3600)
 finally:
  svc.close()
  if mode=='Photos':fallback.shutdown();fallback.server_close()
