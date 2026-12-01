#!/usr/bin/env python3
"""展馆配色试配台 —— 独立自测脚本。

不依赖 pytest：直接调用颜色模块、求解器与 Flask 测试客户端，
重点核对：
  1. WCAG 2.2 比值与 sRGB 叠色的已知向量；
  2. 同一色号在多处联动（一次更换、处处生效）与最少改动数；
  3. 无解场景的诊断、不签发采用凭证、当前用色保持不变；
  4. HTTP 全流程：试配 → 采用 → 状态落盘 → 再次试配 0 改动；
  5. 凭证一次性、配置限额校验、重置。

用法：python scripts/selfcheck.py
退出码 0 表示全部通过。
"""

from __future__ import annotations

import os
import sys
import tempfile
import traceback

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

# 自测使用独立临时数据目录，绝不触碰仓库 data/state.json
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="cm-selfcheck-"))

from app.color import composite_channels_srgb, contrast_ratio  # noqa: E402
from app.handoff import HandoffError, build_handoff, describe_palette, parse_palette  # noqa: E402
from app.seed import seed_state  # noqa: E402
from app.solver import solve_config  # noqa: E402
from app import create_app  # noqa: E402

CHECKS: list[tuple[str, object]] = []
FAILURES: list[str] = []


def check(name: str):
    def deco(fn):
        CHECKS.append((name, fn))
        return fn
    return deco


@check("WCAG 比值：黑/白 = 21，#767676/白 ≈ 4.54，#777/白 < 4.5")
def _():
    assert contrast_ratio("#000000", "#ffffff") == 21.0
    assert abs(contrast_ratio("#767676", "#ffffff") - 4.54) < 0.01
    assert contrast_ratio("#777777", "#ffffff") < 4.5


@check("sRGB 叠色在编码通道混合：白+黑 50% = (127.5,127.5,127.5)")
def _():
    assert composite_channels_srgb((255, 255, 255), (0, 0, 0), 0.5) == (127.5, 127.5, 127.5)


@check("种子配置：最少改 2 个共享色号（共用铜色 s3、次要灰 s7），12 处全达标")
def _():
    st = seed_state()
    r = solve_config({"slots": st["slots"], "texts": st["texts"]})
    assert r["feasible"] is True
    assert r["min_changes"] == 2
    assert {c["slot_id"] for c in r["changed"]} == {"s3", "s7"}
    assert all(it["pass"] for it in r["items"])


@check("颜色联动：s3 同时用于 t3/t4，两处预览取到同一个新色 #6e4a1f")
def _():
    st = seed_state()
    r = solve_config({"slots": st["slots"], "texts": st["texts"]})
    by_id = {it["id"]: it for it in r["items"]}
    assert by_id["t3"]["text_hex"] == by_id["t4"]["text_hex"] == r["assignment"]["s3"] == "#6e4a1f"
    assert by_id["t6"]["text_hex"] == by_id["t7"]["text_hex"] == "#575144"


@check("联动最小改动：一个共享灰号修复两处文字，最少改动 = 1")
def _():
    cfg = {
        "slots": [
            {"id": "shared", "code": "共用灰", "current": "#777777",
             "alternatives": ["#1a1a1a", "#999999"]},
            {"id": "bg", "code": "白底", "current": "#ffffff", "alternatives": []},
        ],
        "texts": [
            {"id": "a", "label": "标题甲", "text_slot": "shared", "bg_slot": "bg",
             "overlay_slot": None, "opacity": 0, "min_ratio": 4.5},
            {"id": "b", "label": "标题乙", "text_slot": "shared", "bg_slot": "bg",
             "overlay_slot": None, "opacity": 0, "min_ratio": 4.5},
        ],
    }
    r = solve_config(cfg)
    assert r["feasible"] and r["min_changes"] == 1
    assert r["changed"][0]["to"] == "#1a1a1a"
    assert {it["text_hex"] for it in r["items"]} == {"#1a1a1a"}


@check("无解处理（硬约束）：要求 21.5 超过理论上限，feasible=False 且定位不可达位置")
def _():
    cfg = {
        "slots": [
            {"id": "t", "code": "文字", "current": "#000000", "alternatives": []},
            {"id": "b", "code": "底色", "current": "#ffffff", "alternatives": []},
        ],
        "texts": [
            {"id": "x", "label": "不可能", "text_slot": "t", "bg_slot": "b",
             "overlay_slot": None, "opacity": 0, "min_ratio": 21.5},
        ],
    }
    r = solve_config(cfg)
    assert r["feasible"] is False and r["changed"] == []
    assert r["diagnostics"]["hard_impossible"][0]["max_ratio"] == 21.0


