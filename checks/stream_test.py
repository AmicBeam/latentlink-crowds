"""SDK filtering and incremental Web boundaries. Never calls a model."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as Obj
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.events import consume
from backend.server import create_app
from backend.store import Store


class Streaming(unittest.TestCase):
    def test_filter(self):
        def event(method, **fields):
            return Obj(method=method, payload=Obj(**fields))

        item = Obj(
            id="a", type="agentMessage", phase=Obj(value="final_answer"), text="回答"
        )
        tool = Obj(type="webSearch", query="hidden", results=["hidden"])
        progress = Obj(
            id="b", type="agentMessage", phase=Obj(value="commentary"), text="进度"
        )
        events = [
            event("item/started", item=Obj(type="reasoning", content="hidden")),
            event("item/reasoning/textDelta", delta="hidden"),
            event("item/started", item=tool),
            event("item/completed", item=tool),
            event("item/completed", item=progress),
            event("item/started", item=item),
            event("item/agentMessage/delta", item_id="wrong", delta="hidden"),
            event("item/agentMessage/delta", item_id="a", delta="回"),
            event("item/completed", item=item),
            event(
                "turn/completed", turn=Obj(status=Obj(value="completed"), error=None)
            ),
        ]
        output = []

        def emit(kind, text):
            output.append((kind, text))

        self.assertEqual(consume(events, emit), "回答")
        self.assertEqual(
            output,
            [
                ("tool", "网页搜索 · 开始"),
                ("tool", "网页搜索 · 结束"),
                ("update", "进度"),
                ("writing", "生成回答"),
                ("delta", "回"),
            ],
        )
        with self.assertRaises(RuntimeError):
            consume(events[:-1], emit)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "test.sqlite"
        self.store = Store(path)
        origin = "https://x.test"

        async def fake(data):
            yield "stage", "准备"
            yield "tool", "网页搜索 · 开始"
            yield "writing", "生成回答"
            yield "delta", "部分"
            if data["当前问题"] == "清空":
                self.store.clear()
            if data["当前问题"] == "故障":
                raise RuntimeError("hidden")
            yield "result", "### 确认"

        self.client = TestClient(
            create_app(path, origin, event_source=fake),
            base_url=origin,
            headers={"Origin": origin},
        )
        self.addCleanup(self.client.close)

    def submit(self, question):
        self.store.approve(self.client.post("/api/pair", json={}).json()["code"])
        fields = {"question": question, "refs": [], "facts": []}
        version = self.client.post("/api/preview", json=fields).json()["version"]
        fields.update(key=str(uuid4()), version=version, consent=True)

        def submit():
            return self.client.post(
                "/api/turn", json=fields, headers={"Accept": "application/x-ndjson"}
            )

        reply = submit()
        self.assertIn("ndjson", reply.headers["content-type"])
        self.assertEqual(reply.headers["cache-control"], "no-store")
        if question != "清空":
            self.assertEqual(submit().status_code, 409)
        return [json.loads(line) for line in reply.iter_lines()]

    def test_persistence(self):
        events = self.submit("试用")
        self.assertEqual(events[-2], {"delta": "部分"})
        entry = events[-1]["workspace"]["entries"][-1]
        self.assertEqual(entry["text"], "### 确认")
        self.assertEqual(entry["activity"][-1]["kind"], "done")
        self.assertEqual(self.store.read()["entries"][-1], entry)
        self.assertNotIn("网页搜索", str(self.store.preview("继续", [entry["id"]], [])))
        self.store.clear()
        with self.store.db() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM activities").fetchone())

    def test_revoke(self):
        self.assertIn("error", self.submit("清空")[-1])
        self.assertFalse(self.store.read()["entries"])

    def test_failure(self):
        result = self.submit("故障")
        self.assertIn("error", result[-1])
        self.assertNotIn("hidden", str(result))
        self.assertFalse(self.store.read()["entries"])
