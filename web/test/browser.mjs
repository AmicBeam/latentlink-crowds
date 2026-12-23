import { chromium } from "playwright";
import { preview } from "vite";
import { strict as assert } from "node:assert";
const server = await preview({ preview: { port: 0, host: "127.0.0.1" } });
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_BIN,
});
try {
  const url = server.resolvedUrls.local[0];
  for (const width of [390, 1280, 320]) {
    const page = await browser.newPage({
      viewport: { width, height: width > 900 ? 1000 : 844 },
      isMobile: width < 600,
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (req) => {
      if (!req.url().startsWith(url)) errors.push(req.url());
    });
    page.setDefaultTimeout(8000);
    const click = (name) =>
      page.getByRole("button", { name, exact: true }).first().click();
    const count = async (n) =>
      assert.equal(await page.locator("article").count(), n);
    await page.goto(url);
    await page.locator("article").first().waitFor();
    await count(2);
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    if (process.env.PREVIEW_DIR)
      await page.screenshot({
        path: process.env.PREVIEW_DIR + "/preview-" + width + ".png",
      });
    await click("对话");
    const input = page.getByLabel("主会话输入");
    const question = "接着昨天的第二个方案，首年预算怎么算？";
    await input.fill(question);
    await click("话题列表");
    await page.getByLabel("搜索话题").fill("报价");
    assert.equal(await page.locator("dialog[open] details").count(), 1);
    if (process.env.PREVIEW_DIR)
      await page.screenshot({
        path: process.env.PREVIEW_DIR + "/topics-" + width + ".png",
      });
    await click("插入引用");
    assert.equal(await input.inputValue(), question);
    assert.equal(await page.locator(".compose .ref").count(), 1);
    await click("话题列表");
    await page.locator("summary").last().click();
    await page.locator("details[open] .insert:enabled").last().click();
    assert.equal(await page.locator(".compose .ref").count(), 2);
    await page.getByRole("button", { name: "移除引用" }).last().click();
    await click("关注");
    await click("对话");
    assert.equal(await input.inputValue(), question);
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    if (process.env.PREVIEW_DIR)
      await page.screenshot({
        path: process.env.PREVIEW_DIR + "/chat-" + width + ".png",
      });
    await click("本地发送");
    assert.equal(await input.inputValue(), "");
    assert.equal(await page.locator(".compose .ref").count(), 0);
    assert.equal(await page.locator(".turn").count(), 4);
    await page.locator(".turn").last().locator(".ref button").click();
    assert.match(await page.locator("dialog[open] p").innerText(), /部署费/);
    await click("关闭");
    await click("发现");
    await click("查看依据");
    await click("已知，隐藏");
    await count(1);
    await click("初始化个人空间");
    await page.locator("[name=match]").check();
    await click("创建本机空间");
    await count(0);
    await click("对话");
    assert.equal(await page.locator(".turn").count(), 0);
    await input.fill("本机问题");
    await click("本地发送");
    await click("引用");
    await input.fill("本机追问");
    await click("本地发送");
    await click("发现");
    for (const [action, tags] of [
      ["添加材料", "A Pro、测试"],
      ["添加关注", "A、测试"],
      ["添加材料", "a,测试"],
    ]) {
      await click(action);
      await page.fill("dialog[open] textarea", action + tags);
      await page.fill("input[name=tags]", tags);
      await click("保存");
      await click("发现");
      await count(tags === "a,测试" ? 1 : 0);
    }
    await page.evaluate(async () => {
      await navigator.serviceWorker.ready;
    });
    await page.waitForFunction(() => !!navigator.serviceWorker.controller);
    await page.context().setOffline(true);
    await page.reload();
    await page.locator("article").waitFor();
    await click("关注");
    await click("对话");
    assert.equal(await page.locator(".turn").count(), 2);
    assert.equal(
      await page.locator(".turn").last().locator(".ref").innerText(),
      "本机问题",
    );
    await click("关注");
    await click("暂停");
    await click("发现");
    await count(0);
    await click("偏好");
    await click("清空并返回示例");
    await click("确认清空");
    await count(2);
    assert.equal(await page.evaluate(() => localStorage.length), 0);
    assert.deepEqual(errors, []);
    await page.close();
    console.log(width, "px OK");
  }
  const file = await browser.newPage();
  await file.goto(new URL("../dist/LatentLink.html", import.meta.url).href);
  await file.locator("article").first().waitFor({ timeout: 5000 });
  assert.ok(
    await file.evaluate(() =>
      Array.from(document.images).every((img) => img.naturalWidth > 0),
    ),
  );
  await file.close();
  console.log("Standalone OK");
} finally {
  await browser.close();
  await server.close();
}
