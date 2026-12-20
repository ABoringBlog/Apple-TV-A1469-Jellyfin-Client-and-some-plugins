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
import os,sys,json,runpy,subprocess,shutil,secrets,ipaddress,plistlib,hashlib,re,signal,socket,traceback,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parent
S=ROOT/'Services'
D=Path(os.environ.get('ATV3_BRIDGE_STATE') or (Path(os.environ.get('XDG_DATA_HOME') or Path.home()/'.local/share')/'atv3-bridge')).expanduser().resolve()
os.umask(0o077) if sys.platform!='win32' else None  # Windows ACLs; umask breaks scheduled-task reads
D.mkdir(mode=0o700,parents=True,exist_ok=True)
if hasattr(os,'getuid') and (D.stat().st_uid!=os.getuid() or D.stat().st_mode&0o077): raise SystemExit('Private folder required')  # Windows: ACLs, no uid/mode bits
for _s in (sys.stdin,sys.stdout,sys.stderr):
 try:_s.reconfigure(encoding='utf-8')
 except Exception:pass
os.environ['BRIDGE_STATE']=str(D)
sys.path[:0]=[str(S/'Jellyfin'),str(S/'Jellyfin/g3'),str(S/'Jellyfin/v2'),str(S/'Volume'),str(S/'upstream-atvr4samsung/src')]
from portable_config import private_ip,validate_config
from jellyfin_authorized_read import JellyfinReadOnly
class Problem(Exception):pass
def need(test,msg):
 if not test:raise Problem(msg)
def save(path,data):
 path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
 with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
  f.write(data if isinstance(data,bytes) else data.encode())
 os.replace(f.name,path)
 if sys.platform=='win32':
  # tempfile/mkdir mode bits map to restrictive ACLs missing the user;
  # re-grant the current user so supervisor/scheduled tasks can read state.
  import getpass
  subprocess.run(['icacls',str(path),'/grant',getpass.getuser()+':F','/Q'],capture_output=True)
def key(name):
 p=D/name
 if not p.exists():save(p,secrets.token_hex(32))
 v=p.read_text(encoding='utf-8').strip()
 need(re.fullmatch('[a-f0-9]{64}',v),'Invalid private key file')
 return v
def port(v):
 need(str(v).isdigit() and 1<=int(v)<=65535,'Invalid SSH port')
 return str(v)
def ip(v):
 try:return private_ip(v)
 except Exception:raise Problem('Enter a private IPv4 address')
def user(v):
 need(re.fullmatch('[A-Za-z0-9_.][A-Za-z0-9_.-]{0,63}',v),'Invalid SSH username')
 return v
def path(v,folder=False):
 p=Path(v).expanduser()
 need(p.is_absolute() and (p.is_dir() if folder else p.is_file()),'Local path unavailable')
 return str(p)
def config():
 return json.loads((D/'settings.json').read_text(encoding='utf-8')) if (D/'settings.json').exists() else {}
def prepare(c):
 host=ip(c['host']);atv=ip(c['atv'])
 chosen=c['enabled']
 need(isinstance(chosen,list) and set(chosen)<=set(tasks)|{'Clock','IR','API'},'Invalid selection')
 for d in ['Phone','Weather','Recorder','Display','Music','Jellyfin','Radio','Photos','Artwork']:(D/d).mkdir(mode=0o700,exist_ok=True)
 if sys.platform=='win32':
  import getpass; subprocess.run(['icacls',str(D),'/grant',getpass.getuser()+':(OI)(CI)F','/T','/Q'],capture_output=True)
 pair=key('pair.key')
 if c.get('known'):path(c['known'])
 if c.get('key'):path(c['key'])
 if 'Server' in chosen:
  need(int(port(c.get('jfPort') or '18096'))>=1024,'Choose a port above 1023')
  if c.get('publishLocal')=='yes':need(c.get('token'),'Enter an API key before enabling LAN access')
  c['server']='http://'+host+':'+port(c.get('jfPort') or '18096')
  if c.get('mediaRoot'):
   m=path(c['mediaRoot'],True);c['mapping']=m+'='+m
 if 'Jellyfin' in chosen:
  need(c['server'] and c['token'],'Jellyfin URL and API key required')
  JellyfinReadOnly(c['token'],server=c['server'])
  maps=[dict(server_root=x.split('=',1)[0].strip(),mounted_root=x.split('=',1)[1].strip()) for x in c['mapping'].splitlines() if x.strip()]
  cfg=dict(version=1,host=host,sender=atv,server=c['server'],token=c['token'],mappings=maps,output_uid=c.get('uid') or None,pair_key=pair,cache_authority=key('cache.key'))
  validate_config(cfg)
  save(D/'Jellyfin/config.json',json.dumps(cfg))
 if 'Weather' in chosen:
  lat,lon=float(c['lat']),float(c['lon'])
  need(-90<=lat<=90 and -180<=lon<=180,'Invalid coordinates')
  save(D/'Weather/weather_config.json',json.dumps(dict(location=c['city'],latitude=lat,longitude=lon,timezone=c.get('zone') or 'auto',auto_location=False)))
 if 'Photos' in chosen:key('photos.key')
 if 'IR' in chosen:key('Phone/ir.token')
 if 'Artwork' in chosen:key('art.key')
 if 'Recorder' in chosen:key('Recorder/control.token')
 save(D/'settings.json',json.dumps(c,ensure_ascii=False))
