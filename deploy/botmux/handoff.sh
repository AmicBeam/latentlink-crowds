#!/bin/bash
# No caller-controlled paths or shell fragments. All DB access runs as the X account.
set -eu
if systemctl is-active --quiet latentlink-botmux.service; then exit 0; fi
if ! systemctl is-active --quiet latentlink-feishu.service; then exit 1; fi
sleep 4
runuser -u latentlink -- /usr/bin/python3 -I - <<'PY'
import sqlite3,time
with sqlite3.connect("file:/var/lib/latentlink/personal.sqlite?mode=ro",uri=True) as db:
    for attempt in range(42):
        if not db.execute("SELECT 1 FROM requests WHERE state='running' AND created>unixepoch()-150").fetchone():
            break
        time.sleep(2)
    else:
        raise SystemExit("X is still busy, retry handoff after the current turn")
PY
rollback() {
    systemctl disable --now latentlink-botmux.service || true
    systemctl stop latentlink-runner.service || true
    systemctl enable --now latentlink-feishu.path
    systemctl start latentlink-feishu.service
    echo "Restored the direct Feishu connector"
}
trap rollback EXIT
# Validate the binding and socket before releasing the current connection.
systemctl restart latentlink-runner.service
systemctl disable --now latentlink-feishu.path
systemctl stop latentlink-feishu.service
start=$(date +%s)
systemctl start latentlink-botmux.service
runuser -u latentlink -- /usr/bin/python3 -I - "$start" <<'PY'
import sys,time
from pathlib import Path
p = Path("/var/lib/latentlink/feishu-connection.online")
for _ in range(65):
    if p.exists() and p.stat().st_mtime>int(sys.argv[1]) and time.time()-p.stat().st_mtime<12:
        break
    time.sleep(1)
else:
    raise SystemExit("Missing BotMux heartbeat")
PY
systemctl is-active --quiet latentlink-runner.service
systemctl is-active --quiet latentlink-botmux.service
systemctl enable latentlink-botmux.service
trap - EXIT
echo "BotMux online for X"
