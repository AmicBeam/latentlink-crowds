"""Private, owner-scoped blobs. Chat history only contains references."""

import base64
import io
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

from .errors import Conflict

LIMIT = 8 * 1024**2
WEEK = 7 * 86400
TYPES = {
    "png",
    "jpg",
    "jpeg",
    "webp",
    "pdf",
    "docx",
    "txt",
    "md",
    "csv",
    "json",
    "log",
    "py",
    "sh",
    "ts",
    "js",
    "yaml",
    "yml",
    "xml",
    "html",
    "css",
    "sql",
    "toml",
    "srt",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS files(
 id TEXT PRIMARY KEY, name TEXT NOT NULL, size INTEGER NOT NULL, owner TEXT,
 message TEXT REFERENCES messages(id) ON DELETE CASCADE,
 expires INTEGER NOT NULL, raw BLOB, picture BLOB, body TEXT, cut INTEGER, ticket TEXT);
CREATE INDEX IF NOT EXISTS files_expiry ON files(expires);
"""
META = "id,name,size,expires,picture IS NOT NULL AS image,raw IS NULL AS expired,cut"


def prune(db):
    now = int(time.time())
    db.execute("DELETE FROM files WHERE message IS NULL AND expires<=?", (now,))
    db.execute(
        "UPDATE files SET raw=NULL,picture=NULL,body=NULL WHERE raw IS NOT NULL AND expires<=?",
        (now,),
    )


def budget(db, size):
    used = db.execute(
        "SELECT coalesce(sum(length(raw)+coalesce(length(picture),0)),0) FROM files"
    ).fetchone()[0]
    if used + size > 256 * 1024**2:
        raise Conflict("附件空间已达 256 MiB，请删除旧附件")


def metadata(db, fid):
    return dict(
        db.execute("SELECT " + META + " FROM files WHERE id=?", (fid,)).fetchone()
    )


def upload(store, device, name, raw, epoch=None):
    ext = name.rsplit(".", 1)[-1].lower()
    if (
        not raw
        or len(raw) > LIMIT
        or ext not in TYPES
        or "." not in name
        or len(name.encode()) > 220
        or re.search(r"[/\\\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", name)
    ):
        raise Conflict("请检查文件名、格式及大小，每份非空文件最大 8 MiB")
    if epoch is None:
        with store.db() as db:
            epoch = db.execute("SELECT epoch FROM policy").fetchone()[0]
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name("extract.py")), ext],
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=10,
            env={},
        )
        data = json.loads(result.stdout)
    except (ValueError, subprocess.SubprocessError, OSError):
        raise Conflict(
            "无法解析附件。请使用静态图片、可提取文字的 PDF（最多 80 页）、DOCX 或 UTF-8 文本。"
        ) from None
    picture = base64.b64decode(data["picture"]) if "picture" in data else None
    with store.db() as db:
        if (
            not store.authenticated(db, device)
            or db.execute("SELECT epoch FROM policy").fetchone()[0] != epoch
        ):
            raise Conflict("授权或个人空间已变化，请重新选择")
        prune(db)
        budget(db, len(raw) + len(picture or b""))
        fid = str(uuid4())
        db.execute(
            "INSERT INTO files(id,name,size,owner,expires,raw,picture,body,cut) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                fid,
                name,
                len(raw),
                device,
                int(time.time()) + 1800,
                raw,
                picture,
                data.get("text"),
                int(data.get("truncated", False)),
            ),
        )
        return {**metadata(db, fid), "body": data.get("text")}


def entries(db):
    prune(db)
    attached = {}
    for row in db.execute(
        "SELECT message,"
        + META
        + " FROM files WHERE message IS NOT NULL ORDER BY rowid"
    ):
        entry = dict(row)
        attached.setdefault(entry.pop("message"), []).append(entry)
    return attached


def preview(db, device, ids):
    result = []
    if len(ids) > 4 or len(ids) != len(set(ids)):
        raise Conflict("每次最多选择四份不同的附件")
    for fid in ids:
        row = db.execute(
            "SELECT "
            + META
            + ",body FROM files WHERE id=? AND owner=? AND message IS NULL AND ticket IS NULL AND expires>? AND raw IS NOT NULL",
            (fid, device, time.time()),
        ).fetchone()
        if not row:
            raise Conflict("附件已过期、移除或提交，请重新选择")
        result.append(dict(row))
    if sum(item["size"] for item in result) > 16 * 1024**2:
        raise Conflict("本轮附件总量不能超过 16 MiB")
    return result


def claim(db, payload, key):
    images = []
    for file in payload.get("附件", []):
        fid = file.pop("id")
        if file["image"]:
            pic = db.execute("SELECT picture FROM files WHERE id=?", (fid,)).fetchone()[
                0
            ]
            images.append("data:image/jpeg;base64," + base64.b64encode(pic).decode())
            file["图片序号"] = len(images)
        db.execute(
            "UPDATE files SET ticket=?,expires=unixepoch()+180 WHERE id=?", (key, fid)
        )
        for field in ("expired", "expires", "size"):
            file.pop(field, None)
    if images:
        payload["_images"] = images


def card(text):
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype(
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 34, index=2
    )
    bold = ImageFont.truetype(
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 39, index=2
    )
    lines = []
    for paragraph in text.splitlines():
        line = ""
        for char in paragraph:
            if font.getlength(line + char) > 920:
                lines.append(line)
                line = ""
            line += char
        lines.append(line)
    if len(lines) > 70:
        raise Conflict("图片文字过长，请缩短内容或选择文档")
    surface = Image.new("RGB", (1080, 265 + len(lines) * 55), "#edf8f4")
    draw = ImageDraw.Draw(surface)
    draw.rounded_rectangle((40, 42, 1040, surface.height - 42), radius=32, fill="white")
    draw.text((82, 78), "X   /   LatentLink", font=bold, fill="#116b62")
    draw.line((82, 157, 998, 157), fill="#a9dacf", width=3)
    for i, line in enumerate(lines):
        draw.text((82, 188 + i * 55), line, font=font, fill="#192338")
    out = io.BytesIO()
    surface.save(out, "PNG")
    return out.getvalue()


def deliver(answer, output):
    if not output:
        return []
    text = re.sub(r"^\x60{3}[^\n]*\n([\s\S]*?)\n\x60{3}$", r"\1", answer.strip())
    if output == "png":
        if len(text) > 1800:
            raise Conflict("图片文字过长，请缩短内容或选择文档")
        return [("X-图文卡片.png", card(text))]
    if output == "csv":
        import csv

        out = io.StringIO()
        writer = csv.writer(out)
        for row in csv.reader(io.StringIO(text)):
            writer.writerow(
                [
                    "'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s
                    for s in row
                ]
            )
        return [("X-表格.csv", out.getvalue().encode("utf-8-sig"))]
    return [("X-回复." + output, text.encode())]


def commit(db, key, message, temporary, outputs):
    if temporary:
        db.execute("DELETE FROM files WHERE ticket=?", (key,))
    else:
        db.execute(
            "UPDATE files SET message=?,expires=?,owner=NULL,ticket=NULL WHERE ticket=?",
            (message, int(time.time()) + WEEK, key),
        )
    for name, raw in outputs:
        pic = raw if name.lower().endswith(".png") else None
        budget(db, len(raw) + len(pic or b""))
        db.execute(
            "INSERT INTO files(id,name,size,message,expires,raw,picture,cut) VALUES(?,?,?,?,?,?,?,0)",
            (str(uuid4()), name, len(raw), message, int(time.time()) + WEEK, raw, pic),
        )
