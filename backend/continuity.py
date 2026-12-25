"""Topic continuity and evidence lineage. No model text is stored in the index."""

import json
import re
import time

from .errors import Conflict

SCHEMA = """
CREATE TABLE IF NOT EXISTS x_inputs(
 ticket TEXT REFERENCES requests(id) ON DELETE CASCADE, input TEXT, PRIMARY KEY(ticket,input));
CREATE TABLE IF NOT EXISTS x_uses(
 answer TEXT REFERENCES messages(id) ON DELETE CASCADE, input TEXT, PRIMARY KEY(answer,input));
CREATE INDEX IF NOT EXISTS by_input ON x_uses(input);
CREATE TABLE IF NOT EXISTS x_retired(
 id TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS x_pairs(
 question TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
 answer TEXT UNIQUE REFERENCES messages(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS x_markers(
 source TEXT PRIMARY KEY REFERENCES x_notes(id) ON DELETE CASCADE,kind TEXT);
CREATE TABLE IF NOT EXISTS x_runs(
 ticket TEXT PRIMARY KEY REFERENCES requests(id) ON DELETE CASCADE, epoch INTEGER,steps TEXT DEFAULT '[]');
CREATE TABLE IF NOT EXISTS x_review_needed(
 id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS x_choices(
 topic TEXT, pattern TEXT, decision TEXT, PRIMARY KEY(topic,pattern));
CREATE TABLE IF NOT EXISTS x_migrations(name TEXT PRIMARY KEY);
"""


def migrate(db):
    if db.execute("INSERT OR IGNORE INTO x_migrations VALUES('pairs')").rowcount:
        db.execute("""INSERT OR IGNORE INTO x_pairs SELECT u.id,a.id FROM messages u JOIN messages a
         ON a.seq=u.seq+1 AND a.topic=u.topic WHERE u.role='user' AND a.role='assistant'""")
        # Pre-lineage replies have no precise dependency list. Cover their topic
        # history and explicit cross-topic references conservatively.
        db.execute(
            """INSERT OR IGNORE INTO x_uses SELECT p.answer,p.question FROM x_pairs p"""
        )
        db.execute("""INSERT OR IGNORE INTO x_uses SELECT p.answer,j.value FROM x_pairs p
          JOIN messages m ON m.id=p.question JOIN json_each(m.refs) j""")
        db.execute("""INSERT OR IGNORE INTO x_uses SELECT id,prior FROM
          (SELECT id,lag(id) OVER(PARTITION BY topic ORDER BY seq) prior FROM messages WHERE role='assistant')
          WHERE prior IS NOT NULL""")
        for r in db.execute("SELECT id,text,kind FROM x_notes"):
            index(db, *r)


def index(db, source, text, kind):
    if kind == "引用或假设":
        return
    for pattern, label in [
        ("取消|否决|排除|放弃|不再|不用", "已排除"),
        ("未决|待办|待验证|待确认|下一步|还缺", "未完成"),
        ("决定|采用|确定用|最终选|选定", "决定"),
        ("预算|必须|上限|下限|最多|截止|只能|限制|不能", "限制"),
        ("目标|希望|计划|想要", "目标"),
    ]:
        if re.search(pattern, text):
            kind = label
            break
    if kind not in ("偏好", "记录"):
        db.execute("INSERT OR REPLACE INTO x_markers VALUES(?,?)", (source, kind))


def markers(db, topic):
    return db.execute(
        """SELECT n.id,n.text,k.kind,m.created,m.seq FROM x_markers k JOIN x_notes n ON k.source=n.id
        JOIN messages m ON m.id=k.source WHERE m.topic=? AND n.state NOT IN ('done','stopped','expired')
        ORDER BY m.seq DESC""",
        (topic,),
    )


