# 展馆配色试配台（Flask + WCAG 2.2）

展馆网页换配色时，标题、提示卡等位置共用同一批色号；一个共享色号变淡，可能让多处原本清楚的文字同时不达标。本项目是一个 Flask 试配页：录入最多 **8 个共享色号**（每号含当前 sRGB 色 + 至多 3 个备选），为最多 **12 处文字**指定文字色号、底色号、可选的一层蒙层色号与不透明度、最低对比度；服务端先在 **sRGB 空间叠出实际底色**，再按 **WCAG 2.2** 计算对比度并用**未取整比值**判定，枚举所有候选组合，求出**全部达标且改动色号数最少**的配色；页面预览各处比值、列出拟改色号，可两步确认采用。备选或检查条件一旦修改，上次试配立即过期，必须重新试配才能采用；无解时给出原因并保留当前用色。

## 功能对照

| 需求 | 实现 |
| --- | --- |
| Flask 试配页 | `app/` 包：应用工厂 + 蓝图路由 + Jinja 模板 + 原生 JS/CSS，无前端构建依赖 |
| 最多 8 个共享色号，每号当前 sRGB + 至多 3 备选 | 前端限额按钮/计数；服务端 `app/config.py` 强校验（`MAX_SLOTS=8`、`MAX_ALTERNATIVES=3`） |
| 最多 12 处文字：文字色号/底色号/可选蒙层色号+不透明度/最低对比度 | 每张文字卡含 3 个色号下拉、透明度滑杆（0–100%）、对比度数字与 3.0/4.5/7.0 快捷阈值；服务端校验引用完整性与取值范围 |
| 先在 sRGB 中叠实际底色 | `app/color.py::composite_channels_srgb` 在 sRGB 编码通道做 `C=α·overlay+(1-α)·base`（浮点不取整），再做 WCAG 线性化 |
| 按 WCAG 2.2 算对比度、未取整比值判定 | 相对亮度 `0.2126R+0.7152G+0.0722B`（sRGB→线性 `≤0.04045 ? c/12.92 : ((c+0.055)/1.055)^2.4`），比值 `(Lhi+0.05)/(Llo+0.05)`；判定直接用浮点 `ratio >= min`，展示才保留两位 |
| 同一色号各处一起换 | 求解器对每个色号只赋一个值，所有引用处共用；页面“联动引用”标注与实时预览即时反映 |
| 所有文字达标且改动色号最少 | `app/solver.py` 按改动数 k=0..n 递增枚举（同 k 按色号下标组合、候选顺序确定），第一个可行解即最少改动最优解；无解时全量扫描并给最接近方案与诊断 |
| 网页预览各处并显示比值 | 结果区 12 张预览卡：真实文字色/实际底色舞台、大比值、达标徽标、阈值刻度条、叠色构成、相对当前比值的升降 |
| 列出拟改色号 | “拟改色号”列表：色号名 + 当前/拟用色块与 hex + 箭头 |
| 可确认采用 | 「确认采用」两段式点击（首次武装、5 秒内再次确认）；`POST /api/adopt` 一次性 token，服务端复核并重算后写入 `data/state.json` |
| 改过须重新试配才能采用 | 前端任何编辑置脏、禁用采用按钮并显示“结果已过期”；服务端只签发与当次配置绑定的一次性 token，采用时弹出即失效 |
| 无解提示并保留当前用色 | 无解返回 `feasible:false`、不签发 token；区分“某位置候选内物理不可达”与“共享色号耦合冲突”；不写状态，页面以当前用色预览 + 处理建议 |
| Docker Compose 启动 | `Dockerfile`（python:3.12-slim + gunicorn）与 `docker-compose.yml`（端口 8000、命名卷持久化、健康检查） |
| 换色交接入口 | `/handoff`：粘贴站点 `:root` 配色表 → 与**最近采用**的共享色号配对 → 生成可贴回站点的 CSS；未采用时提示先采用；重名/引用缺失/循环只报变量不给稿；无关声明照留并列出改动 |
| 自测联动与无解 | `tests/`（81 个 pytest 用例）、`scripts/selfcheck.py`（16 项端到端自检）、`scripts/dom_smoke.js`（jsdom 前端闭环 19 项）、`scripts/handoff_smoke.js`（换色交接 DOM 闭环 17 项） |

