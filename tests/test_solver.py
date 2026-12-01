"""求解器：最少改动、颜色联动、无解与耦合冲突、蒙层、确定性。"""

import time

import pytest

from app.seed import seed_state
from app.solver import solve_config


def _seed_config():
    state = seed_state()
    return {"slots": state["slots"], "texts": state["texts"]}


def test_seed_finds_minimal_two_slot_fix_and_links_shared_colors():
    result = solve_config(_seed_config())
    assert result["feasible"] is True
    assert result["min_changes"] == 2
    changed_ids = {c["slot_id"] for c in result["changed"]}
    # 两处失败的共享色号：共用铜色 s3（t3/t4）、次要灰 s7（t6/t7）
    assert changed_ids == {"s3", "s7"}

    by_id = {it["id"]: it for it in result["items"]}
    # 同一色号在各处使用完全相同的新颜色（联动）
    assert by_id["t3"]["text_hex"] == result["assignment"]["s3"] == "#6e4a1f"
    assert by_id["t4"]["text_hex"] == result["assignment"]["s3"]
    assert by_id["t6"]["text_hex"] == result["assignment"]["s7"] == "#575144"
    assert by_id["t7"]["text_hex"] == result["assignment"]["s7"]

    assert all(it["pass"] for it in result["items"])
    # 基线里恰好 4 处不达标
    failing_baseline = [it["id"] for it in result["baseline_items"] if not it["pass"]]
    assert set(failing_baseline) == {"t3", "t4", "t6", "t7"}
    # 结果比值严格按未取整值判定（全部高于阈值）
    assert all(it["ratio"] >= it["min_ratio"] for it in result["items"])


def test_min_change_is_truly_minimal_for_shared_linkage():
    # 一个共享色号同时服务两处文字；当前灰 #777 对白底约 4.48 < 4.5，
    # 唯一能修复的方式是把共享色换成深色备选 → 最少改动 = 1。
    config = {
        "slots": [
            {"id": "shared", "code": "共用灰", "current": "#777777",
             "alternatives": ["#1a1a1a", "#999999"]},
            {"id": "bg", "code": "白底色", "current": "#ffffff", "alternatives": []},
        ],
        "texts": [
            {"id": "a", "label": "标题甲", "text_slot": "shared", "bg_slot": "bg",
             "overlay_slot": None, "opacity": 0, "min_ratio": 4.5},
            {"id": "b", "label": "标题乙", "text_slot": "shared", "bg_slot": "bg",
             "overlay_slot": None, "opacity": 0, "min_ratio": 4.5},
        ],
    }
    result = solve_config(config)
    assert result["feasible"] is True
    assert result["min_changes"] == 1
    assert result["changed"] == [
        {"slot_id": "shared", "code": "共用灰", "from": "#777777", "to": "#1a1a1a"}
    ]
    assert {it["text_hex"] for it in result["items"]} == {"#1a1a1a"}
    assert all(it["pass"] for it in result["items"])


def test_no_solution_when_threshold_exceeds_all_possible():
    # 对比度理论上限 21（纯黑/纯白）；要求 21.5 必然无解，且能定位硬约束
    config = {
        "slots": [
            {"id": "t", "code": "文字", "current": "#000000", "alternatives": ["#111111"]},
            {"id": "b", "code": "底色", "current": "#ffffff", "alternatives": ["#eeeeee"]},
        ],
        "texts": [
            {"id": "x", "label": "不可能的要求", "text_slot": "t", "bg_slot": "b",
             "overlay_slot": None, "opacity": 0, "min_ratio": 21.5},
        ],
    }
    result = solve_config(config)
    assert result["feasible"] is False
    assert result["min_changes"] is None
    assert result["changed"] == []
    assert len(result["diagnostics"]["hard_impossible"]) == 1
    assert result["diagnostics"]["hard_impossible"][0]["max_ratio"] == pytest.approx(21.0)
    assert result["diagnostics"]["coupling_conflict"] is False
    # 无解时仍给出当前用色评估与最接近方案
    assert result["baseline_items"][0]["ratio"] == pytest.approx(21.0)
    assert result["best_effort_items"]
    assert result["search"]["assignments_checked"] == 4  # 2 槽 × 2 候选


