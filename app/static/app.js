/* 展馆配色试配台前端逻辑（原生 JS，无外部依赖） */
"use strict";

const MAX_SLOTS = 8;
const MAX_ALTS = 3;
const MAX_TEXTS = 12;

const state = {
  config: { slots: [], texts: [] },
  lastResult: null, // 最近一次成功试配的服务端响应（含一次性 token）
  dirty: false, // 配置在试配后是否被修改
  adoptArmed: false,
  armTimer: null,
  solving: false,
};

/* ---------------- 小工具 ---------------- */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

/* 选择器转义：现代浏览器有 CSS.escape，缺失时（如某些无头环境）用兜底实现 */
function cssEscape(value) {
  const s = String(value);
  if (typeof window !== "undefined" && window.CSS && typeof window.CSS.escape === "function") {
    return window.CSS.escape(s);
  }
  return s.replace(/[^A-Za-z0-9_-]/g, (ch) => `\\${ch}`);
}

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function uid(prefix) {
  return `${prefix}_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
}

function hexToRgb(hex) {
  const m = /^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.exec(String(hex ?? "").trim());
  if (!m) return null;
  let h = m[1];
  if (h.length === 3) h = h.split("").map((c) => c + c).join("");
  return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
}

function normalizeHex(hex) {
  const rgb = hexToRgb(hex);
  return rgb ? "#" + rgb.map((c) => c.toString(16).padStart(2, "0")).join("") : null;
}

function srgbLinear(c255) {
  const c = c255 / 255;
  return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
}

function relativeLuminance(rgb) {
  return (
    0.2126 * srgbLinear(rgb[0]) +
    0.7152 * srgbLinear(rgb[1]) +
    0.0722 * srgbLinear(rgb[2])
  );
}

function contrastRatio(rgbText, rgbBg) {
  const lt = relativeLuminance(rgbText);
  const lb = relativeLuminance(rgbBg);
  return (Math.max(lt, lb) + 0.05) / (Math.min(lt, lb) + 0.05);
}

function compositeSrgb(baseRgb, overlayRgb, alpha) {
  return [0, 1, 2].map((i) => alpha * overlayRgb[i] + (1 - alpha) * baseRgb[i]);
}

function rgbToHex(rgb) {
  return "#" + rgb
    .map((c) => Math.max(0, Math.min(255, Math.round(c))).toString(16).padStart(2, "0"))
    .join("");
}

let toastTimer = null;
function toast(message, kind = "info") {
  const el = $("#toast");
  el.textContent = message;
  el.className = `toast ${kind === "error" ? "error" : kind === "success" ? "success" : ""}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 3600);
}

/* ---------------- 数据访问 ---------------- */

function slotById(id) {
  return state.config.slots.find((s) => s.id === id) || null;
}

function usageOfSlot(slotId) {
  const refs = [];
  for (const t of state.config.texts) {
    if (t.text_slot === slotId) refs.push(`${t.label}·文字`);
    if (t.bg_slot === slotId) refs.push(`${t.label}·底色`);
    if (t.overlay_slot === slotId) refs.push(`${t.label}·蒙层`);
  }
  return refs;
}

async function fetchState() {
  const resp = await fetch("/api/state");
  if (!resp.ok) throw new Error(`读取状态失败 HTTP ${resp.status}`);
  return resp.json();
}

/* ---------------- 渲染：色号列表 ---------------- */

