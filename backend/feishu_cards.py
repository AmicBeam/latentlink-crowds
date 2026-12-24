"""Feishu IM replies. Only consume public events from stream.turn."""

import asyncio
import json
import os
import re
from time import monotonic

from .store import digest

REFRESH = 1.0
HEARTBEAT = 5.0
MIN_INTERVAL = 0.3


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def clipped(text, limit):
    # Include JSON escaping in the size budget. Never split a Unicode character.
    if len(encode(text).encode()) <= limit:
        return text
    lo, hi = 0, min(len(text), limit)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if len(encode(text[:mid]).encode()) > limit - 3:
            hi = mid - 1
        else:
            lo = mid
    return text[:lo] + "…"


def markdown(text):
    # Model text must not become Feishu mentions, images or custom URL actions.
    parts = re.split(
        r"(^[ \t]*```[^\n]*\n[\s\S]*?(?:^[ \t]*```[ \t]*$|\Z))",
        text,
        flags=re.MULTILINE,
    )
    for i in range(0, len(parts), 2):
        plain = parts[i].replace("<", "&lt;")
        plain = re.sub(r"!\[([^\]\n]*)\]\([^\n)]*\)", r"\1", plain)
        parts[i] = re.sub(
            r"\]\((?!https?://)[^\n)]*\)", "]", plain, flags=re.IGNORECASE
        )
    if len(parts) > 1 and not parts[-1] and not parts[-2].rstrip().endswith("\n```"):
        parts.append("\n```")
    return {"tag": "markdown", "content": clipped("".join(parts), 12400)}


def card(*elements):
    return {
        "schema": "2.0",
        "config": {"update_multi": True},
        "body": {"elements": list(elements)},
    }


def note(label, link=True):
    origin = os.getenv("X_ORIGIN", "").rstrip("/")
    if link and re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?", origin):
        return f"[{label}]({origin}/#try)"
    return label


def answer_text(answer, files, *, plain=False):
    text = clipped(answer, 12000)
    truncated = text != answer
    if not plain:
        safe = markdown(text)["content"]
        truncated |= len(encode(safe).encode()) > 12000
        text = clipped(safe, 12000)
    if truncated:
        text += "\n\n" + note("请在 X 网页查看全文", not plain)
    if files:
        text += "\n\n" + note("在 X 网页主会话下载生成的文件", not plain)
    return text


class IM:
    """Use the same bot identity for reply and patch. Never log request bodies."""

    def __init__(self, client, message_id):
        self.api = client.im.v1.message
        self.message_id = message_id

    def reply(self, content, role):
        from lark_oapi.api.im.v1 import ReplyMessageRequest, ReplyMessageRequestBody

        text = isinstance(content, str)
        body = (
            ReplyMessageRequestBody.builder()
            .msg_type("text" if text else "interactive")
            .content(encode({"text": content} if text else content))
            .uuid(digest(self.message_id + "/" + role)[:32])
            .build()
        )
        request = (
            ReplyMessageRequest.builder()
            .message_id(self.message_id)
            .request_body(body)
            .build()
        )
        result = self.api.reply(request)
        if result.success():
            return result.data.message_id
        rejected(result)
        return None

    def patch(self, mid, content):
        from lark_oapi.api.im.v1 import PatchMessageRequest, PatchMessageRequestBody

        body = PatchMessageRequestBody.builder().content(encode(content)).build()
        request = (
            PatchMessageRequest.builder().message_id(mid).request_body(body).build()
        )
        result = self.api.patch(request)
        if not result.success():
            rejected(result)
            return False
        return True


def rejected(result):
    code = result.code if isinstance(result.code, int) else "unknown"
    print(f"Feishu message rejected ({code})", flush=True)


def panel(title, elements):
    return {
        "tag": "collapsible_panel",
        "expanded": False,
        "header": {
            "title": {"tag": "plain_text", "content": title},
            "icon": {"tag": "standard_icon", "token": "down-small-ccm_outlined"},
            "icon_position": "follow_text",
            "icon_expanded_angle": -180,
        },
        "elements": elements,
    }


def tool_count(steps):
    return sum(
        step["kind"] == "tool" and step["text"].endswith(" · 开始") for step in steps
    )


def timeline(steps):
    """Group adjacent tool calls between the public updates they belong to."""
    groups = []
    for step in steps:
        if step["kind"] == "tool" and groups and groups[-1][-1]["kind"] == "tool":
            groups[-1].append(step)
        else:
            groups.append([step])
    elements = []
    budget = 6600
    for group in reversed(groups):
        if group[0]["kind"] == "tool":
            lines = [f"`{step['ms'] / 1000:.1f}s`  {step['text']}" for step in group]
            item = panel(
                f"已调用 {tool_count(group)} 次工具", [markdown("\n".join(lines))]
            )
        else:
            step = group[0]
            item = markdown(
                clipped(step["text"], 1100)
                if step["kind"] == "update"
                else f"`{step['ms'] / 1000:.1f}s`  {step['text']}"
            )
        budget -= len(encode(item).encode())
        if budget < 0 or len(elements) >= 14:
            elements.append(markdown("… 更早的步骤见 X 网页"))
            break
        elements.append(item)
    return list(reversed(elements))