@check("无解处理（共享牵制）：同一色号兼作文字色与底色，形成耦合冲突")
def _():
    cfg = {
        "slots": [
            {"id": "x", "code": "一身二任", "current": "#777777",
             "alternatives": ["#000000", "#ffffff"]},
            {"id": "white", "code": "白", "current": "#ffffff", "alternatives": []},
            {"id": "black", "code": "黑", "current": "#000000", "alternatives": []},
        ],
        "texts": [
            {"id": "t1", "label": "x 作文字", "text_slot": "x", "bg_slot": "white",
             "overlay_slot": None, "opacity": 0, "min_ratio": 4.5},
            {"id": "t2", "label": "x 作底色", "text_slot": "black", "bg_slot": "x",
             "overlay_slot": None, "opacity": 0, "min_ratio": 4.5},
        ],
    }
    r = solve_config(cfg)
    assert r["feasible"] is False
    assert r["diagnostics"]["hard_impossible"] == []
    assert r["diagnostics"]["coupling_conflict"] is True


def fresh_client():
    """每个 HTTP 检查使用独立临时数据目录，避免采用记录互相污染。"""
    os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="cm-selfcheck-")
    app = create_app()
    app.testing = True
    return app.test_client()


@check("HTTP 全流程：页面可打开 → 试配签发 token → 采用落盘 → 再试配 0 改动")
def _():
    client = fresh_client()
    assert client.get("/").status_code == 200
    st = seed_state()
    payload = {"slots": st["slots"], "texts": st["texts"]}

    solved = client.post("/api/solve", json=payload).get_json()
    assert solved["ok"] and solved["feasible"] and solved["token"]
    assert solved["min_changes"] == 2

    adopted = client.post("/api/adopt", json={"token": solved["token"]}).get_json()
    assert adopted["ok"] and adopted["changes"]
    state = client.get("/api/state").get_json()
    adopted_map = {c["slot_id"]: c["to"] for c in adopted["changes"]}
    for slot in state["slots"]:
        assert slot["current"] == adopted_map.get(slot["id"], slot["current"])
    assert state["adopted_at"]

    again = client.post("/api/solve", json={"slots": state["slots"], "texts": state["texts"]}).get_json()
    assert again["feasible"] and again["min_changes"] == 0

    # 凭证一次性
    assert client.post("/api/adopt", json={"token": solved["token"]}).status_code == 409


@check("HTTP 无解：阈值 20 对种子首处不可达 → 无 token，状态保持初始")
def _():
    client = fresh_client()
    before = client.get("/api/state").get_json()
    st = seed_state()
    payload = {"slots": st["slots"], "texts": st["texts"]}
    payload["texts"][0]["min_ratio"] = 20.0
    data = client.post("/api/solve", json=payload).get_json()
    assert data["feasible"] is False and data["token"] is None
    after = client.get("/api/state").get_json()
    assert after["adopted_at"] == before["adopted_at"] is None
    assert after["slots"] == before["slots"]


@check("限额校验：9 个色号 / 4 个备选 / 13 处文字均返回 400 中文错误")
def _():
    client = fresh_client()
    st = seed_state()
    p9 = {"slots": st["slots"] + [dict(st["slots"][0], id="s9")], "texts": st["texts"]}
    assert client.post("/api/solve", json=p9).status_code == 400

    palt = {"slots": [dict(st["slots"][0], alternatives=["#111111", "#222222", "#333333", "#444444"])],
            "texts": st["texts"]}
    assert "最多 3" in client.post("/api/solve", json=palt).get_json()["error"]

    pt = {"slots": st["slots"],
          "texts": st["texts"] + [dict(st["texts"][0], id=f"x{i}") for i in range(2)]}
    assert client.post("/api/solve", json=pt).status_code == 400


# ---------------- 换色交接 ----------------

HANDOFF_STATE = {
    "version": 1,
    "adopted_at": "2026-12-01 10:00:00 +0000",
    "slots": [
        {"id": "s1", "code": "标题墨蓝", "current": "#16233d"},
        {"id": "s3", "code": "共用铜色", "current": "#6e4a1f"},
    ],
    "history": [],
}


def _resolve_all(css: str) -> dict[str, str | None]:
    described = describe_palette(parse_palette(css))
    return {v["name"]: v["resolved_color"] for v in described["variables"]}


@check("换色交接：未采用时拒绝生成，并提示先采用")
def _():
    try:
        build_handoff(":root{--a:#111;}", [], {"adopted_at": None, "slots": []})
    except HandoffError as exc:
        assert exc.status == 409 and exc.code == "not_adopted"
        assert "采用" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("未采用配色却生成了替换稿")


@check("换色交接：配对变量固定为采用色，无关声明照留并列出改动")
def _():
    css = ":root{--ink:#20304f;--accent:#a07e52;--radius:14px;--shadow:0 2px 4px rgba(0,0,0,.1);}"
    result = build_handoff(
        css, [{"variable": "--ink", "slot_id": "s1"},
              {"variable": "--accent", "slot_id": "s3"}], HANDOFF_STATE)
    assert "--ink: #16233d;" in result["draft"]
    assert "--accent: #6e4a1f;" in result["draft"]
    assert "--radius:14px;" in result["draft"]
    assert "--shadow:0 2px 4px rgba(0,0,0,.1);" in result["draft"]
    assert [c["variable"] for c in result["changes"]] == ["--ink", "--accent"]
    assert result["kept_count"] == 2


