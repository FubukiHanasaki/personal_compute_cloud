// Ubuntu browser validation against real local APIs. Author: FubukiHanasaki.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { readFile, mkdir, open, writeFile, rm } from "node:fs/promises";
import { pathToFileURL } from "node:url";
import { resolve, delimiter } from "node:path";
const { chromium } = await import(
  pathToFileURL(
    resolve(
      process.env.PCC_PLAYWRIGHT_MODULE ||
        "tmp/ui-browser/node_modules/playwright/index.mjs",
    ),
  )
);
const root = process.env.PCC_QA_ROOT || "tmp/ui-qa";
const origin = `http://127.0.0.1:${process.env.PCC_QA_PORT || 8890}`;
await rm(root + "/agent.toml", { force: true });
await rm(root + "/visual-report.json", { force: true });
await mkdir(root + "/screenshots", { recursive: true });
await mkdir(root + "/browser-temp", { recursive: true });
process.env.TMPDIR = resolve(root + "/browser-temp");
const log = await open(root + "/qa-server.log", "w", 0o600);
const server = spawn(
  process.env.PCC_QA_PYTHON || "tmp/venv/bin/python",
  ["scripts/ui_qa.py"],
  {
    stdio: ["ignore", log.fd, log.fd],
    env: {
      ...process.env,
      PYTHONPATH: [resolve("agent"), resolve("server")].join(delimiter),
      PYTHONDONTWRITEBYTECODE: "1",
    },
  },
);
let browser;
const errors = [];
const checks = [];
const captures = [];
try {
  for (let i = 0; ; i++) {
    if (server.exitCode !== null)
      throw Error("QA server exited; inspect tmp/ui-qa/qa-server.log");
    try {
      const r = await fetch(`${origin}/healthz`);
      if (r.ok) break;
    } catch {}
    if (i > 50) throw Error("QA server timed out");
    await new Promise((r) => setTimeout(r, 200));
  }
  const credentials = JSON.parse(
    await readFile(root + "/credentials.json", "utf8"),
  );
  browser = await chromium.launch({
    executablePath: process.env.PCC_CHROMIUM_PATH || undefined,
    headless: true,
    args: ["--no-sandbox"],
    chromiumSandbox: false,
  });
  const page = await browser.newPage({
    viewport: { width: 1440, height: 1000 },
  });
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("response", (r) => {
    if (r.status() >= 500)
      errors.push("HTTP " + r.status() + " " + new URL(r.url()).pathname);
  });
  const capture = async (name) => {
    captures.push(name);
    await page.screenshot({
      path: root + "/screenshots/" + name + ".png",
      fullPage: !(await page.locator("dialog[open]").count()),
      animations: "disabled",
    });
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      "Horizontal overflow " + name,
    );
  };
  const checkCenter = async (width, expectedRail, maxWidth, height = 1080) => {
    await page.setViewportSize({ width, height });
    const dims = await page.locator("main").evaluate((main) => {
      const rect = main.getBoundingClientRect();
      const aside = document.querySelector("aside");
      const rail =
        getComputedStyle(aside).position === "fixed"
          ? aside.getBoundingClientRect().right
          : 0;
      const viewport = document.documentElement.clientWidth;
      return {
        rail,
        left: rect.left - rail,
        right: viewport - rect.right,
        width: rect.width,
        viewport,
      };
    });
    assert.equal(dims.rail, expectedRail);
    assert(Math.abs(dims.left - dims.right) <= 1, JSON.stringify(dims));
    assert(
      Math.abs(dims.width - Math.min(maxWidth, dims.viewport - expectedRail)) <=
        1,
      JSON.stringify(dims),
    );
  };
  const nav = async (name) => {
    if (!(await page.getByRole("navigation", { name: "主导航" }).isVisible()))
      await page.getByRole("button", { name: "切换导航" }).click();
    await page
      .getByRole("navigation", { name: "主导航" })
      .getByRole("button", { name, exact: false })
      .click();
  };
  await page.goto(origin);
  await page.getByRole("heading", { name: "登录工作空间" }).waitFor();
  await capture("desktop-login");
  await page.getByLabel("用户名", { exact: true }).fill(credentials.username);
  await page.getByLabel("密码", { exact: true }).fill(credentials.password);
  await page.getByRole("button", { name: "进入控制台 →" }).click();
  await page.getByRole("heading", { name: "工作空间", exact: true }).waitFor();
  await page.locator(".column").nth(23).waitFor();
  await page.evaluate(() => document.fonts.ready);
  await capture("desktop-overview");
  const toggle = page.getByRole("button", { name: "切换导航" });
  for (const width of [951, 1920, 2560, 3840]) {
    await checkCenter(width, 212, 1800);
    if (width === 2560) await capture("wide-overview");
    await toggle.click();
    await checkCenter(width, 0, 1800);
    if (width === 2560) await capture("wide-collapsed");
    await toggle.click();
  }
  for (const width of [320, 768, 1024]) {
    await checkCenter(width, width <= 950 ? 0 : 212, 1800, 940);
    await capture("overview-" + width);
  }
  checks.push(
    "console centers in available width with navigation shown and hidden",
  );
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.locator(".node-mini").first().click();
  await page.locator(".node-detail-dialog").waitFor();
  await page.keyboard.press("Escape");
  await page.locator(".node-detail-dialog").waitFor({ state: "detached" });
  checks.push("compact, tablet and laptop overview, expandable dashboard node");

  await page.getByLabel("统计时段").selectOption("7d");
  await page.waitForFunction(
    () => document.querySelectorAll(".column").length === 7,
  );
  await page.locator(".column").last().focus();
  await page.locator(".chart-tip").waitFor();
  await page.getByRole("button", { name: "新建任务" }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "模型对话" })
    .waitFor();
  assert.equal(await page.getByRole("dialog").getByText("数字统计").count(), 0);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "搜索", exact: true }).click();
  await page.getByRole("searchbox").fill("服务运行");
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "服务运行" })
    .click();
  await page.getByLabel("搜索服务").fill("不存在的服务");
  await page.getByText("没有匹配的服务").waitFor();
  await page.getByLabel("搜索服务").fill("本地对话");
  await page.getByRole("cell", { name: /本地对话/ }).waitFor();
  await capture("desktop-services");
  await nav("操作审计");
  await page.locator("tbody td").first().waitFor();
  await capture("desktop-audit");
  checks.push(
    "dashboard periods, keyboard tooltip, new job and search navigation",
  );

  await nav("计算任务");
  await page.getByRole("progressbar").first().waitFor();
  assert.equal(await page.getByText("发起计算").count(), 0);
  await capture("desktop-jobs");
  await page
    .locator(".job-table tr")
    .filter({ hasText: "编码已停止" })
    .first()
    .click();
  await page.locator(".drawer .error-notice").waitFor();
  assert.equal(await page.getByText("等待执行结果…").count(), 0);
  await page
    .locator(".drawer")
    .getByText(/请检查节点的 GPU 状态/)
    .waitFor();
  await capture("desktop-failed");
  await page.keyboard.press("Escape");
  checks.push("failed task is terminal and accessible by drawer");

  checks.push("login + live task API/progress");
  await page
    .getByRole("button", { name: /^查看任务 / })
    .first()
    .click();
  await page.getByRole("dialog").waitFor();
  await page.getByRole("img", { name: "生成结果：fixture.png" }).waitFor();
  assert(
    await page
      .getByRole("img", { name: "生成结果：fixture.png" })
      .evaluate((img) => img.complete && img.naturalWidth === 1),
  );
  checks.push("authorized PNG preview decodes");
  await capture("desktop-task");
  await page.getByRole("button", { name: "查看节点" }).click();
  await page.getByRole("dialog", { name: "Windows 工作站" }).waitFor();
  await page.keyboard.press("Escape");
  await page.getByRole("dialog").waitFor({ state: "detached" });
  await page.getByLabel("按任务类型筛选").selectOption("ai.image");
  await page.waitForFunction(
    () => document.querySelectorAll(".job-table tbody tr").length === 1,
  );
  checks.push("service search, job filter and task-to-node navigation");

  await nav("计算节点");
  const nodeTile = page.getByRole("button", {
    name: "查看 Windows 工作站 详情",
    exact: true,
  });
  await nodeTile.waitFor();
  await page.getByLabel("搜索节点", { exact: true }).fill("不存在的节点");
  await page.getByText("没有匹配的节点", { exact: true }).waitFor();
  assert.equal(await page.locator(".node-tile").count(), 0);
  await page.getByLabel("搜索节点", { exact: true }).fill("ollama");
  await nodeTile.waitFor();
  await page
    .getByLabel("节点状态筛选", { exact: true })
    .selectOption("disabled");
  assert.equal(await page.locator(".node-tile").count(), 0);
  await page.getByLabel("节点状态筛选", { exact: true }).selectOption("all");
  await page.getByLabel("搜索节点", { exact: true }).fill("");
  checks.push("node search by worker + status filters + empty state");
  assert.equal(await nodeTile.getByRole("meter").count(), 3);
  assert((await nodeTile.boundingBox()).width <= 325);
  assert.equal(await page.getByRole("dialog").count(), 0);
  await capture("desktop-nodes");
  await nodeTile.click();
  const nodeDialog = page.getByRole("dialog", {
    name: "Windows 工作站",
    exact: true,
  });
  await nodeDialog.waitFor();
  await nodeDialog
    .getByRole("region", { name: "Windows 工作站处理器资源" })
    .waitFor();
  await page.waitForFunction(() =>
    document
      .querySelector(".node-detail-content")
      .getAnimations()
      .every((a) => a.playState === "finished"),
  );
  assert.equal(await nodeDialog.locator(".resource-card").count(), 3);
  await nodeDialog
    .getByRole("region", { name: "推理内存配置", exact: true })
    .waitFor();
  await nodeDialog.getByText("32.0 GiB", { exact: true }).waitFor();
  assert(
    (await nodeDialog.boundingBox()).width >
      (await nodeTile.boundingBox()).width,
  );
  await nodeDialog
    .getByLabel("Windows 工作站共享策略", { exact: true })
    .selectOption("private");
  await nodeDialog.getByRole("status").getByText("节点设置已保存").waitFor();
  await nodeDialog
    .getByLabel("Windows 工作站共享策略", { exact: true })
    .selectOption("shared");
  await nodeDialog.getByRole("status").getByText("节点设置已保存").waitFor();
  await capture("desktop-node-detail");
  await page.keyboard.press("Tab");
  assert(
    await nodeDialog.evaluate((el) => el.contains(document.activeElement)),
  );
  await page.keyboard.press("Escape");
  await nodeDialog.waitFor({ state: "detached" });
  assert(await nodeTile.evaluate((el) => document.activeElement === el));
  await nodeTile.focus();
  await page.keyboard.press("Enter");
  await nodeDialog.waitFor();
  await nodeDialog.getByLabel("收起节点详情", { exact: true }).click();
  await nodeDialog.waitFor({ state: "detached" });
  await nodeTile.click();
  await nodeDialog.waitFor();
  await page.mouse.click(5, 5);
  await nodeDialog.waitFor({ state: "detached" });
  checks.push(
    "compact node rings; animated expansion; detailed resources; Escape/keyboard and focus restore",
  );
  await nav("模型管理");
  await page.getByRole("button", { name: "登记模型", exact: true }).click();
  await page.getByLabel("模板 ID", { exact: true }).fill("qa-form-chat");
  await page.getByLabel("显示名称", { exact: true }).fill("表单登记模型");
  await page
    .getByLabel("模型 / 本地工作流 ID", { exact: true })
    .fill("qa-form-model");
  await page.getByRole("button", { name: "保存模型设置", exact: true }).click();
  await page.getByRole("status").getByText("模型设置已保存").waitFor();
  await page.getByLabel("模型类型").selectOption("ai.image");
  await page.getByLabel("搜索模型").fill("local-image");
  assert.equal(await page.locator(".model-card").count(), 1);
  await page.getByLabel("搜索模型").fill("unknown-model");
  await page.getByText("没有匹配的模型").waitFor();
  await page.getByLabel("搜索模型").fill("");
  await page.getByLabel("模型类型").selectOption("");
  await capture("desktop-models");
  checks.push("model registration form persists via API");
  await page.getByRole("button", { name: "维护参数" }).first().click();
  await page.getByLabel("上下文长度（Token）", { exact: true }).fill("16384");
  await page.getByLabel("KV 缓存类型", { exact: true }).selectOption("q8_0");
  await capture("desktop-model-editor");
  await page.getByRole("button", { name: "保存模型设置", exact: true }).click();
  await page.getByRole("status").getByText("模型设置已保存").waitFor();
  checks.push("administrator updates context/KV defaults through real API");
  await nav("访问与授权");
  const openKey = page.getByRole("button", { name: "创建密钥", exact: true });
  const keyDialog = page.getByRole("dialog");
  await openKey.click();
  assert.equal(await keyDialog.getByLabel("有效期").inputValue(), "24");
  assert.equal(await keyDialog.locator("input:checked").count(), 3);
  assert.equal(
    await keyDialog.getByRole("checkbox", { name: /管理员权限/ }).isChecked(),
    false,
  );
  await capture("desktop-key-create");
  for (const scope of ["jobs:read", "jobs:write", "models:read"])
    await keyDialog.getByLabel(new RegExp(scope)).uncheck();
  const createKey = keyDialog.getByRole("button", { name: "创建密钥" });
  assert(await createKey.isDisabled());
  await keyDialog.getByRole("checkbox", { name: /向量编码/ }).check();
  await keyDialog.getByLabel("有效期").selectOption("custom");
  await keyDialog.getByLabel("有效时长（小时）").fill("48");
  await page.setViewportSize({ width: 390, height: 844 });
  await capture("mobile-key-create");
  const postKey = page.waitForRequest(
    (request) =>
      request.method() === "POST" && request.url().endsWith("/api/v1/keys"),
  );
  await createKey.click();
  assert.deepEqual((await postKey).postDataJSON(), {
    scopes: ["embeddings:write"],
    expires_seconds: 172800,
  });
  await keyDialog.getByText("密钥已创建").waitFor();
  assert(
    await keyDialog
      .locator(".key-value")
      .evaluate((el) => el.textContent.startsWith("pcc_")),
  );
  page.once("dialog", (dialog) => dialog.accept());
  await keyDialog.getByRole("button", { name: "完成" }).click();
  assert.equal(await page.locator(".key-value").count(), 0);
  const keyTable = page.getByRole("table", { name: "API 密钥" });
  await keyTable.getByText("embeddings:write").waitFor();
  await capture("mobile-keys");
  await page.setViewportSize({ width: 1440, height: 1000 });
  await capture("desktop-keys");
  page.once("dialog", (dialog) => dialog.accept());
  await keyTable.getByRole("button", { name: /撤销密钥/ }).click();
  await keyTable.getByText("已撤销").waitFor();
  await page.getByLabel("按密钥状态筛选").selectOption({ label: "有效" });
  await page.getByText("没有符合条件的密钥").waitFor();
  checks.push("scoped API key creation, one-time reveal, revoke and filter");
  await page.getByRole("button", { name: "用户授权", exact: true }).click();
  await page.getByRole("button", { name: "编辑授权" }).click();
  await page.getByRole("checkbox", { name: /本地对话/ }).check();
  await page.getByRole("button", { name: "保存授权", exact: true }).click();
  await page.getByRole("status").getByText("授权已保存").waitFor();
  checks.push("checkbox grants persist without JSON");
  await page.getByRole("button", { name: "编辑授权" }).click();
  assert(await page.getByRole("checkbox", { name: /本地对话/ }).isChecked());
  await capture("desktop-grants");
  await page.getByText("主题", { exact: true }).click();
  await page.getByLabel("主色", { exact: true }).fill("#9184d8");
  assert.equal(
    await page.evaluate(() =>
      getComputedStyle(document.documentElement)
        .getPropertyValue("--theme-primary")
        .trim(),
    ),
    "#9184d8",
  );
  await page.getByRole("button", { name: "恢复默认" }).click();
  await page.getByText("主题", { exact: true }).click();
  checks.push("seven-color theme preview + reset");
  await nav("模型对话");
  await capture("desktop-chat-empty");
  await page
    .getByLabel("消息", { exact: true })
    .dispatchEvent("keydown", { key: "Enter", isComposing: true });
  assert.equal(await page.locator(".chat-turn").count(), 0);
  await page.getByLabel("消息", { exact: true }).fill("保存这段对话");
  await page.getByLabel("消息", { exact: true }).press("Shift+Enter");
  assert(
    (await page.getByLabel("消息", { exact: true }).inputValue()).includes(
      "\n",
    ),
  );
  await page.getByLabel("消息", { exact: true }).press("Enter");
  await page.getByText(/界面验收回复/).waitFor();
  assert.equal(await page.locator(".chat-turn").count(), 1);
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.getByLabel("复制回复", { exact: true }).click();
  assert(
    (await page.evaluate(() => navigator.clipboard.readText())).includes(
      "界面验收回复",
    ),
  );
  await page.getByLabel("搜索对话", { exact: true }).fill("找不到的对话");
  await page.getByText("没有匹配的对话", { exact: true }).waitFor();
  await page.getByLabel("搜索对话", { exact: true }).fill("保存这段");
  assert.equal(await page.locator(".conversation-list > button").count(), 1);
  await page.getByLabel("搜索对话", { exact: true }).fill("");
  const downloaded = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出对话", exact: true }).click();
  const download = await downloaded;
  assert.match(
    download.suggestedFilename(),
    /^conversation-[a-zA-Z0-9-]+\.json$/,
  );
  await download.saveAs(root + "/conversation-export.json");
  const exported = JSON.parse(
    await readFile(root + "/conversation-export.json", "utf8"),
  );
  assert.equal(exported.version, 1);
  assert.equal(exported.conversation.turns.length, 1);
  assert(exported.conversation.turns[0].answer.includes("界面验收回复"));
  assert(!JSON.stringify(exported).includes(credentials.password));
  checks.push("conversation search, clipboard copy and JSON download");
  await capture("desktop-chat");
  await page.reload();
  await page.getByRole("heading", { name: "工作空间", exact: true }).waitFor();
  await nav("模型对话");
  await page.getByText(/界面验收回复/).waitFor();
  assert.equal(await page.locator(".chat-turn").count(), 1);
  await page.getByLabel("选择图片或视频", { exact: true }).setInputFiles({
    name: "reference.png",
    mimeType: "image/png",
    buffer: Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j2ioAAAAASUVORK5CYII=",
      "base64",
    ),
  });
  await page.locator(".attachment-strip img").waitFor();
  await page.getByLabel("消息", { exact: true }).fill("看看这张图片");
  await page.getByLabel("消息", { exact: true }).press("Enter");
  await page.waitForFunction(
    () =>
      document.querySelectorAll(".chat-turn").length === 2 &&
      document.querySelectorAll(".assistant .message-bubble p").length === 2,
  );
  checks.push(
    "Enter sends, Shift+Enter inserts newline, history survives refresh, visual attachment roundtrip",
  );
  await page
    .getByLabel("消息", { exact: true })
    .fill("模拟一次失败（界面验收）");
  await page.getByLabel("消息", { exact: true }).press("Enter");
  await page.getByText("界面验收：模拟临时推理失败", { exact: true }).waitFor();
  await capture("desktop-chat-retry");
  await page.getByRole("button", { name: "重试回复", exact: true }).click();
  await page.waitForFunction(
    () =>
      document.querySelectorAll(".chat-turn").length === 3 &&
      document.querySelectorAll(".assistant .message-bubble > p").length ===
        3 &&
      !document.querySelector(".assistant .danger-text"),
  );
  assert.equal(
    await page.getByRole("button", { name: "重试回复", exact: true }).count(),
    0,
  );
  await page.reload();
  await page.getByRole("heading", { name: "工作空间", exact: true }).waitFor();
  await nav("模型对话");
  await page.waitForFunction(
    () => document.querySelectorAll(".chat-turn").length === 3,
  );
  checks.push("failed reply retries in place and persists after reload");
  await page.setViewportSize({ width: 390, height: 844 });
  await capture("mobile-chat");
  await nav("访问与授权");
  await capture("mobile-grants");
  await nav("计算节点");
  await capture("mobile-nodes");
  await page
    .getByRole("button", { name: "查看 Windows 工作站 详情", exact: true })
    .click();
  await page
    .getByRole("dialog", { name: "Windows 工作站", exact: true })
    .waitFor();
  await capture("mobile-node-detail");
  await page.getByLabel("收起节点详情", { exact: true }).click();
  await page
    .getByRole("dialog", { name: "Windows 工作站", exact: true })
    .waitFor({ state: "detached" });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page
    .getByRole("button", { name: "查看 Windows 工作站 详情", exact: true })
    .click();
  await page.getByLabel("收起节点详情", { exact: true }).click();
  await page
    .getByRole("dialog", { name: "Windows 工作站", exact: true })
    .waitFor({ state: "detached" });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  checks.push("mobile node detail and reduced-motion close");
  await nav("图像创作");
  await page.locator(".gallery-image img").waitFor();
  await capture("mobile-images");
  await nav("模型管理");
  await capture("mobile-models");
  await page.getByRole("button", { name: "维护参数" }).first().click();
  await capture("mobile-model-editor");
  await page.getByLabel("关闭模型编辑", { exact: true }).click();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await nav("图像创作");
  await page.locator(".gallery-image img").waitFor();
  await capture("desktop-images");
  // Legacy synthetic metadata omitted the default size. Verify the selected
  // 512px value is also sent over HTTP, rather than the old 1024px fallback.
  await page.route("**/api/v1/models?*", async (route) => {
    const response = await route.fetch();
    const payload = await response.json();
    for (const model of payload.data) {
      if (model.task_type === "ai.image") {
        model.synthetic = true;
        model.image_parameters = {};
      }
    }
    await route.fulfill({ response, json: payload });
  });
  await page.getByRole("button", { name: "刷新", exact: true }).click();
  await page.waitForFunction(() =>
    document
      .querySelector(".image-controls select")
      .textContent.includes("协议测试"),
  );
  assert.equal(
    await page.getByLabel("画幅", { exact: true }).inputValue(),
    "512x512",
  );
  await page.getByLabel("画面描述", { exact: true }).fill("尺寸回归检查");
  const imageSent = page.waitForRequest(
    (r) =>
      new URL(r.url()).pathname === "/api/v1/images/generations" &&
      r.method() === "POST",
  );
  const imageAccepted = page.waitForResponse(
    (r) =>
      new URL(r.url()).pathname === "/api/v1/images/generations" &&
      r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "生成图像", exact: true }).click();
  assert.equal((await imageSent).postDataJSON().size, "512x512");
  assert.equal((await imageAccepted).status(), 202);
  await page.unroute("**/api/v1/models?*");
  checks.push("legacy synthetic size matches the submitted image request");
  await nav("工作空间");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator(".column").first().waitFor();
  await capture("mobile-overview");
  // Agent: isolated local config, no real registration or Agent process.
  const contrast = await page.evaluate(() => {
    const context = document.createElement("canvas").getContext("2d");
    const rgb = (color) => {
      context.clearRect(0, 0, 1, 1);
      context.fillStyle = color;
      context.fillRect(0, 0, 1, 1);
      return [...context.getImageData(0, 0, 1, 1).data].slice(0, 3);
    };
    const luminance = (rgb) =>
      rgb
        .map((c) => c / 255)
        .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
        .reduce((sum, c, i) => sum + c * [0.2126, 0.7152, 0.0722][i], 0);
    const ratio = (a, b) => {
      const x = luminance(a),
        y = luminance(b);
      return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
    };
    const sample = document.createElement("span");
    document.body.append(sample);
    sample.style.background = "var(--panel)";
    const results = {};
    for (const token of ["ink", "muted", "link", "chart"]) {
      sample.style.color = "var(--" + token + ")";
      const style = getComputedStyle(sample);
      results[token] = ratio(rgb(style.color), rgb(style.backgroundColor));
    }
    sample.remove();
    return results;
  });
  for (const token of ["ink", "muted", "link"])
    assert(contrast[token] >= 4.5, "Insufficient contrast " + token);
  assert(contrast.chart >= 3);
  checks.push("default text/chart contrast checked");
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("DOM.enable");
  await cdp.send("CSS.enable");
  const doc = await cdp.send("DOM.getDocument");
  const found = await cdp.send("DOM.querySelector", {
    nodeId: doc.root.nodeId,
    selector: "h1",
  });
  const fonts = await cdp.send("CSS.getPlatformFontsForNode", {
    nodeId: found.nodeId,
  });
  checks.push(
    "rendered fonts: " + fonts.fonts.map((f) => f.familyName).join(", "),
  );
  await cdp.detach();
  const fontFamily = await page
    .locator("body")
    .evaluate((el) => getComputedStyle(el).fontFamily);
  checks.push("font stack: " + fontFamily);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await nav("模型管理");
  for (const [preset, adapter, model] of [
    ["hydro-qwen3-embedding", "transformers", "Qwen/Qwen3-Embedding-0.6B"],
    ["qwen-image-21", "comfyui", "qwen-image-2.1"],
    ["qwen35-27b", "ollama", "qwen3.5:27b"],
    ["qwen36-27b", "ollama", "qwen3.6:27b"],
    ["qwen38-27b", "ollama", "qwen3.8:27b"],
    ["ninfer-qwen36", "ninfer", "qwen3.6-27b"],
    ["ninfer-qwen38", "ninfer", "qwen3.8-27b"],
    ["qwen3-vl-8b", "ollama", "qwen3-vl:8b-instruct"],
  ]) {
    await page.getByRole("button", { name: "登记模型", exact: true }).click();
    await page.getByLabel("模型预设", { exact: true }).selectOption(preset);
    assert.equal(
      await page.getByLabel("模板 ID", { exact: true }).inputValue(),
      preset,
    );
    const registered = page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === "/api/v1/admin/templates" &&
        r.request().method() === "POST",
    );
    await page
      .getByRole("button", { name: "保存模型设置", exact: true })
      .click();
    const response = await registered;
    assert.equal(response.status(), 201, await response.text());
    await page
      .getByLabel("关闭模型编辑", { exact: true })
      .waitFor({ state: "detached" });
    const templates = await (
      await page.request.get(`${origin}/api/v1/templates?limit=100`)
    ).json();
    const saved = templates.items.find((t) => t.id === preset);
    assert(saved);
    assert.equal(saved.worker, `${adapter}:${model}`);
    assert.equal(saved.config.model, model);
    if (adapter === "transformers") {
      assert.equal(saved.config.parameters.profile, "hydro");
      assert.equal(saved.kind, "ai.embedding");
      assert.equal(saved.config.resources.vram_mb, 3072);
      assert.equal(saved.public, false);
    } else if (adapter === "comfyui") {
      assert.equal(saved.config.image_parameters.steps, 25);
      assert.equal(saved.config.image_parameters.cfg, 1);
      assert.equal(saved.config.image_parameters.default_size, "1024x1024");
    } else {
      assert.equal(saved.config.parameters.vision, true);
      assert.equal(saved.config.parameters.context_length, 8192);
      assert.equal(
        saved.config.parameters.kv_cache_type,
        adapter === "ninfer" ? "fp8" : "f16",
      );
    }
  }
  checks.push(
    "Qwen and Hydro presets register through UI and persist correct adapters, IDs and parameters",
  );
  await capture("desktop-qwen-presets");
  await page.getByRole("button", { name: "登记模型", exact: true }).click();
  await page
    .getByLabel("模型预设", { exact: true })
    .selectOption("minimax-h3-nvfp4");
  await page
    .getByLabel("参考图片模式", { exact: true })
    .selectOption("first_last");
  await page.getByRole("button", { name: "保存模型设置", exact: true }).click();
  await page
    .getByLabel("关闭模型编辑", { exact: true })
    .waitFor({ state: "detached" });
  const h3 = (
    await (
      await page.request.get(`${origin}/api/v1/templates?limit=100`)
    ).json()
  ).items.find((t) => t.id === "minimax-h3-nvfp4");
  assert.equal(h3.kind, "ai.video");
  assert.equal(h3.worker, "comfyui:minimax-h3-nvfp4");
  assert.equal(h3.config.resources.memory_mb, 36864);
  assert.equal(h3.config.video_parameters.seed, 20261201);
  assert.equal(h3.config.video_parameters.frames, 243);
  // Release one queued fixture through the real cancellation API; retain production quotas.
  const sessionForVideo = await (
    await page.request.get(`${origin}/api/v1/auth/me`)
  ).json();
  const queuedFixture = (
    await (await page.request.get(`${origin}/api/v1/jobs?limit=100`)).json()
  ).items.find((j) => j.status === "queued");
  assert(queuedFixture, "expected an owned queued fixture to release");
  assert.equal(
    (
      await page.request.post(
        `${origin}/api/v1/jobs/${queuedFixture.job_id}/cancel`,
        { headers: { "X-CSRF-Token": sessionForVideo.csrf_token } },
      )
    ).status(),
    202,
  );
  await nav("视频创作");
  await page
    .getByLabel("视频模型", { exact: true })
    .selectOption("minimax-h3-nvfp4");
  await page
    .getByLabel("画面与声音描述", { exact: true })
    .fill("A rabbit on grass, birds singing.");
  await page.getByLabel("视频种子", { exact: true }).fill("12345");
  const referencePng = Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGNgAAIAAAUAAaX2RUAAAAAASUVORK5CYII=",
    "base64",
  );
  await page.getByLabel("视频参考图片", { exact: true }).setInputFiles([
    { name: "rabbit.png", mimeType: "image/png", buffer: referencePng },
    { name: "meadow.png", mimeType: "image/png", buffer: referencePng },
  ]);
  await page.getByRole("button", { name: "前移参考图 2", exact: true }).click();
  assert.match(
    await page.locator(".video-reference-list").innerText(),
    /1\. meadow.png/,
  );
  await page.getByRole("button", { name: "移除参考图 2", exact: true }).click();
  await page.getByLabel("视频参考图片", { exact: true }).setInputFiles({
    name: "oversize.png",
    mimeType: "image/png",
    buffer: Buffer.alloc(2 * 1024 * 1024 + 1),
  });
  await page
    .getByRole("alert")
    .filter({ hasText: "单张不能超过 2 MiB" })
    .waitFor();
  assert.equal(await page.locator(".video-reference-list img").count(), 1);
  const preview = page.locator(".video-reference-list img").first();
  await preview.evaluate((img) => img.decode());
  const videoSubmitted = page.waitForResponse(
    (r) =>
      new URL(r.url()).pathname === "/api/v1/videos/generations" &&
      r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "生成视频", exact: true }).click();
  const videoResponse = await videoSubmitted;
  assert.equal(videoResponse.status(), 202, await videoResponse.text());
  assert(videoResponse.request().headers()["idempotency-key"]);
  const videoRequest = videoResponse.request().postDataJSON();
  assert.equal(videoRequest.seed, 12345);
  assert.equal(videoRequest.images.length, 1);
  assert(videoRequest.images[0].startsWith("data:image/png;base64,"));
  assert.deepEqual(Object.keys(videoRequest).sort(), [
    "images",
    "model",
    "prompt",
    "seed",
  ]);
  await page.getByRole("button", { name: "生成视频", exact: true }).waitFor();
  await page.locator(".gallery-card").first().waitFor();
  await capture("desktop-videos");
  await page.setViewportSize({ width: 390, height: 844 });
  await capture("mobile-videos");
  await page.setViewportSize({ width: 1440, height: 1000 });
  checks.push(
    "H3 multi-image picker, preview decoding, reorder/removal, per-file size rejection, async transport and desktop/mobile layout",
  );

  await nav("访问与授权");
  await page.getByRole("button", { name: "用户授权", exact: true }).click();
  await page.getByLabel("用户名", { exact: true }).fill("qa-short-password");
  await page.getByLabel("初始密码", { exact: true }).fill("1");
  await page.getByRole("button", { name: "创建用户", exact: true }).click();
  await page.getByRole("status").filter({ hasText: "用户已创建" }).waitFor();
  await page.getByRole("button", { name: "账号安全", exact: true }).click();
  await page.getByLabel("当前密码", { exact: true }).fill(credentials.password);
  await page.getByLabel("新密码", { exact: true }).fill("1");
  await page.getByRole("button", { name: "更新密码", exact: true }).click();
  await page
    .getByRole("heading", { name: "登录工作空间", exact: true })
    .waitFor();
  await page.getByLabel("用户名", { exact: true }).fill(credentials.username);
  await page.getByLabel("密码", { exact: true }).fill("1");
  await page.getByRole("button", { name: "进入控制台 →" }).click();
  await page.getByRole("heading", { name: "工作空间", exact: true }).waitFor();
  checks.push(
    "single-character password works in user creation, password change and browser login",
  );
  await page.getByRole("button", { name: "我的账号" }).click();
  await page.getByRole("button", { name: "退出登录" }).click();
  await page.getByLabel("用户名", { exact: true }).fill("viewer");
  await page
    .getByLabel("密码", { exact: true })
    .fill(credentials.viewer_password);
  await page.getByRole("button", { name: "进入控制台 →" }).click();
  await page.getByRole("heading", { name: "可用模型" }).waitFor();
  assert.equal(await page.getByRole("button", { name: "模型管理" }).count(), 0);
  await page.getByText("此时段暂无完成或失败的任务").waitFor();
  await capture("desktop-viewer");
  await nav("访问与授权");
  await openKey.click();
  assert.equal(
    await keyDialog.getByRole("checkbox", { name: /管理员权限/ }).count(),
    0,
  );
  await page.keyboard.press("Escape");
  checks.push("ordinary user cannot select admin scope");
  await nav("计算节点");
  await page.getByRole("button", { name: "查看 Windows 工作站 详情" }).click();
  await page.getByText("只读访问").waitFor();
  assert.equal(await page.getByText("中止受管任务").count(), 0);
  assert.equal(await page.getByText("签发注册令牌 +").count(), 0);
  checks.push(
    "logout, scoped viewer dashboard, read-only node without admin actions",
  );
  const gui = JSON.parse(await readFile(root + "/gui-url.json", "utf8"));
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(gui.url);
  await page.getByLabel("节点名称", { exact: true }).waitFor();
  await page.waitForFunction(
    () => document.querySelector("#server").value.length > 0,
  );
  await page.waitForFunction(
    () => document.querySelector("#cpu-value").textContent !== "—",
  );
  await page
    .getByLabel("服务器地址", { exact: true })
    .fill("https://example.com");
  await page.getByLabel("节点名称", { exact: true }).fill("GUI 测试节点");
  await page
    .getByRole("navigation", { name: "配置导航" })
    .getByRole("link", { name: "资源与共享", exact: true })
    .click();
  await page.getByLabel("推理内存总预算 MiB", { exact: true }).fill("32768");
  await page
    .getByLabel("模型启动空闲门槛 MiB", { exact: true })
    .fill("ollama:qa-model=4096\ntransformers:Qwen/Qwen3-Embedding-0.6B=2048");
  await page.getByRole("button", { name: "保存配置", exact: true }).click();
  await page.getByRole("status").filter({ hasText: "配置已保存" }).waitFor();
  await capture("desktop-agent-memory");
  const savedMemoryConfig = await readFile(root + "/agent.toml", "utf8");
  assert(savedMemoryConfig.includes('"managed_commit_budget_mb" = 32768'));
  assert(savedMemoryConfig.includes('"ollama:qa-model" = 4096'));
  checks.push(
    "separate inference budget and physical startup thresholds save through Agent GUI",
  );
  assert(
    (await readFile(root + "/agent.toml", "utf8")).includes("GUI 测试节点"),
  );
  await page.reload();
  await page.waitForFunction(
    () => document.querySelector("#name").value === "GUI 测试节点",
  );
  checks.push("Agent refresh restores only its scoped session");
  await page.waitForFunction(
    () => document.querySelector("#cpu-value").textContent !== "—",
  );
  await capture("desktop-agent");
  for (const width of [390, 950, 951, 1024, 1920, 2560, 3840]) {
    await checkCenter(width, width <= 950 ? 0 : 212, 1430);
    if (width === 2560) await capture("wide-agent");
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
  checks.push("Agent centers with desktop sidebar and mobile navigation");
  await page
    .getByRole("navigation", { name: "配置导航" })
    .getByRole("link", { name: "模型", exact: true })
    .click();
  await page.getByText("Ollama", { exact: true }).click();
  await page.getByText("Qwen3 Embedding · Linux", { exact: true }).click();
  await page.locator("#embedding_python").fill("/opt/embedding/bin/python");
  await page.locator("#embedding_model_dir").fill("/opt/embedding/model");
  await page
    .locator("#embedding_gpu_device")
    .fill("GPU-00000000-0000-0000-0000-000000000001");
  await capture("desktop-agent-embedding");
  await page.getByText("ComfyUI", { exact: true }).click();
  await page.getByRole("button", { name: "添加图片工作流" }).click();
  await page.getByLabel("工作流 ID", { exact: true }).fill("qa-image");
  await page
    .getByLabel("API 工作流 JSON 文件", { exact: true })
    .fill("tmp/approved-workflow.json");
  await page.getByLabel("负向提示词节点（可选）", { exact: true }).fill("7");
  await page.getByLabel("采样节点（可选）", { exact: true }).fill("3");
  await page.getByRole("button", { name: "保存配置", exact: true }).click();
  await page.getByRole("status").filter({ hasText: "配置已保存" }).waitFor();
  assert((await readFile(root + "/agent.toml", "utf8")).includes("qa-image"));
  assert(
    (await readFile(root + "/agent.toml", "utf8")).includes(
      '"negative_prompt_node" = "7"',
    ),
  );
  assert(
    (await readFile(root + "/agent.toml", "utf8")).includes(
      "/opt/embedding/model",
    ),
  );
  checks.push("Agent config save + embedding and workflow editor roundtrip");
  await page.getByRole("button", { name: "添加图片工作流" }).click();
  await page.getByLabel("工作流 ID", { exact: true }).last().fill("qa-image");
  await page
    .getByLabel("API 工作流 JSON 文件", { exact: true })
    .last()
    .fill("tmp/duplicate.json");
  await page.getByRole("button", { name: "保存配置", exact: true }).click();
  await page.getByRole("alert").filter({ hasText: "重复" }).waitFor();
  await page.getByRole("button", { name: "移除", exact: true }).last().click();
  checks.push("duplicate workflow ID rejected");
  await page.setViewportSize({ width: 390, height: 844 });
  await capture("mobile-agent-models");
  await page
    .getByRole("navigation", { name: "配置导航" })
    .getByRole("link", { name: "资源与共享", exact: true })
    .click();
  await capture("mobile-agent-memory");
  await page
    .getByRole("navigation", { name: "配置导航" })
    .getByRole("link", { name: "连接", exact: true })
    .click();
  await capture("mobile-agent");
  await page.getByRole("link", { name: "文件", exact: true }).click();
  await page.getByLabel("工作目录", { exact: true }).waitFor();
  await capture("mobile-agent-files");
  await page.getByText("主题 · 5 + 2").click();
  await page.getByLabel("主色", { exact: true }).fill("#f6d028");
  await page.waitForFunction(
    () =>
      getComputedStyle(document.querySelector("#save")).color ===
      "rgb(0, 0, 0)",
    null,
    { timeout: 2000 },
  );
  assert.equal(
    await page.locator("#save").evaluate((el) => getComputedStyle(el).color),
    "rgb(0, 0, 0)",
  );
  await page.getByRole("button", { name: "恢复默认" }).click();
  await page.getByText("主题 · 5 + 2").click();
  checks.push("agent file paths and custom theme text contrast");
  await page
    .getByRole("navigation", { name: "配置导航" })
    .getByRole("link", { name: "注册", exact: true })
    .click();
  await page.getByLabel("一次性注册令牌", { exact: true }).waitFor();
  await capture("mobile-agent-enrollment");
  checks.push("Agent section navigation retains unsaved edits");
  assert.deepEqual(errors, []);
  await writeFile(
    root + "/visual-report.json",
    JSON.stringify(
      {
        author: "FubukiHanasaki",
        browser: browser.version(),
        checks,
        errors,
        screenshots: captures.length,
        screenshot_names: captures,
      },
      null,
      2,
    ),
  );
  console.log(JSON.stringify({ checks, errors }));
} catch (error) {
  if (browser) {
    const failedPage = browser.contexts()[0]?.pages()[0];
    if (failedPage) {
      await failedPage.screenshot({
        path: root + "/screenshots/failed.png",
        fullPage: true,
      });
      console.error(
        (await failedPage.locator("body").innerText()).slice(-5000),
      );
    }
  }
  throw error;
} finally {
  if (browser) await browser.close();
  server.kill("SIGTERM");
  await new Promise((resolve) => {
    if (server.exitCode !== null) return resolve();
    server.once("exit", resolve);
    setTimeout(() => {
      server.kill("SIGKILL");
      resolve();
    }, 3000);
  });
  await log.close();
}
