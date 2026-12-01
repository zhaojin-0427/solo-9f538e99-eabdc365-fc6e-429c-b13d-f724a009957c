"""试配配置的数据结构、限额与严格校验/规范化。

配置形态（JSON）::

    {
      "slots": [
        {"id": "s1", "code": "标题墨蓝", "current": "#20304f",
         "alternatives": ["#16233d", "#27406b"]}
      ],
      "texts": [
        {"id": "t1", "label": "首页主标题",
         "text_slot": "s1", "bg_slot": "s5",
         "overlay_slot": null, "opacity": 0.0,
         "min_ratio": 4.5}
      ]
    }

限额来自需求：共享色号最多 8 个、每号备选最多 3 个、文字位置最多 12 处。
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from .color import ColorError, normalize_hex

MAX_SLOTS = 8
MAX_ALTERNATIVES = 3
MAX_TEXTS = 12
MIN_RATIO_MIN = 1.0
MIN_RATIO_MAX = 21.0


class ConfigError(ValueError):
    """提交的试配配置不合法。"""


def _clean_text(value: Any, field: str, index: int, default: str, max_len: int) -> str:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if not isinstance(value, str):
        raise ConfigError(f"第 {index + 1} 项的{field}必须是文字")
    text = value.strip()
    if len(text) > max_len:
        raise ConfigError(f"第 {index + 1} 项的{field}过长（最多 {max_len} 字）")
    return text or default


def _parse_hex(value: Any, what: str) -> str:
    try:
        return normalize_hex(value)
    except ColorError as exc:
        raise ConfigError(f"{what}：{exc}") from exc


def parse_config(raw: Any) -> dict[str, list[dict[str, Any]]]:
    """校验并规范化客户端/持久化的试配配置，返回干净的 dict。"""
    if not isinstance(raw, dict):
        raise ConfigError("请求体必须是 JSON 对象，包含 slots 与 texts")

    raw_slots = raw.get("slots")
    raw_texts = raw.get("texts", [])
    if not isinstance(raw_slots, list) or not raw_slots:
        raise ConfigError("至少需要 1 个共享色号")
    if len(raw_slots) > MAX_SLOTS:
        raise ConfigError(f"共享色号最多 {MAX_SLOTS} 个（当前 {len(raw_slots)} 个）")
    if not isinstance(raw_texts, list):
        raise ConfigError("texts 必须是数组")
    if len(raw_texts) > MAX_TEXTS:
        raise ConfigError(f"文字位置最多 {MAX_TEXTS} 处（当前 {len(raw_texts)} 处）")

    slots: list[dict[str, Any]] = []
    seen_slot_ids: set[str] = set()
    for i, raw_slot in enumerate(raw_slots):
        if not isinstance(raw_slot, dict):
            raise ConfigError(f"第 {i + 1} 个色号必须是对象")
        sid = raw_slot.get("id")
        if not isinstance(sid, str) or not sid.strip():
            raise ConfigError(f"第 {i + 1} 个色号缺少 id")
        sid = sid.strip()
        if len(sid) > 64:
            raise ConfigError(f"第 {i + 1} 个色号 id 过长")
        if sid in seen_slot_ids:
            raise ConfigError(f"色号 id 重复：{sid}")
        seen_slot_ids.add(sid)

        code = _clean_text(raw_slot.get("code"), "色号名称", i, f"色号 {i + 1}", 40)
        current = _parse_hex(raw_slot.get("current"), f"色号「{code}」的当前 sRGB 色")

        raw_alts = raw_slot.get("alternatives") or []
        if not isinstance(raw_alts, list):
            raise ConfigError(f"色号「{code}」的备选必须是数组")
        if len(raw_alts) > MAX_ALTERNATIVES:
            raise ConfigError(f"色号「{code}」最多 {MAX_ALTERNATIVES} 个备选")
        alternatives: list[str] = []
        for j, alt in enumerate(raw_alts):
            hex_value = _parse_hex(alt, f"色号「{code}」的第 {j + 1} 个备选")
            if hex_value not in alternatives:
                alternatives.append(hex_value)

        slots.append(
            {
                "id": sid,
                "code": code,
                "current": current,
                "alternatives": alternatives,
            }
        )

    slot_ids = {s["id"] for s in slots}
    texts: list[dict[str, Any]] = []
    seen_text_ids: set[str] = set()
    for i, raw_text in enumerate(raw_texts):
        if not isinstance(raw_text, dict):
            raise ConfigError(f"第 {i + 1} 处文字必须是对象")
        tid = raw_text.get("id")
        if not isinstance(tid, str) or not tid.strip():
            raise ConfigError(f"第 {i + 1} 处文字缺少 id")
        tid = tid.strip()
        if len(tid) > 64:
            raise ConfigError(f"第 {i + 1} 处文字 id 过长")
        if tid in seen_text_ids:
            raise ConfigError(f"文字位置 id 重复：{tid}")
        seen_text_ids.add(tid)

        label = _clean_text(raw_text.get("label"), "位置名称", i, f"文字位置 {i + 1}", 60)

        text_slot = raw_text.get("text_slot")
        bg_slot = raw_text.get("bg_slot")
        if text_slot not in slot_ids:
            raise ConfigError(f"「{label}」指定的文字色号不存在：{text_slot!r}")
        if bg_slot not in slot_ids:
            raise ConfigError(f"「{label}」指定的底色号不存在：{bg_slot!r}")

        overlay_raw = raw_text.get("overlay_slot")
        if overlay_raw in (None, ""):
            overlay_slot = None
        else:
            if overlay_raw not in slot_ids:
                raise ConfigError(f"「{label}」指定的蒙层色号不存在：{overlay_raw!r}")
            overlay_slot = overlay_raw

        opacity_raw = raw_text.get("opacity", 0.0)
        try:
            opacity = float(opacity_raw)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"「{label}」的蒙层不透明度必须是数字") from exc
        if not math.isfinite(opacity) or not (0.0 <= opacity <= 1.0):
            raise ConfigError(f"「{label}」的蒙层不透明度必须在 0 到 1 之间")

        try:
            min_ratio = float(raw_text.get("min_ratio"))
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"「{label}」的最低对比度必须是数字") from exc
        if not math.isfinite(min_ratio) or not (
            MIN_RATIO_MIN <= min_ratio <= MIN_RATIO_MAX
        ):
            raise ConfigError(
                f"「{label}」的最低对比度须在 {MIN_RATIO_MIN}–{MIN_RATIO_MAX} 之间"
            )

        texts.append(
            {
                "id": tid,
                "label": label,
                "text_slot": text_slot,
                "bg_slot": bg_slot,
                "overlay_slot": overlay_slot,
                "opacity": opacity,
                "min_ratio": min_ratio,
            }
        )

    return {"slots": slots, "texts": texts}


def canonical_json(config: dict[str, Any]) -> str:
    """规范化 JSON 串，用于配置指纹与试配记录比对。"""
    return json.dumps(
        config, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def config_fingerprint(config: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(config).encode("utf-8")).hexdigest()
