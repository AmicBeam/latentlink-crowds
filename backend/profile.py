"""Single-owner introduction. Saving a profile never grants a model permission."""

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import continuity, vault
from .store import Conflict

Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)]


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(default="", max_length=40)
    background: Note = ""
    intent: Literal["", "做决定", "探索新想法", "改善流程", "解决问题"] = ""
    goal: Note = ""
    detail: Note = ""
    language: Literal["跟随提问", "简体中文", "English"] = "跟随提问"
    length: Literal["简短", "适中", "详细"] = "适中"
    evidence: Literal["按需说明", "列出依据与不确定性"] = "按需说明"


class Update(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    profile: Profile | None


class Followup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: Note = Field(min_length=1)
    consent: bool


def read(db):
    row = db.execute("SELECT * FROM introduction WHERE id=1").fetchone()
    return {
        "revision": row["revision"],
        "state": row["state"],
        "profile": json.loads(row["data"]) if row["data"] else None,
    }


def update(store, device, body):
    with store.db() as db:
        if not store.authenticated(db, device):
            raise Conflict("设备已失效")
        result = db.execute(
            "UPDATE introduction SET revision=revision+1,state=?,data=? WHERE id=1 AND revision=?",
            (
                "saved" if body.profile else "skipped",
                body.profile.model_dump_json() if body.profile else None,
                body.revision,
            ),
        )
        if not result.rowcount:
            raise Conflict("个人资料已在别处更改，请刷新页面再试")
        if body.revision:
            retired = continuity.invalidate(db, [f"profile:{body.revision}"])
            if retired:
                vault.record(db, retire=retired)
        else:
            db.execute("UPDATE policy SET epoch=epoch+1")
        return read(db)


def selected(db, revision, style, background):
    current = read(db)
    p = current["profile"]
    if not p or revision != current["revision"]:
        raise Conflict("个人资料有变化，请刷新页面后重新选择")
    fields = {}
    if style:
        fields.update(
            {"语言": p["language"], "篇幅": p["length"], "依据": p["evidence"]}
        )
    if background:
        fields.update(
            {
                "称呼": p["name"],
                "日常与兴趣": p["background"],
                "希望获得的帮助": p["intent"],
                "近期目标": p["goal"],
                "补充条件": p["detail"],
            }
        )
    return {k: v for k, v in fields.items() if v}
