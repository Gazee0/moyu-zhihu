"""端到端：登录页在真实尺寸下导出的画面，二维码必须能被解码。

防的是"看起来像二维码但扫不出来"。做法是让 Textual 导出 SVG，把里面的色块
重建成位图，再用 zxing 解码，断言内容就是二维码链接。
"""

from __future__ import annotations

import asyncio
import time
import xml.etree.ElementTree as ET

import pytest

from zhtui.auth.qrcode_flow import Challenge, LoginState, PollResult
from zhtui.config import Config

np = pytest.importorskip("numpy")
zxingcpp = pytest.importorskip("zxingcpp")

LINK = "https://www.zhihu.com/account/scan/login/ZjY0YzM0ZTktOWQ3?/api/login/qrcode"


class FakeFlow:
    def __init__(self, *args, **kwargs) -> None:
        pass

    def begin(self) -> Challenge:
        return Challenge(token="tok", link=LINK, expires_at=0)

    def check(self, challenge: Challenge) -> PollResult:
        return PollResult(LoginState.WAITING, "等待扫码")

    def close(self) -> None:
        pass


def _rasterize(svg: str) -> "np.ndarray":
    """把 SVG 里的黑白矩形重建成位图（文字是字形，不影响二维码）。"""
    root = ET.fromstring(svg)
    ns = {"s": "http://www.w3.org/2000/svg"}
    rects = root.findall(".//s:rect", ns)
    view_box = root.get("viewBox", "").split()
    height = int(float(view_box[3])) if len(view_box) == 4 else 1200
    width = int(float(view_box[2])) if len(view_box) == 4 else 900

    canvas = np.full((height + 40, width + 40, 3), 255, dtype=np.uint8)
    for rect in rects:
        fill = rect.get("fill") or ""
        if fill not in ("#000000", "#ffffff"):
            continue
        try:
            x = float(rect.get("x", 0))
            y = float(rect.get("y", 0))
            w = float(rect.get("width", 0))
            h = float(rect.get("height", 0))
        except ValueError:
            continue
        color = 0 if fill == "#000000" else 255
        canvas[int(y) : int(y + h), int(x) : int(x + w)] = color
    return canvas


def test_login_qr_is_scannable(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZHTUI_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr("zhtui.ui.login.QrLogin", FakeFlow)
    monkeypatch.setattr("zhtui.ui.login.POLL_INTERVAL", 0.01)

    from zhtui.app import ZhtuiApp

    async def run() -> str:
        app = ZhtuiApp(config=Config(), session=None)
        async with app.run_test(size=(73, 53)) as pilot:
            deadline = time.time() + 4
            while time.time() < deadline:
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#qr").content:
                    break
            return app.export_screenshot()

    svg = asyncio.run(run())
    canvas = _rasterize(svg)
    results = zxingcpp.read_barcodes(
        canvas[:, :, 0], formats=zxingcpp.BarcodeFormat.QRCode, try_rotate=True, try_downscale=True
    )
    assert results, "登录页里的二维码解不出来"
    assert results[0].text == LINK
