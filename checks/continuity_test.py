"""Offline checks for resumption, correction, forgetting and local disaster recovery."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from backend import continuity, exploration, ledger, mind, recall, vault
from backend.server import create_app
from backend.store import Conflict, Store, digest


class Continuity(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        key = self.root / "key"
        key.write_bytes(os.urandom(32))
        env = patch.dict(os.environ, X_WORKSPACE_KEY=str(key))
        env.start()
        self.addCleanup(env.stop)
        self.s = Store(self.root / "source.db")
        token, code = self.s.pair()
        self.s.approve(code)
        self.device = digest(token)
        self.file = self.root / "copy.bin"
        with self.s.db() as db:
            mind.configure(
                db,
                mind.Grant(
                    rev=0,
                    local=True,
                    recall=True,
                    options=True,
                    patterns=True,
                    discover=True,
                    codex=True,
                ),
                {},
            )

    def send(self, text, reply="答复", *, refs=(), facts=(), new=False):
        key = str(uuid4())
        t, _, epoch = self.s.start(
            self.device, key, text, list(refs), list(facts), None, new_topic=new
        )
        self.assertTrue(
            self.s.finish(self.device, key, t, epoch, text, list(refs), reply)
        )
        return self.s.read()["entries"][-2:]

    def test_interrupted_process_and_topic(self):
        a, _ = self.send("报价预算上限 123 元")
        self.send("决定采用蓝色")
        for i in range(12):
            self.send("第" + str(i) + "步怎么办？")
        key = str(uuid4())
        _, _, epoch = self.s.start(self.device, key, "不要泄露未完成正文", [], [], None)
        with self.s.db() as db:
            continuity.tool(db, key, epoch, "运行沙箱脚本 · 开始")
            continuity.tool(db, key, epoch, "敏感命令串 · 开始")
            db.execute("UPDATE requests SET created=created-200 WHERE id=?", (key,))
        self.s = Store(self.s.path)
        self.send("另一个话题", new=True)
        self.assertNotIn("脚本", str(self.s.preview("继续", [], [])))
        p = self.s.preview("继续报价", [], [])["payload"]
        for text in ["脚本", "未确认", "蓝色", "123"]:
            self.assertIn(text, str(p))
        self.assertNotIn("另一个话题", str(p))
        self.assertNotIn("敏感命令串", str(p))
        self.assertNotIn("泄露", str(p))
        self.assertFalse(
            self.s.finish(self.device, key, a["topic"], epoch, "泄露", [], "迟到")
        )
        self.send("继续报价")
        self.assertNotIn("上轮执行回执", self.s.preview("继续", [], [])["payload"])

    def test_format_and_time(self):
        now = int(time.time())
        ids = []
        for i in range(3):
            a, _ = self.send("请用表格对比方案" + str(i))
            ids.append(a["id"])
            with self.s.db() as db:
                db.execute(
                    "UPDATE messages SET created=? WHERE id=?",
                    (now - i * 7 * 86400, a["id"]),
                )
        topic = a["topic"]
        with self.s.db() as db:
            patterns = recall.patterns(db, now)
            self.assertEqual(
                {p["pattern"] for p in patterns}, {"table", recall.band(now)}
            )
            self.assertFalse(recall.ordering(db, mind.read(db), now))
            for target in ("table", recall.band(now)):
                mind.change(
                    db,
                    mind.Action(
                        op="accept", target=topic + ":" + target, rev=mind.read(db).rev
                    ),
                )
            self.assertEqual(recall.ordering(db, mind.read(db), now)[0]["boost"], 3)
        self.assertEqual(
            self.s.preview("还是按老格式", [], [])["payload"][
                "本人在这个话题确认的格式"
            ],
            "用表格对比",
        )
        self.assertNotIn(
            "本人在这个话题确认的格式",
            self.s.preview("这次不用表格", [], [])["payload"],
        )
        self.assertNotIn(
            "本人在这个话题确认的格式",
            self.s.preview("按老格式", [], [], new_topic=True)["payload"],
        )
        with self.s.db() as db:
            mind.change(
                db,
                mind.Action(op="deny", target=topic + ":table", rev=mind.read(db).rev),
            )
            self.assertEqual(
                next(p for p in recall.patterns(db, now) if p["format"])["decision"],
                "deny",
            )
            mind.change(
                db, mind.Action(op="forget", target=ids[0], rev=mind.read(db).rev)
            )
            self.assertFalse(recall.patterns(db, now))
        with self.assertRaises(Conflict):
            self.s.preview("按老格式", [], [])

    def test_correction_cross_topic_and_review(self):
        a, b = self.send("原预算是七百", "1. 七百\n2. 旧结论")
        other, _ = self.send("独立资料", new=True)
        with self.s.db() as db:
            exploration.change(
                db,
                exploration.Control(rev=mind.read(db).rev, op="allow", target=a["id"]),
            )
            ledger.change(
                db,
                ledger.Claim(
                    op="add",
                    subject="我",
                    property="预算",
                    value="七百",
                    source=a["id"],
                ),
            )
            c = ledger.view(db)[0]
            ledger.change(
                db,
                ledger.Claim(
                    op="add",
                    subject="车",
                    property="选项",
                    value="A",
                    related=c["id"],
                    source=other["id"],
                ),
            )
            dependent = next(r for r in ledger.view(db) if r["subject"] == "车")
        _, d = self.send("看预算", "旧派生", facts=[c["version"]], new=True)
        _, e = self.send("再讨论", "后续派生")
        with self.s.db() as db:
            ledger.change(
                db,
                ledger.Claim(
                    op="correct",
                    version=c["version"],
                    source=a["id"],
                    subject="我",
                    property="预算",
                    value="九百",
                ),
            )
            self.assertFalse(db.execute("SELECT 1 FROM x_watches").fetchone())
            with self.assertRaises(Conflict):
                ledger.selected(db, dependent["version"])
            self.assertTrue(
                db.execute(
                    "SELECT 1 FROM x_notes WHERE id=?", (other["id"],)
                ).fetchone()
            )
        for r in [b, d, e]:
            with self.assertRaises(Conflict):
                self.s.preview("看看", [r["id"]], [])
        self.assertNotIn("派生", str(self.s.preview("继续", [], [])))
        self.assertIn("原预算", str(self.s.preview("核对", [a["id"]], [])))
        self.assertNotIn("旧结论", str(self.s.preview("核对", [a["id"]], [])))

    def test_backup_delete_and_restore(self):
        a, _ = self.send("私人原话", "衍生正文")
        other, _ = self.send("无关内容", new=True)
        self.send("跨话题核对", "另一个衍生", refs=[a["id"], other["id"]])
        with self.s.db() as db:
            db.execute(
                "INSERT INTO personal_tools VALUES('private','skill','do-not-backup')"
            )
            db.execute(
                "INSERT INTO files(id,name,size,message,expires,raw) VALUES('test','demo',2,?,unixepoch()+300,x'0001')",
                (a["id"],),
            )
            ledger.change(
                db,
                ledger.Claim(
                    op="add",
                    subject="我",
                    property="旧值",
                    value="私人",
                    source=a["id"],
                ),
            )
        self.assertEqual(vault.backup(self.s, self.file), 6)
        self.assertNotIn("私人".encode(), self.file.read_bytes())
        origin = "https://test.local"
        with TestClient(
            create_app(self.s.path, origin), base_url=origin, headers={"Origin": origin}
        ) as c:
            body = {"source": a["id"]}
            self.assertEqual(c.post("/api/erase", json=body).status_code, 401)
            self.s.approve(c.post("/api/pair", json={}).json()["code"])
            preview = c.post("/api/erase", json=body).json()
            self.assertEqual(preview["messages"], 3)
            self.assertEqual(preview["files"], 1)
            self.assertEqual(preview["claims"], 1)
            self.assertEqual(
                c.post("/api/erase", json=body | {"confirm": "invalid"}).status_code,
                409,
            )
            done = c.post(
                "/api/erase", json=body | {"confirm": preview["token"]}
            ).json()
            self.assertTrue(done["journal"])
        with self.s.db() as db:
            for table in ("files", "x_claims"):
                self.assertFalse(db.execute(f"SELECT 1 FROM {table}").fetchone())
            self.assertFalse(
                db.execute("SELECT 1 FROM x_fts WHERE id=?", (a["id"],)).fetchone()
            )
        with self.assertRaises(Conflict):
            vault.restore(self.s, self.file)
        fresh = Store(self.root / "clean.db")
        with self.assertRaises(Conflict):
            vault.restore(fresh, self.file)
        self.s.path.rename(self.root / "offline.db")
        clean = Store(self.s.path)
        self.assertEqual(vault.restore(clean, self.file), 3)
        self.assertIn("无关内容", str(clean.read()))
        for text in ("私人", "衍生", "do-not-backup"):
            self.assertNotIn(text, str(clean.read()))
        with clean.db() as db:
            for table in (
                "devices",
                "personal_tools",
                "x_notes",
                "x_watches",
                "x_claims",
            ):
                self.assertFalse(db.execute(f"SELECT 1 FROM {table}").fetchone())
            self.assertFalse(mind.read(db).local)
        clean.clear()
        clean.path.rename(self.root / "cleared.db")
        with self.assertRaises(Conflict):
            vault.restore(Store(clean.path), self.file)

    def test_disputed_fact_withdraws_older_reply(self):
        a, _ = self.send("一号材料")
        other, _ = self.send("二号材料", new=True)
        with self.s.db() as db:
            ledger.change(
                db,
                ledger.Claim(
                    op="add", subject="店", property="价格", value="21", source=a["id"]
                ),
            )
            c = ledger.view(db)[0]
        self.send("预算复核", "基于旧价格", new=True, facts=[c["version"]])
        with self.s.db() as db:
            ledger.change(
                db,
                ledger.Claim(
                    op="add",
                    subject="店",
                    property="价格",
                    value="24",
                    source=other["id"],
                ),
            )
        self.assertNotIn("基于旧价格", str(self.s.preview("继续", [], [])))
        self.assertTrue(self.s.read()["entries"][-1]["retired"])

    def test_journal_is_required_and_authenticated(self):
        self.send("不允许在日志中出现的正文")
        vault.backup(self.s, self.file)
        with self.s.db() as db:
            log = vault.journal(db)
        before = log.read_bytes()
        self.assertNotIn("正文".encode(), before)
        log.write_bytes(before[:-1] + bytes([before[-1] ^ 1]))
        self.s.path.rename(self.root / "preserved.db")
        empty = Store(self.s.path)
        with self.assertRaises(Conflict):
            vault.restore(empty, self.file)
        self.assertEqual(empty.read()["entries"], [])