def tool(db, key, epoch, label):
    # Only generic allowlisted event names, never arguments, model deltas or drafts.
    from .events import TOOLS

    names = {
        *TOOLS.values(),
        "读取个人 Skill",
        "运行沙箱脚本",
        "查看 GitHub 仓库",
        "查阅话题附件",
    }
    name, _, state = label.partition(" · ")
    if name not in names or state not in {"开始", "结束", "未成功"}:
        return
    r = db.execute(
        "SELECT steps FROM x_runs WHERE ticket=? AND epoch=?", (key, epoch)
    ).fetchone()
    if r:
        steps = json.loads(r[0])
        steps.append(label)
        db.execute(
            "UPDATE x_runs SET steps=? WHERE ticket=?", (json.dumps(steps[-32:]), key)
        )


def interrupted(db, topic):
    r = db.execute(
        """SELECT x.steps FROM x_runs x JOIN requests r ON r.id=x.ticket JOIN policy p ON p.epoch=x.epoch
      WHERE r.topic=? AND r.state IN ('discarded','interrupted') AND r.rowid>
      coalesce((SELECT max(rowid) FROM requests WHERE topic=? AND state='done'),0)
      ORDER BY r.rowid DESC LIMIT 1""",
        (topic, topic),
    ).fetchone()
    if r:
        return {
            "状态": "上轮中断，结果未确认。请先核实进度，未经明确指示不要重做操作。",
            "工具事件": json.loads(r[0]),
        }


def expire(db):
    db.execute(
        "UPDATE requests SET state='interrupted' WHERE state='running' AND created<?",
        (int(time.time()) - 150,),
    )
    db.execute(
        "DELETE FROM x_inputs WHERE ticket IN (SELECT id FROM requests WHERE state!='running')"
    )
    db.execute(
        "DELETE FROM x_runs WHERE epoch!=(SELECT epoch FROM policy) OR ticket IN (SELECT id FROM requests WHERE created<?)",
        (int(time.time()) - 7 * 86400,),
    )


def commit(db, key, question, answer, topic):
    db.execute("INSERT INTO x_pairs VALUES(?,?)", (question, answer))
    db.execute("INSERT INTO x_uses VALUES(?,?)", (answer, question))
    db.execute(
        "INSERT OR IGNORE INTO x_uses SELECT ?,input FROM x_inputs WHERE ticket=?",
        (answer, key),
    )
    db.execute("DELETE FROM x_inputs WHERE ticket=?", (key,))
    db.execute(
        "DELETE FROM x_runs WHERE ticket IN (SELECT id FROM requests WHERE topic=? AND state!='running')",
        (topic,),
    )


def downstream(db, inputs):
    if not inputs:
        return set()
    return {
        r[0]
        for r in db.execute(
            """WITH RECURSIVE chain(id) AS
       (SELECT value FROM json_each(?) UNION SELECT u.answer FROM chain JOIN x_uses u ON u.input=chain.id)
       SELECT id FROM chain JOIN messages USING(id) WHERE role='assistant'""",
            (json.dumps(list(inputs)),),
        )
    }


def related(db, seeds):
    # A hand-created association can require review, never automatic rewriting.
    return {
        r[0]
        for r in db.execute(
            """WITH RECURSIVE affected(id) AS
       (SELECT value FROM json_each(?) UNION SELECT c.id FROM x_claims c JOIN affected a ON c.related=a.id
        WHERE c.rowid=(SELECT max(rowid) FROM x_claims WHERE id=c.id))
        SELECT id FROM affected""",
            (json.dumps(list(seeds)),),
        )
    }


def invalidate(db, inputs, hide=()):
    retired = set(hide) | downstream(db, inputs)
    db.executemany(
        "INSERT OR IGNORE INTO x_retired SELECT id FROM messages WHERE id=?",
        [(s,) for s in retired],
    )
    # Retain an audit trail in chat. Remove derived projections and research scopes.
    db.executemany("DELETE FROM x_notes WHERE id=?", [(s,) for s in hide])
    db.execute("UPDATE policy SET epoch=epoch+1")
    db.execute("UPDATE x_grant SET rev=rev+1")
    db.execute("DELETE FROM x_runs")
    return retired


