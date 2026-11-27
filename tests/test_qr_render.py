"""二维码渲染：尺寸一致、静区、颜色、自适应选型。"""

from __future__ import annotations

from zhtui.auth import qr_render

LINK = "https://www.zhihu.com/account/scan/login/abc123?/api/login/qrcode"


def test_matrix_is_square_and_has_data() -> None:
    m = qr_render.matrix(LINK)
    assert m and len(m) == len(m[0])
    assert any(any(row) for row in m)


def test_dimensions_match_plain_rendering() -> None:
    cols, rows = qr_render.dimensions(LINK, quiet=2)
    plain = qr_render.render_plain(LINK, quiet=2).split("\n")
    assert len(plain) == rows
    assert len(plain[0]) == cols * 2  # 每模块 2 个字符


def test_quiet_zone_grows_by_two_modules() -> None:
    small = qr_render.dimensions(LINK, quiet=0)
    big = qr_render.dimensions(LINK, quiet=3)
    assert big[0] - small[0] == 6
    assert big[1] - small[1] == 6


def test_double_mode_is_twice_as_wide() -> None:
    single = qr_render.dimensions(LINK, quiet=1, double=False)
    double = qr_render.dimensions(LINK, quiet=1, double=True)
    assert double[0] == single[0] * 2
    assert double[1] == single[1]


def test_colors_are_explicit_on_every_cell() -> None:
    """每格都显式给背景色，不依赖终端字体画半块。"""
    art = qr_render.render(LINK, quiet=1)
    styles = {str(span.style) for span in art.spans}
    assert any("#000000" in s for s in styles)
    assert any("#ffffff" in s for s in styles)
    assert "▀" not in art.plain


def test_fit_prefers_square_when_roomy() -> None:
    fitted = qr_render.fit(LINK, 100, 60, chrome=5)
    assert fitted is not None
    art, label = fitted
    assert "正方形" in label


def test_fit_falls_back_to_stretched_when_narrow() -> None:
    fitted = qr_render.fit(LINK, 50, 60, chrome=5)
    assert fitted is not None
    _, label = fitted
    assert "拉伸" in label


def test_fit_returns_none_when_too_small() -> None:
    assert qr_render.fit(LINK, 30, 15, chrome=5) is None


def test_fit_respects_budget() -> None:
    art, _ = qr_render.fit(LINK, 73, 53, chrome=5)
    lines = art.plain.split("\n")
    assert len(lines) + 5 <= 53
    assert max(len(line) for line in lines) + 2 <= 73
