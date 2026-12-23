"""Owner-managed commands, instructions, and per-repository GitHub authorization."""

import base64
import os
import re
from pathlib import Path
from typing import Literal

from Crypto.Cipher import AES
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from .errors import Conflict


class Identity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["python", "sh", "skill", "github"]
    name: str = Field(min_length=1, max_length=140)


class Install(Identity):
    content: SecretStr = Field(min_length=1, max_length=18000)


def cipher(name, nonce):
    try:
        key = Path(os.environ["X_WORKSPACE_KEY"]).read_bytes()
        instance = AES.new(key, AES.MODE_GCM, nonce=nonce)
        instance.update(name.encode())
        return instance
    except (OSError, KeyError, ValueError):
        raise Conflict("未配置用户凭据密钥。") from None


def token(name, sealed):
    blob = base64.b64decode(sealed)
    return cipher(name, blob[:12]).decrypt_and_verify(blob[28:], blob[12:28]).decode()


def install(db, body):
    value = body.content.get_secret_value().strip()
    if not value or "\x00" in value or len(value.encode()) > 24000:
        raise Conflict("内容无效或超过 24 KB")
    name = body.name
    if body.kind == "github":
        if not re.fullmatch(
            r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}", name
        ) or not re.fullmatch(r"[a-zA-Z0-9_]{12,256}", value):
            raise Conflict("请核对仓库 owner/repo 和 GitHub 令牌")
        name = name.lower()
        nonce = os.urandom(12)
        encrypted, tag = cipher(name, nonce).encrypt_and_digest(value.encode())
        value = base64.b64encode(nonce + tag + encrypted).decode()
    elif not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", name):
        raise Conflict("名称以小写字母开头，可使用小写字母、数字、下划线和短横线")
    if db.execute("SELECT count(*) FROM personal_tools").fetchone()[0] >= 24:
        raise Conflict("最多启用 24 个个人工具")
    if not db.execute(
        "INSERT OR IGNORE INTO personal_tools VALUES (?,?,?)", (name, body.kind, value)
    ).rowcount:
        raise Conflict("已有同名工具，请先删除再添加")
    db.execute("UPDATE policy SET epoch=epoch+1")


def capabilities(db, repos):
    commands = {}
    skills = {}
    sealed = {}
    for name, kind, content in db.execute(
        "SELECT name,kind,content FROM personal_tools"
    ):
        if kind == "github":
            if name in {repo.lower() for repo in repos}:
                sealed[name] = content
        elif kind == "skill":
            skills[name] = content
        elif kind in ("python", "sh"):
            interpreter = "python3" if kind == "python" else "sh"
            data = f"#!/usr/bin/{interpreter}\n{content}\n".encode()
            commands["/commands/" + name] = base64.b64encode(data).decode()
    return {"skills": skills, "commands": commands, "sealed": sealed}
