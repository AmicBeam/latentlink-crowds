"""Offline, authenticated logical snapshots with a separate deletion journal."""

import hashlib
import json
import os
import tempfile
from pathlib import Path

from . import continuity, personal_tools
from .errors import Conflict

# The allowlist deliberately omits credentials, approvals, device identities,
# attachments, model traces, pending actions, tool configurations and profiles.
TABLES = (
    "messages",
    "facts",
    "x_claims",
    "x_pairs",
    "x_uses",
    "x_retired",
    "x_review_needed",
)
DOMAIN = "latentlink.personal.backup.v1"


def journal(db):
    return Path(db.execute("PRAGMA database_list").fetchone()["file"] + ".recovery")


def open_log(path):
    raw = path.read_bytes()
    if not raw:
        raise Conflict("备份已撤销。")
    try:
        return json.loads(
            personal_tools.cipher(DOMAIN + ".journal", raw[:12]).decrypt_and_verify(
                raw[28:], raw[12:28]
            )
        )
    except ValueError:
        raise Conflict("删除日志无法校验，拒绝恢复。") from None


def write_log(path, data):
    raw = b""
    if data:
        nonce = os.urandom(12)
        ciphertext, tag = personal_tools.cipher(
            DOMAIN + ".journal", nonce
        ).encrypt_and_digest(json.dumps(data).encode())
        raw = nonce + tag + ciphertext
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(name).unlink(missing_ok=True)


def record(db, **changes):
    path = journal(db)
    if not path.exists():
        return False
    if changes.get("clear"):
        write_log(path, None)
        return True
    if not path.stat().st_size:
        return False
    try:
        log = open_log(path)
    except Conflict:
        # Never let an unreadable journal silently keep a restorable snapshot.
        write_log(path, None)
        return False
    for key, values in changes.items():
        log[key] = sorted(set(log.get(key, [])) | set(values))
    # Persist before committing deletions. An interrupted write can only
    # over-suppress old material, never restore it without its revocation.
    write_log(path, log)
    return True


def backup(store, target):
    with store.db() as db:
        if Path(target).resolve() == journal(db).resolve():
            raise Conflict("备份文件与删除日志必须分开保存。")
        data = {
            table: [
                list(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")
            ]
            for table in TABLES
        }
        nonce = os.urandom(12)
        ciphertext, tag = personal_tools.cipher(DOMAIN, nonce).encrypt_and_digest(
            json.dumps(data).encode()
        )
        blob = nonce + tag + ciphertext
        with os.fdopen(
            os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
        ) as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        write_log(journal(db), {"digest": hashlib.sha256(blob).hexdigest()})
        return len(data["messages"])


def restore(store, target):
    with store.db() as db:
        if (
            any(
                db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
                for table in (*TABLES, "requests", "devices", "personal_tools", "files")
            )
            or db.execute("SELECT rev FROM x_grant").fetchone()[0]
            or db.execute("SELECT revision FROM introduction").fetchone()[0]
        ):
            raise Conflict("只允许恢复到全新空库。")
        path = journal(db)
        if not path.exists():
            raise Conflict("缺少独立删除日志，拒绝恢复。")
        log = open_log(path)
        blob = Path(target).read_bytes()
        if log.get("digest") != hashlib.sha256(blob).hexdigest():
            raise Conflict("备份已撤销或版本不匹配。")
        data = json.loads(
            personal_tools.cipher(DOMAIN, blob[:12]).decrypt_and_verify(
                blob[28:], blob[12:28]
            )
        )
        for table in TABLES:
            for row in data[table]:
                db.execute(
                    f"INSERT INTO {table} VALUES ({','.join('?' for _ in row)})", row
                )
        continuity.erase(
            db, log.get("messages", []), log.get("claims", []), log.get("review", [])
        )
        db.executemany(
            "DELETE FROM facts WHERE source=?", [(i,) for i in log.get("manual", [])]
        )
        db.executemany(
            "INSERT OR IGNORE INTO x_retired SELECT id FROM messages WHERE id=?",
            [(i,) for i in log.get("retire", [])],
        )
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise Conflict("来源校验失败，恢复已取消。")
        return db.execute("SELECT count(*) FROM messages").fetchone()[0]
