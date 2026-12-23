"""Execute a single script. No host write mounts, network or Codex runtime."""

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path

from . import attachments

MIB = 1024**2
EXPORT_LIMIT = 6 * MIB
BINARIES = [
    "cat",
    "cp",
    "cut",
    "date",
    "grep",
    "head",
    "ls",
    "mkdir",
    "mv",
    "printf",
    "sed",
    "sort",
    "tail",
    "touch",
    "tr",
    "uniq",
    "wc",
    "mawk",
    "dash",
    "python3.12",
]
SUFFIXES = {"csv", "txt", "md", "json", "png", "xlsx", "py", "sh"}


def command():
    args = [
        "/usr/bin/prlimit",
        "--cpu=8",
        "--as=402653184",
        "--core=0",
        "--nofile=96",
        "--fsize=10485760",
        "--",
        "/usr/bin/bwrap",
        "--unshare-all",
        "--unshare-user",
        "--disable-userns",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        "--cap-drop",
        "ALL",
        "--size",
        str(48 * MIB),
        "--tmpfs",
        "/work",
        "--chdir",
        "/work",
        "--symlink",
        "/work/tmp",
        "/tmp",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
    ]

    def bind(src, dest=None):
        args.extend(["--ro-bind", str(src), str(dest or src)])

    for name in BINARIES:
        bind("/usr/bin/" + name)
    for name, target in (
        ("awk", "mawk"),
        ("sh", "dash"),
        ("python", "python3.12"),
        ("python3", "python3.12"),
    ):
        args.extend(["--symlink", target, "/usr/bin/" + name])
    for dev in ("/dev/null", "/dev/zero", "/dev/urandom"):
        args.extend(["--dev-bind", dev, dev])
    for source in ("/usr/lib/x86_64-linux-gnu", "/usr/lib/python3.12"):
        bind(source)
    bind("/usr/lib64/ld-linux-x86-64.so.2", "/usr/lib64/ld-linux-x86-64.so.2")
    bind("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/font.ttc")
    packages = Path(sys.prefix) / "lib/python3.12/site-packages"
    for module in ("PIL", "pillow.libs", "xlsxwriter", "pypdf", "defusedxml"):
        bind(packages / module, "/packages/" + module)
    bind(Path(__file__).with_name("job.py"), "/job.py")
    for key, value in {
        "HOME": "/work",
        "PATH": "/usr/bin:/commands",
        "LANG": "C.UTF-8",
        "PYTHONPATH": "/packages",
        "PYTHONDONTWRITEBYTECODE": "1",
    }.items():
        args.extend(["--setenv", key, value])
    return args


def check_file(name, raw):
    if (
        not re.fullmatch(r"[\w\- ()一-龥.]{1,100}\.[a-z0-9]+", name)
        or name.startswith(".")
        or not 0 < len(raw) <= EXPORT_LIMIT
    ):
        raise ValueError("invalid file")
    ext = name.rsplit(".", 1)[1]
    if ext not in SUFFIXES:
        raise ValueError("unsupported type")
    if ext == "png":
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("invalid image")
    elif ext == "xlsx":
        if not raw.startswith(b"PK\x03\x04"):
            raise ValueError("invalid workbook")
    elif ext == "csv":
        raw = attachments.deliver(raw.decode("utf-8-sig"), "csv")[0][1]
    else:
        raw.decode()
    return raw


def execute(language, code, inputs, timeout=12):
    if (
        language not in ("python", "sh")
        or not isinstance(code, str)
        or not 0 < len(code) <= 24000
    ):
        raise ValueError("invalid script")
    args = command()
    with ExitStack() as stack:
        fds = []
        for path, encoded in inputs.items():
            if not re.fullmatch(
                r"/(?:input|reuse|commands)/[^/\x00]+", path
            ) or path.rsplit("/", 1)[1] in (".", ".."):
                raise ValueError("invalid input")
            fd = os.memfd_create("material")
            stack.callback(os.close, fd)
            fds.append(fd)
            with os.fdopen(fd, "wb", closefd=False) as f:
                f.write(base64.b64decode(encoded, validate=True))
                f.seek(0)
            if path.startswith("/commands/"):
                args.extend(["--perms", "0555", "--file", str(fd), path])
                continue
            args.extend(["--ro-bind-data", str(fd), path])
        args.extend(["--remount-ro", "/", "/usr/bin/python3", "-ISB", "/job.py"])
        # No unbounded pipe reads or host paths supplied by the child.
        with tempfile.TemporaryFile() as out:
            subprocess.run(
                args,
                pass_fds=fds,
                check=True,
                timeout=timeout,
                env={},
                input=json.dumps([language, code]).encode(),
                stdout=out,
                stderr=subprocess.DEVNULL,
            )
            out.seek(0)
            status, text, files = json.loads(out.read(10 * MIB))
    if (
        not isinstance(text, str)
        or len(text) > 12500
        or not isinstance(files, dict)
        or len(files) > 4
    ):
        raise ValueError("invalid response")
    exports = {}
    if status == 0:
        for name, data in files.items():
            exports[name] = check_file(name, base64.b64decode(data, validate=True))
        if sum(map(len, exports.values())) > EXPORT_LIMIT:
            raise ValueError("output too large")
    return status, text, exports