function renderSlots() {
  const list = $("#slot-list");
  $("#slot-count").textContent = `${state.config.slots.length} / ${MAX_SLOTS}`;
  const addBtn = $("#add-slot-btn");
  addBtn.disabled = state.config.slots.length >= MAX_SLOTS;
  addBtn.title = state.config.slots.length >= MAX_SLOTS ? `最多 ${MAX_SLOTS} 个色号` : "";

  list.innerHTML = state.config.slots
    .map((slot, si) => {
      const alts = slot.alternatives || [];
      const altRows = alts
        .map(
          (alt, ai) => `
        <div class="alt-row" data-alt-row="${ai}">
          <input type="color" class="color-picker" data-slot-id="${esc(slot.id)}"
                 data-kind="alt-picker" data-alt="${ai}" value="${esc(normalizeHex(alt) || "#000000")}"
                 aria-label="「${esc(slot.code)}」备选 ${ai + 1} 取色器">
          <input type="text" class="hex-input" data-slot-id="${esc(slot.id)}"
                 data-kind="alt-hex" data-alt="${ai}" value="${esc(alt)}" maxlength="7"
                 spellcheck="false" aria-label="「${esc(slot.code)}」备选 ${ai + 1} 色号">
          <button type="button" class="btn btn-mini alt-remove" data-action="remove-alt"
                  data-slot-id="${esc(slot.id)}" data-alt="${ai}" aria-label="删除备选 ${ai + 1}">删除</button>
        </div>`
        )
        .join("");
      return `
      <article class="slot-card" data-slot-card="${esc(slot.id)}">
        <div class="slot-head">
          <input type="text" class="slot-code" data-slot-id="${esc(slot.id)}" data-kind="code"
                 value="${esc(slot.code)}" maxlength="40" aria-label="色号名称">
          <button type="button" class="btn btn-mini slot-remove" data-action="remove-slot"
                  data-slot-id="${esc(slot.id)}">删除色号</button>
        </div>
        <div class="slot-usage" data-usage="${esc(slot.id)}"></div>
        <div class="slot-colors">
          <div class="color-field">
            <span class="color-field-label">当前 sRGB</span>
            <span class="color-input-wrap">
              <input type="color" class="color-picker" data-slot-id="${esc(slot.id)}"
                     data-kind="current-picker" value="${esc(normalizeHex(slot.current) || "#000000")}"
                     aria-label="「${esc(slot.code)}」当前颜色取色器">
              <input type="text" class="hex-input" data-slot-id="${esc(slot.id)}"
                     data-kind="current-hex" value="${esc(slot.current)}" maxlength="7"
                     spellcheck="false" aria-label="「${esc(slot.code)}」当前 sRGB 色号">
            </span>
          </div>
          <div class="alt-list">
            <span class="color-field-label">备选（至多 ${MAX_ALTS} 个，已填 ${alts.length}）</span>
            ${altRows}
            <button type="button" class="btn btn-mini add-alt" data-action="add-alt"
                    data-slot-id="${esc(slot.id)}" ${alts.length >= MAX_ALTS ? "disabled" : ""}>＋ 添加备选</button>
          </div>
        </div>
      </article>`;
    })
    .join("");

  updateUsageLabels();
}

function updateUsageLabels() {
  for (const slot of state.config.slots) {
    const el = $(`[data-usage="${cssEscape(slot.id)}"]`);
    if (!el) continue;
    const refs = usageOfSlot(slot.id);
    el.textContent = refs.length ? `联动引用：${refs.join("、")}` : "暂未被文字位置引用";
  }
}

/* ---------------- 渲染：文字位置列表 ---------------- */

function slotOptions(selectedId, { allowEmpty = false } = {}) {
  const opts = state.config.slots
    .map(
      (s) =>
        `<option value="${esc(s.id)}"${s.id === selectedId ? " selected" : ""}>${esc(s.code)}（${esc(normalizeHex(s.current) || s.current)}）</option>`
    )
    .join("");
  return (allowEmpty ? `<option value="">无蒙层</option>` : "") + opts;
}

function renderTexts() {
  const list = $("#text-list");
  $("#text-count").textContent = `${state.config.texts.length} / ${MAX_TEXTS}`;
  const addBtn = $("#add-text-btn");
  addBtn.disabled = state.config.texts.length >= MAX_TEXTS;
  addBtn.title = state.config.texts.length >= MAX_TEXTS ? `最多 ${MAX_TEXTS} 处` : "";

  list.innerHTML = state.config.texts
    .map((t) => {
      const pct = Math.round((Number(t.opacity) || 0) * 100);
      return `
      <article class="text-card" data-text-card="${esc(t.id)}">
        <div class="text-head">
          <input type="text" class="text-label" data-text-id="${esc(t.id)}" data-field="label"
                 value="${esc(t.label)}" maxlength="60" aria-label="文字位置名称">
          <button type="button" class="btn btn-mini text-remove" data-action="remove-text"
                  data-text-id="${esc(t.id)}">删除此处</button>
        </div>
        <div class="text-grid">
          <label class="field">
            <span class="field-label">文字色号</span>
            <select class="field-select" data-text-id="${esc(t.id)}" data-field="text_slot">
              ${slotOptions(t.text_slot)}
            </select>
          </label>
          <label class="field">
            <span class="field-label">底色号</span>
            <select class="field-select" data-text-id="${esc(t.id)}" data-field="bg_slot">
              ${slotOptions(t.bg_slot)}
            </select>
          </label>
          <label class="field">
            <span class="field-label">蒙层色号（可选一层）</span>
            <select class="field-select" data-text-id="${esc(t.id)}" data-field="overlay_slot">
              ${slotOptions(t.overlay_slot || "", { allowEmpty: true })}
            </select>
          </label>
          <label class="field">
            <span class="field-label">蒙层不透明度</span>
            <span class="opacity-wrap">
              <input type="range" min="0" max="100" step="1" value="${pct}"
                     data-text-id="${esc(t.id)}" data-field="opacity_pct"
                     aria-label="蒙层不透明度百分比">
              <output class="opacity-output" data-opacity-out="${esc(t.id)}">${pct}%</output>
            </span>
          </label>
          <label class="field">
            <span class="field-label">最低对比度（未取整判定）</span>
            <span class="ratio-wrap">
              <input type="number" class="num-input" min="1" max="21" step="0.1"
                     value="${esc(t.min_ratio)}" data-text-id="${esc(t.id)}" data-field="min_ratio"
                     aria-label="最低对比度">
              <span class="ratio-chips">
                <button type="button" class="chip" data-ratio="3" data-text-id="${esc(t.id)}">3.0</button>
                <button type="button" class="chip" data-ratio="4.5" data-text-id="${esc(t.id)}">4.5</button>
                <button type="button" class="chip" data-ratio="7" data-text-id="${esc(t.id)}">7.0</button>
              </span>
            </span>
          </label>
        </div>
        <div class="live-preview" data-live="${esc(t.id)}">
          <span class="lp-sample">${esc(t.label)} · Aa</span>
          <span class="lp-sub">博物馆展陈文字 ABCabc 0123</span>
          <span class="lp-meta" data-live-meta="${esc(t.id)}"></span>
        </div>
        <div class="text-error" data-text-error="${esc(t.id)}"></div>
      </article>`;
    })
    .join("");

  updateLivePreviews();
}

