"""sRGB 叠色与 WCAG 2.2 对比度计算。

要点
----
1. 叠色严格按需求在 **sRGB 编码通道** 上做 alpha 混合
   ``C_out = alpha * C_overlay + (1 - alpha) * C_base``（0..255 浮点，
   不提前取整），得到“实际底色”。
2. 对比度采用 WCAG 2.x（含 2.2）定义的相对亮度公式
   ``L = 0.2126 R + 0.7152 G + 0.0722 B``（通道先做 sRGB→线性化），
   比值 ``(L_hi + 0.05) / (L_lo + 0.05)``。WCAG 2.2 未改变该比值定义。
3. 所有判定都使用**未取整的浮点比值**；展示层才四舍五入到两位小数。
"""

from __future__ import annotations

import re
from typing import Sequence

_HEX_RE = re.compile(r"^\s*#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})\s*$")


class ColorError(ValueError):
    """色号解析或颜色参数非法。"""


def normalize_hex(value: object) -> str:
    """把 ``#abc`` / ``ABCDEF`` / ``#aabbcc`` 统一为小写 ``#rrggbb``。"""
    if not isinstance(value, str):
        raise ColorError(f"色号必须是字符串，收到 {type(value).__name__}")
    match = _HEX_RE.match(value)
    if not match:
        raise ColorError(f"无法识别的 sRGB 色号：{value!r}（应为 #RRGGBB 或 #RGB）")
    digits = match.group(1)
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    return f"#{digits.lower()}"


def hex_to_rgb255(value: str) -> tuple[int, int, int]:
    """色号 → 0..255 整数通道。"""
    h = normalize_hex(value)[1:]
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb255_to_hex(rgb: Sequence[float]) -> str:
    """0..255 通道（可为浮点）→ 展示用 ``#rrggbb``（四舍五入到 8-bit）。"""
    channels = []
    for c in rgb:
        c = float(c)
        if c != c:  # NaN
            c = 0.0
        channels.append(max(0, min(255, int(round(c)))))
    r, g, b = channels
    return f"#{r:02x}{g:02x}{b:02x}"


def _linearize_srgb_channel(c255: float) -> float:
    """单个 sRGB 通道（0..255）→ 线性光（0..1）。"""
    c = float(c255) / 255.0
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


# 0..255 整数通道的线性化查找表（求解热路径使用）
LINEAR_TABLE: tuple[float, ...] = tuple(
    _linearize_srgb_channel(c) for c in range(256)
)


def relative_luminance(rgb: Sequence[float]) -> float:
    """WCAG 相对亮度 L（输入为 0..255 的 sRGB 通道，允许浮点）。"""
    r, g, b = (float(c) for c in rgb)
    return (
        0.2126 * _linearize_srgb_channel(r)
        + 0.7152 * _linearize_srgb_channel(g)
        + 0.0722 * _linearize_srgb_channel(b)
    )


def contrast_ratio_from_rgb(
    text_rgb: Sequence[float], bg_rgb: Sequence[float]
) -> float:
    """由两组 0..255 通道计算未取整对比度比值（恒 >= 1）。"""
    l_text = relative_luminance(text_rgb)
    l_bg = relative_luminance(bg_rgb)
    lighter = max(l_text, l_bg)
    darker = min(l_text, l_bg)
    return (lighter + 0.05) / (darker + 0.05)


def contrast_ratio(text_hex: str, bg_hex: str) -> float:
    """两个色号之间的未取整 WCAG 对比度比值。"""
    return contrast_ratio_from_rgb(
        hex_to_rgb255(text_hex), hex_to_rgb255(bg_hex)
    )


def composite_channels_srgb(
    base_rgb: Sequence[float], overlay_rgb: Sequence[float], opacity: float
) -> tuple[float, float, float]:
    """在 sRGB 编码空间做一层 alpha 叠色，返回未取整的 0..255 通道。

    ``opacity=0`` 完全是底色；``opacity=1`` 完全是蒙层色。
    """
    alpha = float(opacity)
    if not (0.0 <= alpha <= 1.0):
        raise ColorError(f"蒙层不透明度必须在 0..1 之间，收到 {opacity!r}")
    if not (
        all(0.0 <= float(c) <= 255.0 for c in base_rgb)
        and all(0.0 <= float(c) <= 255.0 for c in overlay_rgb)
    ):
        raise ColorError("叠色通道超出 0..255 范围")
    return tuple(
        alpha * float(overlay_rgb[i]) + (1.0 - alpha) * float(base_rgb[i])
        for i in range(3)
    )


def composite_srgb(
    base_hex: str, overlay_hex: str, opacity: float
) -> tuple[float, float, float]:
    """色号版本的 :func:`composite_channels_srgb`。"""
    return composite_channels_srgb(
        hex_to_rgb255(base_hex), hex_to_rgb255(overlay_hex), opacity
    )


def composite_hex(base_hex: str, overlay_hex: str, opacity: float) -> str:
    """叠色后用于浏览器预览的不透明色号（8-bit 取整仅用于展示）。"""
    return rgb255_to_hex(composite_srgb(base_hex, overlay_hex, opacity))


def passes(ratio: float, minimum: float) -> bool:
    """按未取整比值判定达标（直接浮点比较，不做任何四舍五入）。"""
    return float(ratio) >= float(minimum)