@check("换色交接：未配对变量仍解析原色（跨配对中间变量时固定）")
def _():
    css = ":root{--accent:#a07e52;--accent-soft:var(--accent);--muted:#46506a;}"
    result = build_handoff(css, [{"variable": "--accent", "slot_id": "s3"}], HANDOFF_STATE)
    before = _resolve_all(css)
    after = _resolve_all(result["draft"])
    assert after["--accent"] == "#6e4a1f"
    assert after["--accent-soft"] == before["--accent-soft"] == "#a07e52"
    assert after["--muted"] == before["--muted"] == "#46506a"


@check("换色交接：原引用链经过已配对变量，未配对变量改为继续跟随未配对变量")
def _():
    css = ":root{--q:#abcdef;--z:var(--q);--b:var(--z);}"
    result = build_handoff(css, [{"variable": "--z", "slot_id": "s3"}], HANDOFF_STATE)
    assert "--z: #6e4a1f;" in result["draft"]
    assert "--b: var(--q);" in result["draft"]
    # 复测联动：改 --q 后，替换稿里的 --b 仍跟着变
    bumped = result["draft"].replace("--q:#abcdef", "--q:#001122")
    assert _resolve_all(result["draft"])["--b"] == "#abcdef"
    assert _resolve_all(bumped)["--b"] == "#001122"
    # 对照：链上变量全配对时固定原色，不再跟随
    all_paired = build_handoff(
        css,
        [{"variable": "--q", "slot_id": "s1"}, {"variable": "--z", "slot_id": "s3"}],
        HANDOFF_STATE)
    assert "--b: #abcdef;" in all_paired["draft"]


@check("换色交接：重名 / 引用缺失 / 循环指出变量且不给替换稿")
def _():
    cases = {
        ":root{--a:#111;--a:#222;}": ({"--a"}, "duplicate"),
        ":root{--a:var(--nope);}": ({"--a", "--nope"}, "missing_reference"),
        ":root{--a:var(--b);--b:var(--a);}": ({"--a", "--b"}, "cycle"),
    }
    for css, (variables, code) in cases.items():
        try:
            build_handoff(css, [], HANDOFF_STATE)
        except HandoffError as exc:
            matched = [i for i in exc.issues if i["code"] == code]
            assert matched, exc.issues
            assert variables <= set(matched[0]["variables"])
            assert not hasattr(exc, "draft")
        else:  # pragma: no cover
            raise AssertionError(f"配色表问题 {code} 未拦截")


@check("换色交接 HTTP：未采用 build=409，采用后解析/build 成功且 draft 使用采用色")
def _():
    client = fresh_client()
    assert client.get("/handoff").status_code == 200
    not_adopted = client.post("/api/handoff/build", json={"css": ":root{--a:#111;}", "pairs": []})
    assert not_adopted.status_code == 409
    assert not_adopted.get_json()["code"] == "not_adopted"

    st = seed_state()
    solved = client.post("/api/solve", json={"slots": st["slots"], "texts": st["texts"]}).get_json()
    client.post("/api/adopt", json={"token": solved["token"]})

    css = ":root{--accent:#a07e52;--accent-soft:var(--accent);--radius:14px;}"
    parsed = client.post("/api/handoff/parse", json={"css": css}).get_json()
    assert parsed["ok"] and parsed["variable_count"] == 3
    built = client.post(
        "/api/handoff/build",
        json={"css": css, "pairs": [{"variable": "--accent", "slot_id": "s3"}]},
    ).get_json()
    assert built["ok"] and "--accent: #6e4a1f;" in built["draft"]
    assert "--accent-soft: #a07e52;" in built["draft"]
    broke = client.post("/api/handoff/build", json={"css": ":root{--a:var(--x);}", "pairs": []})
    assert broke.status_code == 422 and broke.get_json()["issues"]


def main() -> int:
    print("=" * 72)
    print("展馆配色试配台 · 自测脚本（颜色联动 / 无解处理 / HTTP 闭环）")
    print("=" * 72)
    for name, fn in CHECKS:
        try:
            fn()
            print(f"[PASS] {name}")
        except Exception as exc:  # noqa: BLE001
            FAILURES.append(name)
            print(f"[FAIL] {name}\n       {type(exc).__name__}: {exc}")
            traceback.print_exc(limit=2)
    print("-" * 72)
    total = len(CHECKS)
    passed = total - len(FAILURES)
    print(f"结果：{passed}/{total} 项通过")
    if FAILURES:
        print("失败项：" + "；".join(FAILURES))
        return 1
    print("全部自测通过 ✔")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
