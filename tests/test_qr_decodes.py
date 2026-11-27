"""回归测试：把我们画出来的点阵还原成图片，真的能被解码。

这一步防的是"看起来像二维码但扫不出来"——之前踩过的坑。
"""

from __future__ import annotations

import pytest

from zhtui.auth import qr_render

zxingcpp = pytest.importorskip("zxingcpp")
np = pytest.importorskip("numpy")

LINK = "https://www.zhihu.com/account/scan/login/ZjY0YzM0ZTktOWQ3?/api/login/qrcode"


def decode(px_w: int, px_h: int, quiet: int) -> str:
    g = np.array(qr_render.grid(LINK, quiet=quiet), dtype=np.uint8)
    img = np.kron((1 - g) * 255, np.ones((px_h, px_w), dtype=np.uint8))
    img = np.pad(img, 32, constant_values=255)
    results = zxingcpp.read_barcodes(img, formats=zxingcpp.BarcodeFormat.QRCode)
    return results[0].text if results else ""


def test_square_modules_decode() -> None:
    assert decode(8, 8, quiet=2) == LINK


def test_double_wide_modules_decode() -> None:
    """2 字符/模块：宽 2 倍、高 1 倍。"""
    assert decode(16, 8, quiet=2) == LINK


def test_stretched_modules_decode() -> None:
    """窄屏模式：模块被拉成 2:1 高，解码器仍应认得。"""
    assert decode(8, 16, quiet=1) == LINK
