"""Run only the dedicated BotMux daemon. Keep its control ports on loopback."""

import json
import os
import signal
import socket
import subprocess
import threading
from pathlib import Path

BIN = "/opt/latentlink/botmux/botmux"
PROVIDER = "/opt/latentlink/current/backend/botmux_provider.py"
HOME = Path("/var/lib/ll-botmux")
REGISTRY = Path("/run/ll-botmux/bots.json")


def config(creds, owner):
    if creds["app_id"] != owner["app"] or not owner["user"].startswith("ou_"):
        raise ValueError("Unverified owner")
    return [
        {
            "name": "LatentLink X",
            "larkAppId": creds["app_id"],
            "larkAppSecret": creds["app_secret"],
            "allowedUsers": [owner["user"]],
            "ownerOpenId": owner["user"],
            "p2pOpen": False,
            "p2pMode": "chat",
            "allowedChatGroups": [],
            "showInTeam": False,
            "autoGrantRequestCards": False,
            "defaultOncall": False,
            "autoInviteOwnerOnGroupAdd": False,
            "hideLocalAddresses": True,
            "vcMeetingAgent": {"enabled": False},
            "workingDir": str(HOME / "work"),
            "cliId": "remote-runner",
            "backendType": "remote-runner",
            "cliPathOverride": PROVIDER,
            "remoteRunner": {"expectedProvider": "latentlink"},
        }
    ]


def pulse(online):
    while True:
        online.wait()
        try:
            with socket.socket(socket.AF_UNIX) as sock:
                sock.settimeout(2)
                sock.connect("/run/latentlink-runner/x.sock")
                sock.sendall(b'{"connected":true}\n')
                sock.recv(1)
        except OSError:
            pass
        threading.Event().wait(5)


def main():
    os.umask(0o077)
    secrets = Path(os.environ["CREDENTIALS_DIRECTORY"])
    creds, owner = (json.loads((secrets / k).read_text()) for k in ("feishu", "owner"))
    tmp = REGISTRY.with_suffix(".tmp")
    tmp.write_text(json.dumps(config(creds, owner)))
    tmp.replace(REGISTRY)
    (HOME / "work").mkdir(exist_ok=True)
    (HOME / ".botmux").mkdir(exist_ok=True)
    env = {
        "PATH": "/opt/latentlink/botmux:/usr/local/bin:/usr/bin:/bin",
        "HOME": str(HOME),
        "LANG": "C.UTF-8",
        "BOTMUX_BOT_INDEX": "0",
        "BOTS_CONFIG": str(REGISTRY),
        "BOTMUX_DAEMON_IPC_BASE_PORT": "18851",
        "BOTMUX_WEB_PROXY_BASE_PORT": "18852",
        "WEB_HOST": "127.0.0.1",
        "BOTMUX_DASHBOARD_HOST": "127.0.0.1",
        "WEB_EXTERNAL_HOST": "127.0.0.1",
        "BOTMUX_DASHBOARD_PORT": "18853",
    }
    online = threading.Event()
    threading.Thread(target=pulse, args=(online,), daemon=True).start()
    with subprocess.Popen(
        [BIN, "__daemon"],
        cwd=HOME,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    ) as child:
        signal.signal(signal.SIGTERM, lambda *_: child.terminate())
        # Drop all free-form daemon output, which can contain chat text and URLs.
        for line in child.stdout:
            if b"[ws]" in line:
                if b"connected attempt=" in line:
                    online.set()
                    print("X Feishu connected", flush=True)
                elif any(
                    k in line
                    for k in (b"reconnecting", b"rebuilding", b"failure", b"failed")
                ):
                    online.clear()
                    print("X Feishu reconnecting", flush=True)
            if b"remote-runner" in line and b"error" in line.lower():
                print("X Remote Runner error", flush=True)
        return child.wait()


if __name__ == "__main__":
    raise SystemExit(main())