function renderAll() {
  renderSlots();
  renderTexts();
}

/* 用表单中的“当前色”即时计算每处预览与比值，直观展示颜色联动 */
function updateLivePreviews() {
  updateUsageLabels();
  for (const t of state.config.texts) {
    const box = $(`[data-live="${cssEscape(t.id)}"]`);
    const meta = $(`[data-live-meta="${cssEscape(t.id)}"]`);
    if (!box || !meta) continue;
    const textSlot = slotById(t.text_slot);
    const bgSlot = slotById(t.bg_slot);
    const textRgb = textSlot ? hexToRgb(textSlot.current) : null;
    const baseRgb = bgSlot ? hexToRgb(bgSlot.current) : null;
    if (!textRgb || !baseRgb) {
      meta.textContent = "色号未填完整";
      box.style.background = "";
      box.style.color = "";
      continue;
    }
    let bgRgb = baseRgb;
    let compNote = "";
    if (t.overlay_slot) {
      const ovSlot = slotById(t.overlay_slot);
      const ovRgb = ovSlot ? hexToRgb(ovSlot.current) : null;
      if (ovRgb) {
        bgRgb = compositeSrgb(baseRgb, ovRgb, Number(t.opacity) || 0);
        compNote = `叠 ${ovSlot.code} ${Math.round((Number(t.opacity) || 0) * 100)}% `;
      }
    }
    const ratio = contrastRatio(textRgb, bgRgb);
    const pass = ratio >= Number(t.min_ratio);
    box.style.background = rgbToHex(bgRgb);
    box.style.color = normalizeHex(textSlot.current) || "#000";
    box.dataset.pass = pass ? "true" : "false";
    meta.innerHTML = `${compNote}实时比值 <strong>${ratio.toFixed(2)}</strong> / 要求 ≥ ${Number(t.min_ratio).toFixed(1)} ${
      pass ? "· 达标" : "· 未达标"
    }`;
    meta.style.color = pass ? "" : "inherit";
  }
}

/* ---------------- 脏检查与状态条 ---------------- */

function disarmAdopt() {
  state.adoptArmed = false;
  clearTimeout(state.armTimer);
  const btn = $("#adopt-btn");
  btn.classList.remove("armed");
  btn.textContent = "确认采用此配色";
  $("#adopt-hint").textContent = "";
}

function markDirty() {
  const hadResult = !!state.lastResult;
  state.dirty = true;
  disarmAdopt();
  const adoptBtn = $("#adopt-btn");
  if (state.lastResult) adoptBtn.disabled = true;
  $("#stale-note").classList.toggle("hidden", !hadResult);
  if (hadResult) {
    setTrialStatus(
      `<span style="color:var(--warn);font-weight:700">配置已修改，上次试配结果已过期。</span>
       请重新点击「开始试配」后再采用。`
    );
  }
}

function setTrialStatus(html) {
  $("#trial-status").innerHTML = html;
}

function setSolving(solving) {
  state.solving = solving;
  const btn = $("#solve-btn");
  btn.disabled = solving;
  btn.innerHTML = solving
    ? `<span class="spinner"></span>正在试配…`
    : `开始试配`;
}

function showFormError(message) {
  const box = $("#form-error");
  box.textContent = message;
  box.classList.remove("hidden");
}
function hideFormError() {
  $("#form-error").classList.add("hidden");
  $("#form-error").textContent = "";
  $$(".hex-input.invalid, .num-input.invalid, select.invalid").forEach((el) =>
    el.classList.remove("invalid")
  );
  $$(".slot-card.is-invalid, .text-card.is-invalid").forEach((el) =>
    el.classList.remove("is-invalid")
  );
}

