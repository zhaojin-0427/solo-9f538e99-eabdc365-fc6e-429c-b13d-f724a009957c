"""配色试配求解器（高性能版）。

模型
----
* 每个共享色号 ``s`` 的可选值域 = ``[当前色] + 至多 3 个备选``（去重），
  域内第 0 个候选永远是当前色。
* 一次赋值给每个色号选一个颜色；同一色号在所有文字处共用同一赋值
  （“同一色号在各处一起换”）。
* 对每处文字：先按 sRGB 通道叠出实际底色，再算 WCAG 2.2 比值，
  用**未取整比值**与该处所填最低对比度比较。
* 目标：在所有文字都达标的赋值中，最小化“选中值 != 当前色”的色号数。
  搜索按改动数 k=0..n 递增；同 k 时按“被改色号的下标组合（升序）→
  各备选在候选表中的顺序”确定性取第一个可行解，因此结果可复现。
* 无解时全量扫描 4^8=65536 个赋值，并记录“最接近”方案与逐处独立上限诊断。

热路径全部使用预计算的整数/浮点亮度表，不在枚举中解析色号或格式化十六进制。
"""

from __future__ import annotations

import itertools
import time
from typing import Any

from .color import (
    LINEAR_TABLE,
    composite_channels_srgb,
    contrast_ratio_from_rgb,
    hex_to_rgb255,
    relative_luminance,
    rgb255_to_hex,
)


def slot_domain(slot: dict[str, Any]) -> list[str]:
    """某色号的去重候选域，当前色排在第一位。"""
    domain = [slot["current"]]
    for hex_value in slot.get("alternatives", []):
        if hex_value not in domain:
            domain.append(hex_value)
    return domain


def luminance_integer(rgb: tuple[int, int, int]) -> float:
    """整数 sRGB 通道的 WCAG 相对亮度（用预计算线性化表）。"""
    r, g, b = rgb
    return (
        0.2126 * LINEAR_TABLE[r]
        + 0.7152 * LINEAR_TABLE[g]
        + 0.0722 * LINEAR_TABLE[b]
    )


def evaluate_spot(spot: dict[str, Any], assignment: dict[str, str]) -> dict[str, Any]:
    """计算单处文字在给定 hex 赋值下的完整预览/判定数据（展示用）。"""
    text_hex = assignment[spot["text_slot"]]
    text_rgb = hex_to_rgb255(text_hex)
    base_rgb = hex_to_rgb255(assignment[spot["bg_slot"]])
    overlay_id = spot.get("overlay_slot")
    if overlay_id:
        bg_channels = composite_channels_srgb(
            base_rgb, hex_to_rgb255(assignment[overlay_id]), float(spot["opacity"])
        )
    else:
        bg_channels = tuple(float(c) for c in base_rgb)

    ratio = contrast_ratio_from_rgb(text_rgb, bg_channels)
    minimum = float(spot["min_ratio"])
    return {
        "id": spot["id"],
        "label": spot["label"],
        "text_slot": spot["text_slot"],
        "bg_slot": spot["bg_slot"],
        "overlay_slot": overlay_id,
        "opacity": float(spot["opacity"]),
        "min_ratio": minimum,
        "text_hex": rgb255_to_hex(text_rgb),
        "base_hex": assignment[spot["bg_slot"]],
        "overlay_hex": assignment[overlay_id] if overlay_id else None,
        # 仅用于浏览器渲染的取整色；判定用的是下面未取整的 ratio
        "effective_bg_hex": rgb255_to_hex(bg_channels),
        "ratio": ratio,
        "ratio_display": f"{ratio:.2f}",
        "pass": ratio >= minimum,
        "shortfall": max(0.0, minimum - ratio),
    }


