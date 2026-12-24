"""BotMux Remote Runner v1. Host lifecycle only. X is the sole conversation owner."""

import asyncio
import contextlib
import json
import os
import pwd
import re
import socket
import struct
from pathlib import Path

from . import feishu_config, stream
from .feishu import Binding, Question
from .feishu_cards import note
from .store import Store, digest

NAME = "latentlink"
WIRE = {"protocol": "botmux.remote-runner", "version": 1}
CAPABILITIES = ["start", "resume", "turn", "cancel", "detach", "reattach", "status"]
LIMIT = 4 * 1024 * 1024


def user_text(content):
    # v3.59 wraps prompts in routing and formatting instructions. No XML field
    # is an identity. Parse ONLY the body, never forward host instructions.
    text = content.replace("\r\n", "\n")
    bodies = re.findall(
        r"^<user_message>\n(.*?)\n</user_message>[ \t]*$",
        text,
        re.MULTILINE | re.DOTALL,
    )
    if len(bodies) == 1:
        return bodies[0].strip()
    if bodies or "<user_message>" in text or "<botmux_" in text or "<sender " in text:
        raise ValueError("Ambiguous message")
    return text.strip()


def verify_owner(binding, owner):
    if owner.get("app") != binding.app or any(
        not owner.get(k) for k in ("user", "tenant", "chat")
    ):
        raise ValueError("Missing owner")
    expected = digest(json.dumps([binding.app, owner["tenant"], owner["user"]]))
    with binding.store.db() as db:
        if binding.owner(db) != expected:
            raise ValueError("Owner binding changed")


