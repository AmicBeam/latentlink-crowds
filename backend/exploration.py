"""Owner-authorized background Codex. No implicit history, authority or side effects."""

import hashlib
import json
import time
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from . import mind, observer
from .errors import Conflict

WEB_LIMITS = {"节约": 1, "标准": 3, "积极": 6}

SCHEMA = """
CREATE TABLE IF NOT EXISTS x_watches(
 source TEXT PRIMARY KEY REFERENCES x_notes(id) ON DELETE CASCADE,
 topic TEXT NOT NULL DEFAULT '',domain TEXT NOT NULL DEFAULT '',channel TEXT NOT NULL DEFAULT 'inbox',
 recipient TEXT NOT NULL DEFAULT '',deadline INTEGER NOT NULL,
 stage TEXT DEFAULT 'plan', due INTEGER NOT NULL,lease TEXT,lease_end INTEGER,
 receipt TEXT,status TEXT DEFAULT '等待探索',last INTEGER,events INTEGER DEFAULT 0,
 empty INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS watch_due ON x_watches(due);
CREATE TABLE IF NOT EXISTS x_reports(
 id INTEGER PRIMARY KEY AUTOINCREMENT,source TEXT REFERENCES x_watches(source) ON DELETE CASCADE,
 signature TEXT NOT NULL,action TEXT NOT NULL,summary TEXT NOT NULL,basis TEXT NOT NULL,
 next_step TEXT NOT NULL,url TEXT,created INTEGER,feedback TEXT NOT NULL DEFAULT '',
 delivery TEXT NOT NULL, batch TEXT, UNIQUE(source,signature));
CREATE TABLE IF NOT EXISTS x_questions(
 report INTEGER PRIMARY KEY REFERENCES x_reports(id) ON DELETE CASCADE,
 approved INTEGER NOT NULL,due INTEGER NOT NULL,status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS x_reviews(
 source TEXT REFERENCES x_watches(source) ON DELETE CASCADE,
 question INTEGER REFERENCES x_questions(report) ON DELETE CASCADE,
 stage TEXT, created INTEGER, status TEXT, tokens INTEGER);
CREATE TABLE IF NOT EXISTS x_answers(
 answer INTEGER PRIMARY KEY REFERENCES x_reports(id) ON DELETE CASCADE,
 question INTEGER REFERENCES x_questions(report) ON DELETE CASCADE);
CREATE TRIGGER IF NOT EXISTS drop_question BEFORE DELETE ON x_questions BEGIN
 DELETE FROM x_reports WHERE id IN (SELECT answer FROM x_answers WHERE question=old.report);
END;
CREATE TABLE IF NOT EXISTS x_dependencies(
 report INTEGER REFERENCES x_reports(id) ON DELETE CASCADE,
 source TEXT REFERENCES x_watches(source) ON DELETE CASCADE,
 cited INTEGER NOT NULL,PRIMARY KEY(report,source));
CREATE TABLE IF NOT EXISTS x_web_counts(day TEXT,source TEXT,tasks INTEGER,actions INTEGER,PRIMARY KEY(day,source));
CREATE TABLE IF NOT EXISTS x_dispatch(
 batch TEXT PRIMARY KEY,day TEXT,mode TEXT,state TEXT);
CREATE TRIGGER IF NOT EXISTS drop_watch BEFORE DELETE ON x_watches BEGIN
 DELETE FROM x_reports WHERE id IN (SELECT report FROM x_dependencies WHERE source=old.source);
 UPDATE x_watches SET stage='plan',receipt=NULL,lease=NULL,lease_end=NULL,status='范围变化，等待复查'
 WHERE source!=old.source AND (lease IS NOT NULL OR stage!='plan');
END;
CREATE TRIGGER IF NOT EXISTS suspend_research BEFORE UPDATE OF state ON x_notes
WHEN old.state!=new.state AND new.state IN ('paused','stopped','expired','done') BEGIN
 DELETE FROM x_watches WHERE source=old.id;
END;
"""


