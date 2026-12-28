# Display Windows sender exporter

The Display monitor (`Services/Display/monitor.py`) is a passive observer.
For the Windows sender host it SSHes in with a dedicated key and sends one
request, `MON1 <base64 JSON>`, expecting one JSON reply with incremental
chunks of a fixed read-only log allowlist plus process/WLAN state.
`display_exporter.py` in this folder is that exporter; it only reads the
allowlisted files from one configured sender directory and never starts,
stops, or reconfigures anything.

## Setup

1. On the Bridge host, generate a dedicated keypair (no passphrase, used
   only for this forced command):

   ```sh
   ssh-keygen -t ed25519 -f ~/.ssh/atv3-display-exporter -N "" -C atv3-display
   ```

2. On the Windows sender, in an elevated PowerShell from this folder:

   ```powershell
   .\install-display-exporter.ps1 -PublicKey "ssh-ed25519 AAAA... atv3-display" `
       -SenderDir "C:\path\to\sender\logs"
   ```

   `-SenderDir` is where the Windows sender writes `controller.log`,
   `broker-state.json`, `video-config.json`, etc. The installer copies the
   exporter to `%USERPROFILE%\ATV3Bridge\Display`, writes
   `display_exporter.json`, and adds a forced-command line
   (`command="python ...\display_exporter.py",no-pty,no-port-forwarding,...`)
   to `administrators_authorized_keys` (admin user) or
   `%USERPROFILE%\.ssh\authorized_keys`, preserving existing entries.

3. On the Bridge host, seed `known_hosts` for BOTH the ATV and the Windows
   sender (the monitor uses `StrictHostKeyChecking=yes` with the configured
   `known` file for both hosts). Verify each fingerprint out-of-band first
   (on Windows: `ssh-keygen -lf C:\ProgramData\ssh\ssh_host_ed25519_key.pub`),
   then:

   ```sh
   ssh-keyscan -t ed25519 <windows-lan-ip> >> ~/.ssh/known_hosts
   ssh-keyscan -t ed25519 <atv-lan-ip> >> ~/.ssh/known_hosts
   ```

4. Bridge config: `win` = Windows sender LAN IP, `winUser`, `winKey` =
   path to `atv3-display-exporter`, `winPort` (22), `known` = the
   known_hosts file from step 3. Enable the `Display` module.

## Test (no ATV needed)

```sh
REQ=$(python3 -c "import base64,json;print(base64.b64encode(json.dumps({'version':1,'offsets':{}}).encode()).decode())")
ssh -i ~/.ssh/atv3-display-exporter -o IdentitiesOnly=yes \
    -o StrictHostKeyChecking=yes -o UserKnownHostsFile=~/.ssh/known_hosts \
    <winUser>@<windows-lan-ip> "MON1 $REQ"
```

Expect one JSON line: `version: 1`, 13 allowlist entries (missing files are
reported as `"missing": true` until the sender writes them), `processes`,
and `wlan`. Any other command with this key still runs only the exporter.

## Not covered here

Actual screen streaming to the TV (sender app + ATV receiver) is separate
from this observer exporter and still needs a real-device test with the
user present. `tcp` and `network_events` are returned empty for now.
