// Real API and owner approval, deterministic model by default. USE_CODEX=1 costs one turn.
import { chromium } from "playwright";
import { execFileSync, spawn } from "node:child_process";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { mkdtempSync, rmSync } from "node:fs";
import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";

const root = fileURLToPath(new URL("../../", import.meta.url));
const dir = mkdtempSync(join(tmpdir(), "files-"));
const python = join(root, ".venv/bin/python");
const port = process.env.TEST_PORT || "18983";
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
app=create_app(model=generate if os.getenv("USE_CODEX")=="1" else lambda _: "图标上有字母 X 和橙色圆点。测试编号为 735。")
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
  const picker = page.locator("input[type=file]");
  const png = join(root, "web/public/icon-192.png");
  await picker.setInputFiles(png);
  await page.locator(".compose .thumb img").waitFor();
  await page.getByRole("button", { name: "图片 / 文件" }).waitFor();
  await picker.setInputFiles({
    name: "测试.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("本次测试的编号是 735。"),
  });
  await page.getByText("测试.txt").waitFor();
  await page.getByLabel("回复格式").selectOption("png");
  await page
    .getByLabel("主会话输入")
    .fill("请写出图片里的字母和右上角圆点的颜色，再写出文档给出的三位编号。");
  await snapshot("attached");
  await click("预览发送");
  await page.locator(".payload .thumb").click();
  await page.locator(".lightbox[open] img").waitFor();
  await click("关闭图片");
  await page.getByText("检查提取的正文").click();
  await page.getByText("本次测试的编号是 735。").waitFor();
  await click("允许本次推理并保存");
  await page.locator(".assistant .file").waitFor({ timeout: 125000 });
  const content = await page.locator(".assistant .reply").innerText();
  console.log(content.slice(0, 110));
  assert.match(content, /735/);
  assert.match(content, /X/i);
  await snapshot("returned");
  const url = await page.locator(".assistant .file a").getAttribute("href");
  const raw = await page.request.get(base + url);
  assert.equal(raw.status(), 200);
  assert.equal((await raw.body()).subarray(1, 4).toString(), "PNG");
  const download = page.waitForEvent("download");
  await page.locator(".assistant .file a").click();
  assert.equal((await download).suggestedFilename(), "X-图文卡片.png");
  await page.reload();
  await page.locator(".assistant .file").waitFor();
  await page.setViewportSize({ width: 320, height: 812 });
  await snapshot("narrow");
  await page.locator(".assistant .file button[aria-label^=再次附加]").click();
  await page.locator(".compose .file").waitFor();
  await page.locator(".compose button[aria-label^=移除]").click();
  await page.locator(".compose .file").waitFor({ state: "detached" });
  page.once("dialog", (d) => d.accept());
  await page.locator(".assistant .file button[aria-label^=删除]").click();
  await page
    .locator(".assistant .file")
    .getByText(/已过期或移除/)
    .waitFor();
  assert.equal((await page.request.get(base + url)).status(), 404);
  assert.deepEqual(errors, []);
  console.log(
    "PASS file picker, image, text, preview, download, refresh and delete",
  );
} finally {
  if (browser) await browser.close();
  server.kill("SIGTERM");
  if (server.exitCode === null && !server.signalCode)
    await new Promise((r) => server.once("exit", r));
  rmSync(dir, { recursive: true, force: true });
}