class Runner:
    def __init__(self, binding, owner, context, writer):
        self.binding = binding
        self.owner = owner
        self.writer = writer
        self.session = context.get("SESSION_ID")
        if (
            not self.session
            or context.get("CHAT_TYPE") != "p2p"
            or context.get("CHAT_ID") != owner["chat"]
            or context.get("LARK_APP_ID") != binding.app
        ):
            raise ValueError("Unverified transport")
        self.status = "new"
        self.task = None
        self.state = {
            "version": 1,
            "provider": NAME,
            "generation": 1,
            "remoteSessionId": "x:" + self.session,
        }

    async def emit(self, kind, **fields):
        data = json.dumps(dict(WIRE, type=kind, **fields), ensure_ascii=False).encode()
        if len(data) > LIMIT:
            raise ValueError("event too large")
        self.writer.write(data + b"\n")
        await self.writer.drain()

    async def fail(self, req):
        await self.emit(
            "failure",
            requestId=req["requestId"],
            code="not_accepted",
            message="未接受本轮请求，请核对本人私聊与绑定状态。",
            status="failed",
            retryable=False,
        )

    async def cancel(self):
        if self.task:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task
            self.task = None

    async def command(self, req):
        if (
            not isinstance(req, dict)
            or any(req.get(k) != v for k, v in WIRE.items())
            or not isinstance(req.get("requestId"), str)
            or not req["requestId"]
        ):
            raise ValueError("Malformed command")
        rid = req["requestId"]
        op = req.get("type")
        if (
            op == "hello"
            and self.status == "new"
            and req.get("sessionId") == self.session
        ):
            self.status = "starting"
            return await self.emit(
                "hello", requestId=rid, provider=NAME, capabilities=CAPABILITIES
            )
        if (
            op in ("start", "resume")
            and self.status == "starting"
            and req.get("sessionId") == self.session
        ):
            if op == "resume":
                state = req.get("state", {})
                gen = state.get("generation")
                if (
                    type(gen) is not int
                    or gen < 1
                    or state != dict(self.state, generation=gen)
                ):
                    return await self.fail(req)
                self.state["generation"] = gen + int(req.get("resumeMode") == "rebuild")
            self.status = "ready"
            return await self.emit("ready", requestId=rid, state=self.state)
        if op == "turn" and self.status == "ready":
            caller = req.get("trustedCaller") or {}
            turn = req.get("turnId")
            if (
                not isinstance(turn, str)
                or not turn
                or not isinstance(req.get("content"), str)
                or not isinstance(caller, dict)
                or caller.get("senderType") != "user"
                or caller.get("requestLarkAppId") != self.binding.app
                or caller.get("requestUserOpenId") != self.owner["user"]
                or caller.get("source")
                or caller.get("taskContinuation")
            ):
                return await self.fail(req)
            try:
                verify_owner(self.binding, self.owner)
                text = user_text(req["content"])
            except ValueError:
                return await self.fail(req)
            self.status = "busy"
            await self.emit("status", requestId=rid, status="busy", state=self.state)
            self.task = asyncio.create_task(self.run(turn, text))
            return
        if op == "cancel":
            await self.cancel()
            self.status = "closed"
        elif op == "detach" and self.status == "ready":
            self.status = "detached"
        elif op == "reattach" and self.status == "detached":
            self.status = "ready"
        elif op != "status" or self.status in ("new", "starting"):
            return await self.fail(req)
        await self.emit("status", requestId=rid, status=self.status, state=self.state)

    async def run(self, turn, text):
        async def deliver(events, allowed):
            async for event in events:
                step = event.get("step")
                if step:
                    await self.emit(
                        "progress", turnId=turn, content=step["text"] + "\n"
                    )
                if "delta" in event:
                    await self.emit("progress", turnId=turn, content=event["delta"])
                if "error" in event:
                    return event["error"]
                if "answer" in event and allowed("done"):
                    answer = event["answer"]
                    if event["files"]:
                        answer += "\n\n" + note("在 X 网页主会话下载文件")
                    return answer
            return "本轮已停止，请刷新 X 网页查看。"

        try:
            incoming = self.binding.prepare(
                self.owner["tenant"],
                self.owner["user"],
                turn,
                text,
                self.owner["chat"],
                via_runner=True,
            )
            if isinstance(incoming, Question):
                result = await self.binding.answer(incoming, deliver)
            else:
                result = incoming
            verify_owner(self.binding, self.owner)
            await self.emit(
                "final", turnId=turn, content=result or "", state=self.state
            )
        except Exception:  # noqa: BLE001 - never put model errors or private data on the wire
            with contextlib.suppress(OSError):
                await self.emit(
                    "failure",
                    turnId=turn,
                    code="turn_failed",
                    message="处理未完成，请在 X 网页核对当前状态。",
                    status="failed",
                    retryable=False,
                )
        finally:
            self.status = "ready"


async def serve(reader, writer, *, binding, owner, uid, stamp):
    runner = None
    try:
        sock = writer.get_extra_info("socket")
        _, peer, _ = struct.unpack(
            "3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        if peer != uid:
            return
        header = json.loads(await asyncio.wait_for(reader.readline(), timeout=6))
        if header == {"connected": True}:
            stamp.touch(mode=0o600)
            return
        runner = Runner(binding, owner, header, writer)
        while line := await reader.readline():
            await runner.command(json.loads(line))
    except (OSError, ValueError, AttributeError, TypeError, KeyError, TimeoutError):
        print("BotMux transport closed or rejected", flush=True)
    finally:
        if runner:
            await runner.cancel()
        writer.close()


async def main():
    account = pwd.getpwnam("ll-botmux")
    cfg = Path(os.environ["X_FEISHU_CONFIG"])
    app = feishu_config.credentials(cfg)[0]
    owner = json.loads(cfg.with_name("botmux-owner.json").read_text())
    binding = Binding(
        Store(os.environ["X_DB"]), app, event_source=stream.events, tools=True
    )
    verify_owner(binding, owner)

    async def connect(reader, writer):
        await serve(
            reader,
            writer,
            binding=binding,
            owner=owner,
            uid=account.pw_uid,
            stamp=feishu_config.heartbeat(cfg),
        )

    path = Path("/run/latentlink-runner/x.sock")
    server = await asyncio.start_unix_server(connect, path, limit=LIMIT)
    os.chown(path, -1, account.pw_gid)
    path.chmod(0o660)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
