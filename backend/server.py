"""Personal demo front door. Start as a single worker, loopback only."""

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote, unquote
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from . import (
    agenda,
    ark,
    attachments,
    briefing,
    continuity,
    exploration,
    feishu_config,
    ledger,
    mind,
    personal_tools,
    profile,
    recall,
    stream,
    vault,
    workspace,
)
from .feishu import Binding
from .store import Conflict, Store, digest

ROOT = Path(__file__).resolve().parents[1]
Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
Ref = Annotated[str, StringConstraints(pattern=r"^[a-f0-9-]{36}$")]


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    style: bool
    background: bool


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    personal: Selection | None = None
    question: Text
    new_topic: bool = False
    files: list[Ref] = Field(default_factory=list, max_length=4)
    output: Literal["", "png", "txt", "md", "csv"] = ""
    temporary: bool = False

    def media(self):
        if self.files or self.output:
            return {
                "files": self.files,
                "output": self.output,
                "temporary": self.temporary,
            }
        return None

    refs: list[Ref] = Field(max_length=6)
    facts: list[Ref] = Field(max_length=6)

    def selection(self):
        return self.personal.model_dump() if self.personal else None


class Turn(Preview):
    key: UUID
    version: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    consent: bool


class FeishuSetup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    app_id: str = Field(pattern=r"^cli_[a-zA-Z0-9]{1,76}$")
    app_secret: SecretStr = Field(min_length=1, max_length=256)


class FeishuConfirmation(BaseModel):
    code: str = Field(pattern=r"^[0-9A-F]{12}$")


class PrivateTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Text
    consent: Literal[True]
    history: list[tuple[Text, Annotated[str, StringConstraints(max_length=8000)]]] = (
        Field(default_factory=list, max_length=4)
    )


class Removal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Ref
    confirm: str | None = None


class Memory(BaseModel):
    source: Ref
    text: Text
    revision: int = Field(ge=0)


def generate(payload):
    # The separate process and its App Server have no shared thread history.
    result = subprocess.run(
        [sys.executable, "-m", "backend.answer"],
        cwd=ROOT,
        input=json.dumps(payload),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=110,
        check=True,
        env={
            k: os.environ[k]
            for k in ("HOME", "PATH", "X_AUTH_FILE", "X_WORKSPACE_KEY")
            if k in os.environ
        },
    )
    if not result.stdout.strip():
        raise RuntimeError("No response")
    answer, exports = json.loads(result.stdout)
    if exports:
        payload["_outputs"] = workspace.unpack(exports)
    return answer


