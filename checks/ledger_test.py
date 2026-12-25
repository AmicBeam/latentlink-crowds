"""Single-user, synthetic data. Never invoke a live provider."""

import tempfile
import time
import unittest
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from backend import ledger, mind
from backend.server import create_app
from backend.store import Conflict, Store, digest


class Personal(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.s = Store(Path(temp.name) / "test.db")
        token, code = self.s.pair()
        self.s.approve(code)
        self.device = digest(token)
        with self.s.db() as db:
            mind.configure(
                db,
                mind.Grant(rev=0, local=True, recall=True, options=True, habits=True),
                {},
            )
        self.source = self.send("面包房工作日和周末的折扣", new=True)
        self.body = {
            "subject": "面包房",
            "property": "折扣",
            "scope": "周末",
            "value": "六折",
            "since": 20,
            "source": self.source,
        }

    def send(self, text, answer="确认", new=False, refs=None):
        key = str(uuid4())
        topic, _, epoch = self.s.start(
            self.device, key, text, refs or [], [], None, new_topic=new
        )
        self.s.finish(self.device, key, topic, epoch, text, refs or [], answer)
        return self.s.read()["entries"][-2]["id"]

    def test_two_clocks(self):
        with self.s.db() as db:

            def save(op, now, **kw):
                ledger.change(db, ledger.Claim(op=op, **(self.body | kw)), now)

            save("add", 21)
            first = ledger.view(db)[0]["version"]
            save("change", 50, since=30, value="七折", version=first)
            self.assertEqual(ledger.view(db, 35, 45)[0]["value"], "六折")
            self.assertEqual(ledger.view(db, 30, 55)[0]["value"], "七折")
            self.assertEqual(ledger.view(db, 29, 55)[0]["value"], "六折")
            self.assertFalse(ledger.view(db, 19, 55))
            new = ledger.view(db)[0]["version"]
            save("correct", 60, since=30, value="八折", version=new)
            self.assertEqual(ledger.view(db, 35, 55)[0]["value"], "七折")
            self.assertEqual(ledger.view(db, 35, 65)[0]["value"], "八折")
            with self.assertRaises(Conflict):
                save("correct", 65, version=new)
            with self.assertRaises(Conflict):
                ledger.selected(db, new)
            save("delete", 70, version=ledger.view(db)[0]["version"])
            self.assertFalse(ledger.view(db, 35, 55))
        self.s.clear()
        with self.s.db() as db:
            self.assertFalse(ledger.history(db))

    def test_conflicts_scope_and_explicit_selection(self):
        with self.s.db() as db:
            for change in ({}, {}, {"scope": "工作日"}, {"value": "五折"}):
                ledger.change(db, ledger.Claim(op="add", **(self.body | change)))
            rows = ledger.view(db)
            self.assertEqual(len(rows), 3)
            self.assertEqual(sum(r["disputed"] for r in rows), 2)
            for r in rows:
                if r["disputed"]:
                    with self.assertRaises(Conflict):
                        ledger.selected(db, r["version"])
                else:
                    version = r["version"]
        self.assertNotIn("六折", str(self.s.preview("折扣", [], [], new_topic=True)))
        self.assertIn(
            "六折", str(self.s.preview("折扣", [], [version], new_topic=True))
        )

    def test_options_and_focus(self):
        self.send("报价备选", "1. 初级\n2. 企业版", True)
        for i in range(7):
            self.send(str(i))
        self.send("配装", "1. 普通\n2. 专武", True)
        with self.assertRaises(Conflict):
            self.s.preview("继续昨天第二个", [], [])
        data = str(self.s.preview("报价第二案", [], []))
        self.assertIn("企业版", data)
        self.assertNotIn("专武", data)
        self.assertNotIn(
            "企业版", str(self.s.preview("报价第二案", [], [], new_topic=True))
        )
        turns = []
        for text in ("慢任务", "快任务"):
            key = str(uuid4())
            topic, _, epoch = self.s.start(
                self.device, key, text, [], [], None, new_topic=True
            )
            turns.append((key, topic, epoch, text))
        for args in reversed(turns):
            self.s.finish(self.device, *args, [], "完成")
        self.assertIn("快任务", str(self.s.preview("继续", [], [])))

    def test_habits_only_submitted_references(self):
        old = self.send("还有更便宜的吗？", refs=[self.source])
        self.send("店里今天有活动吗？", refs=[self.source])
        self.assertFalse(self.s.read()["habits"])
        with self.s.db() as db:
            db.execute(
                "UPDATE messages SET created=? WHERE id=?",
                (int(time.time()) - 86400, old),
            )
        self.assertEqual(self.s.read()["habits"][0]["days"], 2)
        with self.s.db() as db:
            mind.change(db, mind.Action(rev=mind.read(db).rev, op="forget", target=old))
        self.assertFalse(self.s.read()["habits"])

    def test_private_turn_and_claim_endpoints(self):
        calls = []
        origin = "https://private.test"
        with TestClient(
            create_app(
                self.s.path,
                origin,
                model=lambda payload: calls.append(payload) or "临时回复",
            ),
            base_url=origin,
            headers={"Origin": origin},
        ) as c:
            b = {"question": "临时内容", "consent": True}
            self.assertEqual(c.post("/api/private-turn", json=b).status_code, 401)
            self.assertEqual(c.get("/api/claims").status_code, 401)
            self.assertEqual(c.get("/api/memory/export").status_code, 401)
            self.s.approve(c.post("/api/pair", json={}).json()["code"])
            before = self.s.read()
            self.assertEqual(
                c.post("/api/private-turn", json=b).json(), {"answer": "临时回复"}
            )
            self.assertEqual(before, self.s.read())
            self.assertNotIn("面包房", str(calls))
            self.assertNotIn("_workspace", str(calls))
            self.assertEqual(
                c.post("/api/claims", json={"op": "add", **self.body}).status_code, 200
            )
            self.assertEqual(len(c.get("/api/claims").json()["items"]), 1)
            self.assertFalse(c.get("/api/claims?at=10").json()["items"])
            with self.s.db() as db:
                db.execute(
                    "INSERT INTO personal_tools VALUES('example','test','never-export')"
                )
            data = c.get("/api/memory/export").json()
            self.assertNotIn("never-export", str(data))
            self.assertNotIn("临时内容", str(data))
            self.assertEqual(data["claims_ms"][0]["source"], data["sources"][0]["id"])