内置一个展馆示例（8 色号 / 12 处文字）：其中“共用铜色 `#a07e52`”同时用于提示卡标题（当前 3.30:1）与展签小标题（2.88:1），“次要文字灰 `#756e5f`”同时用于辅助说明（4.45:1，贴线不达标）与页脚（3.88:1）。试配给出的最少方案是**改 2 个色号**：共用铜色 → `#6e4a1f`（两处升到 6.94 / 6.06），次要文字灰 → `#575144`（两处升到 6.93 / 6.05），其余 8 处本就达标。

## 目录结构

```
/workspace
├── Dockerfile                 # 容器镜像（gunicorn app.wsgi:app）
├── docker-compose.yml         # Compose 服务：端口 8000 + 命名卷 + 健康检查
├── requirements.txt          # 运行依赖（已按实测版本固定）
├── requirements-dev.txt      # pytest
├── run.py                     # 本地直接启动：python run.py
├── pytest.ini
├── .dockerignore / .gitignore
├── data/.gitkeep              # 运行期 state.json 存放目录（git 忽略 state.json）
├── app/
│   ├── __init__.py            # create_app() 工厂
│   ├── wsgi.py                # Gunicorn 入口 app.wsgi:app
│   ├── color.py               # sRGB 解析/叠色/WCAG 2.2 亮度与比值
│   ├── config.py               # 限额、严格校验、规范化与配置指纹
│   ├── solver.py              # 索引化高速求解器（最少改动 + 诊断）
│   ├── store.py               # state.json 原子持久化
│   ├── trials.py              # 一次性试配 token 存储
│   ├── handoff.py             # 换色交接：:root 解析 / 配对 / 引用链改写 / 诊断
│   ├── seed.py                # 展馆示例配置
│   ├── routes.py              # /、/handoff、/api/state、/api/solve、/api/adopt、/api/reset、/api/health、/api/handoff/*
│   ├── templates/index.html   # 单页试配台
│   ├── templates/handoff.html # 换色交接入口
│   └── static/{app.js,handoff.js,styles.css,favicon.svg}
├── tests/                     # test_color / test_solver / test_api / test_handoff（81 用例）
└── scripts/
    ├── selfcheck.py           # 无 pytest 依赖的 16 项自检
    ├── dom_smoke.js           # 可选 jsdom 前端闭环冒烟
    └── handoff_smoke.js       # 可选 jsdom 换色交接闭环冒烟
```

## 快速开始

### 方式一：Docker Compose（题目要求的方式）

```bash
docker compose up --build
# 打开 http://localhost:8000
```

- 首次构建会在镜像内安装 `Flask==3.1.3`、`gunicorn==27.0.1`。
- 采用结果保存在命名卷 `colormatch-data` 的 `/app/data/state.json`，容器重建不丢。
- 健康检查：`GET /api/health` 返回 `{"ok": true, "service": "museum-color-trial", "wcag": "2.2"}`。
- 停止：`docker compose down`；连数据一起清除：`docker compose down -v`。

