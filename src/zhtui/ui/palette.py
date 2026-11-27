"""按主题算文字层级颜色。

高亮只留给"谁在说话"（用户名），正文一律降一级灰度，避免整页发亮。
"""

from __future__ import annotations

from textual.color import Color


def _background(app) -> Color:
    background = app.screen.styles.background
    return background if isinstance(background, Color) else Color(21, 23, 28)


def _mix(app, ratio: float) -> str:
    foreground = Color.parse(app.theme_variables.get("foreground") or "#e0e0e0")
    background = _background(app)
    mixed = Color(
        round(foreground.r * ratio + background.r * (1 - ratio)),
        round(foreground.g * ratio + background.g * (1 - ratio)),
        round(foreground.b * ratio + background.b * (1 - ratio)),
    )
    return f"#{mixed.r:02x}{mixed.g:02x}{mixed.b:02x}"


def strong(app) -> str:
    """用户名等需要突出的文字。"""
    return _mix(app, 1.0)


def muted(app) -> str:
    """正文：比用户名暗一级，不再抢眼。"""
    return _mix(app, 0.55)
