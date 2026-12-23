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
        self.origin = "https://x.test"
        with patch.dict(os.environ, X_FEISHU_APP_ID="cli_test"):
            self.web = TestClient(
                create_app(db, self.origin),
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