class LiveReply:
    def __init__(self, im, actor):
        self.actor = actor
        self.task = None
        self.im = im
        self.mid = None
        self.attempted = False
        self.steps = []
        self.partial = ""
        self.version = 0
        self.started = monotonic()
        self.last_patch = 0
        self.done = asyncio.Event()

    def stop(self, actor):
        task = self.task
        if self.actor != actor or not task or self.done.is_set():
            return False

        def cancel():
            if not self.done.is_set() and not task.cancelling():
                task.cancel()

        try:
            task.get_loop().call_soon_threadsafe(cancel)
            return True
        except RuntimeError:
            return False

    def observe(self, event):
        if "step" in event:
            step = event["step"]
            self.steps.append(step)
            if step["kind"] == "writing":
                self.partial = ""
        elif "delta" in event and len(self.partial) < 12000:
            self.partial += event["delta"][:12000]
        self.version += 1

    def progress(self):
        title = "正在处理"
        if self.steps:
            latest = self.steps[-1]
            if latest["kind"] == "writing":
                title = "正在生成回答"
            elif latest["kind"] == "tool" and latest["text"].endswith(" · 开始"):
                title = "正在" + latest["text"].removesuffix(" · 开始")
        elements = [markdown(f"**{title}**　{monotonic() - self.started:.0f} 秒")]
        elements.extend(timeline(self.steps))
        if self.partial.strip():
            elements.extend([{"tag": "hr"}, markdown(clipped(self.partial, 10000))])
        elements.extend(
            [
                markdown("也可发送「停止」结束本轮"),
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "结束任务"},
                    "width": "fill",
                    "type": "default",
                    "behaviors": [{"type": "callback", "value": {"action": "stop"}}],
                },
            ]
        )
        return card(*elements)

    def final(self, result):
        if "error" in result:
            return card(markdown(result["error"]))
        elapsed = monotonic() - self.started
        text = answer_text(result["answer"], result["files"])
        count = tool_count(self.steps)
        title = f"执行记录 · {elapsed:.1f} 秒"
        if count:
            title += f" · 已调用 {count} 次工具"
        return card(
            {"tag": "markdown", "content": text},
            {"tag": "hr"},
            panel(title, timeline(self.steps)),
        )

    async def wait_interval(self):
        remaining = self.last_patch + MIN_INTERVAL - monotonic()
        if remaining > 0:
            await asyncio.sleep(remaining)

    async def patch(self, content):
        self.last_patch = monotonic()
        return await asyncio.to_thread(self.im.patch, self.mid, content)

    async def paint(self, allowed):
        # SDK calls are blocking. Keep one writer, separate from the model timeout.
        version = self.version
        if self.done.is_set() or not allowed("running"):
            return
        self.attempted = True
        self.mid = await asyncio.to_thread(self.im.reply, self.progress(), "progress")
        last = monotonic()
        while self.mid and not self.done.is_set():
            try:
                await asyncio.wait_for(self.done.wait(), timeout=REFRESH)
                break
            except TimeoutError:
                pass
            if version == self.version and monotonic() - last < HEARTBEAT:
                continue
            await self.wait_interval()
            if self.done.is_set() or not allowed("running"):
                break
            version = self.version
            if not await self.patch(self.progress()):
                break
            last = monotonic()

    async def deliver(self, events, allowed):
        self.task = asyncio.current_task()
        writer = asyncio.create_task(self.paint(allowed))
        result = {"error": "本轮处理意外中断，请在 X 网页核对状态。"}
        try:
            async for event in events:
                if "answer" in event or "error" in event:
                    result = event
                else:
                    self.observe(event)
        except asyncio.CancelledError:
            result = {"error": "任务已停止，本轮未保存。"}
        finally:
            self.done.set()
            try:
                await writer
            except Exception:  # noqa: BLE001 - SDK errors can contain personal data
                print("Feishu progress unavailable", flush=True)
            await self.wait_interval()
            if "answer" in result and not allowed("done"):
                result = {"error": "授权或资料已变化，本轮已停止。"}
            await self.finish(result, allowed)

    async def finish(self, result, allowed):
        # Do not repeat an ambiguous final send. Only explicit rejections fall back.
        if self.mid:
            if await self.patch(self.final(result)):
                return
            await self.wait_interval()
            await self.patch(
                card(
                    markdown(
                        "本轮已结束。卡片无法显示完整内容，请查看文字回复或 X 网页。"
                    )
                )
            )
        if "answer" in result and not allowed("done"):
            return
        if not self.attempted and await asyncio.to_thread(
            self.im.reply, self.final(result), "final"
        ):
            return
        text = result.get("error") or answer_text(
            result["answer"], result["files"], plain=True
        )
        await asyncio.to_thread(self.im.reply, text, "text")
