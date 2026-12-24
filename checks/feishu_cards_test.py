"""Real Feishu SDK events and requests, fake HTTP responses, isolated owner DB."""

import asyncio
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from lark_oapi.event.callback.model.p2_card_action_trigger import P2CardActionTrigger

from backend.feishu import is_stop
from backend.feishu_cards import IM, LiveReply, encode
from checks import feishu_test


def response(ok=True):
    return SimpleNamespace(
        success=lambda: ok,
        code=0 if ok else 230099,
        data=SimpleNamespace(message_id="card-id"),
    )


def click(user="owner", mid="card-id"):
    return P2CardActionTrigger(
        {
            "header": {
                "app_id": "cli_test",
                "tenant_key": "t",
                "event_type": "card.action.trigger",
            },
            "event": {
                "operator": {"open_id": user, "tenant_key": "t"},
                "context": {"open_message_id": mid},
                "action": {"value": {"action": "stop"}},
            },
        }
    )


class Cards(unittest.TestCase):
    def setUp(self):
        self.case = feishu_test.Feishu()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.case.login()
        self.assertEqual(self.case.confirm(self.case.challenge()), 200)
        self.bot = self.case.bot
        self.client = MagicMock()
        self.api = self.client.im.v1.message
        self.api.reply.return_value = response()
        self.api.patch.return_value = response()
        self.event = self.case.event("提问")
        self.im = IM(self.client, self.event.event.message.message_id)
        self.enterContext(
            patch.multiple(
                "backend.feishu_cards", REFRESH=0.01, HEARTBEAT=0.04, MIN_INTERVAL=0
            )
        )
        self.enterContext(patch.dict(os.environ, X_ORIGIN="https://x.test"))

    def updates(self):
        return [
            json.loads(call.args[0].request_body.content)
            for call in self.api.patch.call_args_list
        ]

    def run_bot(self, source):
        self.bot.event_source = source
        self.assertIsNone(self.bot.receive(self.event, self.im))

    def test_progress_and_markdown(self):
        answer = "## 结果\n\n**成功**\n\n- [链接](https://x.test)\n\n```py\nprint(2 < 3)\n```"

        async def generate(data):
            yield "reasoning", "私密内容"
            yield "update", "先检查附件"
            yield "tool", "查阅话题附件 · 开始"
            yield "tool", "查阅话题附件 · 结束"
            yield "tool", "运行沙箱脚本 · 开始"
            await asyncio.sleep(0.075)
            yield "tool", "运行沙箱脚本 · 结束"
            yield "update", "已经复核"
            yield "writing", "生成回答"
            yield "delta", "半段回答"
            await asyncio.sleep(0.05)
            yield "result", answer

        self.bot.event_source = generate
        for kw in ({"user": "other"}, {"kind": "group"}):
            self.assertIsNone(self.bot.receive(self.case.event("提问", **kw), self.im))
        self.api.reply.assert_not_called()
        self.run_bot(generate)
        self.assertIsNone(self.bot.receive(self.event, self.im))
        self.api.reply.assert_called_once()
        first = self.api.reply.call_args.args[0]
        self.assertEqual(first.message_id, self.im.message_id)
        self.assertEqual(first.request_body.msg_type, "interactive")
        self.assertIn("结束任务", first.request_body.content)
        updates = self.updates()
        for call in self.api.patch.call_args_list:
            self.assertEqual(call.args[0].message_id, "card-id")
        for card in [json.loads(first.request_body.content), *updates]:
            self.assertTrue(card["config"]["update_multi"])
            self.assertNotIn("私密内容", str(card))
        self.assertIn("正在运行沙箱脚本", str(updates[:-1]))
        self.assertIn("半段回答", str(updates[:-1]))
        final = updates[-1]["body"]["elements"]
        self.assertNotIn("结束任务", str(final))
        self.assertEqual(final[0], {"tag": "markdown", "content": answer})
        self.assertFalse(final[-1]["expanded"])
        groups = [
            item for item in final[-1]["elements"] if item["tag"] == "collapsible_panel"
        ]
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["header"]["title"]["content"], "已调用 2 次工具")
        entries = self.case.store.read()["entries"]
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[-1]["text"], answer)
        self.assertEqual(entries[-1]["activity"][-1]["kind"], "done")

    def test_cancel_callback(self):
        closed = []

        async def generate(data):
            try:
                for _ in range(100):
                    if self.bot.current.mid:
                        break
                    await asyncio.sleep(0.005)
                for invalid in (click("other"), click(mid="previous")):
                    self.assertIn("不可用", self.bot.on_action(invalid).toast.content)
                self.assertIn("正在停止", self.bot.on_action(click()).toast.content)
                await asyncio.sleep(0.1)
                yield "result", "不应出现"
            finally:
                closed.append(True)

        self.run_bot(generate)
        self.assertTrue(closed)
        self.assertIn("任务已停止", str(self.updates()[-1]))
        self.assertIn("不可用", self.bot.on_action(click()).toast.content)
        self.assertEqual(self.case.store.read()["entries"], [])
        with self.case.store.db() as db:
            self.assertEqual(
                db.execute("SELECT state FROM requests").fetchone()[0], "discarded"
            )

    def test_stop_message(self):
        async def generate(data):
            await asyncio.sleep(0.04)
            stop = self.case.event("停止")
            self.assertTrue(is_stop(stop))
            self.assertIsNone(
                await asyncio.to_thread(
                    self.bot.receive, stop, stop_target=self.bot.current
                )
            )
            await asyncio.sleep(0.1)
            yield "result", "超时"

        self.run_bot(generate)
        self.assertIn("任务已停止", str(self.updates()[-1]))
        self.assertEqual(self.case.store.read()["entries"], [])

    async def example(self, data):
        await asyncio.sleep(0.02)
        yield "result", "**答案**"

    def test_initial_rejection(self):
        self.api.reply.side_effect = [response(False), response()]
        self.run_bot(self.example)
        self.api.patch.assert_not_called()
        self.check_fallback()

    def test_update_rejection(self):
        self.api.patch.return_value = response(False)
        self.run_bot(self.example)
        self.check_fallback()

    def check_fallback(self):
        cards = [call.args[0].request_body for call in self.api.reply.call_args_list]
        self.assertEqual([c.msg_type for c in cards], ["interactive", "text"])
        self.assertNotEqual(cards[0].uuid, cards[1].uuid)
        self.assertEqual(json.loads(cards[1].content)["text"], "**答案**")
        self.assertEqual(len(self.case.store.read()["entries"]), 2)

    def test_revoke(self):
        async def generate(data):
            await asyncio.sleep(0.03)
            self.case.store.clear()
            yield "result", "已撤权内容"

        self.run_bot(generate)
        self.assertIn("授权", str(self.updates()[-1]))
        self.assertNotIn("已撤权内容", str(self.updates()))
        self.assertEqual(self.case.store.read()["entries"], [])

    def test_size_and_safe_markup(self):
        live = LiveReply(self.im, "owner")
        for _ in range(50):
            live.observe({"step": {"kind": "update", "text": "测试" * 800, "ms": 300}})
        result = {
            "answer": "<at id=all></at> [内容](javascript:bad)\n" + "多" * 18000,
            "files": True,
        }
        card = encode(live.final(result))
        self.assertLess(len(card.encode()), 22000)
        self.assertNotIn("<at", card)
        self.assertNotIn("javascript:", card)
        self.assertIn("查看全文", card)
        self.assertIn("下载生成的文件", card)
        self.assertIn("https://x.test/#try", card)
