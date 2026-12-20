import json,os,sys,plistlib,hashlib,secrets,subprocess,socket,shlex
from pathlib import Path
from __main__ import need,Problem,path
pref='/var/mobile/Library/Preferences/'
def ssh(cmd,data=b'',timeout=35):
 e=os.environ
 args=['/usr/bin/ssh','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=7','-o','IdentitiesOnly=yes','-o',e['KNOWN'],'-p',e['ATV_PORT'],'-i',path(e['ATV_KEY']),e['ATV_LOGIN'],cmd]
 p=subprocess.run(args,input=data,capture_output=True,timeout=timeout)
 if p.returncode and os.environ.get('ATV3_DEV_TRACE')=='1':
  print('SSH status',p.returncode,'reason', next((x for x in ['Permission denied','not found','Read-only','No such file','invalid','timed out','failed','illegal','Operation not permitted','unknown'] if x in p.stderr.decode(errors='ignore')), 'other'))
 need(p.returncode==0,'SSH failed. Check trusted host, key, account, free space and package dependencies. Existing backups are retained.')
 return p.stdout
def select(c,root):
 cat=json.loads((root/'catalog.json').read_text())
 result={}
 for f in c.get('files',[]):
  source=Path(path(f))
  need(source.stat().st_size<100*1024*1024,'File too large')
  data=source.read_bytes()
  spec=cat.get(hashlib.sha256(data).hexdigest())
  need(spec,'Unsupported file or checksum mismatch. Select a listed official release.')
  mod=spec['module']
  need(mod in c['enabled'],'Enable '+mod+' before installing it')
  need(mod not in result,'Choose one language per module')
  result[mod]=(spec['name'],data)
 return result
def settings(c,d,root,previous=None,universal=None):
 out={};enabled=c['enabled'];host=c['host'];url='http://'+host
 for mod,k,tail in [('Weather','weather',':8099/v1/weather'),('Radio','radio',':'+os.environ['ATV3_RADIO_PORT']),('Music','cloudtune',':'+os.environ['ATV3_NETEASE_PORT'])]:
  if mod in enabled:out['/var/root/.atv3-'+k+'-bridge-url']=(url+tail+'\n').encode()
 if 'Jellyfin' in enabled or 'Volume' in enabled:
  out[pref+'org.atv3.jellyfin-audio-v2.plist']=plistlib.dumps(dict(Version=2,Enabled=True,PairKey=bytes.fromhex((d/'pair.key').read_text())))
 if 'Jellyfin' in enabled:
  out[pref+'org.jellyfin.atv3.bridge.plist']=plistlib.dumps(dict(AudioBridgeURL=url+':8899'))
 if 'Artwork' in enabled or ('Jellyfin' in enabled and c.get('jfUser')):
  j=plistlib.loads(previous) if previous else {}
  if 'Artwork' in enabled:j.update(ArtworkCacheSecret=(d/'art.key').read_text(),ArtworkCacheURL=url+':49268')
  if 'Jellyfin' in enabled and c.get('jfUser'):
   old=j.get('ServerConfiguration',{})
   if j.get('SessionCredential'):need(old.get('server')==c['server'] and old.get('username')==c['jfUser'],'Existing Jellyfin login differs. Sign out on ATV first.')
   j['ServerConfiguration']=dict(server=c['server'],username=c['jfUser'],allowHTTP=c['server'].startswith('http://'))
  out[pref+'org.jellyfin.atv3.plist']=plistlib.dumps(j)
 if 'Recorder' in enabled:
  out[pref+'org.atv3.screenrecorder.control.plist']=plistlib.dumps(dict(host=host,port=8910,bearer_token=(d/'Recorder/control.token').read_text()))
 if 'IR' in enabled:
  out[pref+'org.atv3.remoteinput.token']=(d/'Phone/ir.token').read_bytes()
 if set(enabled)&{'Photos','Volume','Recorder','Display'}:
  u=plistlib.loads(universal) if universal else {}
  u['MacHost']=host
  if 'Display' in enabled:
   from __main__ import ip
   u['WindowsHost']=ip(c['win'])
  if 'Photos' in enabled:u['PhotosKey']=(d/'photos.key').read_text().strip()
  out[pref+'org.atv3.universal.plist']=plistlib.dumps(u)
 return out
def perform(action,c,d,root):
 if action=='check':
  for k,host,port in [('Server',c['host'] if c.get('publishLocal')=='yes' else '127.0.0.1',int(c.get('jfPort') or '18096')),('Jellyfin',c['host'],8899),('Weather',c['host'],8099),('Radio',c['host'],int(os.environ['ATV3_RADIO_PORT'])),('Music',c['host'],int(os.environ['ATV3_NETEASE_PORT'])),('Phone',c['host'],49152),('Volume',c['host'],8898),('Recorder',c['host'],8910),('Artwork',c['host'],49268),('Photos',c['host'],18793),('Display',c.get('win'),18897),('IR','127.0.0.1',49154),('API','127.0.0.1',int(os.environ['ATV3_LOCAL_API_PORT']))]:
   if k not in c['enabled']:continue
   try:
    with socket.create_connection((host,port),timeout=1):print(k,port,'TCP OK')
   except Exception:print(k,port,'Unavailable')
  return
 if action=='probe':
  need(b'AppleTV3,2' in ssh("uname -m; /usr/sbin/sysctl -n hw.machine 2>/dev/null || true"),'Expected AppleTV3,2')
  print('SSH OK · AppleTV3,2');return
 from transaction import transact
 if action=='rollback':
  perform('probe',c,d,root)
  need(ssh('id -u').strip()==b'0','Root required')
  return transact(action,c,d,{}, {})
 packages=select(c,root)
 cfg=settings(c,d,root)
 if 'IR' in packages:
  cfg['/Library/MobileSubstrate/DynamicLibraries/org.atv3.remoteinjector.dylib']=packages.pop('IR')[1]
  cfg['/Library/MobileSubstrate/DynamicLibraries/org.atv3.remoteinjector.plist']=(root/'injector.plist').read_bytes()
 need(packages or cfg,'No deployable package or supported config selected')
 for name,data in packages.values():print('Install '+name,flush=True)
 for k in cfg:print('Configure '+k,flush=True)
 if action=='plan':
  print('Target '+os.environ['ATV_LOGIN']+' · SSH '+os.environ['ATV_PORT']);return transact(action,c,d,packages,cfg)
 need(os.environ['ATV_LOGIN'].startswith('root@'),'Deployment needs root SSH')
 perform('probe',c,d,root)
 need(ssh('id -u').strip()==b'0','Root required')
 def existing(name):
  if pref+name not in cfg:return None
  return ssh('p='+pref+name+'; test ! -L "$p" || exit 1; if test -f "$p"; then cat "$p"; fi')
 cfg.update(settings(c,d,root,existing('org.jellyfin.atv3.plist'),existing('org.atv3.universal.plist')))
 return transact(action,c,d,packages,cfg)
