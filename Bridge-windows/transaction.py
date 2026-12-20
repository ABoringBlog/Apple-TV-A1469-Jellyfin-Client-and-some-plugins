"""Install a known self-contained ATV bundle and matching preferences via SSH."""
import io,tarfile,hashlib,json,secrets,os,re,plistlib,subprocess
from pathlib import Path
from __main__ import need,Problem,save
from deploy import pref,ssh
apps={'Clock':'Clock','Radio':'Radio','Music':'CloudTune','Jellyfin':'Jellyfin','Weather':'Weather'}
def payload(data,mod):
 name=apps[mod]
 need(data[:8]==b'!<arch>\n','Invalid deb')
 i=8;parts={}
 while i<len(data):
  h=data[i:i+60];i+=60
  need(h[-2:]==b'\x60\n','Invalid archive')
  n=int(h[48:58]);need(0<=n<=len(data)-i,'Invalid length')
  part=h[:16].decode().strip().rstrip('/').split('.')[0]
  parts[part]=data[i:i+n];i+=n+n%2
 with tarfile.open(fileobj=io.BytesIO(parts['control'])) as t:
  need(all(m.isdir() or m.name.removeprefix('./')=='control' for m in t),'Package requires maintainer scripts')
 prefix='Applications/'+name+'.frappliance/'
 records={}
 with tarfile.open(fileobj=io.BytesIO(parts['data'])) as t:
  for m in t:
   entry=m.name.removeprefix('./')
   if m.isdir():continue
   if m.issym():
    need(entry=='Applications/AppleTV.app/Appliances/'+name+'.frappliance' and m.linkname in ('/'+prefix[:-1],'../../'+name+'.frappliance'),'Unexpected menu link')
    continue
   need(m.isfile() and entry.startswith(prefix),'Unexpected payload')
   rel=entry[len(prefix):]
   need(re.fullmatch(r'[a-zA-Z0-9@_./+-]+',rel) and '..' not in rel and not rel.startswith('/') and rel not in records,'Invalid bundle path')
   records[rel]=(t.extractfile(m).read(),0o755 if m.mode&0o111 else 0o644)
 exe=plistlib.loads(records['Info.plist'][0])['CFBundleExecutable']
 need(exe in records and records[exe][1]==0o755,'Missing executable')
 return name,records
def archive(entries):
 buf=io.BytesIO()
 with tarfile.open(fileobj=buf,mode='w',format=tarfile.USTAR_FORMAT) as tar:
  for name,(data,mode) in entries.items():
   t=tarfile.TarInfo(name);t.size=len(data);t.mode=mode
   tar.addfile(t,io.BytesIO(data))
 return buf.getvalue()
def prepare(packages,cfg):
 entries={};targets=[]
 for mod,(filename,data) in packages.items():
  name,records=payload(data,mod)
  base='/Applications/'+name+'.frappliance'
  idx=len(targets)
  for rel,val in records.items():entries['item%d/'%idx+rel]=val
  targets.append((base,'bundle',list(records)))
  targets.append(('/Applications/AppleTV.app/Appliances/'+name+'.frappliance','link',base))
 for dest,data in cfg.items():
  need(dest.startswith((pref,'/var/root/.atv3-','/Library/MobileSubstrate/DynamicLibraries/')) and re.fullmatch('[a-zA-Z0-9/_.-]+',dest) and '..' not in dest,'Invalid destination')
  entries['item%d'%len(targets)]=(data,0o600)
  targets.append((dest,'setting',None))
 return entries,targets