/* ---------------- 客户端校验 ---------------- */

function buildPayload() {
  return {
    slots: state.config.slots.map((s) => ({
      id: s.id,
      code: s.code,
      current: normalizeHex(s.current) || s.current,
      alternatives: (s.alternatives || []).map((a) => normalizeHex(a) || a),
    })),
    texts: state.config.texts.map((t) => ({
      id: t.id,
      label: t.label,
      text_slot: t.text_slot,
      bg_slot: t.bg_slot,
      overlay_slot: t.overlay_slot || null,
      opacity: Number(t.opacity) || 0,
      min_ratio: Number(t.min_ratio),
    })),
  };
}

function validateClient() {
  const errors = [];
  hideFormError();
  if (state.config.slots.length < 1) errors.push("至少需要 1 个共享色号。");
  if (state.config.slots.length > MAX_SLOTS) errors.push(`共享色号最多 ${MAX_SLOTS} 个。`);

  for (const s of state.config.slots) {
    const card = $(`[data-slot-card="${cssEscape(s.id)}"]`);
    if (!hexToRgb(s.current)) {
      errors.push(`色号「${s.code || s.id}」的当前 sRGB 色号无效：${s.current || "（空）"}。`);
      card?.classList.add("is-invalid");
      $(`[data-kind="current-hex"][data-slot-id="${cssEscape(s.id)}"]`)?.classList.add("invalid");
    }
    (s.alternatives || []).forEach((alt, i) => {
      if (!hexToRgb(alt)) {
        errors.push(`色号「${s.code || s.id}」的第 ${i + 1} 个备选色号无效：${alt || "（空）"}。`);
        card?.classList.add("is-invalid");
        $(`[data-kind="alt-hex"][data-slot-id="${cssEscape(s.id)}"][data-alt="${i}"]`)?.classList.add("invalid");
      }
    });
  }

  if (state.config.texts.length > MAX_TEXTS) errors.push(`文字位置最多 ${MAX_TEXTS} 处。`);
  for (const t of state.config.texts) {
    const card = $(`[data-text-card="${cssEscape(t.id)}"]`);
    if (!slotById(t.text_slot) || !slotById(t.bg_slot)) {
      errors.push(`「${t.label || t.id}」引用了不存在的色号。`);
      card?.classList.add("is-invalid");
    }
    if (t.overlay_slot && !slotById(t.overlay_slot)) {
      errors.push(`「${t.label || t.id}」的蒙层色号不存在。`);
      card?.classList.add("is-invalid");
    }
    const mr = Number(t.min_ratio);
    if (!Number.isFinite(mr) || mr < 1 || mr > 21) {
      errors.push(`「${t.label || t.id}」的最低对比度须为 1–21 之间的数字。`);
      card?.classList.add("is-invalid");
      $(`[data-field="min_ratio"][data-text-id="${cssEscape(t.id)}"]`)?.classList.add("invalid");
    }
    const op = Number(t.opacity);
    if (!Number.isFinite(op) || op < 0 || op > 1) {
      errors.push(`「${t.label || t.id}」的蒙层不透明度须在 0–100% 之间。`);
    }
  }
  return errors;
}

/* ---------------- 试配请求与结果渲染 ---------------- */

async function runSolve(options = {}) {
  const { scroll = true } = options;
  const errors = validateClient();
  if (errors.length) {
    showFormError("请先修正以下问题：\n· " + errors.join("\n· "));
    setTrialStatus(`<span style="color:var(--bad);font-weight:700">配置校验未通过，请按提示修改。</span>`);
    return;
  }
  hideFormError();
  setSolving(true);
  setTrialStatus(`<span class="spinner"></span>正在枚举配色组合并按 WCAG 2.2 核算…`);
  try {
    const resp = await fetch("/api/solve", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildPayload()),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      showFormError(data.error || `试配请求失败（HTTP ${resp.status}）`);
      setTrialStatus(`<span style="color:var(--bad);font-weight:700">试配被服务端拒绝。</span>`);
      return;
    }
    state.lastResult = data;
    state.dirty = false;
    disarmAdopt();
    renderResult(data, scroll);
    if (data.feasible) {
      const baselinePass = data.baseline_items.filter((i) => i.pass).length;
      setTrialStatus(
        `试配完成：<strong style="color:var(--ok)">可行</strong>，最少改动 <strong>${data.min_changes}</strong> 个色号；` +
          `当前配置下 ${baselinePass}/${data.search.text_count} 处达标，` +
          `枚举 ${data.search.assignments_checked} 个组合，用时 ${data.search.elapsed_ms} ms。`
      );
    } else {
      setTrialStatus(
        `试配完成：<strong style="color:var(--bad)">无解</strong>（枚举 ${data.search.assignments_checked} 个组合，${data.search.elapsed_ms} ms）；当前用色未改动。`
      );
    }
  } catch (err) {
    showFormError(`无法连接试配服务：${err.message}`);
    setTrialStatus(`<span style="color:var(--bad);font-weight:700">网络错误，请确认 Flask 服务正在运行。</span>`);
  } finally {
    setSolving(false);
  }
}

