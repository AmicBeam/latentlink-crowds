"""Durable per-owner memory projection, grants, and private discovery controls."""

import json
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import continuity, recall
from .errors import Conflict

SCHEMA = """
CREATE TABLE IF NOT EXISTS x_grant(
 id INTEGER PRIMARY KEY CHECK(id=1),rev INTEGER NOT NULL,settings TEXT NOT NULL);
INSERT OR IGNORE INTO x_grant VALUES(1,0,'{}');
CREATE TABLE IF NOT EXISTS x_destinations(service TEXT PRIMARY KEY,version TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS x_notes(
 id TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
 text TEXT NOT NULL,kind TEXT NOT NULL,tags TEXT NOT NULL DEFAULT '[]',
 vector BLOB,vec_version TEXT,state TEXT NOT NULL,
 due INTEGER,until_ts INTEGER,interval_sec INTEGER DEFAULT 86400,last_check INTEGER);
CREATE VIRTUAL TABLE IF NOT EXISTS x_fts USING fts5(id UNINDEXED, body,tokenize='trigram');
CREATE TRIGGER IF NOT EXISTS x_unindex AFTER DELETE ON x_notes
BEGIN DELETE FROM x_fts WHERE id=old.id; END;
CREATE TABLE IF NOT EXISTS x_jobs(
 source TEXT REFERENCES x_notes(id) ON DELETE CASCADE,service TEXT,
 due INTEGER NOT NULL,lease TEXT,tries INTEGER DEFAULT 0,version TEXT,
 PRIMARY KEY(source,service));
CREATE TABLE IF NOT EXISTS x_links(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 goal TEXT REFERENCES x_notes(id) ON DELETE CASCADE,
 evidence TEXT REFERENCES x_notes(id) ON DELETE CASCADE,
 reason TEXT NOT NULL,created INTEGER,feedback TEXT DEFAULT '',UNIQUE(goal,evidence));
CREATE TABLE IF NOT EXISTS x_usage(
 day TEXT,service TEXT,calls INTEGER,tokens INTEGER,unknown INTEGER,PRIMARY KEY(day,service));
"""
Level = Literal["节约", "标准", "积极"]
Service = Literal["codex", "light", "embedding"]
LIMITS = {"节约": 3, "标准": 10, "积极": 20}


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    local: bool = False
    discover: bool = False
    codex: bool = False
    future: bool = False
    recall: bool = False
    habits: bool = False
    patterns: bool = False
    options: bool = False
    light: bool = False
    embedding: bool = False
    paused: bool = False
    # Older grants carry only level. Untouched services retain that choice.
    level: Level = "标准"
    levels: dict[Service, Level] = Field(default_factory=dict)

    def level_for(self, service: Service) -> Level:
        return self.levels.get(service, self.level)


class Grant(Settings):
    rev: int = Field(ge=0)


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rev: int = Field(ge=0)
    op: Literal[
        "track",
        "pause",
        "resume",
        "stop",
        "done",
        "forget",
        "dismiss",
        "useful",
        "wrong",
        "less",
        "retry",
        "import",
        "accept",
        "deny",
        "reset",
    ]
    target: str = Field(min_length=1, max_length=64)
    days: int = Field(default=30, ge=1, le=365)


def read(db):
    rev, data = db.execute("SELECT rev,settings FROM x_grant").fetchone()
    return Grant(rev=rev, **json.loads(data))


def reset(db):
    db.execute("DELETE FROM x_choices")
    db.execute("DELETE FROM x_runs")
    db.execute("DELETE FROM x_destinations")
    db.execute("DELETE FROM x_notes")
    db.execute("UPDATE x_grant SET rev=rev+1,settings='{}'")
    # Non-personal, daily counters survive toggles, including clearing the space.


def revise(db):
    db.execute("UPDATE policy SET epoch=epoch+1")


