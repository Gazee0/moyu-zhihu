"""头像占位。

终端里没法把真头像和文字内联（Sixel 只能在固定位置整块绘制），所以用
一个按昵称哈希取色的圆点代替：同一个人永远是同一个颜色，扫列表时能靠
颜色快速区分说话人。
"""

from __future__ import annotations

import zlib

from rich.text import Text

# 深浅主题下都能看清的中等明度配色
PALETTE = (
    "#e06c75",  # 红
    "#61afef",  # 蓝
    "#98c379",  # 绿
    "#e5c07b",  # 黄
    "#c678dd",  # 紫
    "#56b6c2",  # 青
    "#d19a66",  # 橙
    "#7f9cf5",  # 靛
)

DOT = "● "


def color_for(name: str) -> str:
    return PALETTE[zlib.crc32((name or "?").encode("utf-8")) % len(PALETTE)]


def avatar(name: str) -> Text:
    """返回可拼进 Text 的「● 」头像块。"""
    return Text(DOT, style=color_for(name))
