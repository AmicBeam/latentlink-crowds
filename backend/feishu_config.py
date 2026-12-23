"""Single-app setup. Only the private deployment opts in via X_FEISHU_CONFIG."""

import json
import os
import time
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from tempfile import NamedTemporaryFile

from .errors import Conflict


def validate(app_id, secret):
    client = HTTPSConnection("open.feishu.cn", timeout=8)
    try:
        client.request(
            "POST",
            "/open-apis/auth/v3/tenant_access_token/internal",
            body=json.dumps({"app_id": app_id, "app_secret": secret}),
            headers={"Content-Type": "application/json"},
        )
        response = client.getresponse()
        if response.status != 200:
            raise Conflict("飞书校验服务暂不可用，请稍后重试。")
        result = json.loads(response.read(16384))
        if (
            not isinstance(result, dict)
            or result.get("code") != 0
            or not result.get("tenant_access_token")
        ):
            raise Conflict("飞书未通过校验，请核对自建应用的 App ID 和 App Secret。")
    except (OSError, HTTPException, ValueError):
        raise Conflict("无法连接飞书校验服务，请稍后重试。") from None
    finally:
        client.close()


def publish(path: Path, app_id, secret):
    # Only a complete, private file can trigger the service. Never replace it remotely.
    with NamedTemporaryFile(dir=path.parent, mode="w") as tmp:
        json.dump({"app_id": app_id, "app_secret": secret}, tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
        try:
            os.link(tmp.name, path)
        except FileExistsError:
            raise Conflict("机器人已经配置，请刷新页面。") from None


def credentials(path: Path):
    data = json.loads(path.read_text())
    return data["app_id"], data["app_secret"]


def heartbeat(path: Path):
    return path.with_suffix(".online")


def online(path: Path):
    try:
        stamp = heartbeat(path).stat().st_mtime
        return stamp >= path.stat().st_mtime and 0 <= time.time() - stamp < 25
    except FileNotFoundError:
        return False
