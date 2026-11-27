"""按显示宽度折行：中文算 2 格，不在半个字上切。"""

from __future__ import annotations

from zhtui.ui.textfit import pad_to, split_two_lines


def test_short_text_stays_on_one_line() -> None:
    assert split_two_lines("短标题", 20) == ("短标题", "")


def test_blank_text() -> None:
    assert split_two_lines("   ", 20) == ("", "")


def test_long_text_uses_two_lines_with_ellipsis() -> None:
    title = "如何看待上海一女教师上课时被老鼠钻进裤子，强忍恐惧隔裤捏鼠上完整节课？"
    first, second = split_two_lines(title, 20)
    assert first and second.endswith("…")
    assert len(first) + len(second) < len(title)


def test_cjk_counts_as_two_cells() -> None:
    first, _ = split_two_lines("汉字汉字汉字", 10)
    assert first == "汉字汉字汉"  # 每字 2 格，10 格正好 5 个字


def test_no_mid_character_split() -> None:
    """任何宽度下，两行都是原文的连续前缀，不会切坏字符。"""
    title = "一二三四五六七八九十甲乙丙"
    for width in range(4, 30):
        first, second = split_two_lines(title, width)
        assert "…" not in first
        assert title.startswith(first)
        rest = second.removesuffix("…")
        assert title[len(first) :].startswith(rest)
        assert first + rest == title[: len(first) + len(rest)]


def test_second_line_leaves_room_for_ellipsis() -> None:
    first, second = split_two_lines("甲乙丙丁戊己庚辛壬癸子丑寅卯", 8)
    assert len(second) <= 4  # 8 格 - 省略号 1 格 => 最多 3.5 个字


def test_pad_to() -> None:
    assert pad_to("ab", 5) == "ab   "
    assert pad_to("甲乙", 3) == "甲乙"  # 已超宽，不截断


def test_punctuation_does_not_start_second_line() -> None:
    """逗号不能跑到行首：应悬挂在上一行末尾。"""
    title = "如何看待蔡磊进入渐冻症终末期，其妻子称上次与蔡磊见面全程没有说话"
    first, second = split_two_lines(title, 28)
    assert first.endswith("，")
    assert not second.startswith("，")


def test_every_width_avoids_leading_punctuation() -> None:
    title = "一二三，四五六。七八九、十甲乙丙"
    for width in range(4, 30):
        _, second = split_two_lines(title, width)
        assert not (second and second[0] in "，。、；：？！"), f"width={width} -> {second!r}"
