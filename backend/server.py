"""Personal demo front door. Start as a single worker, loopback only."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .feishu import Binding
from .store import Conflict, Store, digest

ROOT = Path(__file__).resolve().parents[1]
Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
Ref = Annotated[str, StringConstraints(pattern=r"^[a-f0-9-]{36}$")]


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Text
    refs: list[Ref] = Field(max_length=6)
    facts: list[Ref] = Field(max_length=6)


class Turn(Preview):
    key: UUID
    version: str = Field(pattern="^[a-f0-9]{64}$")
    consent: bool


class FeishuConfirmation(BaseModel):
    code: str = Field(pattern=r"^[0-9A-F]{12}$")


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
            k: os.environ[k] for k in ("HOME", "PATH", "X_AUTH_FILE") if k in os.environ
        },
    )
    if not result.stdout.strip():
        raise RuntimeError("No response")
    return result.stdout.strip()


def create_app(path=None, origin=None, model=generate):
    os.umask(0o077)
    store = Store(path or os.environ.get("X_DB", str(ROOT / "private/personal.sqlite")))
    bot_id = os.getenv("X_FEISHU_APP_ID")
    bot = Binding(store, bot_id) if bot_id else None
    origin = origin or os.environ.get("X_ORIGIN", "http://127.0.0.1:8765")
    secure = origin.startswith("https://")
    cookie = "__Host-llx" if secure else "llx-dev"
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def protect(req: Request, call_next):
        if req.headers.get("host") != origin.split("://")[1]:
            return Response(status_code=400)
        if req.url.path.startswith("/api/"):
            if req.method != "GET" and (
                req.headers.get("origin") != origin
                or req.headers.get("content-type") != "application/json"
            ):
                return Response(status_code=403)
            size = req.headers.get("content-length", "0")
            if (
                not size.isdecimal()
                or len(size) > 6
                or int(size) > 32000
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

    @app.get("/api/status")
    def status(req: Request):
        state = {"authorized": store.authorized(req.state.device)}
        if bot and state["authorized"]:
            with store.db() as db:
                state["feishu"] = "linked" if bot.owner(db) else "available"
        return state

    @app.post("/api/feishu")
    def confirm_feishu(req: Request, body: FeishuConfirmation):
        require(req)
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

    @app.post("/api/memory")
    def remember(req: Request, body: Memory):
        require(req)
        store.remember(body.source, body.text, body.revision)
        return store.read()

    @app.post("/api/preview")
    def preview(req: Request, body: Preview):
        require(req)
        return store.preview(body.question, body.refs, body.facts)

    @app.post("/api/turn")
    def turn(req: Request, body: Turn):
        require(req)
        if not body.consent:
            raise HTTPException(403, "本次未允许远程推理")
        key = str(body.key)
        device = req.state.device
        topic, context, epoch = store.start(
            device, key, body.question, body.refs, body.facts, body.version
        )
        try:
            result = model(context)
        except (subprocess.SubprocessError, OSError, RuntimeError, UnicodeError):
            store.finish(device, key, topic, epoch, body.question, body.refs, None)
            raise HTTPException(
                502, "模型暂不可用，请稍后再试。未保存本轮对话。"
            ) from None
        if not store.finish(
            device, key, topic, epoch, body.question, body.refs, result
        ):
            raise Conflict("授权或记忆发生变化，已丢弃本轮回答")
        require(req)
        return store.read()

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
