"""Offline pairing against real SDK event models. No credentials or network."""

import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from lark_oapi.api.im.v1 import P2ImMessageReceiveV1

from backend.feishu import Binding
from backend.server import create_app
from backend.store import Store, digest


class Feishu(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Path(tmp.name) / "unit.sqlite"
        self.store = Store(db)
        self.bot = Binding(self.store, "cli_test")
        self.web_calls = []

        def model(data):
            self.web_calls.append(data)
            return "网页回答" + str(len(self.web_calls))

        self.origin = "https://x.test"
        with patch.dict(os.environ, X_FEISHU_APP_ID="cli_test"):
            self.web = TestClient(
                create_app(db, self.origin, model=model),
                base_url=self.origin,
                headers={"Origin": self.origin},
            )
        self.addCleanup(self.web.close)

    def event(
        self,
        text="申请绑定",
        user="owner",
        tenant="t",
        app="cli_test",
        kind="p2p",
        age=0,
    ):
        return P2ImMessageReceiveV1(
            {
                "header": {
                    "app_id": app,
                    "tenant_key": tenant,
                    "event_type": "im.message.receive_v1",
                },
                "event": {
                    "sender": {
                        "sender_type": "user",
                        "tenant_key": tenant,
                        "sender_id": {"open_id": user},
                    },
                    "message": {
                        "create_time": str(int((time.time() - age) * 1000)),
                        "message_id": str(uuid4()),
                        "message_type": "text",
                        "chat_type": kind,
                        "content": json.dumps({"text": text}),
                    },
                },
            }
        )

    def challenge(self, **kw):
        return re.search("[0-9A-F]{12}", self.bot.receive(self.event(**kw)))[0]

    def confirm(self, code):
        return self.web.post("/api/feishu", json={"code": code}).status_code

    def login(self):
        self.store.approve(self.web.post("/api/pair", json={}).json()["code"])

    def test_owner_only(self):
        other = self.challenge(user="stranger")
        code = self.challenge()
        self.assertEqual(self.confirm(code), 401)
        self.login()
        self.assertEqual(self.confirm(code), 200)
        self.assertEqual(self.confirm(code), 409)
        self.assertEqual(self.confirm(other), 409)
        token, number = self.store.pair()
        cmd = f"授权我的设备 {number}"
        for invalid in (
            {"kind": "group"},
            {"app": "cli_other"},
            {"tenant": "t2"},
            {"age": 301},
            {"user": "stranger"},
        ):
            self.assertIsNone(self.bot.receive(self.event(cmd, **invalid)))
        self.bot.receive(self.event(number))
        self.assertFalse(self.store.authorized(digest(token)))
        event = self.event(cmd)
        self.assertIn("7 天", self.bot.receive(event))
        self.assertIsNone(Binding(self.store, "cli_test").receive(event))
        self.assertTrue(self.store.authorized(digest(token)))
        self.assertEqual(self.store.read(), {"entries": [], "facts": []})

    def test_expiration_and_replacement(self):
        self.login()
        first = self.challenge()
        second = self.challenge()
        self.assertEqual(self.confirm(first), 409)
        with self.store.db() as db:
            db.execute("UPDATE feishu_pending SET expires=1")
        self.assertEqual(self.confirm(second), 409)
        self.assertIsNone(self.bot.receive(self.event(kind="group")))
        self.assertEqual(self.web.get("/api/status").json()["feishu"], "available")

    def test_private_turn(self):
        self.login()
        self.assertEqual(self.confirm(self.challenge()), 200)
        calls = []

        def model(payload):
            calls.append(payload)
            self.assertEqual(self.store.read()["entries"], [])
            return "回答"

        self.bot.model = model
        self.assertIsNone(self.bot.receive(self.event("提问", user="stranger")))

        self.assertIsNone(self.bot.receive(self.event("提问", kind="group")))
        self.assertIn("无需确认", self.bot.receive(self.event("确认发送 ABC123")))
        self.assertIn("无需确认", self.bot.receive(self.event("取消")))
        self.assertIn("已绑定", self.bot.receive(self.event("帮助")))
        self.assertEqual(calls, [])
        event = self.event("实际问题")
        self.assertEqual(self.bot.receive(event), "回答")
        self.assertIsNone(self.bot.receive(event))
        self.assertEqual(
            calls,
            [
                {
                    "当前问题": "实际问题",
                    "近期对话": [],
                    "明确引用": [],
                    "已确认的当前记忆": [],
                }
            ],
        )
        self.assertEqual(
            [m["text"] for m in self.web.get("/api/workspace").json()["entries"]],
            ["实际问题", "回答"],
        )

        def clear_during_turn(payload):
            self.store.clear()
            return "不应保存"

        self.bot.model = clear_during_turn
        self.assertIn("未保存", self.bot.receive(self.event("清空时正在处理的问题")))
        self.assertEqual(self.store.read()["entries"], [])
        with self.store.db() as db:
            self.assertFalse(
                db.execute(
                    "SELECT 1 FROM devices WHERE digest LIKE 'feishu:%'"
                ).fetchone()
            )

    def test_shared_main_context(self):
        self.login()
        self.assertEqual(self.confirm(self.challenge()), 200)
        self.web.post(
            "/api/profile",
            json={
                "revision": 0,
                "profile": {"background": "仅限本轮", "length": "简短"},
            },
        )

        def web(text, refs=()):
            result = self.web.post(
                "/api/turn",
                json={
                    "question": text,
                    "refs": refs,
                    "facts": [],
                    "key": str(uuid4()),
                    "consent": True,
                    "personal": {"revision": 1, "style": True, "background": False},
                },
                headers={"Accept": "application/x-ndjson"},
            )
            self.assertEqual(result.status_code, 200)
            return json.loads(result.text.splitlines()[-1])["workspace"]["entries"][-1]

        calls = []

        def reply(data):
            calls.append(data)
            return "飞书回答" + str(len(calls))

        first = web("旅行预算 800")
        # A separate process only shares the database, not in-memory state.
        bot = Binding(Store(self.store.path), "cli_test", model=reply)
        self.assertEqual(bot.receive(self.event("还剩多少")), "飞书回答1")
        self.assertEqual(
            [r["text"] for r in calls[-1]["近期对话"]], ["旅行预算 800", "网页回答1"]
        )
        self.assertEqual(calls[-1]["本轮个人资料"], self.web_calls[0]["本轮个人资料"])
        self.assertNotIn("仅限本轮", str(calls))
        second = web("再扣 30")
        self.assertEqual(first["topic"], second["topic"])
        self.assertEqual(
            [r["text"] for r in self.web_calls[-1]["近期对话"]],
            ["旅行预算 800", "网页回答1", "还剩多少", "飞书回答1"],
        )
        self.assertEqual(len(calls), 1)
        self.assertIn("同一条", bot.receive(self.event("/新话题")))
        self.assertEqual(bot.receive(self.event("/新话题 周一开会")), "飞书回答2")
        self.assertEqual(calls[-1]["近期对话"], [])
        self.assertEqual(calls[-1]["当前问题"], "周一开会")
        third = web("具体几点")
        self.assertNotEqual(first["topic"], third["topic"])
        self.assertNotIn("预算", str(self.web_calls[-1]))
        fourth = web("回到旅行", [first["id"]])
        self.assertEqual(first["topic"], fourth["topic"])
        bot.receive(self.event("接着安排"))
        self.assertIn("再扣 30", str(calls[-1]))
        self.assertNotIn("开会", str(calls[-1]))
        self.store.clear()
        bot.receive(self.event("还有记录吗"))
        self.assertEqual(calls[-1]["近期对话"], [])

    def test_setup(self):
        from backend import feishu_config

        path = self.store.path.with_name("bot.json")
        with patch.dict(
            os.environ,
            X_FEISHU_CONFIG=str(path),
            X_FEISHU_APP_ID="",
            X_FEISHU_EXCLUDED_APP="cli_existing",
        ):
            app = create_app(self.store.path, self.origin)
        data = {"app_id": "cli_test", "app_secret": uuid4().hex}
        route = "/api/feishu/setup"
        with (
            TestClient(
                app, base_url=self.origin, headers={"Origin": self.origin}
            ) as web,
            patch.object(feishu_config, "HTTPSConnection") as connection,
        ):
            self.assertEqual(web.get("/api/status").json(), {"authorized": False})
            self.assertEqual(web.post(route, json=data).status_code, 401)
            self.store.approve(web.post("/api/pair", json={}).json()["code"])
            self.assertEqual(web.get("/api/status").json()["feishu"], "setup")
            self.assertEqual(
                web.post(
                    route, json=data, headers={"Origin": "https://other.test"}
                ).status_code,
                403,
            )
            self.assertEqual(
                web.post(route, json=dict(data, app_id="cli_existing")).status_code, 409
            )
            connection.assert_not_called()
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"code": 1}'
            self.assertEqual(web.post(route, json=data).status_code, 409)
            self.assertFalse(path.exists())
            response.read.return_value = b'{"code":0,"tenant_access_token":"fake"}'
            self.assertEqual(web.post(route, json=data).json(), {"ok": True})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(
                web.post(route, json=dict(data, app_id="cli_other")).status_code, 409
            )
            self.assertEqual(
                feishu_config.credentials(path), ("cli_test", data["app_secret"])
            )
            self.assertEqual(
                web.get("/api/status").json(),
                {"authorized": True, "feishu": "available", "online": False},
            )
            feishu_config.heartbeat(path).touch()
            self.assertTrue(web.get("/api/status").json()["online"])
            self.assertEqual(
                web.post("/api/feishu", json={"code": self.challenge()}).status_code,
                200,
            )
            self.assertEqual(web.get("/api/status").json()["feishu"], "linked")
