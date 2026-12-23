import { chromium } from "playwright";
import { execFileSync, spawn } from "node:child_process";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { mkdtempSync, rmSync } from "node:fs";
import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";

const root = fileURLToPath(new URL("../../", import.meta.url));
const dir = mkdtempSync(join(tmpdir(), "reply-"));
const python = join(root, ".venv/bin/python");
const port = process.env.TEST_PORT || "18985";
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
import asyncio,uvicorn
from backend.server import create_app
async def sample(data):
    yield "stage","Codex 已接收问题"
    yield "tool","网页搜索 · 开始"
    await asyncio.sleep(0.8)
    yield "tool","网页搜索 · 结束"
    yield "writing","生成回答"
    text = "### 建议优先从 LatentLink CROWDS 入手\\n\\n- **需求定义**：为什么需要 Agent？\\n- **架构设计**：如何处理上下文？"
    yield "delta",text
    await asyncio.sleep(1.3)
    text += "\\n\\n|功能|状态|\\n|---|---|\\n|安全链接|[访问](https://example.org/)|\\n\\n" + chr(96)*3 + "python\\n" + "x" * 130 + "\\n" + chr(96)*3
    text += "\\n\\n![图片](https://example.org/a.png) [拒绝](javascript:alert) <img src='/leak'>"
    yield "result",text
app=create_app(event_source=sample)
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
  await page.getByLabel("主会话输入").fill("怎么展示我的项目？");
  await click("发送");
  await page
    .locator(".pending .progress summary")
    .filter({ hasText: "网页搜索" })
    .waitFor();
  await page.locator(".pending h3").waitFor();
  await page.getByLabel("主会话输入").fill("下一条草稿");
  await snapshot("generating");
  await page.locator(".assistant:not(.pending) table").waitFor();
  assert.equal(await page.getByLabel("主会话输入").inputValue(), "下一条草稿");
  await page.reload();
  const reply = page.locator(".assistant .reply");
  assert.equal(
    await reply.locator("h3").innerText(),
    "建议优先从 LatentLink CROWDS 入手",
  );
  assert.equal(await reply.locator("li strong").count(), 2);
  assert.equal(await reply.locator("img,script").count(), 0);
  assert.equal(await reply.locator("a").count(), 1);
  assert.equal(
    await reply.locator("a").getAttribute("href"),
    "https://example.org/",
  );
  await page.locator(".progress summary").click();
  assert.match(
    await page.locator(".progress ol").innerText(),
    /网页搜索 · 结束/,
  );
  await page
    .locator(".assistant")
    .evaluate(
      (e) =>
        (e.parentElement.scrollTop = e.offsetTop - e.parentElement.offsetTop),
    );
  await snapshot("complete");
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 844 });
    await click("新话题");
    assert.ok(
      await page
        .locator(".composeActions")
        .evaluate((e) => e.scrollWidth <= e.clientWidth + 1),
    );
    await click("新话题");
    assert.equal(
      await reply.evaluate((e) => e.scrollWidth <= e.clientWidth + 1),
      true,
    );
  }
  await click("话题列表");
  await page.locator(".refDialog summary").first().click();
  await page.locator(".quoteRow h3").waitFor();
  assert.deepEqual(errors, []);
  console.log(
    "PASS incremental progress, Markdown, links, tables, tool history and quotes",
  );
} finally {
  if (browser) await browser.close();
  server.kill("SIGTERM");
  if (server.exitCode === null && !server.signalCode)
    await new Promise((r) => server.once("exit", r));
  rmSync(dir, { recursive: true, force: true });
}
