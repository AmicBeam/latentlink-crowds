"""Per-turn capabilities. Only the trusted broker sees repository IDs and material bytes."""

import base64
import codecs
import json
import re
import subprocess
import time
from http.client import HTTPException, HTTPSConnection
from urllib.parse import quote

from . import personal_tools, sandbox
from .errors import Conflict

REPO = re.compile(
    r"https://github\.com/([A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100})", re.IGNORECASE
)


def prepare(db, topic, key, refs, payload, temporary, inputs=None):
    # Use saved file ownership, not arbitrary paths or model-supplied IDs.
    params = list(refs)
    selected = ",".join("?" for _ in params) or "NULL"
    rows = db.execute(
        f"""SELECT f.id,f.message
      FROM files f LEFT JOIN messages m ON m.id=f.message
      WHERE f.raw IS NOT NULL AND f.expires>? AND (m.id IS NULL OR m.id NOT IN (SELECT id FROM x_retired)) AND
        (f.ticket=? OR m.topic=? OR m.id IN ({selected}))
      ORDER BY f.ticket IS NOT NULL DESC, m.id IN ({selected}) DESC, m.seq DESC, f.rowid
      LIMIT 16""",
        (time.time(), key, topic, *params, *params),
    )
    files = {}
    budget = 24 * sandbox.MIB
    for record in rows:
        row = db.execute(
            "SELECT name,raw,body,picture,ticket,cut FROM files WHERE id=?",
            (record["id"],),
        ).fetchone()
        name = row["name"]
        current = row["ticket"] == key
        picture = row["picture"]
        raw = picture or row["raw"]
        if len(raw) > budget and not current:
            continue
        if inputs is not None and record["message"]:
            inputs.add(record["message"])
        budget -= len(raw)
        prefix = "/input/" if current else "/reuse/"
        path = prefix + str(len(files) + 1) + "_" + name
        files[path] = {
            "data": base64.b64encode(raw).decode(),
            "body": row["body"],
            "image": bool(picture),
            "cut": bool(row["cut"]),
        }
    texts = [payload["当前问题"]]
    for r in db.execute(
        f"""SELECT id,text FROM messages WHERE role='user' AND id NOT IN (SELECT id FROM x_retired)
        AND (topic=? OR id IN ({selected})) ORDER BY seq DESC LIMIT 16""",
        (topic, *params),
    ):
        if REPO.search(r["text"]):
            texts.append(r["text"])
            if inputs is not None:
                inputs.add(r["id"])
    repos = list(
        dict.fromkeys(
            repo.removesuffix(".git") for text in texts for repo in REPO.findall(text)
        )
    )[:5]
    return {
        "files": files,
        "repos": repos,
        "temporary": temporary,
        **personal_tools.capabilities(db, repos),
    }


def github(repo, path, sealed=None, allowed=None):
    # Never let generated query strings or fabricated paths leave the broker.
    if not re.fullmatch(
        r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}", repo
    ) or repo.split("/")[1] in (".", ".."):
        raise ValueError
    if path not in ("README", "") and (not allowed or path not in allowed):
        return False, "请先列出父目录，再使用返回的相对路径。"
    if (
        len(path) > 200
        or any(part in ("", ".", "..") for part in path.split("/"))
        and path
        or not re.fullmatch(r"[\w .@/+-]*", path)
    ):
        raise ValueError
    suffix = "readme" if path == "README" else "contents/" + quote(path)
    client = HTTPSConnection("api.github.com", timeout=7)
    try:
        headers = {
            "User-Agent": "LatentLink-X",
            "Accept": "application/vnd.github+json",
        }
        if sealed:
            headers["Authorization"] = "Bearer " + personal_tools.token(
                repo.lower(), sealed
            )
        client.request("GET", f"/repos/{repo}/{suffix}", headers=headers)
        response = client.getresponse()
        if response.status != 200:
            return False, f"GitHub 返回 HTTP {response.status}，未读取内容。"
        raw = response.read(600001)
        if len(raw) > 600000:
            return False, "响应过大，未读取。"
        result = json.loads(raw)
    finally:
        client.close()
    if isinstance(result, list):
        if allowed is not None:
            allowed.update(
                item["path"] for item in result[:200] if item["type"] in ("file", "dir")
            )
        return True, "\n".join(
            item["type"] + " " + item["path"] for item in result[:200]
        )[:10000]
    if result.get("type") != "file" or result.get("encoding") != "base64":
        return False, "不是可读的文本文件。"
    text = base64.b64decode(result["content"]).decode()
    return True, result["path"] + " @ " + result["sha"][:12] + "\n" + text[:14000] + (
        "\n[已截断]" if len(text) > 14000 else ""
    )


def spec(name, description, /, **fields):
    return {
        "type": "function",
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": {
                key: {"type": "string", "description": value}
                for key, value in fields.items()
            },
            "required": list(fields),
            "additionalProperties": False,
        },
    }


def material_text(item):
    text = item["body"]
    if not text:
        raw = base64.b64decode(item["data"])
        # A byte limit may split a multi-byte character. Never send binary as text.
        try:
            text = codecs.getincrementaldecoder("utf-8-sig")().decode(
                raw[:48000], final=len(raw) <= 48000
            )
        except UnicodeDecodeError:
            text = None
        if not text or "\x00" in text or raw.startswith(b"%PDF-"):
            return (
                "文件没有可用的预提取正文，请用 run_script 按格式读取，PDF 可用 pypdf。"
            )
    return text[:12000] + ("\n[正文截断]" if item["cut"] or len(text) > 12000 else "")


