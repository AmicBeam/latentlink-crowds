"""Optional personal bot. Only the authenticated SDK socket may submit events."""

import asyncio
import json
import logging
import os
import re
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace
from uuid import uuid4

from . import feishu_config, profile, stream
from .feishu_cards import IM, LiveReply
from .store import Conflict, Store, digest

STOP = {"停止", "/stop", "结束任务"}


def is_stop(data):
    try:
        return json.loads(data.event.message.content)["text"].strip() in STOP
    except (AttributeError, TypeError, ValueError, KeyError):
        return False


class Binding:
    def __init__(self, store, app_id, model=None, *, tools=False, event_source=None):
        self.current = None
        self.event_source = event_source
        self.tools = tools
        self.model = model
        if not re.fullmatch(r"cli_[a-zA-Z0-9]+", app_id):
            raise ValueError("Invalid X_FEISHU_APP_ID")
        self.store = store
        self.app = app_id
        with store.db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS feishu_owner(
                app TEXT PRIMARY KEY, actor TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS feishu_pending(
                app TEXT, actor TEXT, challenge TEXT, expires INTEGER,
                PRIMARY KEY(app,actor));
            CREATE TABLE IF NOT EXISTS feishu_seen(
                message TEXT PRIMARY KEY, expires INTEGER);
            """)

    def owner(self, db):
        row = db.execute(
            "SELECT actor FROM feishu_owner WHERE app=?", (self.app,)
        ).fetchone()
        return row[0] if row else None

    def confirm(self, device, code):
        with self.store.db() as db:
            if not self.store.authenticated(db, device):
                raise Conflict("设备已失效")
            row = db.execute(
                "SELECT actor FROM feishu_pending WHERE app=? AND challenge=? AND expires>?",
                (self.app, digest(code), time.time()),
            ).fetchone()
            if not row or self.owner(db):
                raise Conflict("编号已失效或已有绑定")
            db.execute("INSERT INTO feishu_owner VALUES (?,?)", (self.app, row[0]))
            db.execute("DELETE FROM feishu_pending WHERE app=?", (self.app,))

    def on_action(self, data):
        from lark_oapi.event.callback.model.p2_card_action_trigger import (
            P2CardActionTriggerResponse,
        )

        current = self.current
        stopped = False
        try:
            header, event = data.header, data.event
            operator = event.operator
            if (
                current
                and current.mid
                and header.app_id == self.app
                and header.event_type == "card.action.trigger"
                and header.tenant_key
                and header.tenant_key == operator.tenant_key
                and event.context.open_message_id == current.mid
                and event.action.value == {"action": "stop"}
                and operator.open_id
            ):
                actor = digest(
                    json.dumps([self.app, header.tenant_key, operator.open_id])
                )
                stopped = current.stop(actor)
        except (AttributeError, TypeError, ValueError):
            pass
        return P2CardActionTriggerResponse(
            {
                "toast": {
                    "type": "info",
                    "content": "正在停止任务" if stopped else "任务已结束或操作不可用",
                }
            }
        )

    def receive(self, data, im=None, *, stop_target=None):
        try:
            header, message, sender = data.header, data.event.message, data.event.sender
            user = sender.sender_id.open_id
            if (
                header.app_id != self.app
                or header.event_type != "im.message.receive_v1"
                or not header.tenant_key
                or sender.tenant_key != header.tenant_key
                or sender.sender_type != "user"
                or not user
                or message.chat_type != "p2p"
                or message.message_type != "text"
                or not message.message_id
                or abs(time.time() - int(message.create_time) / 1000) > 300
            ):
                return None
            text = json.loads(message.content)["text"].strip()
        except (AttributeError, TypeError, ValueError, KeyError):
            return None
        actor = digest(json.dumps([self.app, header.tenant_key, user]))
        now = int(time.time())
        with self.store.db() as db:
            db.execute("DELETE FROM feishu_pending WHERE expires<=?", (now,))
            db.execute("DELETE FROM feishu_seen WHERE expires<=?", (now,))
            owner = self.owner(db)
            if owner != actor and (owner or text != "申请绑定"):
                return None
            if not db.execute(
                "INSERT OR IGNORE INTO feishu_seen VALUES (?,?)",
                (digest(self.app + "/" + message.message_id), now + 900),
            ).rowcount:
                return None
            if not owner:
                code = secrets.token_hex(6).upper()
                db.execute(
                    "INSERT OR REPLACE INTO feishu_pending VALUES (?,?,?,?)",
                    (self.app, actor, digest(code), now + 300),
                )
                return f"请在已授权的 X 网页确认飞书绑定编号 {code}。5 分钟内有效，请勿转发。"
            match = re.fullmatch(r"授权我的设备\s+([0-9a-fA-F]{10})", text)
            if match:
                try:
                    self.store.approve_in(db, match[1])
                except Conflict as exc:
                    return str(exc)
                return "设备已授权，有效期 7 天。请返回原浏览器。"
            if (
                text.startswith("授权我的设备")
                or re.fullmatch(r"[0-9a-fA-F]{10,12}", text)
                or text in ("申请绑定", "帮助")
                or not (self.model or self.event_source)
            ):
                return "已绑定。私聊问题直接交给远程 Codex，默认接续网页与飞书最近完成的话题。发送「/新话题 问题内容」可另起话题。处理中发「停止」可结束当前飞书任务。仅在核对本人浏览器后发送“授权我的设备 设备编号”。"
            if text in STOP:
                if (
                    stop_target
                    and stop_target is self.current
                    and stop_target.stop(actor)
                ):
                    return None
                return "当前没有可停止的飞书任务。"
            if text == "取消" or re.fullmatch(r"确认发送\s+[0-9a-fA-F]{6}", text):
                return "现在直接发送问题即可，无需确认编号。"
            if not text or len(text) > 2000:
                return "每次请发送 1 至 2000 字。图片、文件和引用请使用 X 网页。"
            command, *rest = text.split(maxsplit=1)
            new_topic = command in ("/新话题", "/new")
            if new_topic and not rest:
                return "请把新问题写在同一条消息中，例如「/新话题 制定旅行计划」。"
            question = rest[0] if new_topic else text
            info = profile.read(db)
            selection = (
                {"revision": info["revision"], "style": True, "background": False}
                if info["profile"]
                else None
            )
            # This non-cookie ID cannot authenticate an HTTP client. It is revoked on unlink.
            device = "feishu:" + str(uuid4())
            db.execute(
                "DELETE FROM devices WHERE digest LIKE 'feishu:%' AND expires<=?",
                (now,),
            )
            db.execute("INSERT INTO devices VALUES (?,NULL,1,?)", (device, now + 150))
        try:
            key = str(uuid4())
            topic, payload, epoch = self.store.start(
                device,
                key,
                question,
                [],
                [],
                None,
                selection,
                new_topic=new_topic,
                tools=self.tools,
            )

            async def simulated():
                yield "result", self.model(payload)

            async def respond():
                body = SimpleNamespace(
                    question=question, refs=[], output="", temporary=False
                )
                source = (
                    self.event_source(payload) if self.event_source else simulated()
                )
                events = stream.turn(
                    self.store, device, key, topic, epoch, body, source
                )
                if im:

                    def allowed(state):
                        return self.store.active(device, key, epoch, state=state)

                    self.current = LiveReply(im, actor)
                    try:
                        await self.current.deliver(events, allowed)
                    finally:
                        self.current = None
                    return None
                async for event in events:
                    if "answer" in event:
                        return event["answer"]
                    if "error" in event:
                        return event["error"] + " 未保存回答。"

            # The SDK maintains its own default loop for the WebSocket connection.
            with asyncio.Runner(loop_factory=asyncio.new_event_loop) as runner:
                return runner.run(respond())
        except Conflict as exc:
            return str(exc)
        finally:
            self.store.logout(device)


def main():
    import lark_oapi as lark

    os.umask(0o077)
    from lark_oapi.core.log import logger

    logging.getLogger("websockets").disabled = True
    logger.disabled = True
    config = os.getenv("X_FEISHU_CONFIG")
    if config:
        app_id, secret = feishu_config.credentials(Path(config))
    else:
        app_id = os.environ["X_FEISHU_APP_ID"]
        secret = os.environ["X_FEISHU_APP_SECRET"]
    if not secret.strip():
        raise ValueError("Missing bot credentials")
    binding = Binding(
        Store(os.environ["X_DB"]), app_id, event_source=stream.events, tools=True
    )
    client = (
        lark.Client.builder()
        .app_id(app_id)
        .app_secret(secret)
        .timeout(6)
        .log_level(lark.LogLevel.ERROR)
        .build()
    )

    def handle(event, target=None):
        try:
            im = IM(client, event.event.message.message_id)
            answer = binding.receive(event, im, stop_target=target)
            if answer:
                im.reply(answer, "control")
        except Exception:  # noqa: BLE001 - isolate SDK failures without logging private data
            # Never log inbound events, request headers or personal messages.
            print("Feishu event processing failed", flush=True)

    with (
        ThreadPoolExecutor(max_workers=1) as pool,
        ThreadPoolExecutor(max_workers=1) as controls,
    ):

        def dispatch(event):
            if is_stop(event):
                # Capture this turn at receipt. A delayed stop must never target a later turn.
                controls.submit(handle, event, binding.current)
            else:
                pool.submit(handle, event)

        handler = (
            lark.EventDispatcherHandler.builder("", "")
            .register_p2_im_message_receive_v1(dispatch)
            .register_p2_card_action_trigger(binding.on_action)
            .build()
        )
        socket = lark.ws.Client(
            app_id, secret, event_handler=handler, log_level=lark.LogLevel.ERROR
        )
        stop = Event()

        def monitor():
            # SDK 1.10 exposes the connection handle after the websocket handshake.
            while not stop.wait(5):
                if config:
                    stamp = feishu_config.heartbeat(Path(config))
                    if socket._conn is not None:
                        stamp.touch(mode=0o600)
                    else:
                        stamp.unlink(missing_ok=True)

        monitor_thread = Thread(target=monitor, daemon=True)
        monitor_thread.start()
        try:
            socket.start()
            raise SystemExit(1)
        except Exception:  # noqa: BLE001 - SDK errors can carry a private socket URL
            raise SystemExit("Feishu connection failed") from None
        finally:
            stop.set()
            monitor_thread.join()
            if config:
                feishu_config.heartbeat(Path(config)).unlink(missing_ok=True)


if __name__ == "__main__":
    main()
