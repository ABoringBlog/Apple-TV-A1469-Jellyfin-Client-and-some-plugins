#!/usr/bin/env python3
"""ATV3 Universal Bridge supervisor for Linux/Docker/Windows.
Serves a localhost config UI, saves settings through runner.py, and runs each
enabled module as a subprocess with restart. Usage:
  python3 linux/supervisor.py [--port 18765] [--no-ui]
Config state dir: $ATV3_BRIDGE_STATE or ~/.local/share/atv3-bridge."""
import argparse, json, os, signal, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_default_state = (Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
                  if sys.platform == "win32" else
                  Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"))
STATE = Path(os.environ.get("ATV3_BRIDGE_STATE") or (_default_state / "atv3-bridge")).expanduser()
STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
if sys.platform != "win32":
    try:
        os.chmod(STATE, 0o700)  # Docker volume/bind may pre-create it 755
    except OSError:
        pass
os.environ["ATV3_BRIDGE_STATE"] = str(STATE)
os.environ.setdefault("PYTHONUTF8", "1")  # Windows locale is not UTF-8
MODULES = ["Server", "Jellyfin", "Radio", "Weather", "Music", "API", "Volume",
           "Photos", "Phone", "IR", "Display", "Artwork", "Recorder"]
procs = {}
starts = {}
sync_lock = threading.Lock()
stop_flag = threading.Event()

def settings():
    p = STATE / "settings.json"
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}

def runner(*args, inp=None):
    return subprocess.run([sys.executable, str(ROOT / "runner.py"), *args],
                          input=inp, capture_output=True, text=True, encoding='utf-8', cwd=ROOT)

def start_module(name):
    if name in procs and procs[name].poll() is None:
        return
    if time.monotonic() - starts.get(name, 0) < 10:
        return  # crash-loop backoff; watchdog retries
    starts[name] = time.monotonic()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    with open(STATE / f"{name}.log", "ab") as log:
        procs[name] = subprocess.Popen([sys.executable, str(ROOT / "runner.py"), name],
                                       cwd=ROOT, stdout=log, stderr=log, creationflags=flags)

def stop_module(proc):
    # Windows terminate() only kills the runner; its node/ssh/ffplay children
    # would orphan, so kill the whole tree there.
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                       capture_output=True)
    else:
        proc.terminate()

def sync_modules():
    # Save handler and watchdog both call this; without the lock they can
    # double-start a module and orphan the first copy from tracking.
    if not sync_lock.acquire(blocking=False):
        return
    try:
        _sync_modules()
    finally:
        sync_lock.release()

def _sync_modules():
    enabled = settings().get("enabled", [])
    # API must precede Music.
    for name in MODULES:
        if name in enabled:
            start_module(name)
    for name, proc in list(procs.items()):
        if name not in enabled and proc.poll() is None:
            stop_module(proc)

def watchdog():
    while not stop_flag.is_set():
        sync_modules()
        time.sleep(5)

UI = """<!doctype html><meta charset=utf-8><title>ATV3 Bridge</title>
<body style="font:14px sans-serif;max-width:820px;margin:24px auto">
<h1>ATV3 Universal Bridge</h1>
<p>Fill host (this machine LAN IP) and atv (Apple TV IP), tick modules, Save.
Keys auto-generate. See README-Linux.md for every field.</p>
<div id=fields></div><div id=mods></div>
<button onclick=save()>Save &amp; apply</button> <span id=msg></span>
<h3>Status</h3><pre id=status></pre>
<script>
const F=['host','atv','server','token','mapping','mediaRoot','jfPort','publishLocal','city','lat','lon','zone','photoFolder','user','port','key','known','phoneName','win','winUser','winKey','winPort','sdk','out','uid','apiPort','musicPort','radioPort'];
const M=%MODULES%;let cur={};
async function load(){cur=await(await fetch('/settings')).json();
 fields.innerHTML=F.map(f=>`<label style="display:block;margin:6px 0">${f}<br><input id="f_${f}" style="width:100%" value="${(cur[f]||'').toString().replaceAll('"','&quot;')}"></label>`).join('');
 mods.innerHTML=M.map(m=>`<label style="margin-right:12px"><input type=checkbox id="m_${m}" ${(cur.enabled||[]).includes(m)?'checked':''}>${m}</label>`).join('');}
async function save(){let c={...cur};F.forEach(f=>c[f]=document.getElementById('f_'+f).value);
 c.enabled=M.filter(m=>document.getElementById('m_'+m).checked);
 let r=await fetch('/save',{method:'POST',body:JSON.stringify(c)});msg.textContent=await r.text();}
async function status(){statusEl.textContent=JSON.stringify(await(await fetch('/status')).json(),null,1)}
const statusEl=document.getElementById('status');load();status();setInterval(status,3000);
</script>""".replace("%MODULES%", json.dumps(MODULES))

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def reply(self, code, body, mime="application/json"):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code); self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(b))); self.end_headers()
        self.wfile.write(b)
    def do_GET(self):
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            return self.reply(403, "{}")
        if self.path == "/":
            return self.reply(200, UI, "text/html; charset=utf-8")
        if self.path == "/settings":
            r = runner("settings")
            return self.reply(200, r.stdout or "{}")
        if self.path == "/status":
            return self.reply(200, json.dumps(
                {n: ("running" if p.poll() is None else f"exited {p.returncode}")
                 for n, p in procs.items()}))
        self.reply(404, "{}")
    def do_POST(self):
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            return self.reply(403, "forbidden", "text/plain")
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/save":
            r = runner("save", inp=body.decode())
            if r.returncode == 0:
                sync_modules()
            return self.reply(200 if r.returncode == 0 else 400,
                              (r.stdout + r.stderr).strip(), "text/plain")
        if self.path in ("/plan", "/deploy", "/rollback", "/probe", "/check"):
            r = runner(self.path[1:], inp=body.decode() or None)
            return self.reply(200 if r.returncode == 0 else 400,
                              (r.stdout + r.stderr).strip(), "text/plain")
        self.reply(404, "{}", "text/plain")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18765)
    ap.add_argument("--no-ui", action="store_true")
    a = ap.parse_args()
    threading.Thread(target=watchdog, daemon=True).start()
    def stop(*_):
        stop_flag.set()
        for p in procs.values():
            if p.poll() is None: stop_module(p)
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop); signal.signal(signal.SIGINT, stop)
    if a.no_ui:
        print("supervisor running, state", STATE, flush=True)
        while True: time.sleep(3600)
    print(f"Config UI: http://127.0.0.1:{a.port}  state {STATE}", flush=True)
    class Server(ThreadingHTTPServer):
        daemon_threads = True
        # SO_REUSEADDR on Windows lets a second process steal a live port.
        allow_reuse_address = sys.platform != "win32"
    try:
        Server(("127.0.0.1", a.port), Handler).serve_forever()
    except OSError as ex:
        raise SystemExit(f"Cannot bind 127.0.0.1:{a.port} ({ex}); "
                         "is another Bridge/supervisor already running?")

if __name__ == "__main__":
    main()
