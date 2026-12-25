"""Synthetic clock, provider and IM transport. No API keys, live calls or real sends."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from backend import agenda, briefing, mind
from backend import exploration as ex
from backend.errors import Conflict
from backend.store import Store, digest

URL = "https://docs.python.org/3.12/library/pathlib.html"
OWNER = ("bound", "app", "fake", "user")


def answer(action="publish", **kw):
    data = {
        "action": action,
        "summary": "核对版本",
        "basis": "两份材料的版本不同",
        "next_step": "请确认版本",
        "revisit_hours": 24,
        "notify": True,
        "references": [0],
    }
    data.update(kw)
    return {"result": data, "tokens": 25}


class Exploration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.s = Store(Path(temp.name) / "isolated.sqlite")
        token, code = self.s.pair()
        self.s.approve(code)
        self.device = digest(token)
        self.now = (int(time.time()) // 86400 + 1) * 86400 + 3600
        self.grant(local=True, discover=True, codex=True)
        self.id = self.send("青柠项目私密预算 128 元")
        self.action("track")
        self.calls = []

    def grant(self, **kwargs):
        with self.s.db() as db:
            g = mind.read(db).model_dump()
            g.update(kwargs)
            mind.configure(db, mind.Grant(**g), {"light": "test"})

    def send(self, text):
        key = str(uuid4())
        topic, _, epoch = self.s.start(
            self.device, key, text, [], [], None, new_topic=True
        )
        self.s.finish(self.device, key, topic, epoch, text, [], "不应发送的助手回复")
        return self.s.read()["entries"][-2]["id"]

    def action(self, op):
        with self.s.db() as db:
            mind.change(db, mind.Action(op=op, target=self.id, rev=mind.read(db).rev))

    def control(self, op="allow", target=None, **options):
        with self.s.db() as db:
            ex.change(
                db,
                ex.Control(
                    op=op, target=target or self.id, rev=mind.read(db).rev, **options
                ),
                OWNER[0],
                self.now,
            )

    def info(self):
        with self.s.db() as db:
            return ex.snapshot(db, self.now)

    def tick(self, response):
        def simulate(payload):
            self.calls.append(payload)
            return response(payload) if callable(response) else response

        ex.step(self.s, simulate, lambda: self.now)

    def test_new_research_requires_exact_approval(self):
        self.control(topic="原公开话题", domain="example.org", channel="instant")
        self.tick(answer("agenda", summary="独立问题"))
        r = self.info()["reports"][0]
        rid = str(r["id"])
        self.assertIsNone(r["research"])
        with self.assertRaises(Conflict):
            self.control("useful", rid)
        with self.assertRaises(Conflict):
            self.control("approve", rid, question="另一题")
        self.control("now")
        self.tick(answer("silent"))
        self.assertNotIn("独立问题", str(self.calls))
        self.control("approve", rid, question=r["summary"])
        self.s = Store(self.s.path)
        self.tick(answer("publish", summary="获准的结果"))
        self.assertEqual(self.calls[-1]["approved_question"], r["summary"])
        self.assertFalse(self.calls[-1]["topic"])
        self.assertIsNone(self.calls[-1]["public_evidence"])
        self.assertEqual(
            [x["delivery"] for x in self.info()["reports"]], ["inbox", "inbox"]
        )
        self.now += 86401
        self.tick(answer("silent"))
        if self.calls[-1]["stage"] != "review":
            self.tick(answer("silent"))
        self.assertIn("获准的结果", str(self.calls[-1]["previous"]))
        self.control("stop", rid)
        self.assertFalse(self.info()["reports"])
        with self.assertRaises(Conflict):
            self.control("approve", rid, question=r["summary"])

    def test_revoke_while_reviewing_and_decline(self):
        for op in ("decline", "stop"):
            self.control()
            self.tick(answer("agenda"))
            r = self.info()["reports"][0]
            rid = str(r["id"])
            if op == "decline":
                self.control(op, rid)
            else:
                self.control("approve", rid, question=r["summary"])

                def late(_, op=op, rid=rid):
                    self.control(op, rid)
                    return answer("publish")

                self.tick(late)
            self.assertFalse(self.info()["reports"])
            with self.assertRaises(Conflict):
                self.control("approve", rid, question=r["summary"])

    def test_review_does_not_inherit_web(self):
        self.control(topic="公开话题", domain="example.org")
        self.tick(answer("agenda"))
        r = self.info()["reports"][0]
        self.control("approve", str(r["id"]), question=r["summary"])
        self.tick(answer("research"))
        self.assertEqual(self.info()["watches"][0]["stage"], "plan")
        self.assertEqual(len(self.info()["reports"]), 1)
        self.now += 31 * 86400
        self.tick(answer("publish"))
        self.assertEqual(len(self.calls), 2)
        self.assertFalse(self.info()["reports"])

    def test_clock_without_event_or_preselection_and_duplicates(self):
        self.tick(answer())
        self.assertFalse(self.calls)
        self.control()
        self.tick(answer())
        self.s = Store(self.s.path)
        self.tick(answer())
        self.assertEqual(len(self.calls), 1)
        self.now += 86400
        self.tick(answer(summary="换个说法"))
        self.assertEqual(self.calls[-1]["trigger"], "clock")
        self.assertEqual(len(self.info()["reports"]), 1)
        self.control("dismiss", str(self.info()["reports"][0]["id"]))
        self.assertFalse(self.info()["reports"])

    def test_future_excludes_prior_messages_and_foreground(self):
        self.grant(future=True)
        self.send("新的问题")
        self.tick(answer("silent"))
        self.assertEqual(len(self.calls[0]["records"]), 1)
        self.assertNotIn("预算", str(self.calls))
        self.assertNotIn("助手回复", str(self.calls))
        self.assertFalse(self.info()["reports"])
        self.assertEqual(len(self.s.read()["entries"]), 4)

    def test_web_separation_receipt_evaluation(self):
        self.control(topic="Python pathlib 文档", domain="docs.python.org")
        self.tick(answer("research"))
        self.s = Store(self.s.path)
        self.tick(
            {
                "result": {"excerpt": "read_text 有两个参数", "url": URL},
                "searches": 3,
                "opened": [URL],
            }
        )
        self.assertEqual(
            self.calls[-1],
            {
                "stage": "web",
                "topic": "Python pathlib 文档",
                "domain": "docs.python.org",
            },
        )
        self.tick(answer())
        self.assertEqual(self.calls[-1]["stage"], "evaluate")
        self.assertEqual(self.calls[-1]["public_evidence"]["url"], URL)
        self.assertEqual(self.info()["reports"][0]["url"], URL)
        self.assertEqual(self.info()["web_actions"], 3)

    def test_same_page_only(self):
        self.assertTrue(
            ex.observer.witnessed(URL + "#method", "docs.python.org", [URL])
        )
        self.assertFalse(
            ex.observer.witnessed(URL + "?other=1", "docs.python.org", [URL])
        )
        self.assertFalse(
            ex.observer.witnessed(URL + "/other", "docs.python.org", [URL])
        )

    def test_material_burst_combines_but_clock_keeps_running(self):
        self.grant(future=True)
        self.send("周一采购苹果")
        self.send("周二采购水果")
        self.tick(answer("silent"))
        self.tick(answer("silent"))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.calls[0]["records"]), 2)
        self.now += 86401
        self.tick(answer("silent"))
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[-1]["trigger"], "clock")

    def test_web_fails_closed(self):
        self.control()
        self.tick(answer("research"))
        self.assertEqual(self.info()["watches"][0]["stage"], "plan")
        for url, opened in [
            (URL, []),
            (
                "https://docs.python.org.evil.com/",
                ["https://docs.python.org.evil.com/"],
            ),
        ]:
            self.control(topic="公开资料", domain="docs.python.org")
            self.tick(answer("research"))
            self.tick(
                {
                    "result": {"excerpt": "文字", "url": url},
                    "opened": opened,
                    "searches": 1,
                }
            )
            self.assertFalse(self.info()["reports"])
            self.assertEqual(self.info()["watches"][0]["stage"], "plan")

    def test_late_response_after_stop_and_expiry(self):
        self.control()

        def stop(_):
            self.action("stop")
            return answer()

        self.tick(stop)
        self.assertFalse(self.info()["reports"])
        self.assertFalse(self.info()["watches"])
        with self.assertRaises(Conflict):
            self.control()

    def test_changed_dependency_removes_report(self):
        other = self.send("同一个项目的其他资料")
        self.control()
        self.control(target=other)
        self.tick(answer(references=[0, 1]))
        self.assertEqual(len(self.info()["reports"][0]["references"]), 2)
        self.s.remember(other, "资料已过期", 0)
        self.assertFalse(self.info()["reports"])

    def test_per_service_daily_limits(self):
        self.grant(level="节约", light=True)
        self.control()
        self.send("另一个待整理问题")
        self.send("再加一条待整理消息")
        day = mind.today(self.now)
        with self.s.db() as db:
            db.execute("INSERT INTO x_usage VALUES(?,'light',2,50,0)", (day,))
        for _ in range(4):
            self.control("now")
            self.tick(answer())
        self.assertEqual(len(self.calls), 3)
        with self.s.db() as db:
            self.assertEqual(mind.spent(db, day, "codex"), 3)
            self.assertEqual(mind.spent(db, day, "light"), 2)
            self.assertIsNotNone(agenda.claim(db, {"light": "test"}, self.now))
            self.assertIsNone(agenda.claim(db, {"light": "test"}, self.now))
            self.assertEqual(mind.spent(db, day, "light"), 3)
            self.assertEqual(mind.spent(db, day, "embedding"), 0)
        self.grant(level="标准")
        self.tick(answer())
        self.assertEqual(len(self.calls), 4)
        self.grant(level="节约")
        self.control("now")
        self.tick(answer())
        self.assertEqual(len(self.calls), 4)
        self.now += 86400
        self.tick(answer())
        self.assertEqual(len(self.calls), 5)
        with self.s.db() as db:
            self.assertEqual(mind.spent(db, mind.today(self.now), "codex"), 1)
            self.assertEqual(mind.spent(db, mind.today(self.now), "light"), 0)

    def test_only_codex_tier_controls_exploration_and_web(self):
        self.grant(level="节约", levels={"codex": "标准", "light": "积极"})
        self.control(topic="公开主题", domain="example.org")
        with self.s.db() as db:
            day = mind.today(self.now)
            db.execute("INSERT INTO x_usage VALUES(?,'codex',9,0,0)", (day,))
            db.execute("INSERT INTO x_web_counts VALUES(?,?,2,2)", (day, self.id))
        self.tick(answer())
        self.assertEqual(self.calls[0]["topic"], "公开主题")
        self.control("now")
        self.tick(answer())
        self.assertEqual(len(self.calls), 1)
        self.grant(levels={"codex": "积极", "light": "节约"})
        self.tick(answer())
        self.assertEqual(len(self.calls), 2)

    def test_budget_lease_and_pause(self):
        self.grant(level="节约", light=True)
        self.control()
        with self.s.db() as db:
            db.execute(
                "INSERT INTO x_usage VALUES(?,'light',2,50,0)", (mind.today(self.now),)
            )
            self.assertIsNotNone(ex.reserve(db, self.now))
            self.assertIsNone(ex.reserve(db, self.now))
            self.assertIsNone(agenda.claim(db, {"light": "test"}, self.now))
            self.assertIsNone(ex.reserve(db, self.now + 200))
        self.grant(paused=True)
        self.now += 2 * 86400
        self.tick(answer())
        self.assertFalse(self.calls)
        self.grant(paused=False)
        self.tick(answer())
        self.assertEqual(len(self.calls), 1)
        self.now += 32 * 86400
        self.tick(answer())
        self.assertFalse(self.info()["watches"])
        self.assertFalse(self.info()["reports"])

    def test_no_role_escalation(self):
        self.control()
        self.tick(answer("memory", summary="凭空生成"))
        self.assertFalse(self.info()["reports"])
        self.control("now")
        self.tick(answer("agenda"))
        self.assertEqual(self.info()["reports"][0]["delivery"], "inbox")
        self.assertEqual(len(self.info()["watches"]), 1)
        self.assertEqual(self.s.read()["facts"], [])
        self.s.clear()
        self.assertFalse(self.info()["reports"])

    @patch("backend.briefing.identity", return_value=OWNER)
    def test_quiet_and_unknown_no_retry(self, _):
        self.control(channel="instant")
        self.tick(answer())
        seen = []

        def timeout(who, batch, text, valid):
            self.assertTrue(valid())
            seen.append(text)
            raise TimeoutError()

        self.now += 14 * 3600
        briefing.step(self.s, timeout, lambda: self.now)
        self.assertFalse(seen)
        self.now += 9 * 3600
        for _ in range(2):
            briefing.step(self.s, timeout, lambda: self.now)
        self.assertEqual(len(seen), 1)
        self.assertEqual(self.info()["reports"][0]["delivery"], "unknown")

    @patch("backend.briefing.identity", return_value=OWNER)
    def test_digest_owner_and_revoke_before_send(self, _):
        self.control(channel="digest")
        self.tick(answer())

        def cancel(who, batch, text, valid):
            self.assertIn("简报", text)
            self.assertEqual(who, OWNER)
            self.grant(codex=False)
            self.assertFalse(valid())
            return "cancelled"

        briefing.step(self.s, cancel, lambda: self.now)
        self.assertFalse(self.info()["reports"])
