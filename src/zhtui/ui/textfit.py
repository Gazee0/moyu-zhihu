"""按终端显示宽度（中文 2 格）折行、截断的小工具。"""

from __future__ import annotations

from rich.cells import cell_len

ELLIPSIS = "…"

# 中文排版里不该出现在行首的字符（标点可以"悬挂"在上一行末尾）
NO_LINE_START = set("，。、；：？！）】》」』’”…·%,.:;?!)]}>")


def split_two_lines(text: str, width: int) -> tuple[str, str]:
    """把文本拆成最多两行；第二行放不下时用省略号收尾。

    宽度按终端单元格算（一个汉字 2 格），避免中文标题被切在半个字上。
    """
    width = max(4, width)
    text = text.strip()
    if not text:
        return "", ""

    first = ""
    used = 0
    index = 0
    while index < len(text):
        char = text[index]
        char_width = cell_len(char)
        if used + char_width > width:
            break
        first += char
        used += char_width
        index += 1

    # 标点落在行首很难看：让它悬挂到上一行末尾（最多溢出 1~2 格）
    if first and index < len(text) and text[index] in NO_LINE_START:
        first += text[index]
        index += 1

    if index >= len(text):
        return first, ""

    # 第二行留 1 格给省略号
    budget = max(1, width - cell_len(ELLIPSIS))
    second = ""
    used = 0
    while index < len(text):
        char = text[index]
        char_width = cell_len(char)
        if used + char_width > budget:
            break
        second += char
        used += char_width
        index += 1

    second = second.rstrip()
    if index < len(text):
        second += ELLIPSIS
    return first, second


def pad_to(text: str, width: int) -> str:
    """右侧补空格到指定显示宽度（不足则返回原样）。"""
    gap = width - cell_len(text)
    return text + " " * gap if gap > 0 else text
