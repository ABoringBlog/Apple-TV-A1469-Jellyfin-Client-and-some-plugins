"""Portable, local-only configuration for the Jellyfin bridge."""
import ipaddress, json, os, secrets, stat, plistlib
from pathlib import Path
from urllib.parse import urlsplit

def private_ip(value):
    address=ipaddress.IPv4Address(value)
    networks=[ipaddress.ip_network(x) for x in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','127.0.0.0/8')]
    if not any(address in net for net in networks): raise ValueError('private IPv4 required')
    return str(address)

def private_dir(value):
    p=Path(value).expanduser().absolute()
    if p.is_symlink(): raise ValueError('configuration directory must not be a symlink')
    p.mkdir(mode=0o700,parents=True,exist_ok=True)
    if hasattr(os,'getuid') and (p.stat().st_uid!=os.getuid() or p.stat().st_mode&0o077): raise ValueError('private owner-only directory required')  # Windows ACLs
    return p.resolve(strict=True)

def write_private(path, data):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_NOFOLLOW',0),0o600)
    with os.fdopen(fd,'wb') as stream:
        stream.write(data);stream.flush();os.fsync(stream.fileno())

def read_private(path):
    p=Path(path).expanduser().absolute()
    if p.parent.resolve()!=p.parent: raise ValueError('invalid configuration path')
    fd=os.open(p,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
    try:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or (hasattr(os,'getuid') and (st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_nlink!=1)) or st.st_size>65536: raise ValueError('private regular config required')
        return json.loads(os.read(fd,65537))
    finally:os.close(fd)

def validate_config(cfg):
    if not isinstance(cfg,dict) or cfg.get('version')!=1: raise ValueError('invalid config version')
    host=private_ip(cfg['host']);sender=private_ip(cfg['sender'])
    if not ipaddress.IPv4Address(host).is_loopback and ipaddress.IPv4Address(sender).is_loopback: raise ValueError('invalid device peer')
    pair=bytes.fromhex(cfg['pair_key']);auth=bytes.fromhex(cfg['cache_authority'])
    if len(pair)!=32 or len(auth)!=32 or pair==auth:raise ValueError('independent keys required')
    mappings=tuple((x['server_root'],Path(x['mounted_root']).expanduser()) for x in cfg['mappings'])
    import re as _re  # accept POSIX, Windows drive and UNC roots, never a bare root
    _abs=lambda x: x.startswith('/') or bool(_re.match(r'^[A-Za-z]:[\\/]',x)) or x.startswith('\\\\')
    _root=lambda x: x in ('/','\\') or bool(_re.fullmatch(r'[A-Za-z]:[\\/]?',x))
    if not mappings or any(not _abs(x) or not p.is_absolute() or _root(x) or _root(str(p)) for x,p in mappings):raise ValueError('explicit media-root mappings required')
    return host,sender,pair,auth,mappings

def initialize(dir, host, sender, server, token, mappings, output_uid=None):
    from jellyfin_authorized_read import JellyfinReadOnly
    d=private_dir(dir)
    JellyfinReadOnly(token,server=server) # validate without making network calls
    cfg=dict(version=1,host=host,sender=sender,server=server,token=token,mappings=mappings,output_uid=output_uid,pair_key=secrets.token_hex(32),cache_authority=secrets.token_hex(32))
    validate_config(cfg)
    write_private(d/'config.json',(json.dumps(cfg,indent=2)+'\n').encode())
    key=bytes.fromhex(cfg['pair_key'])
    write_private(d/'org.atv3.jellyfin-audio-v2.plist',plistlib.dumps({'Version':2,'Enabled':True,'PairKey':key}))
    write_private(d/'org.jellyfin.atv3.bridge.plist',plistlib.dumps({'AudioBridgeURL':'http://'+host+':8899'}))
    return d