### 方式二：本机直接运行（无 Docker 时用于开发/自测）

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run.py                 # 或：gunicorn --bind 0.0.0.0:8000 app.wsgi:app
# 打开 http://localhost:8000
```

可用环境变量 `PORT`（`run.py`）、`DATA_DIR`（状态目录，默认仓库 `data/`）调整。

### 运行测试与自检

```bash
pip install -r requirements-dev.txt
pytest -q                      # 81 passed
python scripts/selfcheck.py    # 16/16 项通过（含 HTTP 全流程与换色交接）
node --check app/static/app.js # 前端语法检查
node --check app/static/handoff.js
```

可选的前端 DOM 冒烟（需另建目录安装 jsdom，避免污染仓库）：

```bash
mkdir -p /tmp/jsdom-pkg && cd /tmp/jsdom-pkg && npm init -y && npm install jsdom
# 先启动服务（docker compose 或 python run.py），然后：
NODE_PATH=/tmp/jsdom-pkg/node_modules node /workspace/scripts/dom_smoke.js      # 试配台闭环
NODE_PATH=/tmp/jsdom-pkg/node_modules node /workspace/scripts/handoff_smoke.js  # 换色交接闭环
```

## 页面使用流程

1. 打开页面会自动按内置示例试配一次，直接看到 12 处预览与最少改动方案。
2. 在「共享色号」区编辑色号名、当前 sRGB（取色器或 `#RRGGBB` 文本，支持 `#RGB` 简写）、增删至多 3 个备选；卡片上会显示该色号被哪些文字位置以何种角色引用。
3. 在「文字位置」区（至多 12 处）选择文字/底色/蒙层色号，拖动不透明度，填写最低对比度或点 3.0/4.5/7.0 快捷阈值；每张卡下方的虚线预览用**表单当前色**即时计算比值，色号一改、所有引用处联动变色。
4. 点「开始试配」：成功则展示横幅、拟改色号清单与 12 张结果预览（含每处未取整比值的两位展示、达标判定、叠色构成、相对当前的变化）；无解则红色横幅说明是“候选不可达”还是“共享牵制”，并展示当前用色预览。
5. 点「确认采用此配色」→ 按钮变为“再点一次确认采用”（5 秒内有效）→ 第二次点击后服务端落盘，表单“当前 sRGB”刷新为采用值，顶栏出现采用时间徽标。
6. 任何输入改动都会使上次结果过期（黄色提示条 + 采用按钮禁用），重新试配后才能采用。
7. 「恢复示例配置」会重置服务端状态并清空试配凭证，然后自动重新试配。

### 换色交接入口（/handoff）

试配台顶栏的「换色交接 →」进入 `/handoff`，用于把已采用的配色落实到站点 CSS：

1. 页面读取服务端最近一次采用的共享色号；**尚未采用**时禁用生成并提示先回试配台采用。
2. 粘贴站点的一段 `:root { … }` 配色表。颜色声明值只接受 `#RGB`、`#RRGGBB`、`var(--名称)`；圆角、阴影、字体等无关声明原样照留。
3. 为要改的变量选择共享色号（也可不配对）。点「生成替换稿」得到可贴回的完整 `:root` 片段、配对清单与逐条改动。
4. 规则细节：
   - 配对变量固定为对应共享色号的**最近采用色**；
   - 未配对变量仍解析为原色；若其原引用链上还有未配对变量，保留/改写为直接跟随该变量（可跨过已配对的中间变量）；若链上变量全被配对，则固定为原色字面值；
   - 变量重名、`var()` 引用缺失、引用成环、复杂 `var()`、`rgb()/hsl()` 等不支持写法、嵌套在 `@media` 内的 `:root` 都会报出涉及的变量并且**不生成**替换稿；带 `!important` 的变量若恰好需要改写也会拒绝（不会静默丢优先级），无需改写时原样保留。

```bash
# 示例：采用种子方案后生成
curl -s -X POST http://localhost:8000/api/handoff/build \
  -H 'Content-Type: application/json' \
  -d '{"css":":root{--accent:#a07e52;--accent-soft:var(--accent);}","pairs":[{"variable":"--accent","slot_id":"s3"}]}'
```

## 计算与求解说明

