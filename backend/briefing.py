"""Opt-in Feishu delivery to the verified X owner. No inbound hook, no automatic retry."""

import hashlib
import json
import os
import time
from http.client import HTTPSConnection
from pathlib import Path
from uuid import uuid4

from . import exploration, feishu_config, mind


def identity(db):
    cfg = os.environ.get("X_FEISHU_CONFIG")
    if not cfg:
        return
    try:
        path = Path(cfg)
        owner = json.loads(path.with_name("botmux-owner.json").read_text())
        app, secret = feishu_config.credentials(path)
        if (
            app != owner["app"]
            or not owner["user"].startswith("ou_")
            or not owner["tenant"]
        ):
            return
        actor = hashlib.sha256(
            json.dumps([app, owner["tenant"], owner["user"]]).encode()
        ).hexdigest()
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='feishu_owner' AND type='table'"
        ).fetchone():
            return
        if db.execute(
            "SELECT 1 FROM feishu_owner WHERE app=? AND actor=?", (app, actor)
        ).fetchone():
            return actor, app, secret, owner["user"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return


def post(path, data, token=None):
    conn = HTTPSConnection("open.feishu.cn", timeout=8)
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        conn.request("POST", "/open-apis/" + path, json.dumps(data).encode(), headers)
        r = conn.getresponse()
        reply = json.loads(r.read(65536))
        if r.status != 200 or reply.get("code") != 0:
            raise RuntimeError("unconfirmed")
        return reply
    finally:
        conn.close()


def send(identity, batch, text, valid):
    _, app, secret, user = identity
    token = post(
        "auth/v3/tenant_access_token/internal", {"app_id": app, "app_secret": secret}
    )["tenant_access_token"]
    if not token or not valid():
        return "cancelled"
    receipt = post(
        "im/v1/messages?receive_id_type=open_id",
        {
            "receive_id": user,
            "msg_type": "text",
            "content": json.dumps({"text": text}, ensure_ascii=False),
            "uuid": batch,
        },
        token,
    )
    return "sent" if receipt.get("data", {}).get("message_id") else "unknown"


def slot(db, now):
    g = mind.read(db)
    hour = time.gmtime(now + 8 * 3600).tm_hour
    if not exploration.enabled(g) or not 8 <= hour < 22:
        return
    exploration.expire(db, now)
    day = mind.today(now)
    for mode, limit in (("instant", 2), ("digest", 1)):
        if (
            db.execute(
                "SELECT count(*) FROM x_dispatch WHERE day=? AND mode=?", (day, mode)
            ).fetchone()[0]
            >= limit
        ):
            continue
        items = db.execute(
            """SELECT r.id,r.summary,w.recipient,r.source FROM x_reports r JOIN x_watches w ON r.source=w.source
          JOIN x_notes n ON n.id=w.source WHERE r.feedback='' AND delivery=? AND channel=? AND n.state='active'
          AND n.until_ts>? AND r.created>=? AND w.deadline>? ORDER BY r.created,r.id LIMIT ?""",
            (mode, mode, now, now - 86400, now, 1 if mode == "instant" else 6),
        ).fetchall()
        if not items:
            continue
        who = identity(db)
        if not who or not all(item["recipient"] == who[0] for item in items):
            return
        batch = str(uuid4())
        db.execute("INSERT INTO x_dispatch VALUES(?,?,?,'unknown')", (batch, day, mode))
        db.executemany(
            "UPDATE x_reports SET batch=?,delivery='unknown' WHERE id=?",
            [(batch, item["id"]) for item in items],
        )
        # Authorization to remind about a goal does not cover other private sources.
        lines = []
        for item in items:
            shared = db.execute(
                "SELECT 1 FROM x_dependencies WHERE report=? AND source!=?",
                (item["id"], item["source"]),
            ).fetchone()
            lines.append(
                "有跨记录的新线索，请在个人工作台核对。"
                if shared
                else item["summary"][:220]
            )
        text = (
            ("X · 今日简报" if mode == "digest" else "X · 关注更新")
            + "\n"
            + "\n".join(f"{i}. {s}" for i, s in enumerate(lines, 1))
        )
        return batch, text, who, g.rev, len(items)


def step(store, sender=send, clock=time.time):
    with store.db() as db:
        item = slot(db, int(clock()))
    if not item:
        return
    batch, text, who, rev, count = item

    def valid():
        now = int(clock())
        with store.db() as db:
            exploration.expire(db, now)
            g = mind.read(db)
            return (
                exploration.enabled(g)
                and g.rev == rev
                and identity(db) == who
                and 8 <= time.gmtime(now + 8 * 3600).tm_hour < 22
                and db.execute(
                    """SELECT count(*) FROM x_reports r JOIN x_watches w ON r.source=w.source
              JOIN x_notes n ON w.source=n.id WHERE r.batch=? AND r.delivery='unknown' AND r.feedback=''
              AND w.recipient=? AND n.state='active' AND n.until_ts>?""",
                    (batch, who[0], now),
                ).fetchone()[0]
                == count
            )

    try:
        state = sender(who, batch, text, valid) if valid() else "cancelled"
    except Exception:  # noqa: BLE001 - never leak or replay an uncertain delivery
        state = "unknown"
    with store.db() as db:
        db.execute("UPDATE x_dispatch SET state=? WHERE batch=?", (state, batch))
        db.execute("UPDATE x_reports SET delivery=? WHERE batch=?", (state, batch))