class _SpotModel:
    """一处文字在索引化赋值上的快速比值计算器。"""

    __slots__ = (
        "spot",
        "text_i",
        "bg_i",
        "overlay_i",
        "minimum",
        "text_lum",
        "bg_lum_plain",
        "bg_lum_overlay",
    )

    def __init__(
        self,
        spot: dict[str, Any],
        index_of: dict[str, int],
        domain_rgb: list[list[tuple[int, int, int]]],
        domain_lum: list[list[float]],
    ) -> None:
        self.spot = spot
        self.text_i = index_of[spot["text_slot"]]
        self.bg_i = index_of[spot["bg_slot"]]
        self.overlay_i = index_of[spot["overlay_slot"]] if spot.get("overlay_slot") else None
        self.minimum = float(spot["min_ratio"])
        self.text_lum = domain_lum[self.text_i]
        self.bg_lum_plain = domain_lum[self.bg_i]
        if self.overlay_i is None:
            self.bg_lum_overlay = None
        else:
            alpha = float(spot["opacity"])
            base_rgbs = domain_rgb[self.bg_i]
            overlay_rgbs = domain_rgb[self.overlay_i]
            table: list[list[float]] = []
            for base in base_rgbs:
                row = []
                for overlay in overlay_rgbs:
                    mixed = composite_channels_srgb(base, overlay, alpha)
                    row.append(relative_luminance(mixed))
                table.append(row)
            self.bg_lum_overlay = table

    def ratio(self, indices: tuple[int, ...]) -> float:
        l_text = self.text_lum[indices[self.text_i]]
        if self.bg_lum_overlay is None:
            l_bg = self.bg_lum_plain[indices[self.bg_i]]
        else:
            l_bg = self.bg_lum_overlay[indices[self.bg_i]][indices[self.overlay_i]]  # type: ignore[index]
        lighter = l_text if l_text >= l_bg else l_bg
        darker = l_bg if l_text >= l_bg else l_text
        return (lighter + 0.05) / (darker + 0.05)


def _iter_assignments_by_cost(n: int, domain_sizes: list[int]):
    """按改动色号数递增产出 ``(cost, indices_tuple)``，顺序确定。"""
    for cost in range(n + 1):
        for changed in itertools.combinations(range(n), cost):
            alt_ranges = [range(1, domain_sizes[p]) for p in changed]
            for alt_choice in itertools.product(*alt_ranges):
                indices = [0] * n
                for pos, choice in zip(changed, alt_choice):
                    indices[pos] = choice
                yield cost, tuple(indices)


def _build_diagnostics(
    texts: list[dict[str, Any]],
    slots: list[dict[str, Any]],
    index_of: dict[str, int],
    domain_hex: list[list[str]],
    spot_models: list[_SpotModel],
) -> list[dict[str, Any]]:
    """逐处文字独立（忽略跨处共享牵制）求可达到的最大比值。"""
    diagnostics = []
    for spot, model in zip(texts, spot_models):
        ref_ids = [spot["text_slot"], spot["bg_slot"]]
        if spot.get("overlay_slot"):
            ref_ids.append(spot["overlay_slot"])
        ref_positions = list(dict.fromkeys(index_of[sid] for sid in ref_ids))
        ref_sizes = [len(domain_hex[p]) for p in ref_positions]

        max_ratio = -1.0
        max_indices: tuple[int, ...] | None = None
        for choices in itertools.product(*(range(s) for s in ref_sizes)):
            full = [0] * len(slots)
            for pos, choice in zip(ref_positions, choices):
                full[pos] = choice
            ratio = model.ratio(tuple(full))
            if ratio > max_ratio:
                max_ratio = ratio
                max_indices = tuple(full)

        best_assignment = None
        if max_indices is not None:
            best_assignment = {
                slots[i]["id"]: domain_hex[i][max_indices[i]] for i in range(len(slots))
            }
        diagnostics.append(
            {
                "text_id": spot["id"],
                "label": spot["label"],
                "min_ratio": float(spot["min_ratio"]),
                "max_ratio": max_ratio,
                "max_ratio_display": f"{max_ratio:.2f}",
                "independently_possible": max_ratio >= float(spot["min_ratio"]),
                "best_assignment": best_assignment,
            }
        )
    return diagnostics