- **叠色（sRGB 空间）**：`C_out = α·C_overlay + (1−α)·C_base`，通道为 0–255 浮点，不提前四舍五入；浏览器预览用的不透明底色是该结果四舍五入到 8-bit 的 hex。
- **WCAG 2.2 对比度**：WCAG 2.2 沿用 WCAG 2.x 的相对亮度与对比度比值定义（2.2 新增的是焦点外观、目标尺寸等准则，未改比值公式）。
- **判定**：`ratio >= min_ratio` 直接比较浮点原始值，不做两位小数取整、不加 epsilon。例如 `#777777` 对白底比值约 `4.4776`（显示 4.48），对 4.5 仍判不达标（有专门测试）。
- **最优性**：每个色号域为 `[当前色] ∪ 备选`（去重，≤4）。搜索按改动色号数 k 从小到大枚举全部恰好 k 个改动的赋值；首个可行解即全局最少改动方案；同 k 的确定性次序保证结果可复现。上限规模 `4^8 = 65536` 赋值 × 12 处；热路径预计算亮度表，种子配置通常只枚举约 170 个组合（~1–2 ms），最坏全量扫描约 0.4 s。
- **无解诊断**：对每处文字独立枚举其引用色号的候选，得到该处在候选内的最大比值：若 `< 最低要求`，列入 `hard_impossible`（物理不可达，建议加更强备选或降阈值）；若各处独立都可行但全局无解，则判定为共享色号 `coupling_conflict`（互相牵制）。同时保留扫描中“失败数最少、缺口最小”的最接近方案。

## HTTP API

| 方法与路径 | 说明 |
| --- | --- |
| `GET /` | 试配台页面 |
| `GET /api/health` | 健康检查 |
| `GET /api/state` | 读取持久化配置与最近采用记录 |
| `POST /api/solve` | 入参 `{slots:[{id,code,current,alternatives[]}], texts:[{id,label,text_slot,bg_slot,overlay_slot,opacity,min_ratio}]}`；返回 `feasible`、`min_changes`、`changed[]`、`assignment`、`items[]`（含 `ratio` 原始浮点与 `ratio_display`）、`baseline_items[]`、`diagnostics`、`search`；可行时附带一次性 `token`。配置非法返回 400 与中文错误 |
| `POST /api/adopt` | 入参 `{token}`；服务端弹出并销毁凭证、对绑定配置重算复核，通过后把每个色号 `current` 置为方案值并保存 `data/state.json`，返回新状态 |
| `POST /api/reset` | 恢复内置示例、清空试配凭证 |
| `GET /handoff` | 换色交接入口页面 |
| `GET /api/handoff/state` | 返回 `{adopted, adopted_at, slots:[{id,code,current}]}`，供交接页读取最近采用色 |
| `POST /api/handoff/parse` | 入参 `{css}`；返回变量清单（`kind` 为 color/alias/other、`target`、`resolved_color`）与 `issues`；存在问题时 422 逐项列出涉及的变量 |
| `POST /api/handoff/build` | 入参 `{css, pairs:[{variable,slot_id}]}`；未采用返回 409 `code=not_adopted`；配色表问题/配对问题返回 422 与 `issues`；成功返回 `draft`（完整 `:root` 片段）、`pairs`、`changes`、`kept_count` |

## 实测结果（本环境执行记录）