def create_app(path=None, origin=None, model=generate, event_source=None):
    os.umask(0o077)
    store = Store(path or os.environ.get("X_DB", str(ROOT / "private/personal.sqlite")))
    bot_id = os.getenv("X_FEISHU_APP_ID")
    bot = Binding(store, bot_id) if bot_id else None
    origin = origin or os.environ.get("X_ORIGIN", "http://127.0.0.1:8765")
    secure = origin.startswith("https://")
    config = os.getenv("X_FEISHU_CONFIG")
    excluded_app = os.getenv("X_FEISHU_EXCLUDED_APP")
    config = Path(config) if config and secure and not bot_id else None

    def current_bot():
        nonlocal bot
        if config and config.exists() and not bot:
            bot = Binding(store, feishu_config.credentials(config)[0])
        return bot

    cookie = "__Host-llx" if secure else "llx-dev"

    models = ark.Ark()

    async def organize(step, *args):
        while True:
            await asyncio.sleep(5)
            try:
                await asyncio.to_thread(step, store, *args)
            except (sqlite3.Error, OSError, ValueError):
                # Keep serving foreground requests. Never include evidence in logs.
                print("Memory worker could not complete a step", file=sys.stderr)

    def cleanup():
        with store.db() as db:
            attachments.prune(db)

    async def ticker():
        while True:
            await asyncio.sleep(60)
            await asyncio.to_thread(cleanup)

    @asynccontextmanager
    async def lifespan(app):
        cleanup()
        workers = [
            asyncio.create_task(organize(fn, *args))
            for fn, args in (
                (agenda.step, (models,)),
                (exploration.step, ()),
                (briefing.step, ()),
            )
        ]
        task = asyncio.create_task(ticker())
        try:
            yield
        finally:
            for worker in workers:
                worker.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def protect(req: Request, call_next):
        if req.headers.get("host") != origin.split("://")[1]:
            return Response(status_code=400)
        if req.url.path.startswith("/api/"):
            upload = req.url.path == "/api/files" and req.method == "POST"
            if req.method != "GET" and (
                req.headers.get("origin") != origin
                or req.headers.get("content-type")
                != ("application/octet-stream" if upload else "application/json")
            ):
                return Response(status_code=403)
            size = req.headers.get("content-length", "0")
            if (
                not size.isdecimal()
                or len(size) > 8
                or int(size) > (attachments.LIMIT if upload else 32000)
                or "transfer-encoding" in req.headers
            ):
                return Response(status_code=413)
            req.state.device = digest(req.cookies.get(cookie, ""))
        res = await call_next(req)
        if req.url.path.startswith("/api/"):
            res.headers["Cache-Control"] = "no-store"
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        )
        res.headers["Referrer-Policy"] = "no-referrer"
        return res

    @app.exception_handler(RequestValidationError)
    def validation(req, err):
        return JSONResponse({"detail": "请检查内容长度和引用数量"}, status_code=422)

    @app.exception_handler(Conflict)
    def conflict(req, err):
        return JSONResponse({"detail": str(err)}, status_code=409)

    def require(req):
        if not store.authorized(req.state.device):
            raise HTTPException(401, "请先绑定这台设备")

    def mind_request(req, body=None, q=""):
        with store.db() as db:
            if not store.authenticated(db, req.state.device):
                raise HTTPException(401, "请先绑定这台设备")
            if isinstance(body, mind.Grant):
                mind.configure(db, body, models.versions())
            elif isinstance(body, exploration.Control):
                recipient = (
                    briefing.identity(db)
                    if body.channel != "inbox" and secure
                    else None
                )
                exploration.change(db, body, recipient[0] if recipient else "")
            elif isinstance(body, mind.Action):
                mind.change(db, body)
            return mind.snapshot(db, models.versions(), q)

    @app.get("/api/mind")
    def discovery(req: Request):
        return mind_request(req)

    @app.post("/api/mind/search")
    def search(req: Request, body: dict[str, Text]):
        if not body.get("q"):
            raise Conflict("请输入查询词")
        return mind_request(req, q=body["q"])

    @app.post("/api/mind/grant")
    def configure_mind(req: Request, body: mind.Grant):
        return mind_request(req, body)

    @app.post("/api/mind/action")
    def adjust_mind(req: Request, body: mind.Action):
        return mind_request(req, body)

    @app.post("/api/mind/explore")
    def adjust_exploration(req: Request, body: exploration.Control):
        return mind_request(req, body)

    @app.get("/api/tools")
    def list_tools(req: Request):
        require(req)
        with store.db() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT name,kind FROM personal_tools ORDER BY kind,name"
                )
            ]

    @app.post("/api/tools")
    def install_tool(req: Request, body: personal_tools.Install):
        require(req)
        if not secure and body.kind == "github":
            raise Conflict("凭据只能在 HTTPS 工作台配置")
        with store.db() as db:
            if not store.authenticated(db, req.state.device):
                raise HTTPException(401)
            personal_tools.install(db, body)
        return {"ok": True}

    @app.post("/api/tools/remove")
    def remove_tool(req: Request, body: personal_tools.Identity):
        require(req)
        with store.db() as db:
            if not store.authenticated(db, req.state.device):
                raise HTTPException(401)
            db.execute(
                "DELETE FROM personal_tools WHERE name=? AND kind=?",
                (body.name, body.kind),
            )
            db.execute("UPDATE policy SET epoch=epoch+1")
        return {"ok": True}

    @app.post("/api/files")
    async def file_upload(req: Request):
        require(req)
        name = unquote(req.headers.get("x-file-name", "")).strip()
        raw = await req.body()
        return await asyncio.to_thread(
            attachments.upload, store, req.state.device, name, raw
        )

    @app.get("/api/files/{fid}")
    def file_read(req: Request, fid: UUID, preview: bool = False):
        require(req)
        with store.db() as db:
            row = db.execute(
                "SELECT name,raw,picture FROM files WHERE id=? AND (owner=? OR message IS NOT NULL) AND expires>? AND raw IS NOT NULL",
                (str(fid), req.state.device, time.time()),
            ).fetchone()
            if not row or (preview and not row["picture"]):
                raise HTTPException(404, "附件不存在或已过期")
            if preview:
                return Response(
                    row["picture"],
                    media_type="image/png"
                    if row["picture"].startswith(b"\x89PNG")
                    else "image/jpeg",
                )
            return Response(
                row["raw"],
                media_type="application/octet-stream",
                headers={
                    "Content-Disposition": "attachment; filename*=UTF-8''"
                    + quote(row["name"], safe="")
                },
            )

    @app.post("/api/files/{fid}/attach")
    def reattach(req: Request, fid: UUID):
        require(req)
        with store.db() as db:
            row = db.execute(
                "SELECT name,raw FROM files WHERE id=? AND message IS NOT NULL AND expires>? AND raw IS NOT NULL",
                (str(fid), time.time()),
            ).fetchone()
            if not row:
                raise HTTPException(404, "附件不存在或已过期")
            epoch = db.execute("SELECT epoch FROM policy").fetchone()[0]
        return attachments.upload(
            store, req.state.device, row["name"], row["raw"], epoch
        )

    @app.post("/api/files/{fid}/remove")
    def file_remove(req: Request, fid: UUID):
        require(req)
        with store.db() as db:
            row = db.execute(
                "SELECT message,ticket FROM files WHERE id=? AND (owner=? OR message IS NOT NULL)",
                (str(fid), req.state.device),
            ).fetchone()
            if row and row["ticket"]:
                raise Conflict("附件正在使用")
            if row and row["message"]:
                db.execute("UPDATE policy SET epoch=epoch+1")
                db.execute(
                    "UPDATE files SET raw=NULL,picture=NULL,body=NULL,expires=0 WHERE id=?",
                    (str(fid),),
                )
            else:
                db.execute(
                    "DELETE FROM files WHERE id=? AND owner=?",
                    (str(fid), req.state.device),
                )
        return {"ok": True}

    @app.get("/api/status")
    def status(req: Request):
        state = {"authorized": store.authorized(req.state.device)}
        if not state["authorized"]:
            return state
        bot = current_bot()
        if config:
            if not bot:
                state["feishu"] = "setup"
            else:
                state["online"] = feishu_config.online(config)
        if bot:
            with store.db() as db:
                state["feishu"] = "linked" if bot.owner(db) else "available"
        return state

    @app.post("/api/feishu/setup")
    def setup_feishu(req: Request, body: FeishuSetup):
        require(req)
        if not config:
            raise HTTPException(404, "未启用网页配置")
        if config.exists():
            raise Conflict("已配置独立应用，不能在线替换。")
        secret = body.app_secret.get_secret_value().strip()
        if body.app_id == excluded_app or not secret:
            raise Conflict("请使用 X 独立应用的凭据。")
        feishu_config.validate(body.app_id, secret)
        with store.db() as db:
            if not store.authenticated(db, req.state.device):
                raise HTTPException(401, "请先绑定这台设备")
            feishu_config.publish(config, body.app_id, secret)
        return {"ok": True}

    @app.post("/api/feishu")
    def confirm_feishu(req: Request, body: FeishuConfirmation):
        require(req)
        bot = current_bot()
        if not bot:
            raise HTTPException(404, "独立机器人未启用")
        bot.confirm(req.state.device, body.code)
        return {"ok": True}

    @app.post("/api/pair")
    def pair(req: Request, response: Response):
        if store.authorized(req.state.device):
            raise Conflict("设备已绑定")
        token, code = store.pair()
        response.set_cookie(
            cookie,
            token,
            httponly=True,
            secure=secure,
            samesite="strict",
            max_age=604800,
            path="/",
        )
        return {"code": code}

    @app.post("/api/logout")
    def logout(req: Request, response: Response):
        store.logout(req.state.device)
        response.delete_cookie(
            cookie, path="/", secure=secure, httponly=True, samesite="strict"
        )
        return {"ok": True}

    @app.get("/api/workspace")
    def workspace(req: Request):
        require(req)
        return store.read()

    @app.get("/api/profile")
    def read_profile(req: Request):
        require(req)
        with store.db() as db:
            return profile.read(db)

    @app.post("/api/profile")
    def save_profile(req: Request, body: profile.Update):
        require(req)
        return profile.update(store, req.state.device, body)

    @app.post("/api/profile/followup")
    def followup(req: Request, body: profile.Followup):
        require(req)
        if not body.consent:
            raise HTTPException(403, "本次未允许远程推理")
        # Use the normal concurrency and revocation checks. No conversation is saved.
        device, key = req.state.device, str(uuid4())
        _, _, epoch = store.start(
            device, key, body.goal, [], [], None, new_topic=True, ephemeral=True
        )
        try:
            question = model(
                {
                    "当前问题": "初次了解用户。仅根据下方用户原话，用一句中文追问一个能改变下一步建议的具体条件，例如成功标准、限制或已有尝试。不要回答原问题，不要索取身份或隐私。只输出一个简短问句。",
                    "用户原话": body.goal,
                }
            )
        except (subprocess.SubprocessError, OSError, RuntimeError, UnicodeError):
            raise HTTPException(502, "暂时无法追问，可以直接补充或跳过。") from None
        finally:
            with store.db() as db:
                db.execute(
                    "DELETE FROM requests WHERE id=? AND device=?", (key, device)
                )
        require(req)
        with store.db() as db:
            if db.execute("SELECT epoch FROM policy").fetchone()[0] != epoch:
                raise Conflict("资料已更新，请刷新页面")
        return {"question": question[:250]}

    @app.post("/api/private-turn")
    def private_turn(req: Request, body: PrivateTurn):
        require(req)
        device, key = req.state.device, str(uuid4())
        _, payload, epoch = store.start(
            device, key, body.question, [], [], None, new_topic=True, ephemeral=True
        )
        payload["近期对话"] = [
            {"role": role, "text": text}
            for q, a in body.history
            for role, text in (("user", q), ("assistant", a))
        ]
        try:
            if not store.active(device, key, epoch):
                raise Conflict("本轮已取消。")
            result = model(payload)
            if not store.active(device, key, epoch):
                raise Conflict("本轮已失效。")
            return {"answer": result}
        except (subprocess.SubprocessError, OSError, RuntimeError, UnicodeError):
            raise HTTPException(502, "本次临时问答失败。") from None
        finally:
            with store.db() as db:
                db.execute(
                    "DELETE FROM requests WHERE id=? AND device=?", (key, device)
                )

    @app.get("/api/memory/export")
    def export_memory(req: Request):
        with store.db() as db:
            if not store.authenticated(db, req.state.device):
                raise HTTPException(401)
            data = {
                "format": 1,
                "claims_ms": ledger.history(db),
                "manual": [
                    dict(r)
                    for r in db.execute("SELECT * FROM facts ORDER BY created,revision")
                ],
                "sources": [
                    dict(r)
                    for r in db.execute("""SELECT id,topic,text,created FROM messages WHERE role='user'
                        AND id IN (SELECT source FROM facts UNION SELECT source FROM x_claims) ORDER BY seq""")
                ],
                "attachments": [
                    dict(r)
                    for r in db.execute("""SELECT id,message,name,size,expires FROM files WHERE message IN
                        (SELECT source FROM facts UNION SELECT source FROM x_claims)""")
                ],
                "reference_habits": [],
            }
            grant = mind.read(db)
            if grant.patterns and grant.local and not grant.paused:
                data["patterns"] = recall.patterns(db, int(time.time()))
            if grant.habits and grant.local and not grant.paused:
                data["reference_habits"] = recall.habits(db, int(time.time()))
            return JSONResponse(
                data,
                headers={
                    "Content-Disposition": 'attachment; filename="latentlink-memory.json"'
                },
            )

    @app.get("/api/claims")
    def claims(req: Request, at: int | None = None, known: int | None = None):
        with store.db() as db:
            if not store.authenticated(db, req.state.device):
                raise HTTPException(401)
            return {"items": ledger.view(db, at, known), "history": ledger.history(db)}

    @app.post("/api/claims")
    def save_claim(req: Request, body: ledger.Claim):
        with store.db() as db:
            if not store.authenticated(db, req.state.device):
                raise HTTPException(401)
            ledger.change(db, body)
        return store.read()

    @app.post("/api/memory")
    def remember(req: Request, body: Memory):
        require(req)
        store.remember(body.source, body.text, body.revision)
        return store.read()

    @app.post("/api/preview")
    def preview(req: Request, body: Preview):
        require(req)
        return store.preview(
            body.question,
            body.refs,
            body.facts,
            body.selection(),
            body.media(),
            req.state.device,
            new_topic=body.new_topic,
        )

    @app.post("/api/turn")
    def turn(req: Request, body: Turn):
        require(req)
        if not body.consent:
            raise HTTPException(403, "本次未允许远程推理")
        key = str(body.key)
        device = req.state.device
        topic, context, epoch = store.start(
            device,
            key,
            body.question,
            body.refs,
            body.facts,
            body.version,
            body.selection(),
            body.media(),
            new_topic=body.new_topic,
            tools=model is generate and event_source is None,
        )
        if req.headers.get("accept") == "application/x-ndjson":

            async def simulated():
                yield "result", model(context)

            source = event_source or (stream.events if model is generate else None)
            return StreamingResponse(
                stream.response(
                    store,
                    device,
                    key,
                    topic,
                    epoch,
                    body,
                    source(context) if source else simulated(),
                ),
                media_type="application/x-ndjson",
                headers={"X-Accel-Buffering": "no"},
            )
        try:
            result = model(context)
        except (subprocess.SubprocessError, OSError, RuntimeError, UnicodeError):
            store.finish(device, key, topic, epoch, body.question, body.refs, None)
            raise HTTPException(
                502, "模型暂不可用，请稍后再试。未保存本轮对话。"
            ) from None
        try:
            saved = store.finish(
                device,
                key,
                topic,
                epoch,
                body.question,
                body.refs,
                result,
                temporary=body.temporary,
                outputs=attachments.deliver(result, body.output)
                + context.get("_outputs", []),
            )
        except Conflict:
            store.finish(device, key, topic, epoch, body.question, body.refs, None)
            raise
        if not saved:
            raise Conflict("授权或记忆发生变化，已丢弃本轮回答")
        require(req)
        return store.read()

    @app.post("/api/erase")
    def erase(req: Request, body: Removal):
        with store.db() as db:
            if not store.authenticated(db, req.state.device):
                raise HTTPException(401)
            plan = continuity.plan_delete(db, body.source)
            token = digest(
                json.dumps([plan, db.execute("SELECT epoch FROM policy").fetchone()[0]])
            )
            receipt = {k: len(v) if isinstance(v, list) else v for k, v in plan.items()}
            if body.confirm is None:
                return {**receipt, "token": token}
            if body.confirm != token:
                raise Conflict("受影响记录已变化，请重新核对。")
            plan.pop("files")
            logged = vault.record(db, **plan)
            continuity.erase(db, **plan)
            return {**receipt, "journal": logged}

    @app.post("/api/clear")
    def clear(req: Request):
        require(req)
        store.clear()
        return store.read()

    app.mount(
        "/",
        StaticFiles(directory=ROOT / "web/dist", html=True, check_dir=False),
        name="web",
    )
    return app