function ratioBarHtml(item) {
  const pct = Math.min(100, (item.ratio / 21) * 100);
  const reqPct = Math.min(100, (item.min_ratio / 21) * 100);
  return `
    <div class="ratio-bar" aria-hidden="true">
      <i class="${item.pass ? "" : "fail"}" style="width:${pct.toFixed(2)}%"></i>
      <span class="req-mark" style="left:${reqPct.toFixed(2)}%"></span>
    </div>`;
}

function previewCardHtml(item, baseline) {
  let compare = "";
  if (baseline) {
    const delta = item.ratio - baseline.ratio;
    const cls = delta > 0.0001 ? "up" : delta < -0.0001 ? "down" : "";
    const sign = delta > 0.0001 ? "▲" : delta < -0.0001 ? "▼" : "＝";
    compare = `<span class="pv-baseline">当前 ${baseline.ratio_display}
      <span class="${cls}">${sign} ${Math.abs(delta).toFixed(2)}</span></span>`;
  }
  const comp = item.overlay_hex
    ? `底色 ${esc(item.base_hex)} ＋ 蒙层 ${esc(item.overlay_hex)} @ ${Math.round(item.opacity * 100)}% → 实际底色 ${esc(item.effective_bg_hex)}`
    : `底色 ${esc(item.base_hex)} → 实际底色 ${esc(item.effective_bg_hex)}`;
  return `
  <article class="preview-card">
    <div class="preview-stage" style="background:${item.effective_bg_hex};color:${item.text_hex}">
      <span class="pv-title">${esc(item.label)}</span>
      <span class="pv-body">Aa 博物馆展陈文字 ABCabc 0123</span>
    </div>
    <div class="preview-body-card">
      <div class="pv-row">
        <span class="pv-label">${esc(item.label)}</span>
        <span class="pv-badge ${item.pass ? "pass" : "fail"}">${item.pass ? "达标" : "不达标"}</span>
      </div>
      <div class="pv-ratio-line">
        <span class="pv-ratio ${item.pass ? "" : "fail"}" title="未取整比值：${item.ratio.toFixed(6)}">${item.ratio_display}</span>
        <span class="pv-req">要求 ≥ ${item.min_ratio.toFixed(1)}</span>
        ${compare}
      </div>
      ${ratioBarHtml(item)}
      <div class="pv-composition">${comp}</div>
    </div>
  </article>`;
}

