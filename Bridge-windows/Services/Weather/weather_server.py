#!/usr/bin/env python3
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.request import urlopen, Request
import json, datetime, time, os

HOST=os.environ.get('ATV3_WEATHER_BIND','127.0.0.1'); PORT=int(os.environ.get('ATV3_WEATHER_PORT','8099'))
CACHE_TTL=300
BASE=os.environ.get('ATV3_WEATHER_STATE',os.path.join(os.path.expanduser('~'),'Library/Application Support/ATV3Bridge/Weather'))
os.makedirs(BASE,mode=0o700,exist_ok=True)
CONFIG_PATH=os.path.join(BASE,'weather_config.json')
CACHE_PATH=os.path.join(BASE,'weather_cache.json')

def load_config():
    cfg={'location':'Not configured','latitude':None,'longitude':None,'timezone':'auto','auto_location':False}
    try:
        with open(CONFIG_PATH,'r',encoding='utf-8') as f: cfg.update(json.load(f))
    except Exception: pass
    return cfg

_geo_cache=None; _geo_time=0
def network_location(cfg):
    global _geo_cache,_geo_time
    if not cfg.get('auto_location',True): return cfg
    now=time.time()
    if _geo_cache and now-_geo_time<21600: return dict(cfg,**_geo_cache)
    try:
        req=Request('https://ipwho.is/',headers={'User-Agent':'ATV3Bridge/1.0'})
        with urlopen(req,timeout=5) as r: g=json.load(r)
        if g.get('success') and g.get('latitude') is not None and g.get('longitude') is not None:
            city=str(g.get('city') or cfg['location']); region=str(g.get('region_code') or g.get('region') or '')
            tz=((g.get('timezone') or {}).get('id') or cfg['timezone'])
            _geo_cache={'location':city+((', '+region) if region else ''),'latitude':float(g['latitude']),'longitude':float(g['longitude']),'timezone':tz}
            _geo_time=now
            return dict(cfg,**_geo_cache)
    except Exception: pass
    return cfg

def load_disk_cache():
    try:
        with open(CACHE_PATH,'r',encoding='utf-8') as f: return json.load(f)
    except Exception: return None

_cache=load_disk_cache(); _cache_time=0

WMO={0:'Clear',1:'Mostly clear',2:'Partly cloudy',3:'Cloudy',45:'Fog',48:'Rime fog',51:'Light drizzle',53:'Drizzle',55:'Heavy drizzle',56:'Freezing drizzle',57:'Heavy freezing drizzle',61:'Light rain',63:'Rain',65:'Heavy rain',66:'Freezing rain',67:'Heavy freezing rain',71:'Light snow',73:'Snow',75:'Heavy snow',77:'Snow grains',80:'Rain showers',81:'Rain showers',82:'Heavy showers',85:'Snow showers',86:'Heavy snow showers',95:'Thunderstorm',96:'Thunderstorm / hail',99:'Severe thunderstorm / hail'}

def fetch():
    global _cache,_cache_time
    now=time.time()
    if _cache and now-_cache_time<CACHE_TTL: return _cache
    current='temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m,wind_direction_10m,wind_gusts_10m,is_day'
    hourly='temperature_2m,apparent_temperature,weather_code,precipitation_probability,wind_speed_10m,is_day'
    daily='weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset,wind_speed_10m_max'
    cfg=network_location(load_config());
    if cfg['latitude'] is None or cfg['longitude'] is None: raise ValueError('weather location not configured')
    lat=float(cfg['latitude']); lon=float(cfg['longitude']); location=str(cfg['location']); tz=str(cfg['timezone'])
    url=f'https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current={current}&hourly={hourly}&daily={daily}&timezone={tz.replace("/", "%2F")}&forecast_days=7'
    req=Request(url,headers={'User-Agent':'ATV3Bridge/1.0'})
    with urlopen(req,timeout=8) as r: raw=json.load(r)
    c=raw.get('current',{}); h=raw.get('hourly',{}); d=raw.get('daily',{})
    def rows(block, keys, limit):
        times=block.get('time',[]); out=[]
        for i,t in enumerate(times[:limit]):
            x={'time':t}
            for k in keys:
                a=block.get(k,[]); x[k]=a[i] if i<len(a) else None
            if 'weather_code' in x: x['condition']=WMO.get(x['weather_code'],'Weather')
            out.append(x)
        return out
    payload={'ok':True,'location':location,'latitude':lat,'longitude':lon,
      'condition':WMO.get(c.get('weather_code'),'Weather'),'weather_code':c.get('weather_code'),
      'temperature_c':c.get('temperature_2m'),'feels_like_c':c.get('apparent_temperature'),
      'humidity':c.get('relative_humidity_2m'),'wind_kmh':c.get('wind_speed_10m'),
      'wind_direction':c.get('wind_direction_10m'),'wind_gust_kmh':c.get('wind_gusts_10m'),
      'is_day':c.get('is_day'),'updated':c.get('time') or datetime.datetime.now().astimezone().isoformat(),
      'hourly':rows(h,['temperature_2m','apparent_temperature','weather_code','precipitation_probability','wind_speed_10m','is_day'],48),  # 48h so late-evening hourly view crosses midnight
      'daily':rows(d,['weather_code','temperature_2m_max','temperature_2m_min','precipitation_probability_max','sunrise','sunset','wind_speed_10m_max'],7)}
    _cache=payload; _cache_time=now
    try:
        tmp=CACHE_PATH+'.tmp'
        with open(tmp,'w',encoding='utf-8') as f: json.dump(payload,f,ensure_ascii=False,separators=(',',':'))
        os.replace(tmp,CACHE_PATH)
    except Exception: pass
    return payload

class H(BaseHTTPRequestHandler):
    def handle(self):
        if self.client_address[0] in (os.environ.get("DEVICE","127.0.0.1"),"127.0.0.1",os.environ.get("BIND")):
            super().handle()
    def send_json(self,obj,status=200):
        body=json.dumps(obj,ensure_ascii=False,separators=(',',':')).encode('utf-8')
        self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path=='/health': self.send_json({'ok':True,'service':'ATV3Bridge Weather'}); return
        if self.path!='/v1/weather': self.send_json({'ok':False,'error':'not found'},404); return
        try: self.send_json(fetch())
        except Exception as e:
            if _cache: self.send_json(dict(_cache,stale=True,error=str(e))); return
            self.send_json({'ok':False,'error':str(e)},502)
    def log_message(self,fmt,*args): pass
if __name__=='__main__':
    class _S(HTTPServer): allow_reuse_address=os.name!='nt'  # Windows SO_REUSEADDR steals live ports
    _S((HOST,PORT),H).serve_forever()
