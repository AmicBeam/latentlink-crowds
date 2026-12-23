"""Observe localImage persistence in two disposable Codex App Server homes.

Uses the public app icon and a loopback Responses fixture, never a real account.
The storage checks are specific to the rollout layout of CLI 0.177.4.
"""
import json
import os
import shutil
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ICON = Path(__file__).resolve().parents[2] / "web/public/icon-192.png"


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path != "/v1/responses" or b"data:image/" not in body:
            self.send_error(400)
            return
        events = [
            ("response.created", {"response": {"id": "resp_mock", "status": "in_progress"}}),
            ("response.output_item.done", {"item": {
                "type": "message", "role": "assistant", "id": "msg_mock",
                "content": [{"type": "output_text", "text": "ok"}],
            }}),
            ("response.completed", {"response": {
                "id": "resp_mock", "status": "completed", "output": [],
            }}),
        ]
        data = "".join(f"event: {k}\ndata: {json.dumps({'type': k, **v})}\n\n"
                       for k, v in events).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def turn(process, work, ephemeral):
    def request(number, method, params):
        process.stdin.write(json.dumps({"id": number, "method": method, "params": params}) + "\n")
        process.stdin.flush()
        for line in process.stdout:
            reply = json.loads(line)
            if reply.get("id") == number:
                if "error" in reply:
                    raise RuntimeError(f"{method} rejected")
                return reply["result"]
        raise RuntimeError(f"No reply to {method}")

    request(1, "initialize", {"clientInfo": {"name": "media_probe", "version": "1"}})
    process.stdin.write('{"method":"initialized"}\n')
    thread = request(2, "thread/start", {
        "ephemeral": ephemeral, "cwd": str(work), "approvalPolicy": "never",
        "sandbox": "read-only", "modelProvider": "fixture",
    })["thread"]
    if thread["ephemeral"] != ephemeral or thread["modelProvider"] != "fixture":
        raise RuntimeError("Unexpected provider or storage mode")
    request(3, "turn/start", {"threadId": thread["id"], "input": [
        {"type": "text", "text": "synthetic icon"},
        {"type": "localImage", "path": str(work / "fixture.png")},
    ]})
    for line in process.stdout:
        message = json.loads(line)
        if message.get("method") == "turn/completed":
            if message["params"]["turn"]["status"] == "completed":
                return
            break
    raise RuntimeError("Fixture turn did not complete")


def probe(binary, port, ephemeral):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        home = work / "codex"
        home.mkdir()
        shutil.copyfile(ICON, work / "fixture.png")
        (home / "config.toml").write_text(f'''model_provider = "fixture"
model = "gpt-5.4"
web_search = "disabled"
check_for_update_on_startup = false
[model_providers.fixture]
name = "loopback"
base_url = "http://127.0.0.1:{port}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
''')
        env = dict(HOME=tmp, CODEX_HOME=str(home), PATH=os.defpath, NO_PROXY="127.0.0.1")
        with subprocess.Popen([binary, "app-server", "--stdio"], env=env, cwd=tmp,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
            timer = threading.Timer(30, process.kill)
            timer.start()
            try:
                turn(process, work, ephemeral)
                process.stdin.close()
                process.wait(timeout=10)
            finally:
                timer.cancel()
                if process.poll() is None:
                    process.kill()
        files = list((home / "sessions").rglob("rollout-*.jsonl"))
        records = b"".join(p.read_bytes() for p in files)
        image, path = b"data:image/" in records, b"fixture.png" in records
        print(f"ephemeral={ephemeral} mock_received_image=True rollouts={len(files)} "
              f"image_in_rollout={image} path_in_rollout={path}")
        if (ephemeral and files) or (not ephemeral and not (image and path)):
            raise RuntimeError("Local storage behavior changed. Review the installed CLI.")


if __name__ == "__main__":
    binary = shutil.which("codex")
    if not binary:
        raise RuntimeError("Missing Codex CLI")
    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            for ephemeral in (False, True):
                probe(binary, server.server_port, ephemeral)
        finally:
            server.shutdown()