def configure(db, grant, versions):
    old = read(db)
    if old.rev != grant.rev:
        raise Conflict("授权已更新，请刷新。")
    if not grant.local and any(
        (
            grant.light,
            grant.embedding,
            grant.recall,
            grant.discover,
            grant.habits,
            grant.patterns,
            grant.options,
        )
    ):
        raise Conflict("请先启用本地整理。")
    if grant.options and not grant.recall:
        raise Conflict("请先开启话题恢复。")
    if (grant.codex and not grant.discover) or (grant.future and not grant.codex):
        raise Conflict("请先开启本地发现并授权后台 Codex。")
    for service in ("light", "embedding"):
        if (
            getattr(grant, service)
            and not getattr(old, service)
            and service not in versions
        ):
            raise Conflict("该模型尚未配置。")
    revise(db)
    if not grant.local:
        reset(db)
        return
    db.execute(
        "UPDATE x_grant SET rev=rev+1,settings=?",
        (grant.model_dump_json(exclude={"rev"}),),
    )
    if not grant.patterns:
        db.execute("DELETE FROM x_choices WHERE decision='accept'")
    if not grant.codex:
        db.execute("DELETE FROM x_watches")
    if not grant.discover:
        db.execute("DELETE FROM x_links")
        db.execute(
            "UPDATE x_notes SET state='draft',due=NULL,until_ts=NULL WHERE state IN ('active','paused')"
        )
    for service in ("light", "embedding"):
        if not getattr(old, service) and getattr(grant, service):
            db.execute(
                "INSERT OR REPLACE INTO x_destinations VALUES(?,?)",
                (service, versions[service]),
            )
        if getattr(old, service) and not getattr(grant, service):
            db.execute("DELETE FROM x_destinations WHERE service=?", (service,))
            db.execute("DELETE FROM x_jobs WHERE service=?", (service,))
            if service == "light":
                db.execute("UPDATE x_notes SET tags='[]'")
            else:
                db.execute("UPDATE x_notes SET vector=NULL,vec_version=NULL")
            db.execute("DELETE FROM x_links WHERE feedback=''")
            db.execute("UPDATE x_links SET reason='' WHERE feedback!=''")
    if grant.discover and not grant.paused:
        db.execute(
            "UPDATE x_notes SET due=0 WHERE state IN ('active','draft','material')"
        )


def capture(db, source, text, *, confirmed=False, local_only=False):
    grant = read(db)
    if not grant.local or grant.paused:
        return
    kind = "已确认" if confirmed else recall.classify(text)
    state = "draft" if kind == "问题" else "material"
    now = int(time.time())
    inserted = db.execute(
        "INSERT OR IGNORE INTO x_notes(id,text,kind,state,due) VALUES(?,?,?,?,?)",
        (source, text, kind, state, now if kind != "引用或假设" else None),
    )
    if not inserted.rowcount:
        return
    continuity.index(db, source, text, kind)
    db.execute("INSERT INTO x_fts VALUES(?,?)", (source, recall.normalize(text)))
    if state == "material" and kind != "引用或假设":
        db.execute("UPDATE x_notes SET due=? WHERE state IN ('active','draft')", (now,))
    if not local_only and kind != "引用或假设":
        from .exploration import capture as enqueue

        enqueue(db, grant, source, now)
        for service in ("light", "embedding"):
            if getattr(grant, service):
                db.execute(
                    "INSERT INTO x_jobs(source,service,due) VALUES(?,?,?)",
                    (source, service, now),
                )