def claim_changed(db, cid, source):
    from . import vault

    affected = related(db, [cid])
    versions = {
        r[0]
        for r in db.execute(
            "SELECT version FROM x_claims WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(list(affected)),),
        )
    }
    db.execute("DELETE FROM x_review_needed WHERE id=?", (cid,))
    db.executemany(
        "INSERT OR IGNORE INTO x_review_needed VALUES(?)",
        [(i,) for i in affected - {cid}],
    )
    retired = invalidate(db, versions | {source}, [source])
    vault.record(db, claims=[cid], retire=retired, review=affected - {cid})


def plan_delete(db, source):
    if not db.execute(
        "SELECT 1 FROM messages WHERE id=? AND role='user'", (source,)
    ).fetchone():
        raise Conflict("原消息已删除，请刷新。")
    ids = {
        r[0] for r in db.execute("SELECT id FROM x_claims WHERE source=?", (source,))
    }
    review = related(db, ids) - ids
    versions = {
        r[0]
        for r in db.execute(
            "SELECT version FROM x_claims WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(list(ids | review)),),
        )
    }
    replies = downstream(db, versions | {source})
    messages = {source} | replies
    payload = json.dumps(sorted(messages))
    files = db.execute(
        "SELECT count(*) FROM files WHERE message IN (SELECT value FROM json_each(?))",
        (payload,),
    ).fetchone()[0]
    return {
        "messages": sorted(messages),
        "claims": sorted(ids),
        "review": sorted(review),
        "files": files,
    }


def erase(db, messages, claims, review):
    ids = json.dumps(list(messages))
    db.execute(
        "DELETE FROM facts WHERE source IN (SELECT value FROM json_each(?))", (ids,)
    )
    db.executemany("DELETE FROM x_claims WHERE id=?", [(i,) for i in claims])
    db.executemany("DELETE FROM x_review_needed WHERE id=?", [(i,) for i in claims])
    db.executemany(
        "INSERT OR IGNORE INTO x_review_needed SELECT id FROM x_claims WHERE id=?",
        [(i,) for i in review],
    )
    db.execute(
        "DELETE FROM messages WHERE id IN (SELECT value FROM json_each(?))", (ids,)
    )
    db.execute(
        "DELETE FROM x_uses WHERE input IN (SELECT value FROM json_each(?))", (ids,)
    )
    db.execute("DELETE FROM x_choices WHERE topic NOT IN (SELECT topic FROM messages)")
    db.execute(
        "DELETE FROM x_web_counts WHERE source IN (SELECT value FROM json_each(?))",
        (ids,),
    )
    db.execute("DELETE FROM x_runs")
    db.execute("UPDATE x_grant SET rev=rev+1")
    db.execute("UPDATE policy SET epoch=epoch+1")


def resumable(db, g):
    if not g.recall or not g.local or g.paused:
        return []
    topics = {}
    for r in db.execute("""SELECT m.topic,m.id FROM x_markers k JOIN x_notes n ON k.source=n.id
        JOIN messages m ON m.id=k.source WHERE n.state NOT IN ('done','stopped','expired') ORDER BY m.seq DESC"""):
        row = topics.setdefault(r["topic"], {"topic": r["topic"], "sources": []})
        if len(row["sources"]) < 10:
            row["sources"].append(r["id"])
    for (
        topic,
    ) in db.execute("""SELECT DISTINCT r.topic FROM x_runs x JOIN requests r ON x.ticket=r.id
        WHERE r.state IN ('discarded','interrupted') ORDER BY r.created DESC"""):
        receipt = interrupted(db, topic)
        if receipt:
            row = topics.setdefault(topic, {"topic": topic, "sources": []})
            row["interruption"] = receipt
    return list(topics.values())
