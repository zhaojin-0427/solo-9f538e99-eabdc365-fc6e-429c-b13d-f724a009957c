#!/usr/bin/env node
/*
 * 前端 DOM 冒烟脚本（可选的自测，需要先 `npm install jsdom`）。
 *
 * 用法：
 *   1. 先启动服务：docker compose up --build  或  python run.py（默认 :8000）
 *   2. 在任意独立目录安装 jsdom：npm init -y && npm install jsdom
 *   3. NODE_PATH=/path/to/node_modules node scripts/dom_smoke.js
 *      （或把 jsdom 装到仓库根的 node_modules 后直接 node scripts/dom_smoke.js）
 *
 * 也可用 BASE_URL=http://127.0.0.1:8000 覆盖目标地址。
 * 该脚本用 jsdom 加载 templates/index.html 并手动执行 static/app.js，
 * 走通：自动试配渲染 → 比值/联动 → 改配置脏检查 → 重新试配 → 两步采用 → 服务端落盘。
 */
"use strict";

const fs = require("fs");
const path = require("path");
const { JSDOM, VirtualConsole } = require("jsdom");

const BASE = process.env.BASE_URL || "http://127.0.0.1:8000";
const REPO_ROOT = path.dirname(__dirname);
const results = [];
const pageErrors = [];

