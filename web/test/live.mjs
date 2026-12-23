import { chromium } from "playwright";
import { execFileSync, spawn } from "node:child_process";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { mkdtempSync, rmSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { strict as assert } from "node:assert";
const root = fileURLToPath(new URL("../../", import.meta.url));
const dir = mkdtempSync(join(tmpdir(), "llx-e2e-"));
const port = process.env.TEST_PORT || "18976";
const base = "http://127.0.0.1:" + port;
const python = join(root, ".venv/bin/python");
const env = { ...process.env, X_DB: join(dir, "test.sqlite"), X_ORIGIN: base };
const server = spawn(
  python,
  [
    "-m",
    "uvicorn",
    "backend.server:create_app",
    "--factory",
    "--port",
    port,
    "--no-access-log",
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
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const click = (name) =>
    page.getByRole("button", { name, exact: true }).first().click();
  const snap = async (name) => {
    if (process.env.PREVIEW_DIR)
      await page.screenshot({
        path: join(process.env.PREVIEW_DIR, "try-" + name + ".png"),
      });
  };
  await page.goto(base + "/");
  await page.getByText("进入 X 个人试用").click();
  await click("生成设备编号");
  const code = await page.locator(".pair").innerText();
  assert.equal((await page.request.get(base + "/api/workspace")).status(), 401);
  execFileSync(python, ["-m", "backend.owner", "--approve", code], {
    cwd: root,
    env,
  });
  await page.reload();
  await click("跳过，直接开始");
  await page.locator(".compose").waitFor();
  await snap("start");
  async function send(text, expected) {
    const n = await page.locator(".turn").count();
    await page.getByLabel("主会话输入").fill(text);
    await click("预览发送");
    await page.locator(".payload").waitFor();
    if (n) await snap("preview");
    await click("允许本次推理并保存");
    await page
      .locator(".turn:not(.pending)")
      .nth(n + 1)
      .waitFor({ timeout: 125000 });
    const output = await page.locator(".turn .reply").last().innerText();
    console.log("Answer", output.slice(0, 120));
    assert.match(output, expected);
  }
  await send("这是测试项目。原始预算 260 元，代号青柠。仅回答代号。", /青柠/);
  await click("记忆");
  await page.getByLabel("记忆内容").fill("青柠项目预算 260 元");
  await click("保存记忆");
  await click("更正记忆");
  await page.getByLabel("记忆内容").fill("更正后的青柠项目预算是 380 元。");
  await click("保存记忆");
  await page.reload();
  await page.getByRole("checkbox").check();
  await click("话题列表");
  await page.locator("summary").filter({ hasText: "测试项目" }).click();
  await click("插入引用");
  await send("按已更正的记忆，项目预算是多少？只答数字。", /380/);
  await snap("done");
  await click("此设备退出");
  await page.getByText("连接个人空间").waitFor();
  assert.equal((await page.request.get(base + "/api/workspace")).status(), 401);
  assert.deepEqual(errors, []);
  console.log("PASS live browser, references, corrected memory and logout");
} finally {
  if (browser) await browser.close();
  server.kill("SIGTERM");
  if (server.exitCode === null && !server.signalCode)
    await new Promise((r) => server.once("exit", r));
  rmSync(dir, { recursive: true, force: true });
}
