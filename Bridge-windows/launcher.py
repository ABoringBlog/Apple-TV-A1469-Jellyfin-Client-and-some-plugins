import os,sys,runpy,ssl,urllib.request,urllib.parse,urllib.error,json,plistlib,shutil,tempfile,pathlib,subprocess,re,hashlib,hmac,fcntl,signal,secrets,threading,collections,statistics,ctypes,ipaddress,tarfile,bz2,lzma,socket,http.server,http.client,concurrent.futures,selectors,select,asyncio,array,logging,traceback,base64,datetime,math,queue,uuid,shlex,struct,inspect,argparse,getpass,sqlite3,zlib,dataclasses,contextlib,certifi
from pathlib import Path
os.umask(0o077)
os.environ['SSL_CERT_FILE']=certifi.where()
os.environ['PATH']='/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin'
root=Path(sys.executable).resolve().parent.parent/'Resources'
sys.path.insert(0,str(root))
os.chdir(root)
runpy.run_path(str(root/'runner.py'),run_name='__main__')
