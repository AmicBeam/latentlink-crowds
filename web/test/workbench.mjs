import { chromium } from "playwright";
import { execFileSync, spawn } from "node:child_process";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { mkdtempSync, rmSync } from "node:fs";
import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";
const root = fileURLToPath(new URL("../../", import.meta.url)),
  dir = mkdtempSync(join(tmpdir(), "desk-"));
const python = join(root, ".venv/bin/python"),
  port = Number(process.env.TEST_PORT || 18998),
  base = "http://127.0.0.1:" + port;
const env = {
  ...process.env,
  X_DB: join(dir, "test.sqlite"),
  X_ORIGIN: base,
  X_FEISHU_APP_ID: "cli_example",
};
const server = spawn(
  python,
  [
    "-c",
    `
import uvicorn
from backend.server import create_app
uvicorn.run(create_app(model=lambda _: "### 比较思路\\n\\n- **场景** 先确定需要解决的问题。\\n- **限制** 记录影响最终选择的条件。"), host="127.0.0.1",port=${port},access_log=False)
`,
  ],
  { cwd: root, env, stdio: "inherit" },
);
let browser;
try {
  for (let i = 0; i < 100; i++) {
    if (server.exitCode !== null) throw Error("server failed");
    try {
      if ((await fetch(base + "/api/status")).ok) break;
    } catch {}
    await new Promise((r) => setTimeout(r, 150));
  }
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM_BIN });
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
  });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("response", (r) => {
    if (r.status() >= 400) errors.push(r.url() + " " + r.status());
  });
  page.setDefaultTimeout(8000);
  const click = (name) =>
    page.getByRole("button", { name, exact: true }).first().click();
  const shot = async (name) => {
    if (process.env.PREVIEW_DIR)
      await page.screenshot({
        path: join(process.env.PREVIEW_DIR, name + ".png"),
      });
  };
  await page.goto(base + "/#try");
  await click("生成设备编号");
  execFileSync(
    python,
    [
      "-m",
      "backend.owner",
      "--approve",
      await page.locator(".pair").innerText(),
    ],
    { cwd: root, env },
  );
  await page.reload();
  await click("跳过，直接开始");
  await page.locator(".rail").waitFor();
  await shot("blank");
  execFileSync(
    python,
    [
      "-c",
      `
from backend.store import Store
import os,uuid
s=Store(os.environ["X_DB"])
with s.db() as db:
 d=db.execute("SELECT digest FROM devices WHERE approved=1").fetchone()[0]
for i in range(28):
 text=["整理本周的工作计划","下次旅行的准备清单","个人助手的交互设计","不同方案之间如何取舍？"][i%4]+" · "+str(i)
 key=str(uuid.uuid4())
 topic,_,ep=s.start(d,key,text,[],[],None,new_topic=True)
 s.finish(d,key,topic,ep,text,[],"### 比较思路\\n\\n- **场景** 先确定需要解决的问题。\\n- **限制** 记录影响最终选择的条件。")
 if i<9:
  s.remember(s.read()["entries"][-2]["id"],text,0)
`,
    ],
    { cwd: root, env },
  );
  await page.reload();
  await page.locator(".railList button").first().waitFor();
  const input = page.getByLabel("主会话输入");
  await input.fill("主会话草稿");
  await click("新话题");
  await page.getByLabel("查找话题或内容").fill("交互设计");
  await page.locator(".railList button").first().click();
  await click("插入引用");
  assert.match(await page.locator(".compose .ref").innerText(), /交互设计/);
  await page.getByLabel("查找话题或内容").fill("");
  await page.locator(".sidePane input[type=checkbox]").first().check();
  await click("附件");
  await click("设置");
  await page.getByText("个人工具与凭据", { exact: true }).click();
  await page.getByLabel("工具名").fill("demo");
  await page.getByLabel("SKILL.md 正文").fill("测试 Skill");
  await click("保存并启用");
  await page.getByText("demo", { exact: true }).waitFor();
  page.once("dialog", (d) => d.accept());
  await click("移除");
  await page.getByText("已移除", { exact: true }).waitFor();
  await page.getByText("个人工具与凭据", { exact: true }).click();
  await page.locator(".bot-pair summary").click();
  await page.getByLabel("飞书绑定编号").waitFor();
  await click("记忆 · 1");
  await click("收起侧栏");
  await click("展开侧栏");
  assert.equal(await input.inputValue(), "主会话草稿");
  for (const [width, height] of [
    [1440, 900],
    [1280, 720],
    [1024, 650],
    [1920, 1080],
  ]) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(180);
    await shot("desk-" + width);
    const dims = await page.evaluate(() => {
      const form = document.querySelector(".compose"),
        list = document.querySelector(".timeline");
      return [
        document.documentElement.scrollHeight <= innerHeight,
        document.documentElement.scrollWidth <= innerWidth,
        form.getBoundingClientRect().bottom <= innerHeight,
        list.scrollHeight > list.clientHeight,
      ];
    });
    assert.deepEqual(
      dims,
      [true, true, true, true],
      String(width) + ":" + dims,
    );
  }
  const requests = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/api/preview") || r.url().endsWith("/api/turn"))
      requests.push(r);
  });
  await input.press("Shift+Enter");
  assert.equal(requests.length, 0);
  await input.press("Enter");
  await page.locator(".turn:not(.pending)").nth(57).waitFor();
  assert.equal(requests.length, 1);
  assert.ok(requests[0].url().endsWith("/api/turn"));
  const turn = requests[0].postDataJSON();
  assert.equal(turn.question, "主会话草稿");
  assert.equal(turn.refs.length, 1);
  assert.equal(turn.new_topic, false);
  assert.equal(turn.facts.length, 1);
  assert.equal(await page.locator("dialog[open]").count(), 0);
  const sendText = async (text, n) => {
    await input.fill(text);
    await click("发送");
    await page.locator(".turn:not(.pending)").nth(n).waitFor();
    const { entries } = await (
      await page.request.get(base + "/api/workspace")
    ).json();
    return entries.at(-1).topic;
  };
  const continued = await sendText("继续上一个问题", 59);
  const old = await (await page.request.get(base + "/api/workspace")).json();
  assert.equal(continued, old.entries[57].topic);
  await click("新话题");
  const next = await sendText("全新的问题", 61);
  assert.notEqual(continued, next);
  assert.equal(await sendText("接续新问题", 63), next);
  assert.deepEqual(
    requests.map((r) => r.postDataJSON().new_topic),
    [false, false, true, false],
  );
  let configured = false;
  await page.route("**/api/status", (route) =>
    route.fulfill({
      json: {
        authorized: true,
        feishu: configured ? "available" : "setup",
        online: configured,
      },
    }),
  );
  await page.route("**/api/feishu/setup", (route) => {
    const data = route.request().postDataJSON();
    configured =
      data.app_id === "cli_example" && data.app_secret === "fake-secret";
    return route.fulfill({ json: { ok: configured } });
  });
  await page.reload();
  await page.locator(".railBottom button").click();
  await page.getByLabel("App ID").fill("cli_example");
  await page.getByLabel("App Secret").fill("fake-secret");
  await click("校验并连接");
  await page.getByText("飞书长连接已建立").waitFor();
  await page.getByLabel("飞书绑定编号").waitFor();
  assert.ok(configured);
  assert.deepEqual(errors, []);
  console.log(
    "PASS desktop panes, references, memory, settings, draft and submit",
  );
} finally {
  if (browser) await browser.close();
  server.kill("SIGTERM");
  if (server.exitCode === null && !server.signalCode)
    await new Promise((r) => server.once("exit", r));
  rmSync(dir, { recursive: true, force: true });
}
