"""One short local review or one leased model request at a time. No external search."""

import http.client
import json
import re
import time
from array import array
from uuid import uuid4

from . import mind, recall


def explain(goal, hit):
    # Only suggest a comparison. Never infer success from an embedding.
    shared = hit["shared"]
    if not (
        hit["exact"]
        or hit["entity"]
        or len(shared) >= 2
        or hit["similarity"] >= 0.78
        or any(s.isascii() and len(s) >= 3 for s in shared)
    ):
        return None
    details = []
    if shared:
        details.append("共同词片段 " + "、".join(shared[:4]))
    if hit["entity"]:
        details.append("命中实体或别名")
    if hit["similarity"]:
        details.append(f"语义相似度 {hit['similarity']:.2f}")
    for pattern, label in [
        (r"(?<!\d)\d+\.\d+(?:\.\d+)?", "版本或数值"),
        (r"工作日|周末|节假日", "日期条件"),
        (r"单屏|双屏", "屏幕条件"),
        (r"旧款|新款", "型号"),
        (r"\d+(?:元|点|级|星|阶|%)", "数值"),
    ]:
        needed = set(re.findall(pattern, goal))
        supplied = set(re.findall(pattern, hit["text"]))
        if needed and not needed & supplied:
            details.append(label + ("不一致，不能直接采用" if supplied else "待核实"))
    return " · ".join(details or ["原文匹配"]) + "。请对照原文核实，尚未判定问题解决。"


def unsolicited(goal, hit):
    """Only show reproducible differences or repeated procedures, never a conclusion."""
    if hit["seq"] >= goal["seq"] or len(hit["shared"]) < 3:
        return None
    a, b = goal["text"], hit["text"]
    for scope in ("工作日", "周末", "新款", "旧款", "单屏", "双屏"):
        if (scope in a) != (scope in b):
            return None
    for pattern in (r"预算.{0,6}?(\d+(?:\.\d+)?)", r"(\d+点)", r"(\d+元)"):
        lhs, rhs = re.findall(pattern, a), re.findall(pattern, b)
        if len(lhs) == len(rhs) == 1 and lhs != rhs:
            return "两次记录的数值不同。请核对日期和适用范围，确认是否需要更正旧判断。"
    for verb in ("整理", "导出", "转换", "提取", "汇总", "统计", "筛选", "对照"):
        if verb in a and verb in b and len(hit["shared"]) >= 4:
            return f"两次都需要{verb}相似的材料。可以把共同步骤整理成可复用的模板。"
    return None


def review(db, now):
    grant = mind.read(db)
    if grant.paused or not grant.discover:
        return False
    db.execute(
        "UPDATE x_notes SET state='expired',due=NULL WHERE state IN ('active','paused') AND until_ts<=?",
        (now,),
    )
    goal = db.execute(
        """SELECT n.*,m.seq FROM x_notes n JOIN messages m ON m.id=n.id
                       WHERE state IN ('draft','active','material') AND n.kind!='引用或假设' AND due<=?
                       ORDER BY due,n.id LIMIT 1""",
        (now,),
    ).fetchone()
    if not goal:
        return False
    sid = goal["id"]
    hits = recall.rank(
        db,
        goal["text"],
        vector=array("f", goal["vector"]) if goal["vector"] else None,
        version=goal["vec_version"],
        exclude=sid,
        evidence=True,
    )
    previous = {
        recall.normalize(r[0])
        for r in db.execute(
            "SELECT n.text FROM x_links l JOIN x_notes n ON l.evidence=n.id WHERE l.goal=?",
            (sid,),
        )
    }
    cap = (
        1
        if db.execute(
            "SELECT 1 FROM x_links WHERE goal=? AND feedback='less'", (sid,)
        ).fetchone()
        else 3
    )
    added = 0
    for hit in hits:
        key = recall.normalize(hit["text"])
        if key in previous or key == recall.normalize(goal["text"]):
            continue
        reason = (
            unsolicited(goal, hit)
            if goal["state"] == "material"
            else explain(goal["text"], hit)
        )
        if not reason:
            continue
        db.execute(
            "INSERT INTO x_links(goal,evidence,reason,created) VALUES(?,?,?,?)",
            (sid, hit["id"], reason, now),
        )
        added += 1
        previous.add(key)
        if added == cap:
            break
    period = (
        86400
        if added or not goal["last_check"]
        else min(7 * 86400, goal["interval_sec"] * 2)
    )
    due = min(now + period, goal["until_ts"]) if goal["state"] == "active" else None
    db.execute(
        "UPDATE x_notes SET due=?,last_check=?,interval_sec=? WHERE id=?",
        (due, now, period, sid),
    )
    return True


