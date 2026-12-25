"""Private, single-owner retrieval. All indexed sources share one local grant."""

import json
import math
import re
import time
import unicodedata
from array import array
from collections import Counter

from . import continuity
from .errors import Conflict

UNCERTAIN = re.compile(
    r"假设|如果我|举例|例如|比方(?!案)|比如|假如|设想|朋友说|据说|听说|转述|他说|她说|引用|[“「]|^>"
)
QUESTION = re.compile(
    r"[?？]|想知道|是否|值不值|该不该|怎么办|如何|为什么|希望找到|想找|怎么选|有没有|想要|待验证|还缺"
)
DECISION = re.compile(
    r"预算|必须|只能|上限|下限|决定|确定|不要|偏好|限制|截止|计划|目标|不能|需要|最多"
)
STOP = {
    "自己",
    "这个",
    "那个",
    "可以",
    "有没有",
    "是否",
    "已经",
    "一下",
    "一个",
    "今天",
    "之前",
    "昨天",
    "继续",
    "关于",
    "话题",
    "刚才",
    "问题",
    "希望",
    "什么",
    "如何",
    "想要",
    "还是",
    "请问",
    "需要",
    "我们",
    "现在",
    "以及",
    "我想",
    "应该",
    "想问",
    "觉得",
    "结果",
    "怎么",
    "实测",
    "帮我",
    "方案",
    "值得",
    "不值",
}


def normalize(text):
    return unicodedata.normalize("NFKC", text).casefold()


def terms(text):
    out = set()
    for word in re.findall(r"[a-z0-9]+(?:[-.][a-z0-9]+)*|[一-鿿]+", normalize(text)):
        if word.isascii():
            if len(word) > 1 and not word.isdigit():
                out.add(word)
        else:
            for i in range(len(word) - 1):
                out.add(word[i : i + 2])
    return out - STOP


def classify(text):
    if UNCERTAIN.search(text):
        return "引用或假设"
    if QUESTION.search(text):
        return "问题"
    if DECISION.search(text):
        return "约束"
    if re.search(r"我喜欢|我习惯|我经常|我通常|我更愿意", text):
        return "偏好"
    return "记录"


def aliases(text):
    return re.findall(
        r"([a-zA-Z0-9一-鿿.-]{2,24})(?:又名|简称|也叫|别名|[（(])([a-zA-Z0-9一-鿿.-]{2,16})",
        text,
    )


def rank(
    db,
    q,
    *,
    topic=None,
    vector=None,
    version=None,
    exclude=None,
    limit=20,
    evidence=False,
):
    # Restrict sources before building any rank lists. No remote query on search.
    where = "WHERE n.id IS NOT ?"
    args = [exclude]
    if topic:
        where += " AND m.topic=?"
        args.append(topic)
    if evidence:
        where += " AND n.kind NOT IN ('问题','引用或假设') AND n.state='material'"
    rows = list(
        db.execute(
            "SELECT n.id,n.text,n.kind,n.tags,n.vec_version,m.topic,m.created,m.seq FROM x_notes n JOIN messages m ON n.id=m.id "
            + where
            + " ORDER BY m.seq DESC",
            args,
        )
    )
    if not rows or not q.strip():
        return []
    query = normalize(q)
    keys = terms(query)
    alias_keys = set()
    for row in rows:
        if row["kind"] == "引用或假设":
            continue
        if evidence:
            # A private finding cites exactly two sources. Avoid any hidden dependency
            # on an alias introduced by a third, independently removable note.
            continue
        for name, other in aliases(normalize(row["text"])):
            if other in query or name in query:
                alias_keys.update(terms(name + " " + other))
    exact, lexical, dense, entity = {}, {}, {}, {}
    info = {}
    hits = set()
    if len(query) >= 3 and chr(0) not in query:
        hits = {
            r[0]
            for r in db.execute(
                "SELECT id FROM x_fts WHERE x_fts MATCH ?",
                ('"' + query.replace('"', '""') + '"',),
            )
        }
    for row in rows:
        sid = row["id"]
        text = normalize(row["text"])
        if sid in hits or query in text:
            exact[sid] = 1
        tokens = terms(text)
        shared = keys & tokens
        if shared:
            lexical[sid] = len(shared) / math.sqrt(max(1, len(tokens)))
        names = {
            normalize(t) for item in json.loads(row["tags"]) for t in item["terms"]
        }
        if any(t in query and len(t) > 1 for t in names) or alias_keys & tokens:
            entity[sid] = 1
        if vector and version and row["vec_version"] == version:
            blob = db.execute(
                "SELECT vector FROM x_notes WHERE id=?", (sid,)
            ).fetchone()[0]
            v = array("f", blob)
            if len(v) == len(vector):
                score = sum(a * b for a, b in zip(v, vector))
                if score >= 0.68:
                    dense[sid] = score
        info[sid] = {
            **dict(row),
            "shared": sorted(shared),
            "exact": sid in exact,
            "entity": sid in entity,
            "similarity": round(dense.get(sid, 0), 3),
        }
    scores = Counter()
    for group in (exact, lexical, entity, dense):
        for i, sid in enumerate(sorted(group, key=group.get, reverse=True)[:20], 1):
            scores[sid] += 1 / (60 + i)
    return [info[sid] for sid, _ in scores.most_common(limit)]


