"""Private, single-owner retrieval. All indexed sources share one local grant."""

import json
import math
import re
import unicodedata
from array import array
from collections import Counter

from .errors import Conflict

UNCERTAIN = re.compile(
    r"假设|如果我|举例|例如|比方|比如|假如|设想|朋友说|据说|听说|转述|他说|她说|引用|[“「]|^>"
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


def checkpoint(db, topic, q, skip):
    # Only user-authored evidence from this topic; never inject model suggestions.
    ranked = rank(db, q, topic=topic, limit=8)
    pins = db.execute(
        "SELECT n.id,n.text,n.kind,m.created FROM x_notes n JOIN messages m ON n.id=m.id WHERE topic=? AND n.kind IN ('约束','问题','已确认') ORDER BY m.seq DESC",
        (topic,),
    )
    found = []
    for row in [*ranked, *pins]:
        if row["id"] in skip or row["kind"] == "引用或假设":
            continue
        skip.add(row["id"])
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
