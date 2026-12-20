# ATV3 Universal Bridge - Windows launcher
# Developed and tested by Muse. Test environment: Surface, Windows 11,
# Python 3.13, Node 26, ffmpeg 9.1, Apple TV 3 (A1469) on LAN, 2026-12-20.
import os, shutil, subprocess, sys, webbrowser, zipfile
from pathlib import Path

def resource(name):
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    return base / name

def main():
    print("ATV3 Universal Bridge (Windows) - by Muse")
    print("Tested: Windows 11 / Python 3.13 / Node 26 / ffmpeg 9.1 / ATV3 A1469")
    app = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ATV3-Bridge-Windows" / "app"
    app.mkdir(parents=True, exist_ok=True)
    z = resource("bridge-source.zip")
    if z.exists():
        print(f"Extracting Bridge source to {app} ...")
        with zipfile.ZipFile(z) as zf:
            for m in zf.infolist():
                dest = (app / m.filename).resolve()
                if not str(dest).startswith(str(app.resolve())):
                    continue
                zf.extract(m, app)
    # app may contain Bridge-windows/ top folder
    root = app / "Bridge-windows" if (app / "Bridge-windows" / "runner.py").exists() else app
    for tool in ("python", "ffmpeg", "ffplay", "node", "ssh"):
        print(tool, "->", shutil.which(tool) or "NOT FOUND (install via winget, see README-Windows.md)")
    py = shutil.which("python") or sys.executable
    print("Installing Python dependencies...")
    subprocess.run([py, "-m", "pip", "install", "-r", str(root / "requirements.txt")], cwd=root)
    api = root / "Services" / "Node" / "api"
    if (api / "package.json").exists() and not (api / "node_modules").exists() and shutil.which("npm"):
        print("Installing NetEase API dependencies (npm ci)...")
        subprocess.run(["npm", "ci", "--omit=dev", "--ignore-scripts"], cwd=api, shell=True)
    env = dict(os.environ, PYTHONUTF8="1",
               ATV3_BRIDGE_STATE=str(Path(os.environ.get("LOCALAPPDATA", Path.home())) / "atv3-bridge"))
    print("Config UI: http://127.0.0.1:18765")
    print("Allow module ports in Windows Firewall (Private) so the ATV can connect.")
    webbrowser.open("http://127.0.0.1:18765")
    subprocess.run([py, str(root / "linux" / "supervisor.py")], cwd=root, env=env)

if __name__ == "__main__":
    main()
