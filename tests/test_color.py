"""颜色数学与 WCAG 比值的单元测试。"""

import math

import pytest

from app.color import (
    ColorError,
    composite_channels_srgb,
    composite_srgb,
    contrast_ratio,
    contrast_ratio_from_rgb,
    hex_to_rgb255,
    normalize_hex,
    passes,
    relative_luminance,
)


def test_normalize_hex_variants():
    assert normalize_hex("#ABC") == "#aabbcc"
    assert normalize_hex("ABCDEF") == "#abcdef"
    assert normalize_hex("#1f2a44") == "#1f2a44"
    assert normalize_hex("  #000000 ") == "#000000"


@pytest.mark.parametrize("bad", ["#12", "#gg0011", "#1234567", "red", "", None, 123])
def test_normalize_hex_rejects(bad):
    with pytest.raises(ColorError):
        normalize_hex(bad)


def test_hex_to_rgb():
    assert hex_to_rgb255("#ffffff") == (255, 255, 255)
    assert hex_to_rgb255("#000000") == (0, 0, 0)
    assert hex_to_rgb255("#767676") == (118, 118, 118)


def test_black_white_ratio_is_21():
    assert math.isclose(contrast_ratio("#000000", "#ffffff"), 21.0, rel_tol=1e-12)
    assert contrast_ratio("#ffffff", "#ffffff") == pytest.approx(1.0)


def test_known_wcag_gray_vector():
    # WCAG 官方常用灰 #767676 对白底约 4.54:1（AA 正文边界附近）
    ratio = contrast_ratio("#767676", "#ffffff")
    assert ratio == pytest.approx(4.54, abs=0.01)
    # #777777 对白底略低于 4.5，说明不能靠两位小数取整判定
    assert contrast_ratio("#777777", "#ffffff") < 4.5


def test_relative_luminance_bounds_and_monotonic():
    assert relative_luminance((0, 0, 0)) == 0.0
    assert relative_luminance((255, 255, 255)) == pytest.approx(1.0)
    assert relative_luminance((255, 0, 0)) > relative_luminance((0, 255, 0)) * 0 + 0.2
    # 绿色通道对亮度贡献最大
    assert relative_luminance((0, 255, 0)) > relative_luminance((255, 0, 0))
    assert relative_luminance((255, 0, 0)) > relative_luminance((0, 0, 255))


def test_srgb_composite_midpoint_and_edges():
    mid = composite_channels_srgb((255, 255, 255), (0, 0, 0), 0.5)
    assert mid == (127.5, 127.5, 127.5)  # sRGB 编码通道直接混合，不线性化
    assert composite_srgb("#ffffff", "#000000", 0.0) == (255.0, 255.0, 255.0)
    assert composite_srgb("#ffffff", "#000000", 1.0) == (0.0, 0.0, 0.0)
    with pytest.raises(ColorError):
        composite_srgb("#ffffff", "#000000", 1.5)


def test_composite_changes_ratio_monotonically_for_dark_overlay():
    # 白底色 + 黑色蒙层，不透明度越高，黑字对比度越低
    r0 = contrast_ratio_from_rgb((0, 0, 0), composite_channels_srgb((255, 255, 255), (0, 0, 0), 0.0))
    r25 = contrast_ratio_from_rgb((0, 0, 0), composite_channels_srgb((255, 255, 255), (0, 0, 0), 0.25))
    r50 = contrast_ratio_from_rgb((0, 0, 0), composite_channels_srgb((255, 255, 255), (0, 0, 0), 0.5))
    assert r0 > r25 > r50
    assert r0 == pytest.approx(21.0)


def test_unrounded_judgment_uses_raw_ratio():
    # #777 对白底的真实比值约 4.4776：显示两位是 4.48，但对 4.5 必须判不达标
    raw = contrast_ratio("#777777", "#ffffff")
    assert f"{raw:.2f}" == "4.48"
    assert passes(raw, 4.5) is False
    assert passes(raw, 4.47) is True
    # 边界附近不做任何 epsilon 放宽
    assert passes(4.5, 4.5) is True