class Control(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    rev: int = Field(ge=0)
    question: str = Field(default="", max_length=420)
    op: Literal[
        "approve",
        "decline",
        "stop",
        "allow",
        "remove",
        "now",
        "dismiss",
        "useful",
        "wrong",
        "less",
    ]
    target: str = Field(min_length=1, max_length=64)
    topic: str = Field(default="", max_length=180)
    domain: str = Field(default="", max_length=180)
    channel: Literal["inbox", "instant", "digest"] = "inbox"


def enabled(grant):
    return grant.local and grant.discover and grant.codex and not grant.paused


def capture(db, grant, sid, now):
    if enabled(grant) and grant.future:
        db.execute(
            "INSERT INTO x_watches(source,due,deadline,events) VALUES(?,?,?,1)",
            (sid, now + 90, now + 30 * 86400),
        )
        # Batch arrivals. An event never pushes an earlier wake into the future.
        db.execute(
            """UPDATE x_watches SET events=1,due=min(due,?) WHERE stage='plan' AND source IN
            (SELECT id FROM x_notes WHERE state='active')""",
            (now + 90,),
        )


def change(db, body, recipient="", now=None):
    now = now or int(time.time())
    g = mind.read(db)
    if g.rev != body.rev or not g.codex:
        raise Conflict("后台授权已变化，请刷新。")
    sid = body.target
    if body.op in ("approve", "decline", "stop"):
        r = db.execute(
            """SELECT r.summary, q.approved FROM x_reports r LEFT JOIN x_questions q ON q.report=r.id
         WHERE r.id=? AND r.action='agenda' AND r.feedback='' AND NOT EXISTS
         (SELECT 1 FROM x_dependencies d JOIN x_watches w ON w.source=d.source WHERE d.report=r.id AND w.deadline<=?)""",
            (sid, now),
        ).fetchone()
        if not r or (body.op == "stop") != (r["approved"] is not None):
            raise Conflict("该问题已处理或授权已变化。")
        if body.op == "approve":
            if (
                not enabled(g)
                or not body.question
                or body.question != r["summary"].strip()
            ):
                raise Conflict("请重新确认问题与后台授权。")
            db.execute(
                "INSERT INTO x_questions VALUES(?,?,?,?)", (sid, now, now, "等待研究")
            )
        else:
            db.execute("UPDATE x_reports SET feedback=? WHERE id=?", (body.op, sid))
            db.execute("DELETE FROM x_questions WHERE report=?", (sid,))
        db.execute("UPDATE x_grant SET rev=rev+1")
        return
    if body.op in ("dismiss", "useful", "wrong", "less"):
        if not db.execute(
            """UPDATE x_reports SET feedback=?,delivery=CASE WHEN delivery IN ('instant','digest') THEN 'inbox' ELSE delivery END
                             WHERE id=? AND feedback='' AND action!='agenda'""",
            (body.op, sid),
        ).rowcount:
            raise Conflict("这条发现已处理。")
        if body.op == "less":
            scheduled = db.execute(
                "UPDATE x_questions SET due=max(due,?) WHERE report=(SELECT question FROM x_answers WHERE answer=?)",
                (now + 72 * 3600, sid),
            )
            if not scheduled.rowcount:
                db.execute(
                    "UPDATE x_watches SET due=max(due,?) WHERE source=(SELECT source FROM x_reports WHERE id=?) AND stage='plan'",
                    (now + 72 * 3600, sid),
                )
        return
    if body.op == "remove":
        db.execute("DELETE FROM x_watches WHERE source=?", (sid,))
    else:
        row = db.execute(
            "SELECT state,until_ts,kind FROM x_notes WHERE id=?", (sid,)
        ).fetchone()
        if (
            not enabled(g)
            or not row
            or row["kind"] == "引用或假设"
            or row["state"] not in ("active", "material", "draft")
        ):
            raise Conflict("请检查记录和后台权限。")
        deadline = min(now + 30 * 86400, row["until_ts"] or now + 30 * 86400)
        if deadline <= now:
            raise Conflict("关注已过期。")
        if body.op == "now":
            if not db.execute(
                "UPDATE x_watches SET due=?,events=1 WHERE source=? AND lease IS NULL AND deadline>?",
                (now, sid, now),
            ).rowcount:
                raise Conflict("当前记录尚未授权或正在执行。")
            return
        domain = body.domain.lower()
        if bool(domain) != bool(body.topic) or (
            domain and not observer.domain_valid(domain)
        ):
            raise Conflict("请同时填写公开主题和一个来源域名，例如 docs.python.org。")
        if (domain or body.channel != "inbox") and row["state"] != "active":
            raise Conflict("外查和提醒只对已关注的目标开放。")
        if body.channel != "inbox" and not recipient:
            raise Conflict("未能核实当前飞书私聊绑定。")
        db.execute("DELETE FROM x_watches WHERE source=?", (sid,))
        db.execute(
            """INSERT INTO x_watches(source,topic,domain,channel,recipient,due,deadline,events)
            VALUES(?,?,?,?,?,?,?,1)""",
            (
                sid,
                body.topic,
                domain,
                body.channel,
                recipient if body.channel != "inbox" else "",
                now,
                deadline,
            ),
        )
    db.execute("UPDATE x_grant SET rev=rev+1")


def snapshot(db, now):
    watches = [
        dict(r)
        for r in db.execute(
            """SELECT source,topic,domain,channel,deadline,stage,due,status,last,lease IS NOT NULL AS running
      FROM x_watches WHERE deadline>? ORDER BY due""",
            (now,),
        )
    ]
    reports = []
    for r in db.execute(
        """SELECT id,source,summary,basis,action,next_step,url,created,delivery FROM x_reports
       WHERE feedback='' AND NOT EXISTS(SELECT 1 FROM x_dependencies d JOIN x_watches w ON d.source=w.source
       WHERE d.report=x_reports.id AND deadline<=?) ORDER BY created DESC""",
        (now,),
    ):
        citations = [
            dict(s)
            for s in db.execute(
                """SELECT n.id,n.text,m.created FROM x_dependencies d JOIN x_notes n ON n.id=d.source
        JOIN messages m ON m.id=n.id WHERE report=? AND cited=1""",
                (r["id"],),
            )
        ]
        q = db.execute(
            "SELECT approved,due,status FROM x_questions WHERE report=?", (r["id"],)
        ).fetchone()
        deadline = db.execute(
            "SELECT min(w.deadline) FROM x_dependencies d JOIN x_watches w ON w.source=d.source WHERE d.report=?",
            (r["id"],),
        ).fetchone()[0]
        reports.append(
            {
                **dict(r),
                "references": citations,
                "research": dict(q) if q else None,
                "deadline": deadline,
            }
        )
    return {
        "watches": watches,
        "reports": reports,
        "activity": [
            dict(r)
            for r in db.execute(
                """SELECT a.source,r.summary as question,a.stage,a.created,a.status,a.tokens FROM x_reviews a
              LEFT JOIN x_reports r ON r.id=a.question JOIN x_watches w ON w.source=a.source
              WHERE w.deadline>? AND (a.question IS NULL OR NOT EXISTS(SELECT 1 FROM x_dependencies d JOIN x_watches b ON d.source=b.source
                 WHERE d.report=a.question AND b.deadline<=?)) ORDER BY a.rowid DESC LIMIT 50""",
                (now, now),
            )
        ],
        "web_actions": db.execute(
            "SELECT coalesce(sum(actions),0) FROM x_web_counts WHERE day=?",
            (mind.today(now),),
        ).fetchone()[0],
    }


def expire(db, now):
    db.execute("DELETE FROM x_watches WHERE deadline<=?", (now,))
    db.execute(
        """UPDATE x_questions SET status='执行中断，等待复查' WHERE status='研究中'
        AND report IN (SELECT r.id FROM x_reports r JOIN x_watches w ON r.source=w.source WHERE w.lease IS NULL OR w.lease_end<=?)""",
        (now,),
    )
    db.execute("DELETE FROM x_web_counts WHERE day<?", (mind.today(now),))
    db.execute(
        "UPDATE x_reports SET delivery='inbox' WHERE delivery IN ('instant','digest') AND created<?",
        (now - 86400,),
    )
    db.execute(
        """UPDATE x_watches SET lease=NULL,lease_end=NULL,status='执行中断，稍后重新评估',stage='plan',
        due=?,receipt=NULL WHERE lease_end<=?""",
        (now + 86400, now),
    )


def reserve(db, now):
    expire(db, now)
    grant = mind.read(db)
    if (
        not enabled(grant)
        or db.execute("SELECT 1 FROM x_watches WHERE lease IS NOT NULL").fetchone()
    ):
        return
    if db.execute(
        "SELECT 1 FROM requests WHERE state='running' AND created>?", (now - 150,)
    ).fetchone():
        return
    day = mind.today(now)
    level = grant.level_for("codex")
    if mind.spent(db, day, "codex") >= mind.LIMITS[level]:
        return
    # Separate alarm. Only explicitly approved questions can reach this path.
    q = db.execute(
        """SELECT q.report,r.source,r.summary,q.due FROM x_questions q JOIN x_reports r ON r.id=q.report
        WHERE q.due<=? AND r.feedback='' ORDER BY q.due,q.report LIMIT 1""",
        (now,),
    ).fetchone()
    w = db.execute(
        """SELECT w.*,n.state FROM x_watches w JOIN x_notes n ON n.id=w.source WHERE w.due<=?
        ORDER BY CASE stage WHEN 'evaluate' THEN 0 WHEN 'web' THEN 1 ELSE 2 END, due, source LIMIT 1""",
        (now,),
    ).fetchone()
    if q and (not w or (w["stage"] == "plan" and q["due"] <= w["due"])):
        w = db.execute(
            """SELECT w.*,n.state FROM x_watches w JOIN x_notes n ON n.id=w.source WHERE w.source=?""",
            (q["source"],),
        ).fetchone()
    else:
        q = None
    if not w:
        return
    sid, stage = w["source"], w["stage"]
    web_count = db.execute(
        "SELECT coalesce(sum(tasks),0) FROM x_web_counts WHERE source=? AND day=?",
        (sid, day),
    ).fetchone()[0]
    web_ok = w["state"] == "active" and w["topic"] and web_count < WEB_LIMITS[level]
    if not q and stage == "web" and not web_ok:
        db.execute(
            "UPDATE x_watches SET status='外查额度不足或权限变化',due=? WHERE source=?",
            (now + 3600, sid),
        )
        return
    ids = [sid]
    if q:
        rows = list(
            db.execute(
                """SELECT n.id,n.text,n.kind,m.created FROM x_dependencies d JOIN x_notes n ON n.id=d.source
            JOIN messages m ON m.id=n.id WHERE d.report=? AND d.cited=1 ORDER BY n.id=? DESC,n.id""",
                (q["report"], sid),
            )
        )
        ids = [r["id"] for r in rows]
        if not ids or ids[0] != sid:
            raise Conflict("问题依据已失效。")
        payload = {
            "stage": "review",
            "approved_question": q["summary"],
            "commissioned": True,
            "trigger": "clock",
            "today": day,
            "topic": "",
            "public_evidence": None,
            "records": [
                {"text": r["text"], "type": r["kind"], "date": mind.today(r["created"])}
                for r in rows
            ],
            "previous": [
                dict(r)
                for r in db.execute(
                    """SELECT summary,feedback FROM x_reports r JOIN x_answers a ON r.id=a.answer
                        WHERE a.question=? ORDER BY r.created DESC LIMIT 3""",
                    (q["report"],),
                )
            ],
        }
        db.execute(
            "UPDATE x_questions SET due=?,status='研究中' WHERE report=?",
            (now + 86400, q["report"]),
        )
    elif stage == "web":
        payload = {"stage": "web", "domain": w["domain"], "topic": w["topic"]}
        db.execute(
            "INSERT INTO x_web_counts VALUES(?,?,1,0) ON CONFLICT(day,source) DO UPDATE SET tasks=tasks+1",
            (day, sid),
        )
    else:
        # Only explicitly opted-in records, with rotating coverage beyond local hits.
        rows = list(
            db.execute(
                """SELECT n.id,n.text,n.kind,m.created FROM x_watches a JOIN x_notes n ON a.source=n.id
          JOIN messages m ON n.id=m.id WHERE a.deadline>? ORDER BY n.id=? DESC,
          EXISTS(SELECT 1 FROM x_links l WHERE l.goal=? AND l.evidence=n.id AND l.feedback='') DESC,
          a.events DESC,m.seq DESC LIMIT 12""",
                (now, sid, sid),
            )
        )
        ids = [r["id"] for r in rows]
        previous = []
        for prior in db.execute(
            "SELECT id,summary,feedback FROM x_reports WHERE source=? AND action!='agenda' AND id NOT IN (SELECT answer FROM x_answers) ORDER BY created DESC LIMIT 4",
            (sid,),
        ):
            dependencies = {
                d[0]
                for d in db.execute(
                    "SELECT source FROM x_dependencies WHERE report=?", (prior["id"],)
                )
            }
            if dependencies.issubset(ids):
                previous.append(
                    {"summary": prior["summary"], "feedback": prior["feedback"]}
                )
        payload = {
            "stage": stage,
            "commissioned": w["state"] == "active",
            "trigger": "event" if w["events"] else "clock",
            "topic": w["topic"] if web_ok and stage == "plan" else "",
            "records": [
                {"text": r["text"], "type": r["kind"], "date": mind.today(r["created"])}
                for r in rows
            ],
            "today": day,
            "public_evidence": json.loads(w["receipt"])
            if stage == "evaluate"
            else None,
            "previous": previous,
        }
    lease = str(uuid4())
    if q:
        db.execute(
            "UPDATE x_watches SET lease=?,lease_end=? WHERE source=?",
            (lease, now + 180, sid),
        )
    else:
        db.execute(
            """UPDATE x_watches SET lease=?,lease_end=?,status='执行中',events=0 WHERE source=?""",
            (lease, now + 180, sid),
        )
    db.execute(
        """INSERT INTO x_usage VALUES(?,'codex',1,0,1) ON CONFLICT(day,service) DO UPDATE SET calls=calls+1,unknown=unknown+1""",
        (day,),
    )
    return {
        "source": sid,
        "question": q["report"] if q else None,
        "lease": lease,
        "rev": grant.rev,
        "day": day,
        "payload": payload,
        "ids": ids,
    }


def authorized(db, job, now):
    g = mind.read(db)
    if g.rev != job["rev"] or not enabled(g):
        if job.get("question"):
            if db.execute(
                "UPDATE x_watches SET lease=NULL,lease_end=NULL WHERE lease=?",
                (job["lease"],),
            ).rowcount:
                db.execute(
                    "UPDATE x_questions SET status='授权变化，结果作废',due=? WHERE report=?",
                    (now + 3600, job["question"]),
                )
            return
        db.execute(
            "UPDATE x_watches SET lease=NULL,lease_end=NULL,stage='plan',receipt=NULL,status='授权变化，结果作废',due=? WHERE lease=?",
            (now + 3600, job["lease"]),
        )
        return
    expire(db, now)
    return db.execute(
        "SELECT * FROM x_watches WHERE source=? AND lease=? AND lease_end>?",
        (job["source"], job["lease"], now),
    ).fetchone()


def finish(db, job, response, now):
    tokens = response.get("tokens")
    if type(tokens) is int and 0 <= tokens < 10**8:
        db.execute(
            "UPDATE x_usage SET tokens=tokens+?,unknown=unknown-1 WHERE day=? AND service='codex'",
            (tokens, job["day"]),
        )
    if job["payload"]["stage"] == "web" and type(response.get("searches")) is int:
        db.execute(
            "UPDATE x_web_counts SET actions=actions+? WHERE source=? AND day=?",
            (response["searches"], job["source"], job["day"]),
        )
    w = authorized(db, job, now)
    if not w:
        return
    sid = w["source"]
    stage = "plan"
    receipt = None
    due = now + 86400
    empty = w["empty"]
    status = "未取得可验证结果，稍后复查"
    question = job.get("question")
    if response.get("result") is not None:
        if not question and w["stage"] == "web":
            evidence = observer.Evidence.model_validate(response["result"])
            if not (
                response.get("searches")
                and observer.witnessed(
                    evidence.url, w["domain"], response.get("opened", [])
                )
            ):
                raise ValueError("missing search receipt")
            receipt = json.dumps(
                dict(**evidence.model_dump(), fetched=now, events=response["searches"]),
                ensure_ascii=False,
            )
            stage, due, status = "evaluate", now, "已核对来源，等待评估"
        else:
            decision = observer.Decision.model_validate(response["result"])
            if question and decision.action not in ("silent", "publish"):
                raise ValueError("approved question only permits private review")
            indices = set(decision.references)
            if (
                decision.action != "silent" and 0 not in indices
            ) or not indices.issubset(range(len(job["ids"]))):
                raise ValueError("invalid citations")
            due = now + decision.revisit_hours * 3600
            if decision.action == "research":
                if w["stage"] != "plan" or not job["payload"]["topic"]:
                    raise ValueError("no web permission")
                stage, due, status = "web", now, "待查公开资料"
            elif decision.action == "silent":
                empty += 1
                due = (
                    now
                    + min(168, decision.revisit_hours * 2 ** min(empty // 2, 7)) * 3600
                )
                status = "本轮无新增发现"
            else:
                if not decision.summary.strip() or not decision.basis.strip():
                    raise ValueError("no basis")
                if (
                    decision.action == "memory"
                    and decision.summary not in job["payload"]["records"][0]["text"]
                ):
                    raise ValueError("unverified quote")
                url = (
                    json.loads(w["receipt"])["url"]
                    if not question and w["receipt"]
                    else None
                )
                # Same underlying sources and public revision cannot notify again on a rephrase.
                key = [decision.action, sorted(job["ids"][i] for i in indices), url]
                if decision.action == "agenda":
                    # A suggestion cannot set its own research cadence.
                    due = now + 86400
                if question:
                    key.extend([question, decision.summary])
                if url:
                    key.append(json.loads(w["receipt"])["excerpt"])
                signature = hashlib.sha256(json.dumps(key).encode()).hexdigest()
                mode = (
                    w["channel"]
                    if not question
                    and decision.notify
                    and decision.action == "publish"
                    and job["payload"]["commissioned"]
                    else "inbox"
                )
                cur = db.execute(
                    """INSERT OR IGNORE INTO x_reports(source,signature,action,summary,basis,next_step,url,created,delivery)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                    (
                        sid,
                        signature,
                        decision.action,
                        decision.summary,
                        decision.basis,
                        decision.next_step,
                        url,
                        now,
                        mode,
                    ),
                )
                if cur.rowcount:
                    db.executemany(
                        "INSERT INTO x_dependencies VALUES(?,?,?)",
                        [
                            (cur.lastrowid, s, int(i in indices))
                            for i, s in enumerate(job["ids"])
                        ],
                    )
                    if question:
                        db.execute(
                            "INSERT INTO x_answers VALUES(?,?)",
                            (cur.lastrowid, question),
                        )
                    status, empty = (
                        (
                            "提案待本人授权"
                            if decision.action == "agenda"
                            else "发现已保存"
                        ),
                        0,
                    )
                else:
                    status = "相同依据已处理"
    db.execute(
        "INSERT INTO x_reviews VALUES(?,?,?,?,?,?)",
        (
            sid,
            question,
            job["payload"]["stage"],
            now,
            status,
            tokens if type(tokens) is int and 0 <= tokens < 10**8 else None,
        ),
    )
    db.execute(
        "DELETE FROM x_reviews WHERE rowid <= (SELECT rowid FROM x_reviews ORDER BY rowid DESC LIMIT 1 OFFSET 50)"
    )
    if question:
        db.execute(
            "UPDATE x_questions SET status=?,due=? WHERE report=?",
            (status, due, question),
        )
        db.execute(
            "UPDATE x_watches SET lease=NULL,lease_end=NULL WHERE lease=?",
            (job["lease"],),
        )
        return
    if stage == "plan" and job["payload"]["stage"] == "plan" and response.get("result"):
        # Group a burst of opted-in material into the same review. Tracked questions
        # always keep their own alarm and independent web/notification permissions.
        db.executemany(
            """UPDATE x_watches SET events=0,due=?,status='已随关联记录回顾',last=?
            WHERE source=? AND stage='plan' AND lease IS NULL AND events=1 AND due<=?
            AND source IN (SELECT id FROM x_notes WHERE state='material')""",
            [(now + 86400, now, i, now + 90) for i in job["ids"][1:]],
        )
    db.execute(
        """UPDATE x_watches SET lease=NULL,lease_end=NULL,stage=?,due=CASE WHEN events=1 THEN min(?,due) ELSE ? END,
               status=?,last=?,empty=?,receipt=? WHERE source=?""",
        (stage, due, due, status, now, empty, receipt, sid),
    )


def step(store, runner=observer.invoke, clock=time.time):
    with store.db() as db:
        job = reserve(db, int(clock()))
    if not job:
        return
    with store.db() as db:
        if not authorized(db, job, int(clock())):
            return
    response = {}
    try:
        response = runner(job["payload"])
        with store.db() as db:
            finish(db, job, response, int(clock()))
    except Exception:  # noqa: BLE001 - untrusted providers may include personal material in errors
        with store.db() as db:
            usage = (
                {k: response.get(k) for k in ("tokens", "searches")}
                if isinstance(response, dict)
                else {}
            )
            finish(db, job, usage, int(clock()))
