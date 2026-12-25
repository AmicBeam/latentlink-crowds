"""Single-owner demo. Persist messages separately from user-confirmed facts."""

import hashlib
import json
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from . import attachments, continuity, exploration, ledger, mind, recall, vault
from .errors import Conflict


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.db() as db:
            db.executescript(
                """
            CREATE TABLE IF NOT EXISTS devices(
                digest TEXT PRIMARY KEY, code TEXT UNIQUE, approved INTEGER, expires INTEGER);
            CREATE TABLE IF NOT EXISTS messages(
                seq INTEGER PRIMARY KEY, id TEXT UNIQUE, topic TEXT, role TEXT,
                text TEXT, refs TEXT, created INTEGER);
            CREATE INDEX IF NOT EXISTS by_topic ON messages(topic,seq);
            CREATE TABLE IF NOT EXISTS activities(
                message TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
                steps TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS facts(
                id TEXT, revision INTEGER, source TEXT REFERENCES messages(id),
                text TEXT, created INTEGER, PRIMARY KEY(id,revision));
            CREATE TABLE IF NOT EXISTS requests(
                id TEXT PRIMARY KEY, topic TEXT, state TEXT, created INTEGER, device TEXT);
            CREATE TABLE IF NOT EXISTS introduction(
                id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER, state TEXT, data TEXT);
            INSERT OR IGNORE INTO introduction VALUES(1,0,'new',NULL);
            CREATE TABLE IF NOT EXISTS personal_tools(
                name TEXT PRIMARY KEY, kind TEXT NOT NULL, content TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS policy(epoch INTEGER NOT NULL);
            INSERT INTO policy SELECT 1 WHERE NOT EXISTS (SELECT 1 FROM policy);
            """
                + attachments.SCHEMA
                + mind.SCHEMA
                + exploration.SCHEMA
                + ledger.SCHEMA
                + continuity.SCHEMA
            )
            db.execute("BEGIN IMMEDIATE")
            continuity.migrate(db)

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA secure_delete = ON")
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        finally:
            connection.close()

    def pair(self):
        token = secrets.token_urlsafe(32)
        code = secrets.token_hex(5).upper()
        with self.db() as db:
            db.execute("DELETE FROM devices WHERE expires<=?", (time.time(),))
            if (
                db.execute("SELECT count(*) FROM devices WHERE approved=0").fetchone()[
                    0
                ]
                >= 100
            ):
                raise Conflict("待确认设备过多，请稍后再试")
            db.execute(
                "INSERT INTO devices VALUES (?,?,0,?)",
                (digest(token), code, int(time.time()) + 600),
            )
        return token, code

    def approve(self, code):
        with self.db() as db:
            self.approve_in(db, code)

    @staticmethod
    def approve_in(db, code):
        now = int(time.time())
        row = db.execute(
            "UPDATE devices SET approved=1,code=NULL,expires=? "
            "WHERE approved=0 AND code=? AND expires>?",
            (now + 7 * 86400, code.upper(), now),
        )
        if row.rowcount != 1:
            raise Conflict("设备编号不存在或已失效")

    @staticmethod
    def authenticated(db, device):
        return bool(
            db.execute(
                "SELECT 1 FROM devices WHERE digest=? AND approved=1 AND expires>?",
                (device, time.time()),
            ).fetchone()
        )

    def authorized(self, device):
        with self.db() as db:
            return self.authenticated(db, device)

    def logout(self, device):
        with self.db() as db:
            db.execute("DELETE FROM devices WHERE digest=?", (device,))

    def read(self):
        with self.db() as db:
            ledger.refresh(db)
            activity = {
                row[0]: json.loads(row[1])
                for row in db.execute("SELECT message,steps FROM activities")
            }
            continuity.expire(db)
            retired = {r[0] for r in db.execute("SELECT id FROM x_retired")}
            linked = attachments.entries(db)
            entries = [
                {
                    **dict(r),
                    **({"retired": True} if r["id"] in retired else {}),
                    **({"files": linked[r["id"]]} if r["id"] in linked else {}),
                    "refs": json.loads(r["refs"]),
                    **({"activity": activity[r["id"]]} if r["id"] in activity else {}),
                }
                for r in db.execute("SELECT * FROM messages ORDER BY seq")
            ]
            facts = [
                dict(r)
                for r in db.execute("SELECT * FROM facts ORDER BY created,revision")
            ]
            result = {"entries": entries, "facts": facts}
            g = mind.read(db)
            if g.recall and g.local and not g.paused:
                result["resumable"] = continuity.resumable(db, g)
            if (g.habits or g.patterns) and g.local and not g.paused:
                result["habits"] = recall.ordering(db, g, int(time.time()))
            if db.execute("SELECT 1 FROM x_claims").fetchone():
                result["claims"] = ledger.view(db)
            return result

    def remember(self, source, text, revision):
        with self.db() as db:
            if not db.execute(
                "SELECT id FROM messages WHERE id=? AND role='user'", (source,)
            ).fetchone():
                raise Conflict("只能根据自己的消息确认记忆")
            current = db.execute(
                "SELECT coalesce(max(revision),0) FROM facts WHERE id=?", (source,)
            ).fetchone()[0]
            if current != revision:
                raise Conflict("另一端已更正，请刷新后再试")
            db.execute(
                "INSERT INTO facts VALUES (?,?,?,?,?)",
                (source, current + 1, source, text, int(time.time())),
            )
            indexed = db.execute(
                "SELECT 1 FROM x_notes WHERE id=?", (source,)
            ).fetchone()
            if (
                current
                or text
                != db.execute(
                    "SELECT text FROM messages WHERE id=?", (source,)
                ).fetchone()[0]
            ):
                claims = {
                    r[0]
                    for r in db.execute(
                        "SELECT id FROM x_claims WHERE source=?", (source,)
                    )
                }
                review = continuity.related(db, claims)
                db.executemany(
                    "INSERT OR IGNORE INTO x_review_needed VALUES(?)",
                    [(i,) for i in review],
                )
                retired = continuity.invalidate(db, [source], [source])
                vault.record(db, retire=retired, manual=[source], review=review)
            else:
                db.execute("UPDATE policy SET epoch=epoch+1")
                db.execute("DELETE FROM x_notes WHERE id=?", (source,))
            if indexed:
                mind.capture(db, source, text, confirmed=True, local_only=True)

    def clear(self):
        with self.db() as db:
            db.execute("UPDATE policy SET epoch=epoch+1")
            db.execute(
                "UPDATE introduction SET revision=revision+1,state='new',data=NULL"
            )
            vault.record(db, clear=True)
            db.execute("DELETE FROM x_review_needed")
            mind.reset(db)
            for table in ("files", "facts", "messages", "requests", "personal_tools"):
                db.execute("DELETE FROM " + table)

    @staticmethod
    def context(
        db,
        question,
        refs,
        facts,
        selection=None,
        media=None,
        device=None,
        *,
        new_topic=False,
        inputs=None,
    ):
        ledger.refresh(db)
        if inputs is None:
            inputs = set()
        inputs.update(refs)
        inputs.update(facts)
        refs = list(dict.fromkeys(refs))
        rows = [
            db.execute(
                "SELECT * FROM messages WHERE id=? AND (role='user' OR id NOT IN (SELECT id FROM x_retired))",
                (ref,),
            ).fetchone()
            for ref in refs
        ]
        if None in rows:
            raise Conflict("原消息已不可用，请重新选择")
        topics = {r["topic"] for r in rows}
        topic = next(iter(topics)) if len(topics) == 1 else None
        if new_topic and refs:
            raise Conflict("新话题不能同时接续引用，请选择一种方式")
        grants = mind.read(db)
        recover = grants.local and grants.recall and not grants.paused
        pick = None
        if not refs and not new_topic:
            # Both clients resolve the same last committed turn, even after restart.
            last = (
                db.execute(
                    """SELECT topic FROM requests WHERE state='done' AND EXISTS(SELECT 1 FROM messages m WHERE m.topic=requests.topic)
                   ORDER BY rowid DESC LIMIT 1"""
                ).fetchone()
                or db.execute(
                    "SELECT topic FROM messages ORDER BY seq DESC LIMIT 1"
                ).fetchone()
            )
            topic = last["topic"] if last else None
            if recover:
                if grants.options:
                    pick = recall.option(db, question, inputs=inputs)
                topic = pick[0] if pick else recall.resume(db, question, topic)
        # A cross-topic comparison only gets the selected texts.
        history = []
        if topic:
            recent = db.execute(
                "SELECT * FROM messages WHERE topic=? AND id NOT IN (SELECT id FROM x_retired) ORDER BY seq DESC LIMIT 8",
                (topic,),
            ).fetchall()
            inputs.update(r["id"] for r in recent)
            history = [
                {"role": r["role"], "text": r["text"]}
                for r in reversed(recent)
                if r["id"] not in refs
            ]
        current = []
        for fid in dict.fromkeys(facts):
            fact = db.execute(
                "SELECT * FROM facts WHERE id=? ORDER BY revision DESC LIMIT 1", (fid,)
            ).fetchone()
            current.append(fact["text"] if fact else ledger.selected(db, fid))
            if not fact:
                inputs.add(
                    db.execute(
                        "SELECT source FROM x_claims WHERE version=?", (fid,)
                    ).fetchone()[0]
                )
        payload = {
            "近期对话": history,
            "明确引用": [{"role": r["role"], "text": r["text"]} for r in rows],
            "已确认的当前记忆": current,
            "当前问题": question,
        }
        if grants.patterns and grants.local and not grants.paused and topic:
            style = recall.old_format(db, question, topic, inputs)
            if style:
                payload["本人在这个话题确认的格式"] = style
        if pick:
            payload["曾列出的候选方案，未经本人确认"] = pick[1]
        if recover and topic:
            interruption = continuity.interrupted(db, topic)
            if interruption:
                payload["上轮执行回执"] = interruption
            evidence = recall.checkpoint(
                db,
                topic,
                question,
                set(refs + facts) | {r["id"] for r in recent},
                inputs=inputs,
            )
            if evidence:
                payload["同话题早期记录"] = evidence
        if selection:
            from .profile import selected

            payload["本轮个人资料"] = selected(db, **selection)
            if selection["background"]:
                inputs.add("profile:" + str(selection["revision"]))
        raw = json.dumps(payload, ensure_ascii=False)
        if len(raw) > 32000 and payload.pop("同话题早期记录", None):
            raw = json.dumps(payload, ensure_ascii=False)
        # Drop the oldest history first, never the user's explicit selections.
        while len(raw) > 32000 and history:
            history.pop(0)
            raw = json.dumps(payload, ensure_ascii=False)
        if len(raw) > 32000:
            raise Conflict("上下文过长，请减少引用或另起问题")
        if media:
            if media["files"]:
                payload["附件"] = attachments.preview(db, device, media["files"])
            if media["output"]:
                payload["交付格式"] = media["output"]
            raw = json.dumps([payload, media["temporary"]], ensure_ascii=False)
        epoch = db.execute("SELECT epoch FROM policy").fetchone()[0]
        return topic, payload, digest(json.dumps([epoch, topic, new_topic, raw])), epoch

    def preview(
        self,
        question,
        refs,
        facts,
        selection=None,
        media=None,
        device=None,
        *,
        new_topic=False,
    ):
        with self.db() as db:
            _, payload, version, _ = self.context(
                db, question, refs, facts, selection, media, device, new_topic=new_topic
            )
            return {"payload": payload, "version": version}

    def start(
        self,
        device,
        key,
        question,
        refs,
        facts,
        version,
        selection=None,
        media=None,
        *,
        new_topic=False,
        tools=False,
        ephemeral=False,
    ):
        with self.db() as db:
            if not self.authenticated(db, device):
                raise Conflict("请重新绑定设备")
            inputs = set()
            continuity.expire(db)
            topic, payload, current, epoch = self.context(
                db,
                question,
                refs,
                facts,
                selection,
                media,
                device,
                new_topic=new_topic,
                inputs=inputs,
            )
            # Direct sends resolve the selected context once in this transaction.
            # Older clients may pin a revision returned by /api/preview.
            if version is not None and current != version:
                raise Conflict("上下文发生变化，请刷新后重新发送")
            now = int(time.time())
            if db.execute("SELECT 1 FROM requests WHERE id=?", (key,)).fetchone():
                raise Conflict("这次请求已经提交，请刷新查看结果")
            if (
                not refs
                and not new_topic
                and db.execute(
                    "SELECT 1 FROM requests WHERE state='running'"
                ).fetchone()
            ):
                raise Conflict("主会话正在回答，请等回复完成后再发，或另起新话题")
            if (
                topic
                and db.execute(
                    "SELECT 1 FROM requests WHERE topic=? AND state='running'", (topic,)
                ).fetchone()
            ):
                raise Conflict("这个话题正在回答中")
            if (
                db.execute(
                    "SELECT count(*) FROM requests WHERE state='running'"
                ).fetchone()[0]
                >= 2
            ):
                raise Conflict("有两个回答正在生成，请稍后再试")
            topic = topic or str(uuid.uuid4())
            db.execute(
                "INSERT INTO requests VALUES (?,?,'running',?,?)",
                (key, topic, now, device),
            )
            attachments.claim(db, payload, key)
            if tools:
                from .workspace import prepare

                payload["_workspace"] = prepare(
                    db,
                    topic,
                    key,
                    refs,
                    payload,
                    bool(media and media["temporary"]),
                    inputs=inputs,
                )
            if not ephemeral:
                db.executemany(
                    "INSERT INTO x_inputs VALUES(?,?)", [(key, i) for i in inputs]
                )
                g = mind.read(db)
                if (
                    g.local
                    and g.recall
                    and not g.paused
                    and not (media and media["temporary"])
                ):
                    db.execute(
                        "INSERT INTO x_runs(ticket,epoch) VALUES(?,?)", (key, epoch)
                    )
            return topic, payload, epoch

    def active(self, device, key, epoch, *, state="running"):
        with self.db() as db:
            return self.authenticated(db, device) and bool(
                db.execute(
                    "SELECT 1 FROM requests,policy WHERE id=? AND device=? AND state=? AND epoch=?",
                    (key, device, state, epoch),
                ).fetchone()
            )

    def finish(
        self,
        device,
        key,
        topic,
        epoch,
        question,
        refs,
        answer,
        activity=None,
        temporary=False,
        outputs=(),
    ):
        with self.db() as db:
            ledger.refresh(db)
            current = db.execute("SELECT epoch FROM policy").fetchone()[0]
            valid = bool(answer) and epoch == current and self.authenticated(db, device)
            change = db.execute(
                "UPDATE requests SET state=? WHERE id=? AND topic=? AND device=? "
                "AND state='running'",
                ("done" if valid else "discarded", key, topic, device),
            )
            if change.rowcount != 1 or not valid:
                db.execute("DELETE FROM x_inputs WHERE ticket=?", (key,))
                db.execute("DELETE FROM files WHERE ticket=?", (key,))
                return False
            for role, text, links in [
                ("user", question, refs),
                ("assistant", answer, []),
            ]:
                message = str(uuid.uuid4())
                db.execute(
                    "INSERT INTO messages(id,topic,role,text,refs,created) VALUES(?,?,?,?,?,?)",
                    (
                        message,
                        topic,
                        role,
                        text,
                        json.dumps(links),
                        int(time.time()),
                    ),
                )
                if role == "user":
                    asked = message
                    attachments.commit(db, key, message, temporary, [])
                    if not temporary:
                        mind.capture(db, message, text)
                elif outputs:
                    attachments.commit(db, key, message, False, outputs)
                if activity and role == "assistant":
                    db.execute(
                        "INSERT INTO activities VALUES (?,?)",
                        (message, json.dumps(activity)),
                    )
            continuity.commit(db, key, asked, message, topic)
            return True


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()
