"""按主题算三级文字颜色：标题 / 用户名 / 正文，由前景色和背景混合得到。"""

from __future__ import annotations

from textual.color import Color


def _background(app) -> Color:
    """取配色的基准底色：屏幕透明时（直接用终端背景）退到主题里的 background。"""
    background = app.screen.styles.background
    if isinstance(background, Color) and background.a > 0:
        return background
    theme_background = app.theme_variables.get("background")
    return Color.parse(theme_background) if theme_background else Color(21, 23, 28)


def _mix(app, ratio: float) -> str:
    foreground = Color.parse(app.theme_variables.get("foreground") or "#e0e0e0")
    background = _background(app)
    mixed = Color(
        round(foreground.r * ratio + background.r * (1 - ratio)),
        round(foreground.g * ratio + background.g * (1 - ratio)),
        round(foreground.b * ratio + background.b * (1 - ratio)),
    )
    return f"#{mixed.r:02x}{mixed.g:02x}{mixed.b:02x}"


def title(app) -> str:
    """标题：亮，但不至于刺眼。"""
    return _mix(app, 0.9)


def name(app) -> str:
    """用户名：浅亮，比标题暗一档。"""
    return _mix(app, 0.78)


def body(app) -> str:
    """正文：不亮，让眼睛歇着。"""
    return _mix(app, 0.55)
