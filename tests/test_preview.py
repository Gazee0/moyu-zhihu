"""右侧预览：标题、统计、摘要、配图。"""

from __future__ import annotations

import asyncio
import time

import pytest
from rich.text import Text

from zhtui.api.models import HotItem
from zhtui.config import Config
from zhtui.session import Session


def run_preview(item: HotItem, config: Config, expect: str, monkeypatch, timeout: float = 4.0):
    from zhtui.app import ZhtuiApp

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [item])

    async def go():
        app = ZhtuiApp(config=config, session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        text = ""
        async with app.run_test(size=(79, 50)) as pilot:
            deadline = time.time() + timeout
            while time.time() < deadline:
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    text = app.screen.query_one("#preview-body").content.plain
                except Exception:
                    continue
                if expect in text:
                    break
        return text

    return asyncio.run(go())


ITEM = HotItem(
    qid="2109172404547228699",
    title="如何看待蔡磊进入渐冻症终末期？",
    heat="709 万热度",
    answers=145,
    excerpt="蔡磊已进入渐冻症终末期，其妻子称没办法接受他现在的样子。",
    image_url="https://picx.zhimg.com/v2-abc_720w.webp",
)


def test_preview_shows_excerpt_and_image(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fake_thumb(url: str, cols: int, max_rows: int = 10) -> Text:
        calls.append(url)
        return Text("▀▀▀ 缩略图")

    monkeypatch.setattr("zhtui.ui.home.images.to_text", fake_thumb)
    text = run_preview(ITEM, Config(), "缩略图", monkeypatch)

    assert "709 万热度" in text
    assert "145 回答" in text
    assert "蔡磊已进入渐冻症终末期" in text
    assert "▀▀▀ 缩略图" in text
    assert calls == [ITEM.image_url]


def test_preview_skips_image_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        "zhtui.ui.home.images.to_text",
        lambda url, cols, max_rows=10: calls.append(url) or Text("▀▀▀"),
    )
    text = run_preview(ITEM, Config(image_mode="none"), "蔡磊已进入渐冻症终末期", monkeypatch)
    assert "蔡磊已进入渐冻症终末期" in text
    assert calls == []


def test_preview_without_excerpt(monkeypatch: pytest.MonkeyPatch) -> None:
    item = HotItem(qid="2", title="标题二", heat="1 万热度")
    monkeypatch.setattr("zhtui.ui.home.images.to_text", lambda *a, **k: None)
    text = run_preview(item, Config(), "标题二", monkeypatch)
    assert "标题二" in text
    assert "zhihu.com/question/2" in text