def test_coupling_conflict_between_two_roles_of_one_shared_slot():
    # 同一色号 x 既要当 t1 的文字（在白底上需深），又要当 t2 的底色（黑字在上需浅）；
    # 候选 {当前 #777, 备选 #000, #fff} 中没有任何取值能同时满足 → 耦合冲突。
    config = {
        "slots": [
            {"id": "x", "code": "一身二任", "current": "#777777",
             "alternatives": ["#000000", "#ffffff"]},
            {"id": "white", "code": "固定白", "current": "#ffffff", "alternatives": []},
            {"id": "black", "code": "固定黑", "current": "#000000", "alternatives": []},
        ],
        "texts": [
            {"id": "t1", "label": "x 作文字", "text_slot": "x", "bg_slot": "white",
             "overlay_slot": None, "opacity": 0, "min_ratio": 4.5},
            {"id": "t2", "label": "x 作底色", "text_slot": "black", "bg_slot": "x",
             "overlay_slot": None, "opacity": 0, "min_ratio": 4.5},
        ],
    }
    result = solve_config(config)
    assert result["feasible"] is False
    assert result["diagnostics"]["hard_impossible"] == []
    assert result["diagnostics"]["coupling_conflict"] is True
    # 每处独立都能达到 21
    for d in result["diagnostics"]["per_text"]:
        assert d["independently_possible"] is True
        assert d["max_ratio"] == pytest.approx(21.0)


def test_overlay_is_composited_in_srgb_before_ratio():
    base = {"id": "b", "code": "白底", "current": "#ffffff", "alternatives": []}
    overlay = {"id": "o", "code": "黑蒙层", "current": "#000000", "alternatives": []}
    text = {"id": "t", "code": "黑字", "current": "#000000", "alternatives": []}

    def solve_with_alpha(alpha):
        config = {
            "slots": [text, base, overlay],
            "texts": [
                {"id": "x", "label": "蒙层测试", "text_slot": "t", "bg_slot": "b",
                 "overlay_slot": "o", "opacity": alpha, "min_ratio": 4.5}
            ],
        }
        return solve_config(config)

    low = solve_with_alpha(0.2)
    high = solve_with_alpha(0.6)
    assert low["feasible"] is True
    assert high["feasible"] is False  # 60% 黑蒙层叠出的灰底上黑字不足 4.5
    item_low = low["items"][0]
    # 实际底色是 sRGB 通道混合：255*(1-0.2)=204 → #cccccc
    assert item_low["effective_bg_hex"] == "#cccccc"
    assert item_low["ratio"] > 4.5
    item_high = high["best_effort_items"][0]
    assert item_high["effective_bg_hex"] == "#666666"  # 255*0.4=102
    assert item_high["ratio"] < 4.5


def test_deterministic_same_input_same_output():
    config = _seed_config()
    r1 = solve_config(config)
    r2 = solve_config(config)
    assert r1["assignment"] == r2["assignment"]
    assert [c["to"] for c in r1["changed"]] == [c["to"] for c in r2["changed"]]


def test_empty_texts_returns_zero_changes():
    config = {"slots": [{"id": "s", "code": "c", "current": "#123456", "alternatives": ["#abcdef"]}],
              "texts": []}
    result = solve_config(config)
    assert result["feasible"] is True
    assert result["min_changes"] == 0
    assert result["changed"] == []


def test_eight_slots_full_domain_is_fast_enough():
    slots = [
        {"id": f"s{i}", "code": f"色{i}", "current": "#%02x%02x%02x" % (i * 20 % 256, 40, 80),
         "alternatives": ["#111111", "#eeeeee", "#777777"]}
        for i in range(8)
    ]
    texts = [
        {"id": f"t{i}", "label": f"位置{i}", "text_slot": f"s{i % 8}",
         "bg_slot": f"s{(i + 1) % 8}", "overlay_slot": None, "opacity": 0,
         "min_ratio": 4.5}
        for i in range(12)
    ]
    start = time.perf_counter()
    result = solve_config({"slots": slots, "texts": texts})
    elapsed = time.perf_counter() - start
    assert result["search"]["assignments_checked"] <= 65536
    assert elapsed < 2.0  # 全量扫描也应在 2 秒内