def scripts(entries,targets,stage):
 undo=['set -eu','cd '+stage]
 install=['set -eu','cd '+stage,"trap 'sh rollback.sh' EXIT",'trap "exit 1" HUP INT TERM']
 verify=['set -eu','cd '+stage]
 for i,(dest,kind,detail) in enumerate(targets):
  item='item%d'%i
  backup=stage+'/old%d'%i
  new=dest+'.'+stage.rsplit('/',1)[1]+'.new'
  marker='changed%d'%i
  exists='[ -e '+dest+' ] || [ -L '+dest+' ]'
  install+=['test ! -e '+new+' && test ! -L '+new+' || exit 10']
  if kind=='link':
   install+=['if '+exists+'; then test -L '+dest+'; fi','ln -s '+detail+' '+new]
   verify+=['test "$(readlink '+dest+')" = '+detail]
  else:
   install+=['test ! -L '+dest]
   if kind=='bundle':
    install+=['if test -e '+dest+'; then test -d '+dest+'; fi','cp -Rp '+item+' '+new,'chmod 755 '+new,'chown -R root:wheel '+new]
    files=[('/'+rel,entries[item+'/'+rel][0]) for rel in detail]
   else:
    install+=['if test -e '+dest+'; then test -f '+dest+'; fi','cp '+item+' '+new,'chown '+('mobile:mobile' if dest.startswith(pref) else 'root:wheel')+' '+new,'chmod '+('600' if dest.startswith(pref) else '644')+' '+new]
    files=[('',entries[item][0])]
   for suffix,b in files:
    sha=hashlib.sha256(b).hexdigest()
    verify+=['hash=$(sha256sum '+dest+suffix+'); test "${hash%% *}" = '+sha]
  install+=['if '+exists+'; then cp -Rp '+dest+' '+backup+'; touch existed%d; fi'%i,
            'touch '+marker,
            'if '+exists+'; then mv '+dest+' '+stage+'/original%d; fi'%i,
            'mv '+new+' '+dest]
  undo[2:2]=['if test -f '+marker+'; then',
    ' if test -e original%d || test -L original%d || ! test -f existed%d; then'%(i,i,i),
    '  if '+exists+'; then mv '+dest+' '+stage+'/replaced%d; fi'%i,
    '  if test -f existed%d; then mv original%d '%(i,i)+dest+'; fi',
    ' fi',' rm -f '+marker,'fi','if test -e '+new+' || test -L '+new+'; then mv '+new+' '+stage+'/unused%d; fi'%i]
 undo+=['touch restored']
 install+=['sh verify.sh','touch committed','trap - EXIT HUP INT TERM']
 for name,lines in [('install',install),('rollback',undo),('verify',verify)]:
  entries[name+'.sh']=(('\n'.join(lines)+'\n').encode(),0o600)
def transact(action,c,d,packages,cfg):
 journal=d/'last-deployment.json'
 identity=os.environ['ATV_LOGIN']+':'+os.environ['ATV_PORT']
 if action=='rollback':
  need(journal.exists(),'No deployment to roll back')
  v=json.loads(journal.read_text());stage=v['stage']
  need(v['identity']==identity and re.fullmatch('/var/root/atv3bridge-[a-f0-9]{20}',stage),'Saved target mismatch')
  ssh('set -e; cd '+stage+'; test ! -f restored; if test -f committed; then sh verify.sh; fi; sh rollback.sh; test -f restored',timeout=100)
  journal.unlink();print('Rollback verified. Previous files restored.');return
 entries,targets=prepare(packages,cfg)
 if action=='plan':
  print('Validated payloads',len(packages),'targets',len(targets));return
 if journal.exists():
  previous=json.loads(journal.read_text())
  need(previous['identity']==identity,'Pending deployment belongs to another target')
  need(ssh('cd '+previous['stage']+' && test -f committed && echo ok').strip()==b'ok','Recover previous deployment first')
  save(d/('history-'+previous['stage'].split('-')[-1]+'.json'),journal.read_bytes())
 stage='/var/root/atv3bridge-'+secrets.token_hex(10)
 scripts(entries,targets,stage)
 data=archive(entries)
 digest=hashlib.sha256(data).hexdigest()
 ssh('set -e; umask 077; mkdir '+stage+'; cd '+stage+'; cat > incoming.tar; sum=$(sha256sum incoming.tar); test "${sum%% *}" = '+digest+'; tar -xpf incoming.tar; rm incoming.tar',data,100)
 save(journal,json.dumps(dict(stage=stage,identity=identity)))
 try:
  ssh('cd '+stage+' && sh install.sh && test -f committed && test ! -f restored',timeout=150)
 except Exception:
  try:
   if ssh('cd '+stage+' && test -f restored && echo yes').strip()==b'yes':
    journal.unlink();print('Automatic rollback complete')
  except Exception:pass
  raise
 print('Installed and verified',len(packages),'applications and',len(cfg),'configuration files. Backup retained.')

