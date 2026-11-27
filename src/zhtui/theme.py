"""Textual 主题定义：深色 / 浅色。

配色取自参考项目 zhihu-tui（MIT）并微调，保证正文、引用、代码块对比度足够。
B7 会补上高对比主题。
"""

from __future__ import annotations

from textual.theme import Theme

# Textual 的默认设计变量里 $block-cursor-text-style 是 bold，所以列表"选中项"会整行加粗。
# 这里统一改成不加粗：选中只用左侧竖线 / 底色提示，字形不作变化。
NO_BOLD_SELECTION = {
    "block-cursor-text-style": "none",
    "block-cursor-blurred-text-style": "none",
}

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
    variables=dict(NO_BOLD_SELECTION),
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
    variables=dict(NO_BOLD_SELECTION),
)

THEMES: dict[str, Theme] = {"light": LIGHT, "dark": DARK}
