#!/usr/bin/env node
/*
 * 换色交接入口 DOM 冒烟脚本（可选自测，需要 jsdom）。
 *
 * 前置：
 *   1. 启动服务：docker compose up --build  或  python run.py
 *   2. 服务端已通过试配台完成一次「确认采用」（脚本也会自动走一遍 adopt）
 *   3. 在独立目录安装 jsdom：npm init -y && npm install jsdom
 *   4. NODE_PATH=/path/to/node_modules node scripts/handoff_smoke.js
 *
 * 该脚本连接真实 HTTP 服务，覆盖：未采用提示 → 解析变量 → 配对选择 →
 * 生成替换稿 → 跨中间变量改写 → 错误（重名/缺失/循环）不生成。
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

const CROSS_CSS = `:root {
  --q: #abcdef;
  --z: var(--q);
  --b: var(--z);
  --accent: #a07e52;
  --accent-soft: var(--accent);
  --line: var(--accent-soft);
  --radius: 14px;
}`;

async function resetAndAdopt() {
  await fetch(`${BASE}/api/reset`, { method: "POST" });
  const state = await (await fetch(`${BASE}/api/state`)).json();
  const solved = await (
    await fetch(`${BASE}/api/solve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slots: state.slots, texts: state.texts }),
    })
  ).json();
  const adopted = await (
    await fetch(`${BASE}/api/adopt`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: solved.token }),
    })
  ).json();
  return adopted;
}

async function makePage() {
  const html = fs.readFileSync(path.join(REPO_ROOT, "app", "templates", "handoff.html"), "utf8");
  const js = fs.readFileSync(path.join(REPO_ROOT, "app", "static", "handoff.js"), "utf8");
  const vc = new VirtualConsole();
  vc.on("jsdomError", (e) => pageErrors.push("jsdomError: " + (e.detail?.stack || e.message || e)));
  const dom = new JSDOM(html, {
    url: `${BASE}/handoff`,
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
  window.eval(js);
  if (window.document.readyState !== "loading") {
    window.document.dispatchEvent(new window.Event("DOMContentLoaded", { bubbles: true }));
  }
  return { dom, window, doc: window.document };
}

function setSelect(window, doc, variable, slotId) {
  const select = doc.querySelector(`select[data-pair-variable="${variable}"]`);
  select.value = slotId;
  select.dispatchEvent(new window.Event("change", { bubbles: true }));
}

(async () => {
  // --- 1) 未采用时：明确提示先采用，禁用生成 ---
  await fetch(`${BASE}/api/reset`, { method: "POST" });
  {
    const { dom, doc } = await makePage();
    await waitFor(() => doc.getElementById("handoff-status").textContent.includes("尚未采用"), {
      label: "not adopted status",
    });
    check("未采用时提示先采用", doc.getElementById("handoff-status").textContent.includes("先回到"));
    check("未采用时生成按钮禁用", doc.getElementById("build-btn").disabled === true);
    dom.window.close();
  }

  // --- 2) 采用后：解析 → 配对 → 生成 ---
  const adopted = await resetAndAdopt();
  check("准备：服务端已采用", !!adopted.adopted_at, adopted.adopted_at);
  {
    const { dom, window, doc } = await makePage();
    await waitFor(() => !doc.getElementById("build-btn").disabled
      && doc.querySelectorAll("#adopted-list .adopted-item").length === 8,
      { label: "adopted loaded" });
    check("采用后顶栏徽标出现", !doc.getElementById("handoff-adopted-badge").classList.contains("hidden"));
    check("采用色列表渲染 8 个", doc.querySelectorAll("#adopted-list .adopted-item").length === 8);

    doc.getElementById("palette-input").value = CROSS_CSS;
    doc.getElementById("parse-btn").click();
    await waitFor(() => doc.querySelectorAll("#variable-list .variable-row").length === 7, {
      label: "7 variables",
    });
    check("解析出 7 个变量", doc.querySelectorAll("#variable-list .variable-row").length === 7);
    check("无关声明 --radius 标为其他", doc.querySelector('[data-variable="--radius"]').classList.contains("is-other"));

    setSelect(window, doc, "--z", "s3");
    setSelect(window, doc, "--accent", "s3");
    doc.getElementById("build-btn").click();
    await waitFor(() => !doc.getElementById("result-panel").classList.contains("hidden"), {
      label: "draft rendered",
    });

    const draft = doc.getElementById("draft-output").textContent;
    check("配对变量固定为采用色 #6e4a1f", draft.includes("--z: #6e4a1f;") && draft.includes("--accent: #6e4a1f;"));
    check("跨过已配对中间变量改写为 var(--q)", draft.includes("--b: var(--q);"), draft.match(/--b:[^\n]*/)?.[0]);
    check("链上其余变量固定为原色", draft.includes("--accent-soft: #a07e52;"));
    check("无关声明原样保留", draft.includes("--radius: 14px;"));
    check("改动清单包含 alias 与 pin",
      !!doc.querySelector('#change-list .change-item[data-action="alias"]') &&
      !!doc.querySelector('#change-list .change-item[data-action="pin"]'));
    check("配对与采用色区渲染 2 条", doc.querySelectorAll("#pair-list .pair-item").length === 2);

    // --- 3) 错误：重名 / 缺失 / 循环都不给替换稿 ---
    const cases = [
      [":root{--a:#111;--a:#222;}", "重名"],
      [":root{--a:var(--nope);}", "引用缺失"],
      [":root{--a:var(--b);--b:var(--a);}", "循环"],
    ];
    for (const [css, label] of cases) {
      doc.getElementById("palette-input").value = css;
      doc.getElementById("build-btn").click();
      await waitFor(() => !doc.getElementById("handoff-error").classList.contains("hidden"), {
        label: `error ${label}`,
      });
      const text = doc.getElementById("handoff-error").textContent;
      check(`${label}：不生成替换稿并列出变量`, doc.getElementById("result-panel").classList.contains("hidden") &&
        (text.includes("--a") || text.includes("--b")), text.split("\n")[0]);
    }

    if (pageErrors.length) console.log("PAGE ERRORS:\n" + pageErrors.join("\n"));
    check("页面无脚本错误", pageErrors.length === 0, pageErrors.join(" | "));
    dom.window.close();
  }

  const failed = results.filter((r) => !r.ok);
  console.log("-".repeat(60));
  console.log(`换色交接 DOM 冒烟：${results.length - failed.length}/${results.length} 项通过`);
  process.exit(failed.length ? 1 : 0);
})().catch((e) => {
  console.error("HARNESS ERROR:", e);
  process.exit(2);
});