function renderResult(res, scroll = true) {
  const section = $("#result-section");
  section.classList.remove("hidden");
  $("#stale-note").classList.add("hidden");
  if (scroll) section.scrollIntoView({ behavior: "smooth", block: "start" });

  const banner = $("#result-banner");
  const changedWrap = $("#changed-wrap");
  const changedList = $("#changed-list");
  const adoptBtn = $("#adopt-btn");
  const diagBox = $("#diag-box");

  if (res.feasible) {
    const n = res.min_changes;
    banner.className = "banner banner-success";
    banner.innerHTML = `
      <h3>✔ 找到可行配色：全部 ${res.search.text_count} 处文字达标，最少只需改动 ${n} 个色号</h3>
      <div>同一色号在所有引用处已联动替换；下方卡片展示方案中的实际底色叠色与 WCAG 2.2 比值。</div>
      <div class="banner-stats">
        <span>改动色号：<code>${n}</code> 个</span>
        <span>枚举组合：<code>${res.search.assignments_checked}</code></span>
        <span>求解耗时：<code>${res.search.elapsed_ms} ms</code></span>
      </div>`;

    changedWrap.classList.remove("hidden");
    if (res.changed.length === 0) {
      changedList.innerHTML = `<p class="panel-hint" style="margin:0">当前色号组合已让所有文字达标，无需改动；仍可确认采用以记录本次试配。</p>`;
    } else {
      changedList.innerHTML = res.changed
        .map(
          (c) => `
        <div class="changed-item">
          <span class="changed-code">${esc(c.code)}</span>
          <span class="swatch" style="background:${c.from}" title="当前 ${esc(c.from)}"></span>
          <span class="hex-stack"><span class="hex-from">${esc(c.from)}</span></span>
          <span class="change-arrow">→</span>
          <span class="swatch" style="background:${c.to}" title="拟采用 ${esc(c.to)}"></span>
          <span class="hex-stack"><span class="hex-to">${esc(c.to)}</span></span>
        </div>`
        )
        .join("");
    }
    adoptBtn.disabled = false;
    adoptBtn.textContent = n === 0 ? "确认采用当前配色" : "确认采用此配色";
    $("#adopt-hint").textContent = "采用后将更新服务端保存的当前用色；修改任意配置后需重新试配。";

    const baselineById = new Map(res.baseline_items.map((i) => [i.id, i]));
    $("#preview-grid").innerHTML = res.items
      .map((item) => previewCardHtml(item, baselineById.get(item.id)))
      .join("");

    // 诊断区：可行时仅展示“当前未达标但被修复”的提示信息
    const fixed = res.baseline_items.filter((b) => !b.pass);
    if (fixed.length) {
      diagBox.classList.remove("hidden");
      diagBox.className = "diag-box";
      diagBox.innerHTML = `
        <h4>本次方案修复了 ${fixed.length} 处当前不达标的文字</h4>
        <ul>${fixed
          .map(
            (b) =>
              `<li>「${esc(b.label)}」当前比值 <code>${b.ratio_display}</code>（要求 ≥ ${b.min_ratio.toFixed(1)}）→ 方案 <code>${res.items.find((i) => i.id === b.id).ratio_display}</code></li>`
          )
          .join("")}</ul>`;
    } else {
      diagBox.classList.add("hidden");
      diagBox.innerHTML = "";
    }
  } else {
    banner.className = "banner banner-error";
    const hard = res.diagnostics.hard_impossible || [];
    let detail = "";
    if (hard.length) {
      detail = `
        <p style="margin:8px 0 0">以下位置即使把该位置涉及的色号在全部候选中逐一尝试，也无法达到所填最低对比度：</p>
        <ul>${hard
          .map(
            (d) =>
              `<li>「${esc(d.label)}」要求 ≥ <code>${d.min_ratio.toFixed(1)}</code>，候选内最高仅 <code>${d.max_ratio_display}</code></li>`
          )
          .join("")}</ul>
        <p style="margin:8px 0 0">请为相关色号补充对比度更强的备选（更深的文字色 / 更浅的底色），或适当下调最低对比度后重新试配。</p>`;
    } else if (res.diagnostics.coupling_conflict) {
      detail = `
        <p style="margin:8px 0 0">每处文字单独看都存在达标候选，但它们共用同一批色号、彼此牵制，无法在同一组配色下同时满足。</p>
        <p style="margin:8px 0 0">请为被多方共用的色号增加更多备选，或放宽其中一处的对比度要求后重新试配。</p>`;
    }
    banner.innerHTML = `
      <h3>✖ 无解：给定备选与检查条件下不存在全部达标的配色</h3>
      <div>已枚举全部 ${res.search.assignments_checked} 个色号组合；<strong>当前用色保持不变</strong>，不会写入任何修改。下方为当前用色的各处实际比值。</div>
      ${detail}`;

    changedWrap.classList.add("hidden");
    adoptBtn.disabled = true;
    disarmAdopt();
    $("#preview-grid").innerHTML = res.baseline_items
      .map((item) => previewCardHtml(item, null))
      .join("");

    diagBox.classList.remove("hidden");
    diagBox.className = "diag-box";
    const near = (res.best_effort_items || [])
      .filter((i) => !i.pass)
      .map((i) => `<li>「${esc(i.label)}」最接近组合下比值 <code>${i.ratio_display}</code> / 要求 ≥ ${i.min_ratio.toFixed(1)}</li>`)
      .join("");
    diagBox.innerHTML = `<h4>处理建议</h4><ul>${
      near || "<li>请调整备选色号或对比度条件。</li>"
    }</ul>`;
  }
}

/* ---------------- 采用 ---------------- */

async function adoptTrial() {
  if (!state.lastResult || !state.lastResult.token || state.dirty) {
    toast("请先重新试配，再采用最新结果。", "error");
    return;
  }
  if (!state.adoptArmed) {
    state.adoptArmed = true;
    const btn = $("#adopt-btn");
    btn.classList.add("armed");
    btn.textContent = "再点一次确认采用";
    $("#adopt-hint").textContent = "将写入服务端当前用色；5 秒内再次点击完成确认。";
    state.armTimer = setTimeout(disarmAdopt, 5000);
    return;
  }

  clearTimeout(state.armTimer);
  disarmAdopt();
  const btn = $("#adopt-btn");
  btn.disabled = true;
  btn.textContent = "采用中…";
  try {
    const resp = await fetch("/api/adopt", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: state.lastResult.token }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      toast(data.error || "采用失败", "error");
      btn.disabled = false;
      btn.textContent = "确认采用此配色";
      return;
    }

    state.config = { slots: data.state.slots, texts: data.state.texts };
    state.lastResult = null;
    state.dirty = false;
    renderAll();
    renderAdoptedBanner(data);
    showAdoptedBadge(data.adopted_at, data.changes);
    toast(`已采用新配色：更新 ${data.changes.length} 个色号，当前用色已保存。`, "success");
  } catch (err) {
    toast(`网络错误：${err.message}`, "error");
    btn.disabled = false;
    btn.textContent = "确认采用此配色";
  }
}

