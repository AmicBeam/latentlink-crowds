"""Explicit personal claims. Two clocks, immutable revisions and opt-in edges."""

import json
import time
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from . import continuity
from .errors import Conflict
from .recall import normalize

SCHEMA = """
CREATE TABLE IF NOT EXISTS x_claims(
 id TEXT NOT NULL, version TEXT PRIMARY KEY, source TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
 subject TEXT, property TEXT, value TEXT, scope TEXT, since INTEGER, until_time INTEGER,
 known INTEGER NOT NULL, operation TEXT NOT NULL, related TEXT);
CREATE INDEX IF NOT EXISTS claim_id ON x_claims(id,known);
CREATE INDEX IF NOT EXISTS claim_version ON x_claims(known);
"""


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    op: Literal["add", "correct", "change", "delete"]
    version: str = Field(default="", max_length=36)
    source: str = Field(default="", max_length=36)
    subject: str = Field(default="", max_length=80)
    property: str = Field(default="", max_length=80)
    value: str = Field(default="", max_length=500)
    scope: str = Field(default="", max_length=120)
    since: int | None = None
    until_time: int | None = None
    related: str = Field(default="", max_length=36)


def view(db, at=None, known=None):
    now = int(time.time() * 1000)
    at = now if at is None else at
    known = now if known is None else known
    rows = [
        dict(r)
        for r in db.execute(
            """WITH latest AS (
        SELECT *,row_number() OVER (PARTITION BY id ORDER BY known DESC,rowid DESC) AS pos
        FROM x_claims WHERE known<=?)
        SELECT * FROM latest WHERE pos=1 AND (since IS NULL OR since<=?) AND
        (until_time IS NULL OR until_time>?) ORDER BY known DESC""",
            (known, at, at),
        )
    ]
    review = {r[0] for r in db.execute("SELECT id FROM x_review_needed")}
    groups = {}
    for r in rows:
        r.pop("pos")
        r["review"] = r["id"] in review
        key = tuple(normalize(r[k]) for k in ("subject", "property", "scope"))
        groups.setdefault(key, set()).add(normalize(r["value"]))
    for r in rows:
        r["disputed"] = (
            len(
                groups[tuple(normalize(r[k]) for k in ("subject", "property", "scope"))]
            )
            > 1
        )
    return rows


def history(db):
    return [
        dict(r)
        for r in db.execute("SELECT * FROM x_claims ORDER BY known DESC,rowid DESC")
    ]


def change(db, b, now=None):
    now = int(time.time() * 1000) if now is None else now
    previous = None
    if b.op != "add":
        previous = db.execute(
            """SELECT * FROM x_claims WHERE id=(SELECT id FROM x_claims WHERE version=?)
            ORDER BY known DESC,rowid DESC LIMIT 1""",
            (b.version,),
        ).fetchone()
        if not previous or previous["version"] != b.version:
            raise Conflict("记录已更新，请刷新后再试。")
    if b.op == "delete":
        continuity.claim_changed(db, previous["id"], previous["source"])
        db.execute("DELETE FROM x_claims WHERE id=?", (previous["id"],))
        db.execute("UPDATE policy SET epoch=epoch+1")
        return
    if not (
        b.subject
        and b.property
        and b.value
        and db.execute(
            "SELECT 1 FROM messages WHERE id=? AND role='user'", (b.source,)
        ).fetchone()
    ):
        raise Conflict("请选择自己的原话并填写主体、属性和内容。")
    if b.since is not None and b.until_time is not None and b.since >= b.until_time:
        raise Conflict("结束时间须晚于生效时间。")
    if (
        b.related
        and not db.execute("SELECT 1 FROM x_claims WHERE id=?", (b.related,)).fetchone()
    ):
        raise Conflict("关联记录已经失效。")

    def insert(
        cid, source, subject, prop, value, scope, since, until, operation, related
    ):
        db.execute(
            "INSERT INTO x_claims VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                cid,
                str(uuid4()),
                source,
                subject,
                prop,
                value,
                scope,
                since,
                until,
                now,
                operation,
                related,
            ),
        )

    cid = str(uuid4())
    if previous:
        if b.op == "change":
            if (
                b.since is None
                or (previous["since"] is not None and b.since <= previous["since"])
                or (
                    previous["until_time"] is not None
                    and b.since >= previous["until_time"]
                )
                or any(
                    previous[k] != getattr(b, k)
                    for k in ("subject", "property", "scope")
                )
            ):
                raise Conflict(
                    "实际变化须指定原有效期内的变更时间，并保持主体、属性和条件一致。"
                )
            insert(
                previous["id"],
                previous["source"],
                previous["subject"],
                previous["property"],
                previous["value"],
                previous["scope"],
                previous["since"],
                b.since,
                "close",
                previous["related"],
            )
        else:
            cid = previous["id"]
            if b.related == cid:
                raise Conflict("不能关联自己。")
    elif db.execute(
        """SELECT 1 FROM x_claims c WHERE source=? AND subject=? AND property=? AND value=? AND scope=? AND since IS ?
        AND until_time IS ? AND related=? AND rowid=(SELECT max(rowid) FROM x_claims WHERE id=c.id)""",
        (
            b.source,
            b.subject,
            b.property,
            b.value,
            b.scope,
            b.since,
            b.until_time,
            b.related,
        ),
    ).fetchone():
        return
    if previous:
        continuity.claim_changed(db, previous["id"], previous["source"])
    insert(
        cid,
        b.source,
        b.subject,
        b.property,
        b.value,
        b.scope,
        b.since,
        b.until_time,
        b.op,
        b.related,
    )
    db.execute("UPDATE policy SET epoch=epoch+1")


def refresh(db):
    """Recheck time-sensitive and newly disputed inputs before reuse or commit."""
    uses = {
        r[0]
        for r in db.execute("""SELECT c.version FROM x_claims c JOIN x_uses u ON c.version=u.input
       WHERE u.answer NOT IN (SELECT id FROM x_retired) UNION SELECT c.version FROM x_claims c
       JOIN x_inputs i ON c.version=i.input JOIN requests r ON i.ticket=r.id WHERE r.state='running'""")
    }
    if not uses:
        return
    invalid = uses - {
        r["version"] for r in view(db) if not r["disputed"] and not r["review"]
    }
    if invalid:
        retired = continuity.invalidate(db, invalid)
        db.execute(
            "DELETE FROM x_inputs WHERE input IN (SELECT value FROM json_each(?))",
            (json.dumps(list(invalid)),),
        )
        if retired:
            from . import vault

            vault.record(db, retire=retired)


def selected(db, version):
    r = db.execute("SELECT id FROM x_claims WHERE version=?", (version,)).fetchone()
    if not r:
        raise Conflict("记忆已失效，请刷新")
    current = next((x for x in view(db) if x["version"] == version), None)
    if not current:
        raise Conflict("记忆已订正或不再适用，请刷新后重新选择。")
    if current["review"]:
        raise Conflict("关联依据已变化，请先复核这项事实。")
    if current["disputed"]:
        raise Conflict("该条件下有不同说法，请先核对依据。")
    return {
        "主体": current["subject"],
        "属性": current["property"],
        "内容": current["value"],
        "适用条件": current["scope"],
        "开始时间毫秒": current["since"],
        "结束时间毫秒": current["until_time"],
    }
