"""NDJSON progress with final commit gated on owner session and policy version."""

import asyncio
import json
import os
import sys
from pathlib import Path
from time import monotonic

from . import attachments, workspace
from .store import Conflict


async def events(payload):
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "backend.answer",
        "--stream",
        cwd=Path(__file__).resolve().parents[1],
        env={
            k: os.environ[k]
            for k in ("HOME", "PATH", "X_AUTH_FILE", "X_WORKSPACE_KEY")
            if k in os.environ
        },
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        limit=10 * 1024 * 1024,
    )
    try:
        proc.stdin.write(json.dumps(payload).encode())
        await proc.stdin.drain()
        proc.stdin.close()
        async for line in proc.stdout:
            yield json.loads(line)
        if await proc.wait() != 0:
            raise RuntimeError("Model failed")
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


def frame(**payload):
    return json.dumps(payload, ensure_ascii=False) + "\n"


async def response(store, device, key, topic, epoch, body, source):
    start = monotonic()
    steps = []
    committed = False

    def step(kind, text):
        entry = {"kind": kind, "text": text, "ms": int((monotonic() - start) * 1000)}
        if len(steps) < 64 or kind == "done":
            steps.append(entry)
        return frame(step=entry)

    def finish(answer, outputs=()):
        return store.finish(
            device,
            key,
            topic,
            epoch,
            body.question,
            body.refs,
            answer,
            steps,
            body.temporary,
            outputs,
        )

    try:
        yield step("stage", "已整理本轮材料")
        result = None
        exports = []
        async with asyncio.timeout(110):
            try:
                async for kind, text in source:
                    if not store.active(device, key, epoch):
                        raise Conflict("授权或资料已变化，本轮已停止。")
                    if kind == "result":
                        result = text.strip()
                    elif kind == "exports":
                        exports = workspace.unpack(text)
                    elif kind == "delta":
                        yield frame(delta=text)
                    elif kind in ("stage", "writing", "update", "tool"):
                        yield step(kind, text)
            finally:
                await source.aclose()
        if not result:
            raise RuntimeError("Empty answer")
        if body.output:
            yield step("stage", "生成附件")
        outputs = await asyncio.to_thread(attachments.deliver, result, body.output)
        step("done", "回答完成")
        committed = finish(result, outputs + exports)
        if not committed or not store.authorized(device):
            raise Conflict("授权或资料已变化，请刷新查看。")
        yield frame(workspace=store.read())
    except Conflict as exc:
        yield frame(error=str(exc))
    except (OSError, RuntimeError, ValueError, TimeoutError):
        yield frame(error="本次生成中断，未保存回答。请稍后重试。")
    finally:
        if not committed:
            finish(None)
