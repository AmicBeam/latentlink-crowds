"""Offline tests against a fresh SQLite database and a deterministic responder."""

import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.server import create_app
from backend.store import Conflict, Store


class Personal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "test.sqlite"
        self.db = Store(path)
        self.origin = "https://x.test"
        self.sent = []

        def model(payload):
            self.sent.append(payload)
            return "回答" + str(len(self.sent))

        self.client = TestClient(
            create_app(path, self.origin, model),
            base_url=self.origin,
            headers={"Origin": self.origin},
        )
        self.addCleanup(self.client.close)

    def post(self, path, **body):
        return self.client.post("/api/" + path, json=body)

    def login(self):
        response = self.post("pair")
        code = response.json()["code"]
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertIn("Secure", response.headers["set-cookie"])
        self.assertFalse(self.client.get("/api/status").json()["authorized"])
        self.db.approve(code)
        with self.assertRaises(Conflict):
            self.db.approve(code)
        self.assertTrue(self.client.get("/api/status").json()["authorized"])

    def plan(self, question, refs=(), facts=(), *, new_topic=False):
        fields = {
            "question": question,
            "refs": refs,
            "facts": facts,
            "new_topic": new_topic,
        }
        preview = self.post("preview", **fields).json()
        return dict(
            **fields, consent=True, key=str(uuid4()), version=preview["version"]
        )

    def send(self, question, refs=(), facts=(), *, new_topic=False):
        response = self.post(
            "turn", **self.plan(question, refs, facts, new_topic=new_topic)
        )
        self.assertEqual(response.status_code, 200)
        return response.json()["entries"][-2:]

    def test_owner_origin_and_logout(self):
        self.assertEqual(self.client.get("/api/workspace").status_code, 401)
        self.assertEqual(self.post("clear").status_code, 401)
        self.assertEqual(
            self.client.post(
                "/api/pair", json={}, headers={"Origin": "https://other.test"}
            ).status_code,
            403,
        )
        self.login()
        self.assertEqual(
            self.client.get("/api/workspace").headers["cache-control"], "no-store"
        )
        self.post("logout")
        self.assertEqual(self.client.get("/api/workspace").status_code, 401)

    def test_parallel_topics_and_comparison(self):
        self.login()
        a, b = self.send("工作")
        c, d = self.send("娱乐", new_topic=True)
        e, _f = self.send("工作第二项", [b["id"]])
        self.assertEqual(a["topic"], e["topic"])
        self.assertNotIn("娱乐", str(self.sent[-1]))
        g, h = self.send("比较", [a["id"], d["id"]])
        self.assertNotIn(g["topic"], [a["topic"], c["topic"]])
        self.assertEqual(self.sent[-1]["近期对话"], [])
        self.assertEqual(
            [r["text"] for r in self.sent[-1]["明确引用"]], ["工作", "回答2"]
        )
        self.assertEqual(Store(self.db.path).read()["entries"][-1]["id"], h["id"])

    def test_shared_context_limit_and_stale_version(self):
        self.login()
        for i in range(6):
            self.send(f"问题{i}")
        history = self.sent[-1]["近期对话"]
        self.assertEqual(len(history), 8)
        self.assertEqual(history[0]["text"], "问题1")
        self.assertEqual(history[-1]["text"], "回答5")
        plan = self.plan("旧版预览")
        self.send("换话题", new_topic=True)
        self.assertEqual(self.sent[-1]["近期对话"], [])
        self.assertEqual(self.post("turn", **plan).status_code, 409)
        self.send("继续")
        self.assertEqual(
            [m["text"] for m in self.sent[-1]["近期对话"]], ["换话题", "回答7"]
        )

    def test_busy_then_failed_turn_keeps_previous_topic(self):
        from backend.store import digest

        self.login()
        a, _ = self.send("之前的话题")
        device = digest(self.client.cookies["__Host-llx"])
        key = str(uuid4())
        topic, _, epoch = self.db.start(
            device, key, "临时问题", [], [], None, new_topic=True
        )
        self.assertEqual(self.post("turn", **self.plan("继续")).status_code, 409)
        self.assertFalse(
            self.db.finish(device, key, topic, epoch, "临时问题", [], None)
        )
        b, _ = self.send("继续")
        self.assertEqual(a["topic"], b["topic"])
        self.assertNotIn("临时问题", str(self.sent[-1]))

    def test_manual_revision_and_stale_preview(self):
        self.login()
        a, b = self.send("旧预算")
        self.assertEqual(
            self.post(
                "memory", source=b["id"], text="模型猜测", revision=0
            ).status_code,
            409,
        )
        self.post("memory", source=a["id"], text="260", revision=0)
        stale = self.plan("预算", facts=[a["id"]])
        self.post("memory", source=a["id"], text="380", revision=1)
        self.assertEqual(self.post("turn", **stale).status_code, 409)
        self.assertEqual(
            self.post("memory", source=a["id"], text="410", revision=1).status_code, 409
        )
        self.send("预算", facts=[a["id"]])
        self.assertEqual(self.sent[-1]["已确认的当前记忆"], ["380"])
        self.send("别的话题")
        self.assertEqual(self.sent[-1]["已确认的当前记忆"], [])

    def test_direct_send(self):
        fields = {
            "question": "直接提问",
            "refs": [],
            "facts": [],
            "key": str(uuid4()),
            "consent": True,
        }
        self.assertEqual(self.post("turn", **fields).status_code, 401)
        self.login()
        self.assertEqual(
            self.post("turn", **{**fields, "consent": False}).status_code, 403
        )
        self.assertEqual(self.post("turn", **fields).status_code, 200)
        self.assertEqual(self.post("turn", **fields).status_code, 409)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0]["当前问题"], "直接提问")

    def test_duplicates_missing_consent_and_unknown_refs(self):
        self.login()
        fields = self.plan("一次")
        self.assertEqual(
            self.post("turn", **{**fields, "consent": False}).status_code, 403
        )
        self.assertEqual(self.post("turn", **fields).status_code, 200)
        self.assertEqual(self.post("turn", **fields).status_code, 409)
        self.assertEqual(
            self.post(
                "preview", question="丢失", refs=[str(uuid4())], facts=[]
            ).status_code,
            409,
        )
        self.assertEqual(len(self.sent), 1)

    def test_intro_permissions_and_ephemeral_followup(self):
        self.assertEqual(self.client.get("/api/profile").status_code, 401)
        self.assertEqual(self.post("profile", revision=0, profile={}).status_code, 401)
        self.assertEqual(
            self.post("profile/followup", goal="目标", consent=True).status_code, 401
        )
        self.login()

        def read():
            return self.client.get("/api/profile").json()

        self.assertEqual(read()["state"], "new")
        self.assertEqual(
            self.post("profile/followup", goal="目标", consent=False).status_code, 403
        )
        self.assertEqual(self.sent, [])
        self.assertEqual(
            self.post("profile/followup", goal="目标", consent=True).status_code, 200
        )
        self.assertEqual(set(self.sent[0]), {"当前问题", "用户原话"})
        self.assertEqual(self.db.read()["entries"], [])
        self.assertEqual(read()["state"], "new")
        with self.db.db() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM requests").fetchone()[0], 0
            )
        self.assertEqual(
            self.post("profile", revision=0, profile=None).json()["state"], "skipped"
        )
        self.assertEqual(
            self.post("profile", revision=1, profile={"notify": True}).status_code, 422
        )
        self.assertEqual(
            self.post("profile", revision=1, profile={"name": "A" * 41}).status_code,
            422,
        )

    def test_personal_scope_revision_and_forgetting(self):
        self.login()
        p = {"name": "小林", "background": "摄影", "goal": "选择设备", "length": "简短"}
        self.assertEqual(
            self.post("profile", revision=0, profile=p).json()["revision"], 1
        )
        self.assertEqual(
            self.post("profile", revision=0, profile=None).status_code, 409
        )
        self.assertEqual(self.sent, [])
        self.send("不带资料")
        self.assertNotIn("本轮个人资料", self.sent[-1])
        fields = {
            "question": "哪种",
            "refs": [],
            "facts": [],
            "personal": {"revision": 1, "style": True, "background": False},
        }
        preview = self.post("preview", **fields).json()
        self.assertEqual(preview["payload"]["本轮个人资料"]["篇幅"], "简短")
        self.assertNotIn("摄影", str(preview))
        turn = dict(
            **fields, consent=True, key=str(uuid4()), version=preview["version"]
        )
        self.assertEqual(self.post("turn", **turn).status_code, 200)
        self.assertEqual(self.sent[-1], preview["payload"])
        fields["personal"]["background"] = True
        preview = self.post("preview", **fields).json()
        self.assertIn("摄影", str(preview))
        self.assertEqual(
            self.post("profile", revision=1, profile=None).json()["profile"], None
        )
        self.assertEqual(
            self.post(
                "turn",
                **fields,
                consent=True,
                key=str(uuid4()),
                version=preview["version"],
            ).status_code,
            409,
        )
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(len(self.db.read()["entries"]), 4)
        self.post("profile", revision=2, profile=p)
        self.post("clear")
        info = self.client.get("/api/profile").json()
        self.assertEqual(info, {"state": "new", "revision": 4, "profile": None})

    def test_clear_rejects_late_reply(self):
        self.login()
        a, _ = self.send("工作")
        self.post("memory", source=a["id"], text="取消", revision=0)
        fields = self.plan("继续", [a["id"]])
        from backend.store import digest

        device = digest(self.client.cookies["__Host-llx"])
        key = fields["key"]
        topic, _, epoch = self.db.start(
            device, key, "继续", [a["id"]], [], fields["version"]
        )
        self.post("clear")
        self.assertFalse(
            self.db.finish(device, key, topic, epoch, "继续", [a["id"]], "迟到")
        )
        self.assertEqual(self.db.read(), {"entries": [], "facts": []})


if __name__ == "__main__":
    unittest.main()
