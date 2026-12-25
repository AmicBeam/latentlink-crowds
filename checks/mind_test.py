"""Offline acceptance around owner grants, topic recovery and the durable agenda."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from backend import agenda, ark, mind, recall
from backend.server import create_app
from backend.store import Conflict, Store, digest


class Fake:
    def __init__(self):
        self.calls = []

    def versions(self):
        return {"light": "lite/v1", "embedding": "vec/v1"}

    def __call__(self, service, text):
        self.calls.append((service, text))
        if service == "light":
            return [{"kind": "事实", "quote": text, "terms": []}], 6
        return [0.0, 1.0], 4


class Mind(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name) / "memory.sqlite")
        token, code = self.store.pair()
        self.store.approve(code)
        self.device = digest(token)
        self.provider = Fake()

    def settings(self, **changes):
        with self.store.db() as db:
            data = mind.read(db).model_dump()
            data.update(changes)
            mind.configure(db, mind.Grant(**data), self.provider.versions())

    def send(self, text, new=False, temporary=False):
        key = str(uuid4())
        topic, _, epoch = self.store.start(
            self.device, key, text, [], [], None, new_topic=new
        )
        self.assertTrue(
            self.store.finish(
                self.device,
                key,
                topic,
                epoch,
                text,
                [],
                "助手回复",
                temporary=temporary,
            )
        )
        return self.store.read()["entries"][-2]["id"]

    def snapshot(self, q=""):
        with self.store.db() as db:
            return mind.snapshot(db, self.provider.versions(), q)

    def step(self):
        agenda.step(self.store, self.provider)

    def act(self, op, sid):
        with self.store.db() as db:
            mind.change(db, mind.Action(op=op, target=str(sid), rev=mind.read(db).rev))

    def test_auth_and_grant_revision(self):
        origin = "https://private.test"
        with TestClient(
            create_app(self.store.path, origin),
            base_url=origin,
            headers={"Origin": origin},
        ) as c:
            self.assertEqual(c.get("/api/mind").status_code, 401)
            self.store.approve(c.post("/api/pair", json={}).json()["code"])
            change = {"rev": 0, "local": True}
            self.assertEqual(c.post("/api/mind/grant", json=change).status_code, 200)
            self.assertEqual(c.post("/api/mind/grant", json=change).status_code, 409)
            self.assertEqual(
                c.post(
                    "/api/mind/grant", json={"rev": 1, "local": True, "arbitrary": True}
                ).status_code,
                422,
            )
            self.assertEqual(c.get("/api/mind").json()["services"], {})
            saved = c.get("/api/mind").json()["grant"]
            for invalid in ({"light": "无限"}, {"unknown": "标准"}):
                self.assertEqual(
                    c.post(
                        "/api/mind/grant", json={**saved, "levels": invalid}
                    ).status_code,
                    422,
                )
            levels = {"codex": "积极", "light": "标准", "embedding": "节约"}
            self.assertEqual(
                c.post("/api/mind/grant", json={**saved, "levels": levels}).status_code,
                200,
            )
            updated = c.get("/api/mind").json()["grant"]
            self.assertEqual(updated["levels"], levels)
            self.assertFalse(any(updated[k] for k in levels))

    def test_off_local_history_pause_and_hypotheticals(self):
        old = self.send("黄山预算三百")
        self.settings(local=True, light=True, embedding=True)
        self.send("假设我住南京")
        self.send("临时信息", temporary=True)
        self.act("import", old)
        self.settings(paused=True)
        self.send("暂停中")
        self.settings(paused=False)
        self.step()
        self.assertEqual(self.provider.calls, [])
        self.assertEqual(
            {r["kind"] for r in self.snapshot()["notes"]}, {"约束", "引用或假设"}
        )
        self.assertEqual(self.snapshot("黄山预算")["notes"][0]["id"], old)

    def test_reverse_match_update_and_clear(self):
        self.settings(local=True, discover=True)
        goal = self.send("青柠扩展坞 3.2 旧款能接双屏吗？")
        self.step()
        self.assertFalse(self.snapshot()["links"])
        source = self.send("青柠扩展坞 3.1 旧款单屏测试完成", True)
        self.step()
        (link,) = self.snapshot()["links"]
        self.assertEqual(link["goal"], goal)
        self.assertIn("不一致", link["reason"])
        self.assertEqual(link["evidence"], source)
        self.act("wrong", link["id"])
        self.send(link["material"], True)
        self.step()
        self.assertEqual(self.snapshot()["links"], [])
        self.store.remember(source, "已更正 青柠扩展坞 3.2 双屏", 0)
        self.step()
        self.assertTrue(
            any("已更正" in l["material"] for l in self.snapshot()["links"])
        )
        self.store.clear()
        with self.store.db() as db:
            for table in ("x_notes", "x_jobs", "x_fts", "x_links"):
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0], 0
                )
        self.assertFalse(self.snapshot()["grant"].local)

    def test_prior_evidence_pause_resume_restart_and_stop(self):
        self.settings(local=True, discover=True)
        self.send("青柠扩展坞支持双屏")
        q = self.send("青柠扩展坞有实测吗？", True)
        self.act("track", q)
        self.act("pause", q)
        self.store = Store(self.store.path)
        self.step()
        self.assertFalse(self.snapshot()["links"])
        self.act("resume", q)
        self.step()
        self.assertEqual(len(self.snapshot()["links"]), 1)
        self.act("stop", q)
        self.send("青柠扩展坞实测支持单屏")
        self.step()
        self.assertFalse(self.snapshot()["links"])
        with self.assertRaises(Conflict):
            self.act("resume", q)

    def test_long_topic_no_cross_topic_leak(self):
        self.settings(local=True, recall=True)
        first = self.send("极光投标预算上限 3000 元")
        for i in range(7):
            self.send("工作进度 " + str(i))
        other = self.send("娱乐秘密", True)
        reply = self.store.preview("继续极光投标", [], [])["payload"]
        self.assertIn("3000", str(reply))
        self.assertNotIn("娱乐秘密", str(reply))
        self.assertNotIn(
            "早期记录", str(self.store.preview("对比", [first, other], []))
        )
        self.assertNotIn(
            "3000", str(self.store.preview("继续极光投标", [], [], new_topic=True))
        )
        self.send("极光投标另一方案", True)
        with self.assertRaises(Conflict):
            self.store.preview("继续极光投标", [], [])

    def test_remote_quota_unknown_and_correction(self):
        self.settings(local=True, light=True, level="节约")
        src = self.send("我喜欢苹果")
        for item in ("工作", "娱乐", "购物"):
            self.send(item)
        for _ in range(5):
            self.step()
        self.assertEqual(len(self.provider.calls), 3)
        self.assertEqual(self.snapshot()["usage"][0]["tokens"], 18)
        self.assertEqual(self.snapshot()["pending"], 1)
        self.store.remember(src, "我喜欢梨", 0)
        self.assertEqual(self.snapshot("喜欢梨")["notes"][0]["tags"], [])
        self.assertFalse(any("苹果" in n["text"] for n in self.snapshot()["notes"]))

    def test_light_and_embedding_continue_after_codex_limit(self):
        self.settings(local=True, light=True, embedding=True, level="节约")
        for text in ("苹果", "工作", "娱乐", "购物"):
            self.send(text)
        day = mind.today(int(time.time()))
        with self.store.db() as db:
            db.execute("INSERT INTO x_usage VALUES(?,'codex',3,50,0)", (day,))
        for _ in range(8):
            self.step()
        snapshot = self.snapshot()
        self.assertEqual(snapshot["daily_limits"]["节约"], 3)
        self.assertEqual(snapshot["web_limit"], 1)
        self.assertEqual(
            {u["service"]: u["calls"] for u in snapshot["usage"]},
            {"light": 3, "embedding": 3, "codex": 3},
        )
        self.assertEqual(snapshot["pending"], 2)

    def test_service_tiers_keep_legacy_settings_and_usage(self):
        with self.store.db() as db:
            db.execute(
                "UPDATE x_grant SET settings=?",
                (json.dumps({"local": True, "level": "节约"}),),
            )
            old = mind.read(db)
            for service in ("codex", "light", "embedding"):
                self.assertEqual(old.level_for(service), "节约")
        self.settings(
            light=True, embedding=True, levels={"light": "标准", "embedding": "积极"}
        )
        for i in range(2):
            self.send(f"工作进度 {i}")
        day = mind.today(int(time.time()))
        with self.store.db() as db:
            db.executemany(
                "INSERT INTO x_usage VALUES(?,?,?,0,0)",
                [(day, "light", 9), (day, "embedding", 19)],
            )
        for _ in range(4):
            self.step()
        snap = self.snapshot()
        self.assertEqual(
            {u["service"]: u["calls"] for u in snap["usage"]},
            {"light": 10, "embedding": 20},
        )
        self.assertEqual(snap["pending"], 2)
        self.assertEqual(snap["web_limit"], 1)
        self.settings(levels={"codex": "积极", "light": "节约", "embedding": "积极"})
        self.step()
        self.assertEqual(self.snapshot()["pending"], 2)
        self.assertEqual(self.snapshot()["web_limit"], 6)
        self.assertEqual(len(self.provider.calls), 2)

    def test_semantic_only_and_revoke(self):
        self.settings(local=True, embedding=True, discover=True)
        self.send("怎么选代步工具？")
        self.send("通勤实测电动车续航八十公里", True)
        for _ in range(3):
            self.step()
        self.assertIn("相似度", self.snapshot()["links"][0]["reason"])
        self.settings(embedding=False)
        self.step()
        self.assertFalse(self.snapshot()["links"])
        self.assertTrue(all(not n["vec_version"] for n in self.snapshot()["notes"]))

    def test_revoke_during_provider_call(self):
        self.settings(local=True, embedding=True)
        self.send("我想学物理")

        def late(service, text):
            self.settings(embedding=False)
            return [1.0, 0.0], 5

        late.versions = self.provider.versions
        agenda.step(self.store, late)
        self.assertFalse(self.snapshot()["pending"])
        self.assertFalse(self.snapshot()["notes"][0]["vec_version"])

    def test_retry_expired_lease_and_expiry(self):
        self.settings(local=True, light=True, discover=True)
        goal = self.send("青柠扩展坞有实测吗？")
        self.act("track", goal)
        now = int(time.time())
        with self.store.db() as db:
            self.assertIsNotNone(agenda.claim(db, self.provider.versions(), now))
            self.assertIsNone(agenda.claim(db, self.provider.versions(), now + 181))
            agenda.review(db, now + 31 * 86400)
        self.assertEqual(self.snapshot()["notes"][0]["state"], "expired")
        self.assertEqual(self.snapshot()["notes"][0]["failed"], 1)
        self.act("retry", goal)
        self.step()
        self.assertEqual(self.snapshot()["pending"], 0)

    def test_proactive_workflow_and_changed_prior_without_question(self):
        self.settings(local=True, discover=True)
        self.send("整理本月销售统计表格")
        self.send("整理本周销售统计表格", True)
        self.send("极光会议预算 100 元")
        self.send("极光会议预算 800 元")
        self.step()
        self.step()
        reasons = [r["reason"] for r in self.snapshot()["links"]]
        self.assertTrue(any("模板" in s for s in reasons))
        self.assertTrue(any("数值不同" in s for s in reasons))
        self.assertEqual(self.provider.calls, [])

    def test_alias_and_forget(self):
        self.settings(local=True)
        source = self.send("极光显示器（Aurora）预算为 2300")
        self.assertEqual(self.snapshot("Aurora")["notes"][0]["id"], source)
        self.act("forget", source)
        self.assertFalse(self.snapshot("Aurora")["notes"])
        self.assertEqual(self.store.read()["entries"][0]["id"], source)
        self.assertFalse(recall.terms("这个"))

    def test_new_model_needs_fresh_consent(self):
        self.settings(local=True, light=True)
        self.send("工作安排")
        self.provider.versions = lambda: {"light": "other"}
        self.step()
        self.assertEqual(self.provider.calls, [])
        self.assertEqual(self.snapshot()["mismatch"], ["light"])

    def test_model_contract(self):
        with self.assertRaises(ValueError):
            ark.parse("embedding", {"data": {"embedding": [0.0] * 2048}}, "a")
        with self.assertRaises(ValueError):
            ark.parse("embedding", {"data": {"embedding": [1, 2]}}, "a")
        self.assertEqual(
            len(ark.parse("embedding", {"data": {"embedding": [1.0] * 2048}}, "a")),
            2048,
        )
        items = [{"kind": "偏好", "quote": "我爱苹果", "terms": ["苹果"]}]
        obj = {
            "choices": [
                {
                    "message": {"content": json.dumps({"items": items})},
                    "finish_reason": "stop",
                }
            ]
        }
        self.assertEqual(ark.parse("light", obj, "我爱苹果"), items)
        with self.assertRaises(ValueError):
            ark.parse("light", obj, "周末")
