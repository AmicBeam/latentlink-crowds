import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image

from backend.server import create_app
from backend.store import Store


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "test.sqlite"
        self.db = Store(path)
        self.sent = []

        def model(data):
            self.sent.append(data)
            if data["当前问题"] == "失败":
                raise RuntimeError
            return "学习清单\n1. 复习"

        self.origin = "https://x.test"
        self.app = create_app(path, self.origin, model)
        self.c = self.client()
        self.other = self.client()
        self.png = Path("web/public/icon-192.png").read_bytes()

    def client(self):
        c = TestClient(self.app, base_url=self.origin, headers={"Origin": self.origin})
        self.addCleanup(c.close)
        return c

    def login(self, c):
        self.db.approve(c.post("/api/pair", json={}).json()["code"])

    def upload(self, name, raw):
        return self.c.post(
            "/api/files",
            content=raw,
            headers={
                "X-File-Name": quote(name),
                "content-type": "application/octet-stream",
            },
        )

    def plan(self, ids, **opts):
        fields = {"question": "整理", "facts": [], "refs": [], "files": ids, **opts}
        r = self.c.post("/api/preview", json=fields)
        self.assertEqual(r.status_code, 200, r.text)
        return {
            **fields,
            "version": r.json()["version"],
            "key": str(uuid4()),
            "consent": True,
        }

    def test_pair_and_output(self):
        self.assertEqual(self.upload("x.png", self.png).status_code, 401)
        self.login(self.c)
        image = self.upload("图.png", self.png).json()
        doc = self.upload("字.txt", "预算380".encode()).json()
        url = "/api/files/" + image["id"]
        self.assertEqual(self.other.get(url).status_code, 401)
        self.login(self.other)
        self.assertEqual(self.other.get(url).status_code, 404)
        fields = self.plan([image["id"], doc["id"]], output="png")
        self.assertFalse(self.sent)
        self.assertEqual(
            self.c.post("/api/turn", json={**fields, "output": "csv"}).status_code, 409
        )
        self.assertEqual(
            self.c.post("/api/turn", json={**fields, "temporary": True}).status_code,
            409,
        )
        r = self.c.post(
            "/api/turn", json=fields, headers={"Accept": "application/x-ndjson"}
        )
        self.assertEqual(r.status_code, 200)
        result = json.loads(r.text.splitlines()[-1])
        self.assertNotIn("预算380", r.text)
        self.assertIn("预算380", str(self.sent[0]["附件"]))
        self.assertTrue(
            self.sent[0]["_images"][0].startswith("data:image/jpeg;base64,")
        )
        records = result["workspace"]["entries"]
        self.assertEqual(len(records[0]["files"]), 2)
        self.assertEqual(self.other.get(url).content, self.png)
        self.assertEqual(
            self.c.get(url + "?preview=true").headers["content-type"], "image/jpeg"
        )
        output = "/api/files/" + records[1]["files"][0]["id"]
        data = self.c.get(output)
        self.assertIn("attachment", data.headers["content-disposition"])
        self.assertEqual(Image.open(io.BytesIO(data.content)).format, "PNG")
        self.assertNotIn(
            "附件", self.db.preview("继续", [records[0]["id"]], [])["payload"]
        )
        self.c.post(url + "/remove", json={})
        self.assertEqual(self.c.get(url).status_code, 404)
        self.assertTrue(self.db.read()["entries"][0]["files"][0]["expired"])
        self.c.post("/api/clear", json={})
        self.assertEqual(self.c.get(output).status_code, 404)

    def test_disposal(self):
        self.login(self.c)
        for question, status in [("失败", 502), ("完成", 200)]:
            fid = self.upload("a.txt", b"hello").json()["id"]
            data = self.plan([fid], temporary=True, question=question)
            self.assertEqual(self.c.post("/api/turn", json=data).status_code, status)
            self.assertEqual(self.c.get("/api/files/" + fid).status_code, 404)
        fid = self.upload("a.txt", b"hello").json()["id"]
        data = self.plan([fid])
        with self.db.db() as db:
            db.execute("UPDATE files SET expires=1")
        self.assertEqual(self.c.post("/api/turn", json=data).status_code, 409)
        self.assertEqual(self.c.get("/api/files/" + fid).status_code, 404)

    def test_document_and_limits(self):
        self.login(self.c)
        self.assertEqual(self.upload("bad.png", b"wrong").status_code, 409)
        self.assertEqual(self.upload("../a.txt", b"wrong").status_code, 409)
        self.assertEqual(
            self.upload("a.txt", b"a" * (8 * 1024**2 + 1)).status_code, 413
        )
        doc = io.BytesIO()
        with zipfile.ZipFile(doc, "w") as z:
            z.writestr(
                "word/document.xml", '<w:p xmlns:w="urn:example"><w:t>Hi</w:t></w:p>'
            )
        ids = [
            self.upload("a.docx", doc.getvalue()).json()["id"],
            self.upload("b.md", b"a" * 16000).json()["id"],
        ]
        r = self.c.post(
            "/api/preview",
            json={"question": "试", "refs": [], "facts": [], "files": ids},
        )
        a, b = r.json()["payload"]["附件"]
        self.assertEqual(a["body"], "Hi")
        self.assertTrue(b["cut"])
        self.assertEqual(len(b["body"]), 12000)

    def test_pdf_and_formats(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

        from backend.attachments import deliver

        self.login(self.c)
        writer = PdfWriter()
        page = writer.add_blank_page(width=300, height=300)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 14 Tf 10 200 Td (PDF check 918) Tj ET")
        page[NameObject("/Contents")] = stream
        buf = io.BytesIO()
        writer.write(buf)
        fid = self.upload("example.pdf", buf.getvalue()).json()["id"]
        result = self.c.post("/api/turn", json=self.plan([fid], output="md"))
        self.assertIn("PDF check 918", self.sent[0]["附件"][0]["body"])
        out = result.json()["entries"][-1]["files"][0]
        self.assertTrue(out["name"].endswith(".md"))
        self.assertIn(
            "学习清单", self.c.get("/api/files/" + out["id"]).content.decode()
        )
        self.assertEqual(deliver("hello", "txt")[0][1], b"hello")
        self.assertIn("'=2", deliver("item,value\nname,=2", "csv")[0][1].decode())
        with self.db.db() as db:
            db.execute("UPDATE files SET expires=1")
        self.assertEqual(self.c.get("/api/files/" + fid).status_code, 404)
        self.assertTrue(self.db.read()["entries"][0]["files"][0]["expired"])