def change(db, action):
    g = read(db)
    if not g.local or action.rev != g.rev:
        raise Conflict("授权变化，请刷新后再试。")
    op, sid = action.op, action.target
    if op in ("accept", "deny", "reset"):
        topic, _, pattern = sid.partition(":")
        if (
            not g.patterns
            or g.paused
            or not any(
                p["topic"] == topic and p["pattern"] == pattern
                for p in recall.patterns(db, int(time.time()))
            )
        ):
            raise Conflict("习惯依据已失效，请刷新。")
        if op == "accept" and pattern in recall.FORMATS:
            db.execute(
                "DELETE FROM x_choices WHERE topic=? AND pattern IN ('brief','steps','table','list') AND decision='accept'",
                (topic,),
            )
        db.execute(
            "DELETE FROM x_choices WHERE topic=? AND pattern=?", (topic, pattern)
        )
        if op != "reset":
            db.execute("INSERT INTO x_choices VALUES(?,?,?)", (topic, pattern, op))
        revise(db)
        db.execute("UPDATE x_grant SET rev=rev+1")
        return
    if op == "import":
        row = db.execute(
            """SELECT coalesce((SELECT text FROM facts WHERE source=m.id ORDER BY revision DESC LIMIT 1),text),
             EXISTS(SELECT 1 FROM facts WHERE source=m.id) FROM messages m WHERE id=? AND role='user' AND id NOT IN (SELECT id FROM x_retired)""",
            (sid,),
        ).fetchone()
        if not row or g.paused:
            raise Conflict("当前无法整理该来源。")
        capture(db, sid, row[0], confirmed=bool(row[1]), local_only=True)
        return
    if op == "forget":
        db.execute("DELETE FROM x_notes WHERE id=?", (sid,))
        revise(db)
        return
    if op == "retry":
        db.execute(
            "UPDATE x_jobs SET due=0,tries=0,lease=NULL WHERE source=? AND tries>=3 AND lease IS NULL",
            (sid,),
        )
        return
    if not g.discover:
        raise Conflict("本地发现尚未开启。")
    if op in ("dismiss", "useful", "wrong", "less"):
        if not db.execute(
            "UPDATE x_links SET feedback=? WHERE id=? AND feedback=''", (op, sid)
        ).rowcount:
            raise Conflict("线索已处理或失效。")
        return
    row = db.execute("SELECT state,until_ts FROM x_notes WHERE id=?", (sid,)).fetchone()
    before, after = {
        "track": (("draft", "material"), "active"),
        "pause": (("active",), "paused"),
        "resume": (("paused",), "active"),
        "stop": (("draft", "active", "paused"), "stopped"),
        "done": (("draft", "active", "paused"), "done"),
    }[op]
    if not row or row[0] not in before:
        raise Conflict("关注状态已经变化，请刷新。")
    now = int(time.time())
    until = now + action.days * 86400 if op == "track" else row[1]
    if after == "active" and (g.paused or until <= now):
        raise Conflict("后台已暂停或目标已到期。")
    db.execute(
        "UPDATE x_notes SET state=?,due=?,until_ts=?,interval_sec=86400 WHERE id=?",
        (after, now if after == "active" else None, until, sid),
    )
    if row[0] == "material":
        db.execute("DELETE FROM x_links WHERE goal=? OR evidence=?", (sid, sid))
    if after != "active":
        db.execute("DELETE FROM x_links WHERE goal=? AND feedback=''", (sid,))


def today(now):
    return time.strftime("%Y-%m-%d", time.gmtime(now + 8 * 3600))


def spent(db, day, service):
    row = db.execute(
        "SELECT calls FROM x_usage WHERE day=? AND service=?", (day, service)
    ).fetchone()
    return row[0] if row else 0


def snapshot(db, versions, q=""):
    from . import exploration

    grant = read(db)
    notes = []
    links = []
    now = int(time.time())
    if grant.local:
        sql = """SELECT n.id,n.text,n.kind,n.state,n.tags,n.last_check,n.until_ts,n.vec_version,m.created,
               EXISTS(SELECT 1 FROM x_jobs WHERE source=n.id AND tries>=3 AND lease IS NULL) AS failed
               FROM x_notes n JOIN messages m ON m.id=n.id"""
        if q.strip():
            rows = [
                db.execute(sql + " WHERE n.id=?", (r["id"],)).fetchone()
                for r in recall.rank(db, q)
            ]
        else:
            rows = db.execute(sql + " ORDER BY m.seq DESC")
        for r in rows:
            notes.append({**dict(r), "tags": json.loads(r["tags"])})
    if grant.discover:
        links = [
            dict(r)
            for r in db.execute(
                """SELECT l.id,l.goal,l.evidence,l.reason,l.created,g.text AS question,e.text AS material,g.state AS origin,
             a.created AS asked,b.created AS seen FROM x_links l JOIN x_notes g ON l.goal=g.id JOIN x_notes e ON l.evidence=e.id
             JOIN messages a ON a.id=g.id JOIN messages b ON b.id=e.id
             WHERE l.feedback='' AND g.state IN ('draft','active','material') AND (g.until_ts IS NULL OR g.until_ts>?)
             ORDER BY l.created DESC,l.id DESC""",
                (now,),
            )
        ]
    return {
        "grant": grant,
        "daily_limits": LIMITS,
        "web_limit": exploration.WEB_LIMITS[grant.level_for("codex")],
        "resumable": continuity.resumable(db, grant),
        "habits": recall.ordering(db, grant, now),
        "patterns": recall.patterns(db, now)
        if grant.local and grant.patterns and not grant.paused
        else [],
        **exploration.snapshot(db, now),
        "services": versions,
        "mismatch": [
            s
            for s, v in db.execute("SELECT service,version FROM x_destinations")
            if versions.get(s) != v
        ],
        "notes": notes,
        "links": links,
        "pending": db.execute("SELECT COUNT(*) FROM x_jobs").fetchone()[0],
        "usage": [
            dict(r)
            for r in db.execute(
                "SELECT service,calls,tokens,unknown FROM x_usage WHERE day=?",
                (today(now),),
            )
        ],
    }
