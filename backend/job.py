"""Runs inside the offline namespace. Its entire response is untrusted."""

import base64
import json
import os
import resource
import stat
import subprocess
import sys

resource.setrlimit(resource.RLIMIT_NPROC, (12, 12))
os.umask(0o077)
os.mkdir("tmp")
os.mkdir("out")
language, code = json.load(sys.stdin)
cmd = ["python3", "-B", "-c", code] if language == "python" else ["sh", "-c", code]
with open("log", "w+b") as log:
    result = subprocess.run(
        cmd, check=False, stdin=subprocess.DEVNULL, stdout=log, stderr=log
    )
    log.seek(0)
    text = log.read(12000).decode(errors="replace")
    if log.read(1):
        text += "\n[输出截断]"
files = {}
if result.returncode == 0:
    folder = os.open("out", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    remaining = 6 * 1024**2
    with os.scandir(folder) as entries:
        for entry in entries:
            st = entry.stat(follow_symlinks=False)
            if (
                not stat.S_ISREG(st.st_mode)
                or not 0 < st.st_size <= remaining
                or len(files) >= 4
            ):
                raise ValueError("invalid output")
            fd = os.open(
                entry.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=folder
            )
            with os.fdopen(fd, "rb") as f:
                data = f.read(remaining + 1)
            remaining -= len(data)
            files[entry.name] = base64.b64encode(data).decode()
print(json.dumps([result.returncode, text, files]))