function renderAdoptedBanner(data) {
  const banner = $("#result-banner");
  banner.className = "banner banner-success";
  const list = (data.changes || [])
    .map((c) => `${esc(c.code)} <code>${esc(c.from)}→${esc(c.to)}</code>`)
    .join("；");
  banner.innerHTML = `
    <h3>✔ 已确认采用（${esc(data.adopted_at)}）</h3>
    <div>服务端当前用色已更新${data.changes.length ? `：${list}` : "（无颜色变化）"}。表单中的“当前 sRGB”已刷新为采用值；再次修改配置后需重新试配。</div>`;
  $("#changed-wrap").classList.add("hidden");
  const adoptBtn = $("#adopt-btn");
  adoptBtn.disabled = true;
  adoptBtn.textContent = "已采用 ✓";
  $("#adopt-hint").textContent = "";
  $("#stale-note").classList.add("hidden");
}

function showAdoptedBadge(at, changes) {
  const badge = $("#adopted-badge");
  badge.classList.remove("hidden");
  badge.textContent = `当前用色已于 ${at} 采用${changes && changes.length ? ` · ${changes.length} 个色号` : ""}`;
}

/* ---------------- 重置 ---------------- */

async function resetExample() {
  if (!window.confirm("恢复内置展馆示例配置？当前已采用的配色与全部修改将被重置。")) return;
  try {
    const resp = await fetch("/api/reset", { method: "POST" });
    const data = await resp.json();
    if (!resp.ok || !data.ok) throw new Error(data.error || "重置失败");
    state.config = { slots: data.slots, texts: data.texts };
    state.lastResult = null;
    state.dirty = false;
    $("#adopted-badge").classList.add("hidden");
    $("#result-section").classList.add("hidden");
    renderAll();
    toast("已恢复示例配置，正在重新试配…", "success");
    await runSolve();
  } catch (err) {
    toast(`重置失败：${err.message}`, "error");
  }
}

/* ---------------- 事件绑定 ---------------- */

