import os
from pathlib import Path
STATE=Path(os.environ["BRIDGE_STATE"])
#!/usr/bin/env python3
"""One-time DMAP pairing of the Mac Bridge with the real Apple TV 3.

This is independent of iPhone Control Center pairing to the emulated
Companion server. It does not require a custom iPhone app or browser.
"""
import asyncio
import json
import os
from pathlib import Path
import secrets
import sys
import time

import pyatv
from pyatv import const

BRIDGE=STATE/"Phone"
PRIVATE=BRIDGE/"private_state.json"
ATV_IP=os.environ["DEVICE"]
MAC_IP=os.environ["BIND"]
OUT=BRIDGE/"dmap_pairing_status.json"
GUID_FILE=BRIDGE/"dmap_pairing_guid.private"

def stable_guid():
    if GUID_FILE.exists():
        value=GUID_FILE.read_text().strip().upper()
        if len(value)!=16 or any(c not in "0123456789ABCDEF" for c in value):
            raise RuntimeError("Invalid stored pairing GUID")
        return "0x"+value
    value=secrets.token_hex(8).upper()
    fd=os.open(str(GUID_FILE), os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600)
    with os.fdopen(fd,"w") as f:f.write(value+"\n")
    return "0x"+value

def save(data):
    fd=os.open(str(OUT),os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,"w") as f:json.dump(data,f)

async def main():
    print("DMAP_PAIRING_DISCOVERY_STARTED",flush=True)
    configs=await pyatv.scan(asyncio.get_running_loop(),timeout=5,hosts=[ATV_IP],protocol=const.Protocol.DMAP)
    cfg=next((c for c in configs if str(c.address)==ATV_IP),None)
    if cfg is None:raise RuntimeError("ATV3 DMAP not found")
    pairing=await pyatv.pair(cfg,const.Protocol.DMAP,asyncio.get_running_loop(),
                              name="ATV3 Native Remote Bridge",addresses=[MAC_IP],
                              pairing_guid=stable_guid())
    pin=1000+secrets.randbelow(9000)
    pairing.pin(pin)
    print("PIN "+str(pin),flush=True)
    try:
        await pairing.begin()
        save({"status":"waiting","started":int(time.time())})
        print("Pairing",flush=True)
        print("On Apple TV 3 select Settings > General > Remotes > Remote App and choose ATV3 Native Remote Bridge, then enter PIN.",flush=True)
        for i in range(120):
            if pairing.has_paired:
                await pairing.finish()
                creds=pairing.service.credentials
                if not creds:raise RuntimeError("Paired without credentials")
                private={}
                private["dmap_credentials"]=creds
                fd=os.open(str(PRIVATE),os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
                with os.fdopen(fd,"w") as f:json.dump(private,f)
                save({"status":"paired","time":int(time.time())})
                print("ATV3_DMAP_PAIRING_SUCCESS",flush=True)
                return
            await asyncio.sleep(1)
        save({"status":"timeout","time":int(time.time())})
        raise RuntimeError("timeout")
    finally:
        await pairing.close()

if __name__=="__main__":
    asyncio.run(main())
