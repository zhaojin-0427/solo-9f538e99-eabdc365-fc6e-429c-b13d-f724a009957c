"""内置的展馆网页示例配置。

场景：展馆线上页面里，标题墨蓝、卡片米白、共用铜色等色号被多处复用；
其中“共用铜色”当前偏淡，同时用于提示卡标题与展签小标题，两处对比度都
不足。试配器应能用最少的改动（把共用铜色换成更深的备选）同时修复两处。
"""

from __future__ import annotations

import copy
from typing import Any


SEED_SLOTS: list[dict[str, Any]] = [
    {
        "id": "s1",
        "code": "标题墨蓝",
        "current": "#20304f",
        "alternatives": ["#16233d", "#27406b", "#101b30"],
    },
    {
        "id": "s2",
        "code": "卡片米白",
        "current": "#f6f0e2",
        "alternatives": ["#fcf8ee", "#efe6d2", "#f3ecda"],
    },
    {
        # 关键共享色号：同时被 t3（提示卡标题）与 t4（展签小标题）引用
        "id": "s3",
        "code": "共用铜色",
        "current": "#a07e52",
        "alternatives": ["#6e4a1f", "#8a5a24", "#7c5a33"],
    },
    {
        "id": "s4",
        "code": "正文炭黑",
        "current": "#2a2a2a",
        "alternatives": ["#111111", "#3d3d3d", "#1f1f1f"],
    },
    {
        "id": "s5",
        "code": "展厅暖底",
        "current": "#e9e1ce",
        "alternatives": ["#efe7d4", "#e2d8c0", "#f1eadb"],
    },
    {
        "id": "s6",
        "code": "蒙层深墨",
        "current": "#171a21",
        "alternatives": ["#0c0f16", "#232838", "#2a2f3d"],
    },
    {
        "id": "s7",
        "code": "次要文字灰",
        "current": "#756e5f",
        "alternatives": ["#575144", "#837b6a", "#4c463a"],
    },
    {
        "id": "s8",
        "code": "图片基底",
        "current": "#3a4150",
        "alternatives": ["#2e3440", "#454c5e", "#232833"],
    },
]

SEED_TEXTS: list[dict[str, Any]] = [
    {
        "id": "t1",
        "label": "首页主标题",
        "text_slot": "s1",
        "bg_slot": "s5",
        "overlay_slot": None,
        "opacity": 0.0,
        "min_ratio": 4.5,
    },
    {
        "id": "t2",
        "label": "展区板块标题",
        "text_slot": "s1",
        "bg_slot": "s2",
        "overlay_slot": None,
        "opacity": 0.0,
        "min_ratio": 4.5,
    },
    {
        "id": "t3",
        "label": "提示卡标题",
        "text_slot": "s3",
        "bg_slot": "s2",
        "overlay_slot": None,
        "opacity": 0.0,
        "min_ratio": 4.5,
    },
    {
        "id": "t4",
        "label": "展签小标题",
        "text_slot": "s3",
        "bg_slot": "s5",
        "overlay_slot": None,
        "opacity": 0.0,
        "min_ratio": 4.5,
    },
    {
        "id": "t5",
        "label": "提示卡正文",
        "text_slot": "s4",
        "bg_slot": "s2",
        "overlay_slot": None,
        "opacity": 0.0,
        "min_ratio": 4.5,
    },
    {
        "id": "t6",
        "label": "辅助说明文字",
        "text_slot": "s7",
        "bg_slot": "s2",
        "overlay_slot": None,
        "opacity": 0.0,
        "min_ratio": 4.5,
    },
    {
        "id": "t7",
        "label": "页脚信息",
        "text_slot": "s7",
        "bg_slot": "s5",
        "overlay_slot": None,
        "opacity": 0.0,
        "min_ratio": 4.5,
    },
    {
        "id": "t8",
        "label": "大图展名（半透明蒙层）",
        "text_slot": "s2",
        "bg_slot": "s8",
        "overlay_slot": "s6",
        "opacity": 0.55,
        "min_ratio": 4.5,
    },
    {
        "id": "t9",
        "label": "蒙层按钮文字",
        "text_slot": "s2",
        "bg_slot": "s8",
        "overlay_slot": "s6",
        "opacity": 0.35,
        "min_ratio": 4.5,
    },
    {
        "id": "t10",
        "label": "数据标签（大号字）",
        "text_slot": "s4",
        "bg_slot": "s2",
        "overlay_slot": None,
        "opacity": 0.0,
        "min_ratio": 3.0,
    },
    {
        "id": "t11",
        "label": "展览年份大字",
        "text_slot": "s2",
        "bg_slot": "s1",
        "overlay_slot": None,
        "opacity": 0.0,
        "min_ratio": 7.0,
    },
    {
        "id": "t12",
        "label": "闭馆提示（AAA）",
        "text_slot": "s4",
        "bg_slot": "s2",
        "overlay_slot": None,
        "opacity": 0.0,
        "min_ratio": 7.0,
    },
]


def seed_state() -> dict[str, Any]:
    """返回一份全新的种子状态（深拷贝，避免运行时污染）。"""
    return {
        "version": 1,
        "slots": copy.deepcopy(SEED_SLOTS),
        "texts": copy.deepcopy(SEED_TEXTS),
        "adopted_at": None,
        "history": [],
    }