class Tools:
    def __init__(self, info):
        self.files = info["files"]
        self.repos = info["repos"]
        self.temporary = info["temporary"]
        self.sealed = info.get("sealed", {})
        self.commands = info.get("commands", {})
        self.skills = info.get("skills", {})
        self.allowed = {repo: set() for repo in self.repos}
        self.calls = 0
        self.runs = 0
        self.exports = {}
        self.script = None
        self.specs = [
            spec(
                "run_script",
                "离线运行 Python 3.12 或 POSIX sh。每次 /work 重建。输入文件只读，保存交付文件到 out/，"
                f"最多4份共{sandbox.EXPORT_LIMIT // sandbox.MIB}MiB。支持任意格式的非空普通文件，可无扩展名。"
                "使用简短安全的文件名，不用隐藏文件、子目录或链接。"
                "Python 有 PIL、xlsxwriter、pypdf，中文字体 /font.ttc。打印必要结果，最多12000字符。",
                language="python 或 sh",
                code="完整脚本",
            )
        ]
        if self.files:
            self.specs.append(
                spec(
                    "read_material",
                    "按清单路径读取当前或同话题的文档正文、图片或脚本。长文档截断时可用 run_script 继续处理。",
                    path="清单中的完整路径",
                )
            )
        if self.skills:
            self.specs.append(
                spec(
                    "read_skill",
                    "读取用户启用的 SKILL.md 工作说明。只对匹配的任务使用。",
                    name="已启用的名称",
                )
            )
        if self.repos:
            self.specs.append(
                spec(
                    "read_github",
                    "只读访问用户给出的 GitHub 仓库。返回默认分支文件或目录。",
                    repo="清单中的 owner/repo",
                    path="README 读取项目说明，空字符串列根目录，或已列出的仓库相对路径",
                )
            )

    def manifest(self):
        return {
            "已启用的个人 CLI": list(self.commands),
            "已启用的 Skill": list(self.skills),
            "可用材料": list(self.files),
            "用户提供的仓库": self.repos,
        }

    def __call__(self, method, params):
        if method != "item/tool/call":
            return {"decision": "decline"} if method.endswith("requestApproval") else {}
        ok = False
        content = []
        self.calls += 1
        try:
            if (
                self.calls > 10
                or not params
                or not isinstance(params.get("arguments"), dict)
            ):
                raise ValueError
            tool = params["tool"]
            args = params["arguments"]
            if tool == "read_github" and args["repo"] in self.repos:
                ok, text = github(
                    args["repo"],
                    args["path"],
                    self.sealed.get(args["repo"].lower()),
                    self.allowed[args["repo"]],
                )
            elif tool == "read_skill":
                ok, text = True, self.skills[args["name"]]
            elif tool == "read_material":
                item = self.files[args["path"]]
                if item["image"]:
                    mime = "png" if item["data"].startswith("iVBOR") else "jpeg"
                    content.append(
                        {
                            "type": "inputImage",
                            "imageUrl": f"data:image/{mime};base64," + item["data"],
                        }
                    )
                    text = "已取得图片"
                else:
                    text = material_text(item)
                ok = True
            elif tool == "run_script" and self.runs < 4:
                self.runs += 1
                language, code = args["language"], args["code"]
                status, log, files = sandbox.execute(
                    language,
                    code,
                    {k: v["data"] for k, v in self.files.items()} | self.commands,
                )
                ok = status == 0
                text = f"退出码 {status}\n" + log
                if ok:
                    combined = self.exports | files
                    if (
                        len(combined) > 4
                        or sum(map(len, combined.values())) > sandbox.EXPORT_LIMIT
                    ):
                        raise ValueError
                    self.exports = combined
                    if not self.temporary and (files or self.script is None):
                        self.script = (
                            "X-script." + ("py" if language == "python" else "sh"),
                            code.encode(),
                        )
                    text += "\n已生成 " + json.dumps(list(files), ensure_ascii=False)
                    for name, data in files.items():
                        self.files["/reuse/" + name] = {
                            "data": base64.b64encode(data).decode(),
                            "body": None,
                            "image": name.lower().endswith(".png"),
                            "cut": False,
                        }
            else:
                raise ValueError
        except (
            Conflict,
            OSError,
            HTTPException,
            subprocess.SubprocessError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            RecursionError,
            OverflowError,
        ):
            ok = False
            text = "工具失败。请检查参数、路径、运行限制和输出格式，勿假定成功。"
        content.append({"type": "inputText", "text": text})
        if (params or {}).get("supportedResultFormat") == "structuredContent" and len(
            content
        ) == 1:
            return (
                {"success": True, "structuredContent": {"text": text}}
                if ok
                else {"success": False, "errorMessage": text}
            )
        return {"success": ok, "contentItems": content}

    def artifacts(self):
        files = dict(self.exports)
        if self.script:
            files.setdefault(*self.script)
        return {name: base64.b64encode(raw).decode() for name, raw in files.items()}


def unpack(files):
    return [(name, base64.b64decode(raw, validate=True)) for name, raw in files.items()]