def env(c):
 host=ip(c['host']);atv=ip(c['atv'])
 os.environ['ATV3_LOCAL_API_PORT']=port(c.get('apiPort') or '18300')
 os.environ['ATV3_NETEASE_PORT']=port(c.get('musicPort') or '8101')
 os.environ['ATV3_RADIO_PORT']=port(c.get('radioPort') or '8100')
 os.environ['KNOWN']='UserKnownHostsFile='+('"'+path(c['known'])+'"' if c.get('known') else '"'+str(Path.home()/'.ssh/known_hosts')+'"')
 os.environ.update(BIND=host,DEVICE=atv,ATV3_WEATHER_BIND=host,ATV3_WEATHER_STATE=str(D/'Weather'),ATV3_RADIO_BIND=host,ATV3_RADIO_STATE=str(D/'Radio'),ATV3_ALLOWED_DEVICE=atv,ATV3_NETEASE_BIND=host,ATV3_PHONE_ATV=atv,ATV3_PHONE_BIND=host,ATV3_IR_INJECT='1' if 'IR' in c['enabled'] else '0',ATV3_NATIVE_REMOTE_NAME=c.get('phoneName') or 'ATV3 Bridge',ATV_LOGIN=user(c.get('user') or 'root')+'@'+atv,ATV_PORT=port(c.get('port') or '22'),ATV_KEY=str(Path(c.get('key') or '').expanduser()),WINDOWS_LOGIN=(c.get('winUser') or '')+'@'+(c.get('win') or ''),WINDOWS_KEY=str(Path(c.get('winKey') or '').expanduser()),WIN_PORT=c.get('winPort') or '22',SDK=str(Path(c.get('sdk') or '').expanduser()),OUTPUT=str(Path(c.get('out') or '~/Videos').expanduser()))
 if c.get('tools'):os.environ['PATH']=path(c['tools'],True)+os.pathsep+os.environ['PATH']
tasks={'Server':'../components.py','Jellyfin':'Jellyfin/bridge_service.py','Radio':'Radio/radio_server.py','Weather':'Weather/weather_server.py','Music':'Music/netease_bridge.py','Volume':'Volume/mac_volume_server.py','Photos':'Local/localmedia.py','Phone':'Phone/native_ios_remote.py','Display':'Display/monitor.py','Artwork':'Artwork/art_server.py','Recorder':'Recorder/capture_control_server.py'}
def exec_or_run(argv):
 if sys.platform=='win32':  # execv would orphan the child from supervisor tracking
  raise SystemExit(subprocess.run(argv).returncode)
 os.execv(argv[0],argv)
