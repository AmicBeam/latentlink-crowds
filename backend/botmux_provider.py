#!/usr/bin/python3 -I
"""Unprivileged stdio transport. No DB, model credentials or user-configurable target."""

import json
import os
import select
import socket
import sys


def proxy(path):
    with socket.socket(socket.AF_UNIX) as conn:
        conn.connect(path)
        # Supplied by the BotMux worker, never parsed from user-controlled text.
        header = {
            k: os.getenv("BOTMUX_" + k)
            for k in ("CHAT_ID", "CHAT_TYPE", "LARK_APP_ID", "SESSION_ID")
        }
        conn.sendall(json.dumps(header).encode() + b"\n")
        while True:
            for fd in select.select([0, conn], [], [])[0]:
                if fd == 0:
                    chunk = os.read(0, 65536)
                    if not chunk:
                        return
                    conn.sendall(chunk)
                else:
                    chunk = conn.recv(65536)
                    if not chunk:
                        return
                    sys.stdout.buffer.write(chunk)
                    sys.stdout.buffer.flush()


if __name__ == "__main__":
    if "--version" in sys.argv:
        print("latentlink 1.0.0")
    else:
        proxy("/run/latentlink-runner/x.sock")
