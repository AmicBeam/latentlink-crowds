"""Offline tests. No real credentials, repositories or owner DB."""

import base64
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from backend import sandbox, workspace
from backend.server import create_app
from backend.store import Store, digest


class Sandbox(unittest.TestCase):
    def test_isolation_and_outputs(self):
        script = """
import os,socket,resource
from PIL import Image,ImageFont
import xlsxwriter
assert not any(os.path.exists(p) for p in ('/home','/proc','/var/lib/latentlink','/run/credentials','/etc','/bin/codex'))
assert not any(k in os.environ for k in ('X_AUTH_FILE','X_WORKSPACE_KEY','X_DB','X_FEISHU_APP_SECRET'))
assert [n for i,n in socket.if_nameindex()]==['lo']
assert open('/input/value').read()=='12'
try: open('/input/value','w')
except OSError: pass
else: raise AssertionError
assert resource.getrlimit(resource.RLIMIT_NPROC)[1]==12
assert resource.getrlimit(resource.RLIMIT_AS)[1]<=384*1024**2
assert resource.getrlimit(resource.RLIMIT_CPU)[1]==8
assert os.statvfs('/work').f_blocks*os.statvfs('/work').f_frsize<=48*1024**2
ImageFont.truetype('/font.ttc', 14)
Image.new('RGB',(20,20),'green').save('out/a.png')
with xlsxwriter.Workbook('out/test.xlsx') as book:
 book.add_worksheet().write(0,0,12)
open('out/data.csv','w').write('=3+4')
open('hidden','w').write('test')
"""
        status, log, files = sandbox.execute("python", script, {"/input/value": "MTI="})
        self.assertEqual(status, 0, log)
        self.assertIn(b"'=3+4", files["data.csv"])
        self.assertEqual(set(files), {"a.png", "test.xlsx", "data.csv"})
        self.assertEqual(
            sandbox.execute("sh", "test ! -e hidden && echo clear", {})[:2],
            (0, "clear\n"),
        )

    def test_rejection(self):
        with self.assertRaises(ValueError):
            sandbox.execute("sh", "echo ok", {"/input/../bad": "YQ=="})
        with self.assertRaises(subprocess.TimeoutExpired):
            sandbox.execute("python", "import time;time.sleep(5)", {}, timeout=0.4)
        with self.assertRaises(subprocess.CalledProcessError):
            sandbox.execute(
                "python", "import os; os.symlink('/job.py','out/no.py')", {}
            )
        with self.assertRaises(ValueError):
            sandbox.execute("sh", "echo test >out/no.html", {})
        status, _, files = sandbox.execute("sh", "echo test >out/fail.txt;exit 1", {})
        self.assertNotEqual(status, 0)
        self.assertFalse(files)


class Workspace(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "app.sqlite"
        key = path.with_suffix(".key")
        key.write_bytes(os.urandom(32))
        env = patch.dict(os.environ, X_WORKSPACE_KEY=str(key))
        env.start()
        self.addCleanup(env.stop)
        self.store = Store(path)
        origin = "https://x.test"
        self.web = TestClient(
            create_app(path, origin), base_url=origin, headers={"Origin": origin}
        )
        self.addCleanup(self.web.close)
        self.assertEqual(self.web.get("/api/tools").status_code, 401)
        self.store.approve(self.web.post("/api/pair", json={}).json()["code"])
        self.device = digest(self.web.cookies["__Host-llx"])

    def turn(self, text, files=(), temporary=False, new=False, refs=()):
        key = str(uuid4())
        topic, payload, epoch = self.store.start(
            self.device,
            key,
            text,
            refs,
            [],
            None,
            media={"files": files, "output": "", "temporary": temporary},
            new_topic=new,
            tools=True,
        )
        self.assertTrue(
            self.store.finish(
                self.device, key, topic, epoch, text, refs, "done", temporary=temporary
            )
        )
        return workspace.Tools(payload["_workspace"])

    def upload(self, text):
        return self.web.post(
            "/api/files",
            content=text.encode(),
            headers={
                "content-type": "application/octet-stream",
                "x-file-name": "resume.txt",
            },
        ).json()["id"]

    def test_material_scope(self):
        fid = self.upload("123")
        self.turn("info", [fid])
        source = self.store.read()["entries"][0]["id"]
        for i in range(5):
            self.turn(str(i))
        previous = self.turn("follow up")
        self.assertNotIn("123", json.dumps(previous.manifest()))
        path = next(iter(previous.files))
        self.assertEqual(
            self.call(previous, "read_material", path=path)["contentItems"][0]["text"],
            "123",
        )
        self.assertFalse(self.turn("other", new=True).files)
        self.assertIn(path, self.turn("quote", refs=[source]).files)
        self.web.post("/api/files/" + fid + "/remove", json={})
        self.assertFalse(self.turn("gone").files)
        tmp = self.turn("temp", [self.upload("remove")], temporary=True)
        self.assertTrue(tmp.files)
        self.assertTrue(
            self.call(tmp, "run_script", language="sh", code="cat /input/*")["success"]
        )
        self.assertFalse(tmp.artifacts())
        self.assertFalse(self.turn("next").files)

    @staticmethod
    def call(tools, tool, **kwargs):
        return tools("item/tool/call", {"tool": tool, "arguments": kwargs})

    def test_owner_tools(self):
        fake = uuid4().hex
        for kind, name, value in (
            ("python", "double", "print(20*2)"),
            ("skill", "intro", "Review"),
            ("github", "Acme/project", fake),
        ):
            result = self.web.post(
                "/api/tools", json={"kind": kind, "name": name, "content": value}
            )
            self.assertEqual(result.status_code, 200)
        self.assertNotIn(fake, self.web.get("/api/tools").text)
        self.assertNotIn(fake.encode(), self.store.path.read_bytes())
        tools = self.turn("https://github.com/Acme/project.git")
        self.assertNotIn(fake, json.dumps(tools.manifest()))
        self.assertIn("Review", str(self.call(tools, "read_skill", name="intro")))
        result = self.call(tools, "run_script", language="sh", code="double")
        self.assertIn("40", str(result))
        self.assertNotIn(fake, str(result))
        with patch.object(workspace, "HTTPSConnection") as conn:
            self.assertFalse(
                self.call(tools, "read_github", repo="other/repo", path="README")[
                    "success"
                ]
            )
            self.assertFalse(
                self.call(tools, "read_github", repo="Acme/project", path="unknown")[
                    "success"
                ]
            )
            conn.assert_not_called()
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps(
                {
                    "type": "file",
                    "path": "README.md",
                    "sha": "a",
                    "encoding": "base64",
                    "content": base64.b64encode(b"sample").decode(),
                }
            ).encode()
            result = self.call(tools, "read_github", repo="Acme/project", path="README")
            self.assertTrue(result["success"])
            self.assertIn("sample", str(result))
            self.assertNotIn(fake, str(result))
            self.assertEqual(
                conn.return_value.request.call_args.kwargs["headers"]["Authorization"],
                "Bearer " + fake,
            )
        self.web.post(
            "/api/tools/remove", json={"kind": "github", "name": "acme/project"}
        )
        self.assertFalse(self.turn("more").sealed)
        self.store.clear()
        self.assertEqual(self.web.get("/api/tools").json(), [])