def resume(db, question, latest):
    # Never auto-switch on a vague pronoun or on semantic similarity alone.
    cue = re.search(
        r"(?:继续(?:聊|讨论)?|接着(?:聊|说)?|回到|再说说|上次的?|昨天的?)\s*([^，。？?\s]{2,60})",
        question,
    )
    if not cue:
        return latest
    tail = re.sub(r"^(?:昨天|上次|之前)的?", "", cue[1])
    name = re.split(
        r"那个|这个|的第|第二|第一|第[三四五六]|方案呢|话题|的问题|怎么样", tail
    )[0]
    if not terms(name) or name in {"第二个", "第一个", "那个", "那个方案"}:
        if db.execute("SELECT count(DISTINCT topic) FROM messages").fetchone()[0] > 1:
            raise Conflict("有多个可能的话题，请补上关键词或引用原消息。")
        return latest
    topics = {
        r[0]
        for r in db.execute(
            "SELECT DISTINCT topic FROM messages JOIN x_notes n ON messages.id=n.id WHERE instr(lower(n.text),lower(?))>0",
            (name,),
        )
    }
    if len(topics) > 1:
        raise Conflict("多个话题都提到了这个关键词，请引用想继续的那条消息。")
    return next(iter(topics), latest)


def checkpoint(db, topic, q, skip, inputs=None):
    ranked = rank(db, q, topic=topic, limit=8)
    # Reserve one slot per different kind of constraint/decision first.
    pins = {}
    for row in continuity.markers(db, topic):
        if row["id"] not in skip:
            pins.setdefault(row["kind"], row)
    found = []
    for row in [*pins.values(), *ranked]:
        if row["id"] in skip or row["kind"] == "引用或假设":
            continue
        skip.add(row["id"])
        if inputs is not None:
            inputs.add(row["id"])
        found.append(
            {
                "类型": row["kind"],
                "日期戳": row["created"],
                "记录": row["text"][:450],
                "节选": len(row["text"]) > 450,
            }
        )
        if len(found) >= 6:
            break
    return found


def option(db, question, topic=None, inputs=None):
    """Recover only numbered suggestions explicitly referenced by the owner."""
    match = re.search(
        r"第([一二三四五六七八九1-9])(?:个|套|项|种|案|条|方案)", question
    )
    if not match:
        return
    numeral = match[1]
    number = (
        int(numeral) if numeral.isdigit() else "零一二三四五六七八九".index(numeral)
    )
    prefix = re.sub(
        r"^(?:请|继续|聊|一下|昨天|之前|上次|回到|那个|的|\s)+",
        "",
        question[: match.start()],
    ).rstrip("的")
    found = {}
    for row in db.execute(
        """SELECT a.id,a.topic,a.text,n.text as question,a.created FROM messages a JOIN x_pairs p ON p.answer=a.id
        JOIN messages u ON u.id=p.question JOIN x_notes n ON n.id=u.id
        WHERE a.role='assistant' AND u.role='user' AND a.id NOT IN (SELECT id FROM x_retired) AND n.kind NOT IN ('引用或假设','已确认')
        AND (? IS NULL OR a.topic=?) ORDER BY a.seq DESC""",
        (topic, topic),
    ):
        if prefix and normalize(prefix) not in normalize(row["question"]):
            continue
        options = re.findall(
            r"^\s*(?:\*\*)?([1-9])[.)、．]\s*(.+)$", row["text"], re.MULTILINE
        )
        if len(options) < 2 or options[0][0] != "1":
            continue
        hits = [text for n, text in options if int(n) == number]
        if not hits:
            continue
        if len(hits) > 1 or row["topic"] in found:
            raise Conflict("同一话题有多组选项，请直接引用原回答。")
        if inputs is not None:
            inputs.add(row["id"])
        found[row["topic"]] = {
            "原问题": row["question"][:300],
            "编号": number,
            "选项": hits[0][:500],
            "时间戳": row["created"],
        }
        if len(found) > 1:
            raise Conflict("多个话题都有这一项，请补充话题关键词或引用原回答。")
    if len(found) == 1:
        return next(iter(found.items()))