function check(name, cond, extra = "") {
  results.push({ name, ok: !!cond });
  console.log(`[${cond ? "PASS" : "FAIL"}] ${name}${extra ? "  " + extra : ""}`);
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(fn, { timeout = 15000, interval = 100, label } = {}) {
  const start = Date.now();
  let lastErr;
  while (Date.now() - start < timeout) {
    try {
      const v = fn();
      if (v) return v;
    } catch (e) {
      lastErr = e;
    }
    await sleep(interval);
  }
  throw new Error(`waitFor timeout: ${label || ""} ${lastErr ? lastErr.stack : ""}`);
}

(async () => {
  const html = fs.readFileSync(path.join(REPO_ROOT, "app", "templates", "index.html"), "utf8");
  const appJs = fs.readFileSync(path.join(REPO_ROOT, "app", "static", "app.js"), "utf8");
  const vc = new VirtualConsole();
  vc.on("jsdomError", (e) => pageErrors.push("jsdomError: " + (e.detail?.stack || e.message || e)));

  const dom = new JSDOM(html, {
    url: `${BASE}/`,
    runScripts: "outside-only",
    pretendToBeVisual: true,
    virtualConsole: vc,
    beforeParse(window) {
      const nodeFetch = globalThis.fetch;
      window.fetch = (input, init) => {
        const url = typeof input === "string" ? input : input.url;
        const full = url.startsWith("http") ? url : BASE + url;
        return nodeFetch(full, init).then(async (r) => ({
          ok: r.ok,
          status: r.status,
          json: () => r.json(),
          text: () => r.text(),
        }));
      };
      window.Element.prototype.scrollIntoView = function () {};
      window.addEventListener("error", (e) => pageErrors.push("error: " + e.message));
      window.addEventListener("unhandledrejection", (e) =>
        pageErrors.push("unhandledrejection: " + (e.reason?.stack || e.reason)));
    },
  });
  const { window } = dom;
  const doc = window.document;

  window.eval(appJs);
  if (doc.readyState !== "loading") {
    doc.dispatchEvent(new window.Event("DOMContentLoaded", { bubbles: true }));
  }

  try {
    await waitFor(() => doc.querySelectorAll("#preview-grid .preview-card").length === 12,
      { label: "12 preview cards", timeout: 20000 });
  } catch (e) {
    console.log("DEBUG trial-status:", doc.getElementById("trial-status")?.textContent);
    console.log("DEBUG slot cards:", doc.querySelectorAll("#slot-list .slot-card").length,
      "text cards:", doc.querySelectorAll("#text-list .text-card").length);
    console.log("PAGE ERRORS:\n" + pageErrors.join("\n"));
    process.exit(2);
  }

  check("页面渲染 8 个色号卡", doc.querySelectorAll("#slot-list .slot-card").length === 8);
  check("页面渲染 12 个文字位置卡", doc.querySelectorAll("#text-list .text-card").length === 12);
  check("结果区渲染 12 张预览卡", doc.querySelectorAll("#preview-grid .preview-card").length === 12);
  check("拟改色号条目 = 2", doc.querySelectorAll("#changed-list .changed-item").length === 2);
  check("采用按钮初始可用（新鲜试配）", doc.getElementById("adopt-btn").disabled === false);
  check("成功横幅显示最少改动 2", doc.getElementById("result-banner").textContent.includes("最少只需改动 2 个色号"));

  const cards = Array.from(doc.querySelectorAll("#preview-grid .preview-card"));
  const t3 = cards.find((c) => c.querySelector(".pv-label")?.textContent.trim() === "提示卡标题");
  check("t3 方案比值显示 6.94", t3?.querySelector(".pv-ratio")?.textContent.trim() === "6.94",
    t3?.querySelector(".pv-ratio")?.textContent);
  check("t3 徽标为达标", t3?.querySelector(".pv-badge")?.textContent.trim() === "达标");
  check("t3 展示当前基线 3.30 对比", t3?.querySelector(".pv-baseline")?.textContent.includes("3.30"));

  const liveT3 = doc.querySelector('[data-live="t3"]');
  check("t3 实时联动预览显示比值", /实时比值/.test(liveT3?.querySelector(".lp-meta")?.textContent || ""));

  const s3Hex = doc.querySelector('input[data-kind="current-hex"][data-slot-id="s3"]');
  s3Hex.value = "#c9a87a";
  s3Hex.dispatchEvent(new window.Event("input", { bubbles: true }));
  await sleep(50);
  check("修改后出现“结果已过期”提示", !doc.getElementById("stale-note").classList.contains("hidden"));
  check("修改后采用按钮被禁用（须重新试配）", doc.getElementById("adopt-btn").disabled === true);

  doc.getElementById("solve-btn").click();
  await waitFor(() => doc.getElementById("stale-note").classList.contains("hidden")
    && doc.getElementById("adopt-btn").disabled === false
    && doc.getElementById("trial-status").textContent.includes("试配完成"),
    { label: "re-solve fresh", timeout: 20000 });
  check("重新试配后采用按钮恢复可用", doc.getElementById("adopt-btn").disabled === false);
  const changedFrom = doc.querySelector("#changed-list .changed-item .hex-from")?.textContent.trim();
  check("新试配改动基线反映刚编辑的 #c9a87a", changedFrom === "#c9a87a", changedFrom);

  const adoptBtn = doc.getElementById("adopt-btn");
  adoptBtn.click();
  await sleep(50);
  check("首次点击进入武装确认态", adoptBtn.classList.contains("armed")
    && adoptBtn.textContent.includes("再点一次"));
  adoptBtn.click();
  await waitFor(() => adoptBtn.textContent.includes("已采用"), { timeout: 15000, label: "adopt done" });
  check("二次点击后按钮变为“已采用 ✓”", adoptBtn.textContent.includes("已采用"));
  check("顶栏出现已采用徽标", !doc.getElementById("adopted-badge").classList.contains("hidden"));
  const s3After = doc.querySelector('input[data-kind="current-hex"][data-slot-id="s3"]')?.value;
  check("采用后表单 s3 当前色刷新为 #6e4a1f", s3After === "#6e4a1f", s3After);

  const state = await (await fetch(`${BASE}/api/state`)).json();
  const s3Server = state.slots.find((s) => s.id === "s3");
  check("服务端 state 中 s3 已落盘 #6e4a1f", s3Server.current === "#6e4a1f", s3Server.current);

  const failed = results.filter((r) => !r.ok);
  console.log("-".repeat(60));
  console.log(`DOM 冒烟：${results.length - failed.length}/${results.length} 项通过`);
  if (pageErrors.length) console.log("PAGE ERRORS:\n" + pageErrors.join("\n"));
  dom.window.close();
  process.exit(failed.length ? 1 : 0);
})().catch((e) => {
  console.error("HARNESS ERROR:", e);
  process.exit(2);
});
