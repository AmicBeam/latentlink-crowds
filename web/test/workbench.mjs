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
from backend.server import create_app, exploration
step = exploration.step
def fixture(payload):
    if payload["stage"]=="plan":
        return {"result":{"action":"agenda","summary":"需不需要核对型号？","basis":"同款有两个版本","next_step":"决定是否继续","references":[0],"revisit_hours":24,"notify":False},"tokens":20}
    return {"result": {"action":"publish","summary":"有一条新的测试发现","basis":"请复核材料版本","next_step":"核对屏幕数量","references":[0],"revisit_hours":24,"notify":False},"tokens":21}
exploration.step = lambda db: step(db,fixture)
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
  await page.getByText("临时问答", { exact: true }).click();
  await page.getByLabel("临时问题").fill("暂存一个问题");
  await click("仅发送至 Codex");
  await page.locator(".ledger article").first().waitFor();
  await page.getByText("临时问答", { exact: true }).click();
  assert.equal(await page.locator(".turn").count(), 56);
  await page.getByText("X 眼中的我", { exact: true }).click();
  await page.locator(".ledger fieldset:not([disabled])").waitFor();
  await page.locator(".ledger select").first().selectOption({ index: 1 });
  await page.getByLabel("主体", { exact: true }).fill("青柠");
  await page.getByLabel("属性", { exact: true }).fill("预算");
  await page.getByLabel("内容", { exact: true }).fill("200 元");
  await click("确认新增");
  await page
    .locator(".ledger article")
    .getByText("青柠 · 预算 · 200 元", { exact: true })
    .waitFor();
  await page.getByText("X 眼中的我", { exact: true }).click();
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
  await page.locator(".discover > summary").click();
  await page.getByLabel("本地整理新消息").click();
  await page.getByLabel("跨话题发现").click();
  await page.locator(".discover fieldset:not([disabled])").waitFor();
  await click("新话题");
  await sendText("青柠扩展坞 3.2 有双屏实测吗？", 65);
  await click("新话题");
  await sendText("青柠扩展坞 3.1 单屏测试完成", 67);
  await click("线索");
  await page.locator(".discover .basis").waitFor({ timeout: 20000 });
  assert.match(await page.locator(".discover .basis").innerText(), /不一致/);
  await click("条件不符");
  await page.locator(".discover .basis").waitFor({ state: "detached" });
  await click("整理");
  await page.getByLabel("检索整理记录").fill("青柠扩展坞");
  await click("查找");
  await page.locator(".discover fieldset:not([disabled])").waitFor();
  assert.equal(await page.locator(".discover article").count(), 2);
  await click("关注 30 天");
  await click("权限");
  page.once("dialog", (d) => d.accept());
  await page.getByLabel("恢复同话题早期记录").click();
  const topicResume = page.getByText("接续话题", { exact: true });
  await topicResume.waitFor();
  await topicResume.click();
  await page
    .locator(".ledger article button")
    .filter({ hasText: "青柠扩展坞" })
    .first()
    .waitFor();
  await page.getByLabel("恢复同话题早期记录").click();
  await topicResume.waitFor({ state: "detached" });
  await page.getByLabel("Codex 后台自主探索").click();
  await page.getByLabel("自动加入今后新提问").waitFor();
  const quotas = page.getByRole("region", { name: "每日后台额度" });
  const chooseQuota = async (name, level) => {
    const saved = page.waitForResponse(
      (r) => r.url().endsWith("/api/mind/grant") && r.request().method() === "POST",
    );
    await quotas.getByLabel(name + "每日额度").selectOption(level);
    assert.equal((await saved).status(), 200);
    await page.locator(".discover fieldset:not([disabled])").waitFor();
  };
  await chooseQuota("Codex", "积极");
  await chooseQuota("轻量模型", "节约");
  await chooseQuota("向量索引", "积极");
  await chooseQuota("向量索引", "标准");
  const checkQuotas = async () => {
    assert.deepEqual(
      await quotas.locator("select").evaluateAll((items) => items.map((s) => s.value)),
      ["积极", "节约", "标准"],
    );
    assert.match(await quotas.innerText(), /每天最多外查 6 次/);
  };
  await checkQuotas();
  for (const width of [980, 320, 390, 1440]) {
    await page.setViewportSize({ width, height: 844 });
    if (width < 980) await click("打开记忆");
    const overflow = await page.locator(".discover").evaluate((panel) => {
      const bad = [];
      if (panel.scrollWidth > panel.clientWidth + 1) bad.push("panel");
      const tabs = panel.querySelector("nav");
      if (getComputedStyle(tabs).position === "fixed") bad.push("tabs");
      for (const box of panel.querySelectorAll('input[type="checkbox"]')) {
        const label = box.closest("label");
        if (
          box.offsetWidth > 28 ||
          label.scrollWidth > label.clientWidth + 1 ||
          label.offsetHeight > 60
        ) bad.push(label.textContent);
      }
      return bad;
    });
    assert.deepEqual(overflow, [], "Permission layout at " + width);
  }
  await click("整理");
  const target = page
    .locator(".discover article")
    .filter({ hasText: "暂停关注" });
  await target.locator(".researchControls summary").click();
  await target.getByLabel("公开主题").fill("青柠扩展坞公开说明");
  await target.getByLabel("来源域名").fill("example.org");
  page.once("dialog", (d) => d.accept());
  await target.getByRole("button", { name: "允许探索这条记录" }).click();
  await click("线索");
  await page
    .getByText("需不需要核对型号？", { exact: true })
    .waitFor({ timeout: 25000 });
  page.once("dialog", (d) => d.accept());
  await click("授权研究这一题");
  await page.getByText("有一条新的测试发现").waitFor({ timeout: 20000 });
  await page
    .locator(".researchResult")
    .getByText("有用", { exact: true })
    .click();
  page.once("dialog", (d) => d.accept());
  await click("停止研究");
  await page
    .getByText("需不需要核对型号？", { exact: true })
    .waitFor({ state: "detached" });
  await click("整理");
  await click("暂停关注");
  await click("继续关注");
  await click("已解决");
  await page.setViewportSize({ width: 390, height: 844 });
  await click("打开记忆");
  await page.locator(".discover article").first().scrollIntoViewIfNeeded();
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await page.setViewportSize({ width: 1440, height: 900 });
  const lastDelete = page
    .locator(".turn.user")
    .last()
    .getByRole("button", { name: "删除", exact: true });
  const previewDialog = page.waitForEvent("dialog");
  const initial = lastDelete.click();
  const preview = await previewDialog;
  assert.match(preview.message(), /共 2 条消息/);
  await preview.dismiss();
  await initial;
  assert.equal(await page.locator(".turn:not(.pending)").count(), 68);
  const handled = [];
  function handleDelete(d) {
    handled.push(d.message());
    void d.accept();
  }
  page.on("dialog", handleDelete);
  await lastDelete.click();
  await page.waitForFunction(
    () => document.querySelectorAll(".turn:not(.pending)").length === 66,
  );
  await page.waitForTimeout(150);
  page.off("dialog", handleDelete);
  assert.equal(handled.length, 2);
  assert.match(handled[1], /已从 X 删除 2 条消息/);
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