def habits(db, now):
    """Only submitted user references to opted-in user messages. No event log."""
    seen = {}
    for r in db.execute(
        """SELECT u.id,u.created,t.topic FROM messages u JOIN x_notes n ON n.id=u.id
        JOIN json_each(u.refs) j JOIN messages t ON t.id=j.value JOIN x_notes target ON target.id=t.id
        WHERE u.role='user' AND u.created>=? AND n.kind!='引用或假设' AND target.kind!='引用或假设'
        ORDER BY u.seq DESC""",
        (now - 30 * 86400,),
    ):
        day = (r["created"] + 28800) // 86400
        seen.setdefault(r["topic"], {}).setdefault(day, r["id"])
    return sorted(
        [
            {"topic": k, "days": len(v), "sources": list(v.values())}
            for k, v in seen.items()
            if len(v) >= 2
        ],
        key=lambda x: -x["days"],
    )


# Only a fixed set of presentation hints can ever be handed to the model.
FORMATS = {
    "table": "用表格对比",
    "brief": "先给结论",
    "steps": "分步骤说明",
    "list": "分点列出",
}
FORMAT_RE = {
    "table": r"(用表格|列个表|表格对比|表格形式)",
    "brief": r"(先给结论|先说结论|结论先行)",
    "steps": r"(分步骤|一步一步|逐步说明)",
    "list": r"(分点列|用列表|列成清单)",
}


def band(ts):
    local = time.gmtime(ts + 28800)
    if 8 <= local.tm_hour < 18:
        return "工作日白天" if local.tm_wday < 5 else "周末白天"
    return "晚间" if local.tm_hour >= 18 else "凌晨与清晨"


def patterns(db, now):
    groups = {}
    for row in db.execute(
        """SELECT m.id,m.topic,m.created,m.text FROM messages m JOIN x_notes n ON n.id=m.id
        WHERE m.role='user' AND n.kind NOT IN ('引用或假设','已确认') AND m.id NOT IN (SELECT id FROM x_retired)
        AND m.created BETWEEN ? AND ? ORDER BY m.seq DESC""",
        (now - 30 * 86400, now),
    ):
        text = row["text"]
        if (
            len(text) > 300
            or UNCERTAIN.search(text)
            or re.search(r"\n|`|https?://|复制|粘贴|转发", text)
        ):
            continue
        keys = [band(row["created"])]
        if not re.search(r"别|不要|不用|不想|无需|能否|如何|怎么|吗|不再|禁止", text):
            keys.extend(
                k for k, pattern in FORMAT_RE.items() if re.search(pattern, text)
            )
        for k in keys:
            days = groups.setdefault((row["topic"], k), {})
            days.setdefault((row["created"] + 28800) // 86400, row["id"])
    decisions = {(r[0], r[1]): r[2] for r in db.execute("SELECT * FROM x_choices")}
    result = []
    for (topic, k), days in groups.items():
        if len(days) < 3:
            continue
        result.append(
            {
                "topic": topic,
                "pattern": k,
                "label": FORMATS.get(k, k),
                "format": k in FORMATS,
                "decision": decisions.get((topic, k), ""),
                "days": len(days),
                "sources": list(days.values()),
            }
        )
    return result


def ordering(db, grant, now):
    if not grant.local or grant.paused:
        return []
    ranked = {h["topic"]: h for h in habits(db, now)} if grant.habits else {}
    if grant.patterns:
        for p in patterns(db, now):
            if p["pattern"] == band(now) and p["decision"] == "accept":
                h = ranked.setdefault(
                    p["topic"], {"topic": p["topic"], "days": 0, "sources": []}
                )
                h["boost"] = p["days"]
    return list(ranked.values())


def old_format(db, question, topic, inputs):
    if not re.fullmatch(
        r"(?:请|还是|照|按|用|照着|按照|继续|之前的|原来的|上次的|老|旧|之前|上次|原来){1,8}(?:格式|排版|样式)[吧。！! ]*",
        question.strip(),
    ):
        return
    picks = [
        p
        for p in patterns(db, int(time.time()))
        if p["topic"] == topic and p["format"] and p["decision"] == "accept"
    ]
    if len(picks) == 1:
        inputs.update(picks[0]["sources"])
        return picks[0]["label"]
    raise Conflict("这个话题还没有唯一确认的格式，请直接说明想用的格式。")