def claim(db, versions, now):
    grant = mind.read(db)
    if not grant.local or grant.paused:
        return
    day = mind.today(now)
    # A request interrupted after dispatch may have consumed quota. Do not resend it.
    db.execute(
        "UPDATE x_jobs SET lease=NULL,tries=3 WHERE lease IS NOT NULL AND due<=?",
        (now,),
    )
    choices = []
    for service, version in versions.items():
        if (
            not getattr(grant, service)
            or not db.execute(
                "SELECT 1 FROM x_destinations WHERE service=? AND version=?",
                (service, version),
            ).fetchone()
        ):
            continue
        if mind.spent(db, day, service) >= mind.LIMITS[grant.level_for(service)]:
            continue
        item = db.execute(
            """SELECT j.source,j.tries,j.due,n.text FROM x_jobs j JOIN x_notes n ON j.source=n.id
          WHERE j.service=? AND j.lease IS NULL AND j.tries<3 AND j.due<=? AND (j.version IS NULL OR j.version=?)
          ORDER BY j.due,j.rowid LIMIT 1""",
            (service, now, version),
        ).fetchone()
        if item:
            choices.append((item["due"], service, version, item))
    if not choices:
        return
    _, service, version, item = min(choices)
    lease = str(uuid4())
    db.execute(
        "UPDATE x_jobs SET lease=?,version=?,tries=tries+1,due=? WHERE source=? AND service=?",
        (lease, version, now + 180, item["source"], service),
    )
    db.execute(
        """INSERT INTO x_usage VALUES(?,?,1,0,1) ON CONFLICT(day,service) DO UPDATE SET calls=calls+1,unknown=unknown+1""",
        (day, service),
    )
    return dict(
        item, lease=lease, service=service, day=day, rev=grant.rev, version=version
    )


def current(db, job, now):
    g = mind.read(db)
    return (
        g.rev == job["rev"]
        and g.local
        and not g.paused
        and getattr(g, job["service"])
        and db.execute(
            "SELECT 1 FROM x_jobs WHERE lease=? AND due>?", (job["lease"], now)
        ).fetchone()
    )


def step(store, client, clock=time.time):
    now = int(clock())
    with store.db() as db:
        for _ in range(4):
            if not review(db, now):
                break
        job = claim(db, client.versions(), now)
    if not job:
        return
    with store.db() as db:
        if not current(db, job, int(clock())):
            return
    try:
        result, tokens = client(job["service"], job["text"])
    except (
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        OverflowError,
        http.client.HTTPException,
    ):
        # Never log provider messages, request bodies or credentials.
        with store.db() as db:
            if current(db, job, int(clock())):
                db.execute(
                    "UPDATE x_jobs SET lease=NULL,due=? WHERE lease=?",
                    (int(clock()) + 60 * 4 ** job["tries"], job["lease"]),
                )
        return
    with store.db() as db:
        if tokens is not None:
            db.execute(
                "UPDATE x_usage SET tokens=tokens+?,unknown=unknown-1 WHERE day=? AND service=?",
                (tokens, job["day"], job["service"]),
            )
        if not current(db, job, int(clock())):
            return
        sid = job["source"]
        if job["service"] == "light":
            db.execute(
                "UPDATE x_notes SET tags=? WHERE id=?",
                (json.dumps(result, ensure_ascii=False), sid),
            )
        else:
            db.execute(
                "UPDATE x_notes SET vector=?,vec_version=? WHERE id=?",
                (array("f", result).tobytes(), job["version"], sid),
            )
        db.execute("DELETE FROM x_jobs WHERE lease=?", (job["lease"],))
        db.execute("UPDATE x_notes SET due=0 WHERE state IN ('active','draft')")