- `pytest -q`：**81 passed**（原 40 + 换色交接 41：解析 1、配对固定/未配对保色 3、跨中间变量与链上全配对固定 5、无关声明/多块/注释/嵌套 :root/!important 6、重名/缺失/循环等错误 7+、语义逐变量解析复测 4、限定 :root 选择器 1、交接 HTTP 全流程 13），全套约 0.75 s。
- `python scripts/selfcheck.py`：**16/16 通过**，除原 10 项外新增换色交接 6 项：未采用拒绝生成、配对固定采用色且无关声明照留、未配对变量保持原色、跨已配对中间变量改写为 `var(--q)` 并复测改色后仍跟随、重名/缺失/循环逐变量报错、交接 HTTP 未采用 409→采用后 parse/build 成功。
- 以 Dockerfile 同款 WSGI 入口与参数实启 gunicorn（`--worker-class gthread --workers 1 --threads 8 --bind 127.0.0.1:8011 app.wsgi:app`）并跑真实 HTTP：`/handoff`、`/static/handoff.js` 均 200；采用前 `POST /api/handoff/build` 返回 409 `not_adopted`；走真实 `/api/solve`→`/api/adopt` 采用种子方案（s3→`#6e4a1f`、s7→`#575144`）后，交接页读到 `adopted=true`；`--accent:#a07e52 → #6e4a1f`、`--accent-soft`（引用 `--accent`）固定原色 `#a07e52`、`--line` 继续跟随 `--accent-soft`、`--radius:14px` 原样保留；成环配色表返回 422 且 `issues` 列出 `--a、--b`。
- `node scripts/dom_smoke.js`：**19/19 通过**（换色交接改版后回归）；`node scripts/handoff_smoke.js`（jsdom 加载真实 `handoff.html`+`handoff.js`、桥接真实 HTTP）：**17/17 通过**——未采用提示/禁用、采用后徽标与 8 色列表、解析 7 变量、配对生成、跨中间变量改写 `--b: var(--q)`、链上全配对固定原色、无关声明保留、改动清单 pair/pin/alias、重名/缺失/循环均隐藏替换稿并列出变量、页面无脚本错误。
- `node --check`（`app.js`、`handoff.js`）通过；`docker-compose.yml` 通过 YAML 解析校验；`python -m compileall` 通过。

### 环境限制（未在本沙箱执行的部分）

- 本工作沙箱是无特权容器（`CapEff=0`），**没有 docker / docker compose CLI，也没有 Docker 守护进程或 `/var/run/docker.sock`**，且无 sudo，因此未能在此实际执行 `docker compose up --build`。Compose/Dockerfile 未改动的部分按标准语法编写并通过 YAML 校验；应用已用容器内同款 WSGI 命令在本机（Python 3.11 + Flask 3.1.3 + gunicorn 27.0.1，与 `requirements.txt` 固定版本一致）完成真实 HTTP 与 DOM 验证；在装有 Docker Engine 的环境中执行 `docker compose up --build` 即可启动（镜像基于 python:3.12-slim）。
- 未做真实浏览器（Chrome/Firefox）像素级截图核对；前端逻辑由 jsdom 闭环与语法检查覆盖，CSS 视觉效果建议在浏览器中最终确认。
- 换色交接只做**文本级** `:root` 解析与改写，不解析整份样式表、不执行浏览器层叠/优先级计算；`@media` 内的 `:root`、`#RGB`/`#RRGGBB`/`var()` 之外的写法都会显式拒绝而不是猜测；`var()` 仅支持无 fallback 的单变量引用。带 `!important` 的变量只有在**需要改写**时才拒绝（其余原样保留），避免静默改变优先级。交接页不写回任何站点文件，只提供可复制片段。

## 已知边界 / 未完成项

- 试配 token 保存在单进程内存（Compose 固定 1 个 gunicorn worker + 多线程）；若未来改为多 worker/多副本，需要把 token 存储改为 Redis/数据库。
- 配置草稿只保存在浏览器中；服务端只持久化“已采用”的状态与历史（最近 50 条），不提供多用户/权限与多人协作。
- 颜色输入仅支持 sRGB hex（`#RGB`/`#RRGGBB`）；不支持 HSL/具名色或带 alpha 的色号（蒙层不透明度单独填写）。
- 未集成 WCAG 非文字对比度（1.4.11）等其他准则；本工具聚焦文字对比度（1.4.3/1.4.6 所用比值）。
- 换色交接页的变量选择、配对只存在于当前页面会话，刷新后需重新解析与配对；不记录交接历史。
- 交接生成的片段假定变量仍声明在同一顶层 `:root` 作用域；若站点用 Shadow DOM、`@layer` 或 `@media` 内的 `:root` 覆盖，需要人工把片段合并到对应作用域。
