// Real API and owner approval, deterministic model by default. USE_CODEX=1 costs one turn.
import { chromium } from "playwright";
import { execFileSync, spawn } from "node:child_process";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { mkdtempSync, rmSync } from "node:fs";
import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";

const root = fileURLToPath(new URL("../../", import.meta.url));
const dir = mkdtempSync(join(tmpdir(), "intro-"));
const python = join(root, ".venv/bin/python");
const port = process.env.TEST_PORT || "18981";
const base = "http://127.0.0.1:" + port;
const env = {
  ...process.env,
  X_DB: join(dir, "db.sqlite"),
  X_ORIGIN: base,
  X_FEISHU_APP_ID: "",
};
const server = spawn(
  python,
  [
    "-c",
    `
import os,uvicorn
from backend.server import create_app,generate
app=create_app(model=generate if os.getenv("USE_CODEX")=="1" else lambda _: "你希望节省多少时间？")
uvicorn.run(app,host="127.0.0.1",port=${Number(port)},access_log=False)
`,
  ],
  { cwd: root, env, stdio: "inherit" },
);
let browser;
try {
  for (let i = 0; i < 100; i++) {
    if (server.exitCode !== null) throw Error("server failed to start");
    try {
      if ((await fetch(base + "/api/status")).ok) break;
    } catch {}
    await new Promise((r) => setTimeout(r, 150));
  }
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM_BIN });
  const page = await browser.newPage({
    viewport: { width: 390, height: 844 },
    isMobile: true,
  });
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const click = (name) =>
    page.getByRole("button", { name, exact: true }).click();
  const snapshot = async (name) => {
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      true,
    );
    if (process.env.PREVIEW_DIR)
      await page.screenshot({
        path: join(process.env.PREVIEW_DIR, name + ".png"),
      });
  };
  await page.goto(base + "/#try");
  await click("生成设备编号");
  const code = await page.locator(".pair").innerText();
  execFileSync(python, ["-m", "backend.owner", "--approve", code], {
    cwd: root,
    env,
  });
  await page.reload();
  await page.getByText("最近想解决什么？").waitFor();
  await snapshot("intro");
  await click("跳过，直接开始");
  await page.locator(".compose").waitFor();
  await page.reload();
  await click("打开记忆");
  await click("让 X 了解我");
  await click("改善流程");
  await page
    .getByLabel("近期目标")
    .fill("每周要整理很多重复的表格，想省点时间。");
  await click("继续");
  await page.getByText("哪一步最花时间，或者总得反复做？").waitFor();
  await click("允许发送目标，让 X 追问一句");
  await page.locator(".probe").waitFor({ state: "detached", timeout: 125000 });
  const follow = await page.locator(".intro [aria-live]").innerText();
  assert.match(follow, /[？?]/);
  console.log("follow-up", follow.slice(0, 100));
  await page.getByLabel("补充条件").fill("合并多张表格");
  await page.getByLabel("日常与兴趣").fill("摄影");
  await snapshot("followup");
  await click("继续");
  await page.getByLabel("篇幅").selectOption("简短");
  await click("查看我的资料");
  await page.getByText("摄影", { exact: true }).waitFor();
  await snapshot("review");
  await click("确认保存");
  await page.getByRole("button", { name: "我的资料与偏好" }).waitFor();
  await page.reload();
  await page.getByLabel("主会话输入").fill("你好");
  const sent = [];
  await page.route("**/api/turn", (route) => {
    const data = route.request().postDataJSON();
    sent.push(data);
    return route.fulfill({
      contentType: "application/x-ndjson",
      body: JSON.stringify({ workspace: { entries: [], facts: [] } }) + "\n",
    });
  });
  await click("发送");
  await page.getByLabel("主会话输入").fill("新草稿");
  await click("打开记忆");
  await click("带上个人背景，发送第一问");
  await click("打开记忆");
  await page.getByRole("button", { name: "我的资料与偏好" }).waitFor();
  await click("我的资料与偏好");
  page.once("dialog", (d) => d.accept());
  await click("删除个人资料");
  await page.getByText("让 X 了解我").waitFor();
  await click("打开主会话");
  assert.equal(await page.getByLabel("主会话输入").inputValue(), "新草稿");
  assert.equal(sent.length, 2);
  assert.ok(sent[0].personal.style);
  assert.equal(sent[0].personal.background, false);
  assert.equal(sent[1].personal.background, true);
  assert.deepEqual(errors, []);
  console.log(
    "PASS introduction, follow-up, reload, direct send scope and deletion",
  );
} finally {
  if (browser) await browser.close();
  server.kill("SIGTERM");
  if (server.exitCode === null && !server.signalCode)
    await new Promise((r) => server.once("exit", r));
  rmSync(dir, { recursive: true, force: true });
}
