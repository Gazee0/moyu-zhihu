"""把二维码画到终端里。

为什么不用半块字符 `▀`：它假设终端把字形精确画满半个字符高度。浏览器类终端
（xterm.js 等）受行高/字体影响，字形可能只占半格的一部分，模块边界就会错位，
二维码因此扫不出来——这是实测踩过的坑。

现在的做法：**每个模块 = 一个空格 + 背景色**。空格没有字形，整格就是背景色，
边界永远精确，不依赖字体。

两种排布：
- `double=True`：每个模块 2 个字符宽，模块接近正方形（最好扫，但更宽）
- `double=False`：每个模块 1 个字符宽，垂直方向被拉长成 2:1（宽屏不够时用，
  zxing 这类解码器能正确处理这种等比拉伸）
"""

from __future__ import annotations

import qrcode
from rich.text import Text

DARK = "#000000"
LIGHT = "#ffffff"


def matrix(text: str, ecc: str = "M") -> list[list[bool]]:
    """生成二维码点阵，True 表示黑块。不带静区。"""
    level = {"L": qrcode.constants.ERROR_CORRECT_L,
             "M": qrcode.constants.ERROR_CORRECT_M,
             "Q": qrcode.constants.ERROR_CORRECT_Q,
             "H": qrcode.constants.ERROR_CORRECT_H}[ecc]
    qr = qrcode.QRCode(border=0, error_correction=level)
    qr.add_data(text)
    qr.make(fit=True)
    return [[bool(cell) for cell in row] for row in qr.get_matrix()]


def grid(text: str, quiet: int = 2, ecc: str = "M") -> list[list[bool]]:
    src = matrix(text, ecc)
    width = len(src[0]) + quiet * 2
    out: list[list[bool]] = [[False] * width for _ in range(quiet)]
    for row in src:
        out.append([False] * quiet + row + [False] * quiet)
    out.extend([[False] * width for _ in range(quiet)])
    return out


def dimensions(text: str, quiet: int = 2, double: bool = False, ecc: str = "M") -> tuple[int, int]:
    """返回渲染占用的（字符列数, 文本行数）。"""
    g = grid(text, quiet, ecc)
    return len(g[0]) * (2 if double else 1), len(g)


def render(text: str, quiet: int = 2, double: bool = False, ecc: str = "M") -> Text:
    """把二维码画成带背景色的空格。"""
    g = grid(text, quiet, ecc)
    cell = "  " if double else " "
    art = Text(no_wrap=True)
    for y, row in enumerate(g):
        for dark in row:
            art.append(cell, style="on " + (DARK if dark else LIGHT))
        if y + 1 < len(g):
            art.append("\n")
    return art


def render_plain(text: str, quiet: int = 2, ecc: str = "M") -> str:
    """无色版本，测试与排查用。"""
    g = grid(text, quiet, ecc)
    return "\n".join("".join("##" if c else "  " for c in row) for row in g)


# 依次尝试：正方形模块（好扫）→ 降纠错级别 → 收窄静区 → 1 字符宽（垂直拉伸）
_LAYOUTS = (
    ("double", 2, "M"),
    ("double", 2, "L"),
    ("double", 1, "M"),
    ("double", 1, "L"),
    ("single", 2, "M"),
    ("single", 1, "L"),
)


def fit(text: str, width: int, height: int, *, chrome: int = 5) -> tuple[Text, str] | None:
    """按终端尺寸挑一种能放下的画法。返回 (图画, 说明) 或 None。"""
    for mode, quiet, ecc in _LAYOUTS:
        double = mode == "double"
        cols, rows = dimensions(text, quiet, double, ecc)
        if cols <= width - 2 and rows <= height - chrome:
            label = "正方形模块" if double else "窄屏拉伸"
            return render(text, quiet, double, ecc), f"{label} · {cols}×{rows}"
    return None


def save_png(text: str, path) -> bool:
    """另存一张 PNG，给"终端画不下/画不好"的情况兜底。"""
    try:
        import qrcode as _qrcode

        img = _qrcode.make(text)
        path.parent.mkdir(parents=True, exist_ok=True)
        img.save(path)
        return True
    except Exception:
        return False
