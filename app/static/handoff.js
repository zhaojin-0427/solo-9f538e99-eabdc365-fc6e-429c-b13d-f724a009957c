/* 换色交接入口前端逻辑（原生 JS，无外部依赖） */
"use strict";

const handoff = {
  adopted: false,
  slots: [],
  variables: [],
  paletteIssues: [],
  pairs: new Map(), // 变量名 -> slot_id
  draft: null,
};

const $ = (sel, root = document) => root.querySelector(sel);

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

let toastTimer = null;
function toast(message, kind = "info") {
  const el = $("#toast");
  el.textContent = message;
  el.className = `toast ${kind === "error" ? "error" : kind === "success" ? "success" : ""}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 3600);
}

function setStatus(html) {
  $("#handoff-status").innerHTML = html;
}

function clearError() {
  const box = $("#handoff-error");
  box.classList.add("hidden");
  box.textContent = "";
}

/* 错误对象 → 可读文本；issues 逐项列出涉及的变量 */
function renderError(data, fallback) {
  const issues = Array.isArray(data && data.issues) ? data.issues : [];
  const lines = [data && data.error ? data.error : fallback];
  for (const item of issues) {
    const vars = Array.isArray(item.variables) && item.variables.length
      ? `（${item.variables.filter(Boolean).join("、")}）`
      : "";
    lines.push(`· ${item.message}${vars}`);
  }
  const box = $("#handoff-error");
  box.textContent = lines.join("\n");
  box.classList.remove("hidden");
}

async function postJson(url, payload) {
  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  let data;
  try {
    data = await resp.json();
  } catch {
    data = { ok: false, error: `服务端返回了非 JSON 响应（HTTP ${resp.status}）` };
  }
  return { ok: resp.ok && data.ok, data, status: resp.status };
}

/* ---------------- 读取已采用状态 ---------------- */

async function loadAdopted() {
  const resp = await fetch("/api/handoff/state");
  const data = await resp.json();
  if (!resp.ok || !data.ok) throw new Error(data.error || `HTTP ${resp.status}`);
  handoff.adopted = !!data.adopted;
  handoff.slots = Array.isArray(data.slots) ? data.slots : [];

  const panel = $("#adopted-panel");
  const badge = $("#handoff-adopted-badge");
  const buildBtn = $("#build-btn");
  if (!handoff.adopted) {
    panel.classList.add("hidden");
    badge.classList.add("hidden");
    buildBtn.disabled = true;
    buildBtn.title = "服务端尚未采用配色，请先回试配台采用";
    setStatus(
      `<span style="color:var(--warn);font-weight:700">服务端尚未采用配色。</span>
       请先回到 <a href="/">试配台</a> 完成一次「确认采用」，再生成换色替换稿。`
    );
    return;
  }

  buildBtn.disabled = false;
  buildBtn.title = "";
  panel.classList.remove("hidden");
  badge.classList.remove("hidden");
  badge.textContent = `配色已采用 · ${data.adopted_at}`;
  $("#adopted-when").textContent = `采用时间 ${data.adopted_at}`;
  $("#adopted-list").innerHTML = handoff.slots
    .map(
      (s) => `
      <div class="adopted-item">
        <span class="swatch" style="background:${esc(s.current)}" title="${esc(s.current)}"></span>
        <span class="adopted-code">${esc(s.code || s.id)}</span>
        <code>${esc(s.current)}</code>
        <span class="adopted-id">${esc(s.id)}</span>
      </div>`
    )
    .join("");
  setStatus("已读取服务端采用色，可粘贴配色表并解析。");
}

/* ---------------- 解析与变量表 ---------------- */

function slotOptions(selected) {
  const none = `<option value=""${selected ? "" : " selected"}>不配对（保持原色）</option>`;
  return (
    none +
    handoff.slots
      .map(
        (s) =>
          `<option value="${esc(s.id)}"${s.id === selected ? " selected" : ""}>${esc(s.code || s.id)}（${esc(s.current)}）</option>`
      )
      .join("")
  );
}

function leadOf(name) {
  const seen = new Set();
  const chain = [];
  let current = name;
  const byName = new Map(handoff.variables.map((v) => [v.name, v]));
  while (current) {
    if (seen.has(current)) {
      return { chain, final: null, cycle: true };
    }
    seen.add(current);
    chain.push(current);
    const v = byName.get(current);
    if (!v || v.kind !== "alias" || !v.target) {
      return { chain, final: v ? v.resolved_color : null, cycle: false };
    }
    current = v.target;
  }
  return { chain, final: null, cycle: false };
}

function renderVariables() {
  const panel = $("#palette-panel");
  panel.classList.remove("hidden");
  $("#palette-count").textContent = `${handoff.variables.length} 个变量`;

  $("#variable-list").innerHTML = handoff.variables
    .map((v) => {
      const { chain, cycle } = leadOf(v.name);
      const kindLabel =
        v.kind === "color" ? "色值" : v.kind === "alias" ? "引用" : "其他";
      const pairable = v.kind === "color" || v.kind === "alias";
      const pairValue = handoff.pairs.get(v.name) || "";
      const chainNote =
        v.kind === "alias" && chain.length > 1
          ? `<span class="var-chain">原链：${esc(chain.join(" → "))}${cycle ? "（成环）" : ""} → ${esc(v.resolved_color || "（无法解析）")}</span>`
          : v.kind === "color"
            ? `<span class="var-chain">原色 ${esc(v.resolved_color || v.value)}</span>`
            : "";
      const warn =
        v.duplicate_count > 1
          ? `<span class="var-warn">重复声明 ${v.duplicate_count} 次</span>`
          : "";
      return `
      <div class="variable-row ${pairable ? "is-color" : "is-other"}" data-variable="${esc(v.name)}">
        <div class="var-name"><code>${esc(v.name)}</code>${warn}</div>
        <div class="var-value">
          <span class="var-kind">${kindLabel}</span>
          <code class="var-raw">${esc(v.value)}</code>
          ${chainNote}
        </div>
        <label class="var-pair">
          <span class="field-label">配对共享色号</span>
          <select data-pair-variable="${esc(v.name)}" ${pairable ? "" : "disabled"}>
            ${slotOptions(pairValue)}
          </select>
        </label>
      </div>`;
    })
    .join("");
}

function onPairChange(event) {
  const select = event.target.closest("select[data-pair-variable]");
  if (!select) return;
  const name = select.dataset.pairVariable;
  if (select.value) handoff.pairs.set(name, select.value);
  else handoff.pairs.delete(name);
  // 配对变化后旧替换稿失效
  handoff.draft = null;
  $("#result-panel").classList.add("hidden");
  setStatus(`配对已更新：${handoff.pairs.size} 个变量指定了共享色号。请点击「生成替换稿」。`);
}

async function parsePalette() {
  clearError();
  handoff.draft = null;
  $("#result-panel").classList.add("hidden");
  const css = $("#palette-input").value;
  if (!css.trim()) {
    renderError({ error: "请先粘贴站点 :root 配色表。" }, "请先粘贴配色表。");
    return;
  }
  setStatus("正在解析配色表…");
  try {
    const { ok, data } = await postJson("/api/handoff/parse", { css });
    if (!ok) {
      renderError(data, "配色表解析失败。");
      setStatus(`<span style="color:var(--bad);font-weight:700">配色表无法解析。</span>`);
      $("#palette-panel").classList.add("hidden");
      return;
    }
    handoff.variables = data.variables || [];
    handoff.paletteIssues = data.issues || [];
    // 清理已不存在的变量配对
    const names = new Set(handoff.variables.map((v) => v.name));
    for (const key of Array.from(handoff.pairs.keys())) {
      if (!names.has(key)) handoff.pairs.delete(key);
    }
    renderVariables();
    if (handoff.paletteIssues.length) {
      renderError(
        { error: "配色表存在问题，暂不生成替换稿。", issues: handoff.paletteIssues },
        "配色表存在问题。"
      );
      setStatus(
        `<span style="color:var(--bad);font-weight:700">发现 ${handoff.paletteIssues.length} 项问题，请先修正配色表。</span>`
      );
      return;
    }
    setStatus(
      `解析完成：${data.variable_count} 个变量、${data.declaration_count} 条声明；请选择配对后生成。`
    );
  } catch (err) {
    renderError({ error: `无法连接服务：${err.message}` }, "网络错误。");
  }
}

/* ---------------- 生成替换稿 ---------------- */

async function buildDraft() {
  clearError();
  const css = $("#palette-input").value;
  if (!css.trim()) {
    renderError({ error: "请先粘贴站点 :root 配色表。" }, "请先粘贴配色表。");
    return;
  }
  if (!handoff.variables.length) {
    await parsePalette();
    if (!handoff.variables.length) return;
  }
  const buildBtn = $("#build-btn");
  buildBtn.disabled = true;
  setStatus("正在按已采用配色生成替换稿…");
  try {
    const pairs = Array.from(handoff.pairs.entries()).map(([variable, slot_id]) => ({
      variable,
      slot_id,
    }));
    const { ok, data } = await postJson("/api/handoff/build", { css, pairs });
    if (!ok) {
      handoff.draft = null;
      $("#result-panel").classList.add("hidden");
      renderError(data, "生成失败。");
      const kind = data.code === "not_adopted" ? "warn" : "bad";
      setStatus(
        `<span style="color:var(--${kind});font-weight:700">暂不生成替换稿。</span>请按上方提示处理。`
      );
      if (data.code === "not_adopted") {
        $("#adopted-panel").classList.add("hidden");
        $("#build-btn").disabled = true;
      }
      return;
    }
    handoff.draft = data.draft;
    renderDraft(data);
    setStatus(
      `<span style="color:var(--ok);font-weight:700">已生成替换稿。</span>
       改动 ${data.changes.length} 处，其余 ${data.kept_count} 条声明原样保留。`
    );
  } catch (err) {
    renderError({ error: `无法连接服务：${err.message}` }, "网络错误。");
  } finally {
    buildBtn.disabled = !handoff.adopted;
  }
}

const ACTION_LABEL = {
  pair: "配对换色",
  alias: "改写为跟随未配对变量",
  pin: "固定为原色",
};

function renderDraft(data) {
  $("#result-panel").classList.remove("hidden");
  $("#draft-output").textContent = data.draft;

  const list = $("#change-list");
  if (!data.changes.length) {
    list.innerHTML = `<p class="panel-hint" style="margin:0">没有变量需要改动；替换稿与原文等价。</p>`;
  } else {
    list.innerHTML = data.changes
      .map(
        (c) => `
        <div class="change-item" data-action="${esc(c.action)}">
          <span class="change-var"><code>${esc(c.variable)}</code></span>
          <span class="change-badge">${esc(ACTION_LABEL[c.action] || c.action)}</span>
          <span class="change-from"><code>${esc(c.from)}</code></span>
          <span class="change-arrow">→</span>
          <span class="change-to"><code>${esc(c.to)}</code></span>
          <span class="change-reason">${esc(c.reason)}</span>
        </div>`
      )
      .join("");
  }
  $("#kept-note").textContent =
    `共 ${data.declaration_count} 条声明：改动 ${data.changes.length} 条，原样保留 ${data.kept_count} 条（含无关声明与未受影响的变量）。`;

  const pairs = Array.isArray(data.pairs) ? data.pairs : [];
  $("#pair-list").innerHTML = pairs.length
    ? pairs
        .map(
          (p) => `
        <div class="pair-item">
          <code>${esc(p.variable)}</code>
          <span class="pair-link">＝</span>
          <span class="pair-slot">${esc(p.slot_code)}</span>
          <span class="swatch" style="background:${esc(p.to)}" title="${esc(p.to)}"></span>
          <code>${esc(p.to)}</code>
          ${p.from ? `<span class="pair-from">原色 ${esc(p.from)}</span>` : ""}
        </div>`
        )
        .join("")
    : `<p class="panel-hint" style="margin:0">尚未配对任何变量；如需换色，请在上一步选择共享色号。</p>`;
  $("#result-panel").scrollIntoView({ behavior: "smooth", block: "start" });
}

async function copyDraft() {
  if (!handoff.draft) return;
  try {
    await navigator.clipboard.writeText(handoff.draft);
    toast("替换稿已复制到剪贴板。", "success");
  } catch {
    toast("复制失败，请手动选中替换稿复制。", "error");
  }
}

const EXAMPLE = `:root {
  --paper: #f4efe4;
  --ink: #20304f;
  --ink-soft: #46506a;
  --muted: var(--ink-soft);
  --accent: #a07e52;
  --accent-soft: var(--accent);
  --line: var(--paper);
  --radius: 14px;
  --shadow: 0 10px 30px rgba(34, 48, 74, 0.08);
  --font-sans: "PingFang SC", system-ui, sans-serif;
}`;

function loadExample() {
  $("#palette-input").value = EXAMPLE;
  handoff.pairs.clear();
  handoff.variables = [];
  handoff.draft = null;
  $("#palette-panel").classList.add("hidden");
  $("#result-panel").classList.add("hidden");
  clearError();
  setStatus("已填入示例片段；点击「解析配色表」查看变量。");
}

async function init() {
  $("#parse-btn").addEventListener("click", parsePalette);
  $("#build-btn").addEventListener("click", buildDraft);
  $("#copy-btn").addEventListener("click", copyDraft);
  $("#load-example-btn").addEventListener("click", loadExample);
  $("#variable-list").addEventListener("change", onPairChange);
  try {
    await loadAdopted();
  } catch (err) {
    renderError({ error: `读取服务端采用色失败：${err.message}` }, "读取失败。");
    setStatus(`<span style="color:var(--bad);font-weight:700">无法读取服务端状态。</span>`);
  }
}

document.addEventListener("DOMContentLoaded", init);