function bindEvents() {
  $("#solve-btn").addEventListener("click", runSolve);
  $("#adopt-btn").addEventListener("click", adoptTrial);
  $("#reset-btn").addEventListener("click", resetExample);

  $("#add-slot-btn").addEventListener("click", () => {
    if (state.config.slots.length >= MAX_SLOTS) return;
    const n = state.config.slots.length + 1;
    state.config.slots.push({
      id: uid("s"),
      code: `新色号 ${n}`,
      current: "#33415c",
      alternatives: [],
    });
    renderSlots();
    renderTexts(); // 新色号要出现在文字下拉中
    markDirty();
  });

  $("#add-text-btn").addEventListener("click", () => {
    if (state.config.texts.length >= MAX_TEXTS) return;
    const first = state.config.slots[0]?.id;
    const second = state.config.slots[1]?.id || first;
    state.config.texts.push({
      id: uid("t"),
      label: `文字位置 ${state.config.texts.length + 1}`,
      text_slot: first,
      bg_slot: second,
      overlay_slot: null,
      opacity: 0.4,
      min_ratio: 4.5,
    });
    renderTexts();
    updateUsageLabels();
    markDirty();
  });

  /* 色号列表事件委托 */
  $("#slot-list").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-action]");
    if (!btn) return;
    const action = btn.dataset.action;
    const sid = btn.dataset.slotId;
    const slot = slotById(sid);
    if (!slot) return;

    if (action === "remove-slot") {
      const refs = usageOfSlot(sid);
      if (refs.length) {
        toast(`色号「${slot.code}」仍被 ${refs.length} 处引用（${refs.join("、")}），请先改派这些文字。`, "error");
        return;
      }
      state.config.slots = state.config.slots.filter((s) => s.id !== sid);
      renderSlots();
      renderTexts();
      markDirty();
    } else if (action === "add-alt") {
      if ((slot.alternatives || []).length >= MAX_ALTS) return;
      slot.alternatives = slot.alternatives || [];
      slot.alternatives.push("#9aa0aa");
      renderSlots();
      markDirty();
    } else if (action === "remove-alt") {
      const ai = Number(btn.dataset.alt);
      slot.alternatives.splice(ai, 1);
      renderSlots();
      markDirty();
    }
  });

  $("#slot-list").addEventListener("input", (e) => {
    const el = e.target.closest("input[data-kind]");
    if (!el) return;
    const slot = slotById(el.dataset.slotId);
    if (!slot) return;
    const kind = el.dataset.kind;

    if (kind === "code") {
      slot.code = el.value;
      updateUsageLabels();
      markDirty();
      return;
    }
    if (kind === "current-picker") {
      slot.current = el.value;
      const hex = $(`[data-kind="current-hex"][data-slot-id="${cssEscape(slot.id)}"]`);
      if (hex) hex.value = el.value;
      el.classList.remove("invalid");
    } else if (kind === "current-hex") {
      slot.current = el.value;
      const rgb = hexToRgb(el.value);
      const picker = $(`[data-kind="current-picker"][data-slot-id="${cssEscape(slot.id)}"]`);
      if (rgb && picker) picker.value = normalizeHex(el.value);
      el.classList.toggle("invalid", !rgb);
    } else if (kind === "alt-picker") {
      const ai = Number(el.dataset.alt);
      slot.alternatives[ai] = el.value;
      const hex = $(`[data-kind="alt-hex"][data-slot-id="${cssEscape(slot.id)}"][data-alt="${ai}"]`);
      if (hex) hex.value = el.value;
      el.classList.remove("invalid");
    } else if (kind === "alt-hex") {
      const ai = Number(el.dataset.alt);
      slot.alternatives[ai] = el.value;
      const rgb = hexToRgb(el.value);
      const picker = $(`[data-kind="alt-picker"][data-slot-id="${cssEscape(slot.id)}"][data-alt="${ai}"]`);
      if (rgb && picker) picker.value = normalizeHex(el.value);
      el.classList.toggle("invalid", !rgb);
    }
    updateLivePreviews();
    markDirty();
  });

  /* 文字列表事件委托 */
  $("#text-list").addEventListener("click", (e) => {
    const chip = e.target.closest(".chip[data-ratio]");
    if (chip) {
      const tid = chip.dataset.textId;
      const t = state.config.texts.find((x) => x.id === tid);
      if (!t) return;
      t.min_ratio = Number(chip.dataset.ratio);
      const num = $(`input[data-field="min_ratio"][data-text-id="${cssEscape(tid)}"]`);
      if (num) num.value = t.min_ratio;
      updateLivePreviews();
      markDirty();
      return;
    }
    const btn = e.target.closest("[data-action='remove-text']");
    if (btn) {
      const tid = btn.dataset.textId;
      state.config.texts = state.config.texts.filter((t) => t.id !== tid);
      renderTexts();
      renderSlots();
      markDirty();
    }
  });

  $("#text-list").addEventListener("input", (e) => {
    const el = e.target.closest("[data-field]");
    if (!el) return;
    const tid = el.dataset.textId;
    const t = state.config.texts.find((x) => x.id === tid);
    if (!t) return;
    const field = el.dataset.field;

    if (field === "label") {
      t.label = el.value;
      const sample = $(`[data-live="${cssEscape(tid)}"] .lp-sample`);
      if (sample) sample.textContent = `${el.value || "文字位置"} · Aa`;
    } else if (field === "opacity_pct") {
      t.opacity = Number(el.value) / 100;
      const out = $(`[data-opacity-out="${cssEscape(tid)}"]`);
      if (out) out.textContent = `${el.value}%`;
    } else if (field === "min_ratio") {
      t.min_ratio = el.value === "" ? NaN : Number(el.value);
      el.classList.toggle("invalid", !Number.isFinite(t.min_ratio) || t.min_ratio < 1 || t.min_ratio > 21);
    }
    updateLivePreviews();
    markDirty();
  });

  $("#text-list").addEventListener("change", (e) => {
    const el = e.target.closest("select[data-field]");
    if (!el) return;
    const t = state.config.texts.find((x) => x.id === el.dataset.textId);
    if (!t) return;
    const field = el.dataset.field;
    if (field === "text_slot" || field === "bg_slot" || field === "overlay_slot") {
      t[field] = el.value || null;
      updateLivePreviews();
      updateUsageLabels();
      markDirty();
    }
  });
}

/* ---------------- 初始化 ---------------- */

let initStarted = false;
async function init() {
  if (initStarted) return; // 防止 DOMContentLoaded 与手动触发重复初始化
  initStarted = true;
  bindEvents();
  try {
    const data = await fetchState();
    state.config = { slots: data.slots || [], texts: data.texts || [] };
    if (data.adopted_at) {
      const lastChange = data.history && data.history.length ? data.history[data.history.length - 1].changes : [];
      showAdoptedBadge(data.adopted_at, lastChange || []);
    }
    renderAll();
    await runSolve({ scroll: false }); // 打开页面即按当前配置试配，直接展示预览与最少改动方案
  } catch (err) {
    setTrialStatus(`<span style="color:var(--bad);font-weight:700">加载配置失败：${esc(err.message)}</span>`);
    showFormError("无法读取服务端配置，请确认 Flask 服务已启动（docker compose up --build 或 python run.py）。");
  }
}

document.addEventListener("DOMContentLoaded", init);