def launch(name,c,check=False):
 env(c)
 e=os.environ
 args={'Jellyfin':['--state',str(D/'Jellyfin')],'Volume':['--lan'],'Recorder':['--host',c['host'],'--port','8910','--token-file',str(D/'Recorder/control.token'),'--enable-live'],'Artwork':['--host',c['host'],'--trusted-ip',c['atv'],'--key-file',str(D/'art.key'),'--cache',str(D/'Artwork')],'PIN':['open'],'oneshot':sys.argv[2:]}
 from components import ensure,server
 if name=='Server':return server(D,c)
 if name=='Photos':
  sys.path.insert(0,str(S/'Local'))
  from localmedia import run
  return run(name,c,D)
 if name=='Jellyfin' and sys.platform!='win32' and ('Server' in c['enabled'] or not shutil.which('ffmpeg') or not shutil.which('ffprobe')):
  e['PATH']=str(ensure(D,'Jellyfin'))+os.pathsep+e['PATH']  # Windows: existing Jellyfin server + system ffmpeg
 if name=='API':
  prog=path(c.get('api') or str(S/'Node/api/app.js'));node=shutil.which('node') or path(str(S/'Node/node'))
  need(node,'Node.js missing')
  e.update(HOST='127.0.0.1',PORT=e['ATV3_LOCAL_API_PORT'],TMPDIR=str(D/'Music'))
  os.chdir(Path(prog).parent)
  exec_or_run([node,prog])
 if name=='IR':
  path(e['ATV_KEY'])
  ssh=shutil.which('ssh') or '/usr/bin/ssh';exec_or_run([ssh,'-N','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ExitOnForwardFailure=yes','-o',e['KNOWN'],'-o','ServerAliveInterval=15','-i',e['ATV_KEY'],'-p',e['ATV_PORT'],'-L','127.0.0.1:49154:127.0.0.1:49154',e['ATV_LOGIN']])
 if name=='Display':ip(c['win']);user(c['winUser']);path(e['WINDOWS_KEY']);port(e['WIN_PORT']);path(e['ATV_KEY'])
 if name=='Recorder':path(e['SDK'],True);path(e['OUTPUT'],True);path(e['ATV_KEY'])
 if name=='Jellyfin':
  for row in json.loads((D/'Jellyfin/config.json').read_text(encoding='utf-8'))['mappings']:path(row['mounted_root'],True)
 for tool in {'Jellyfin':['ffmpeg','ffprobe'],'Recorder':['ffmpeg','ffprobe']}.get(name,[]):need(shutil.which(tool),tool+' missing')
 if name=='Music' and not check:
  for i in range(120):
   try:
    with socket.create_connection(('127.0.0.1',int(e['ATV3_LOCAL_API_PORT'])),timeout=.25):break
   except OSError:time.sleep(.25)
  else:raise Problem('Start a local NetEase API on 18300')
 f=S/{**tasks,'PIN':'Phone/native_remote_pair.py','Pair':'Phone/dmap_pair_atv3.py','oneshot':'Recorder/record_atv3_once.py'}[name]
 sys.path.insert(0,str(f.parent))
 sys.argv=[str(f)]+args.get(name,[])
 runpy.run_path(str(f),run_name='__main__' if not check else 'check')
def main():
 action=sys.argv[1];c=config()
 if action=='settings':
  if not c.get('host'):
   try:
    s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.connect(('192.168.1.1',9));c['host']=private_ip(s.getsockname()[0]);s.close()
   except Exception:pass
  for field in ['token']:
   if field in c:c[field]=''
  print(json.dumps(c));return
 if action=='save':
  incoming=json.load(sys.stdin)
  if c.get('token') and not incoming.get('token') and ('Jellyfin' in incoming['enabled'] or 'Server' in incoming['enabled']):
   target=('http://'+incoming['host']+':'+(incoming.get('jfPort') or '18096')) if 'Server' in incoming['enabled'] else incoming.get('server')
   need(target==c.get('server'),'Enter a new API key for a changed server')
  for field in ['token']:
   if not incoming.get(field):incoming[field]=c.get(field,'')
  if not set(incoming['enabled']) & {'Server','Jellyfin'} and c.get('server')!=incoming.get('server'):incoming['token']=''
  prepare(incoming);print('Saved');return
 if action in ('plan','deploy','rollback','probe','check'):
  from deploy import perform
  env(c);perform(action,c,D,ROOT);return
 if action=='inspect':
  for name in tasks:
   f=S/tasks[name];sys.path.insert(0,str(f.parent))
   env(dict(host='127.0.0.1',atv='127.0.0.1',enabled=[]))
   runpy.run_path(str(f),run_name='inspect_service')
   print(name, 'import OK')
  return
 if action not in ['Pair','PIN','oneshot']:need(action in c.get('enabled',[]),'Save enabled modules first')
 launch(action,c)
if __name__=='__main__':
 try:main()
 except Problem as ex:print('ERROR '+str(ex),flush=True);sys.exit(2)
 except Exception as ex:
  if os.environ.get('ATV3_DEV_TRACE')=='1':traceback.print_exc()
  print('ERROR '+type(ex).__name__+' • check settings and local dependencies',flush=True);sys.exit(1)

