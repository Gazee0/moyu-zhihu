"""按终端显示宽度（中文 2 格）折行、截断的小工具。"""

from __future__ import annotations

import math

from rich.cells import cell_len
from rich.text import Text

ELLIPSIS = "…"

# 中文排版里不该出现在行首的字符（标点可以"悬挂"在上一行末尾）
NO_LINE_START = set("，。、；：？！）】》」』’”…·%,.:;?!)]}>")


def split_two_lines(text: str, width: int, *, hanging: bool = True) -> tuple[str, str]:
    """把文本拆成最多两行；第二行放不下时用省略号收尾。

    宽度按终端单元格算（一个汉字 2 格），避免中文标题被切在半个字上。

    hanging=True 时，换行处如果正好是标点，会把它悬挂到上一行末尾（最多
    超出 width 2 格），中文排版更好看；但热榜的 Label 是 nowrap，超宽会被
    当成多行撑出一条空白行，这种地方传 hanging=False，保证每行都不超宽。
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

    if index < len(text) and text[index] in NO_LINE_START:
        if hanging and first:
            # 标点落在行首很难看：让它悬挂到上一行末尾（最多溢出 1~2 格）
            first += text[index]
            index += 1
        elif index > 1 and first[-1].isascii() and not first[-1].isspace():
            # 不能悬挂：把上一行的英文/数字整段让到下一行（别拆开 "11%"）
            cut = index
            while cut > 1 and text[cut - 1].isascii() and not text[cut - 1].isspace():
                cut -= 1
            if cut > 1:
                first = text[:cut]
                index = cut
        elif index > 1 and not first[-1].isascii():
            # 不能悬挂：把上一行最后一个汉字让到下一行，标点就不会打头
            first = text[: index - 1]
            index -= 1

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


def clip_display_lines(text: Text, max_lines: int, width: int) -> Text:
    """把富文本裁到最多 max_lines 个**显示行**（考虑自动换行），保留样式。"""
    out = Text()
    used = 0
    truncated = False
    for line in text.split("\n"):
        span = max(1, math.ceil(cell_len(line.plain) / max(1, width))) if line.plain else 1
        if used + span > max_lines:
            remaining = max_lines - used
            if remaining > 0:
                part = Text()
                part.append_text(line)
                part.truncate(remaining * width - 1, overflow="ellipsis")
                if out.plain:
                    out.append("\n")
                out.append_text(part)
                truncated = True
            break
        if out.plain:
            out.append("\n")
        out.append_text(line)
        used += span
    if truncated and out.plain and not out.plain.rstrip().endswith("…"):
        out.append("…", style="dim")
    return out