def solve_config(config: dict[str, Any]) -> dict[str, Any]:
    """对已校验的配置执行试配，返回完整结果 dict。"""
    slots = config["slots"]
    texts = config["texts"]
    n = len(slots)
    index_of = {s["id"]: i for i, s in enumerate(slots)}

    domain_hex = [slot_domain(s) for s in slots]
    domain_rgb = [[hex_to_rgb255(h) for h in domain] for domain in domain_hex]
    domain_lum = [[luminance_integer(rgb) for rgb in rgbs] for rgbs in domain_rgb]
    domain_sizes = [len(d) for d in domain_hex]

    spot_models = [
        _SpotModel(spot, index_of, domain_rgb, domain_lum) for spot in texts
    ]

    current_assignment = {s["id"]: s["current"] for s in slots}
    baseline_items = [evaluate_spot(t, current_assignment) for t in texts]
    diagnostics = _build_diagnostics(texts, slots, index_of, domain_hex, spot_models)
    hard_impossible = [d for d in diagnostics if not d["independently_possible"]]

    started = time.perf_counter()
    checked = 0
    best_feasible: tuple[int, tuple[int, ...], list[float]] | None = None
    best_effort: tuple[tuple[int, float, int], tuple[int, ...], list[float]] | None = None

    for cost, indices in _iter_assignments_by_cost(n, domain_sizes):
        checked += 1
        ratios = [m.ratio(indices) for m in spot_models]
        passes = [r >= m.minimum for r, m in zip(ratios, spot_models)]
        fail_count = sum(1 for ok in passes if not ok)
        shortfall = sum(max(0.0, m.minimum - r) for r, m in zip(ratios, spot_models))

        effort_key = (fail_count, shortfall, cost)
        if best_effort is None or effort_key < best_effort[0]:
            best_effort = (effort_key, indices, ratios)

        if fail_count == 0 and best_feasible is None:
            # 按 cost 递增、同 cost 顺序确定，第一个可行解即最少改动最优解
            best_feasible = (cost, indices, ratios)
            break

    elapsed_ms = (time.perf_counter() - started) * 1000.0

    def describe(indices: tuple[int, ...], ratios: list[float]) -> list[dict[str, Any]]:
        assignment = {
            slots[i]["id"]: domain_hex[i][indices[i]] for i in range(n)
        }
        items = []
        for spot, ratio in zip(texts, ratios):
            item = evaluate_spot(spot, assignment)
            # 以热路径同一未取整比值为准，避免两条计算路径的浮点差异
            item["ratio"] = ratio
            item["ratio_display"] = f"{ratio:.2f}"
            item["pass"] = ratio >= float(spot["min_ratio"])
            item["shortfall"] = max(0.0, float(spot["min_ratio"]) - ratio)
            items.append(item)
        return items

    result: dict[str, Any] = {
        "feasible": best_feasible is not None,
        "baseline_items": baseline_items,
        "diagnostics": {
            "per_text": [
                {
                    k: v
                    for k, v in d.items()
                    if k != "best_assignment"
                }
                for d in diagnostics
            ],
            "hard_impossible": [
                {
                    "text_id": d["text_id"],
                    "label": d["label"],
                    "min_ratio": d["min_ratio"],
                    "max_ratio": d["max_ratio"],
                    "max_ratio_display": d["max_ratio_display"],
                }
                for d in hard_impossible
            ],
            # 每处单独都能达标、但共享色号互相牵制 → 耦合冲突
            "coupling_conflict": False,
        },
        "search": {
            "assignments_checked": checked,
            "elapsed_ms": round(elapsed_ms, 2),
            "slot_count": n,
            "text_count": len(texts),
        },
    }

    if best_feasible is not None:
        cost, indices, ratios = best_feasible
        assignment = {
            slots[i]["id"]: domain_hex[i][indices[i]] for i in range(n)
        }
        changed = [
            {
                "slot_id": sid,
                "code": slots[index_of[sid]]["code"],
                "from": slots[index_of[sid]]["current"],
                "to": assignment[sid],
            }
            for sid in (s["id"] for s in slots)
            if assignment[sid] != slots[index_of[sid]]["current"]
        ]
        result.update(
            {
                "min_changes": cost,
                "changed": changed,
                "assignment": assignment,
                "items": describe(indices, ratios),
            }
        )
    else:
        result["diagnostics"]["coupling_conflict"] = not hard_impossible and bool(texts)
        assert best_effort is not None
        _key, indices, ratios = best_effort
        assignment = {
            slots[i]["id"]: domain_hex[i][indices[i]] for i in range(n)
        }
        result.update(
            {
                "min_changes": None,
                "changed": [],
                "assignment": assignment,
                "best_effort_items": describe(indices, ratios),
            }
        )

    return result
