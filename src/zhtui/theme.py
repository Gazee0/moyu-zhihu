"""Textual 主题定义：深色 / 浅色。

配色取自参考项目 zhihu-tui（MIT）并微调，保证正文、引用、代码块对比度足够。
B7 会补上高对比主题。
"""

from __future__ import annotations

from textual.theme import Theme

LIGHT = Theme(
    name="light",
    primary="#1f5fbf",
    secondary="#5b6b7c",
    accent="#b45309",
    warning="#b45309",
    error="#b91c1c",
    success="#15803d",
    foreground="#1c1e21",
    background="#f6f7f9",
    surface="#eceff3",
    panel="#e2e6ec",
    dark=False,
)

DARK = Theme(
    name="dark",
    primary="#6cb2ff",
    secondary="#8a94a6",
    accent="#ffb454",
    warning="#ffb454",
    error="#ff7b72",
    success="#7ee787",
    foreground="#d7dae0",
    background="#15171c",
    surface="#1c1f26",
    panel="#262a33",
    dark=True,
)

THEMES: dict[str, Theme] = {"light": LIGHT, "dark": DARK}
