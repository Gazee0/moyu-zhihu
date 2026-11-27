"""选中项不加粗：主题变量与实际渲染样式。"""

from __future__ import annotations

import asyncio

from textual.app import App
from textual.widgets import Label, ListItem, ListView

from zhtui.theme import THEMES


def test_themes_disable_bold_block_cursor() -> None:
    """Textual 默认 $block-cursor-text-style 是 bold，我们自己两套主题必须关掉。"""
    assert THEMES
    for theme in THEMES.values():
        assert theme.variables["block-cursor-text-style"] == "none"
        assert theme.variables["block-cursor-blurred-text-style"] == "none"


class _ListApp(App):
    def compose(self):
        yield ListView(ListItem(Label("第一行")), ListItem(Label("第二行")), id="lv")


def test_highlighted_list_item_is_not_bold() -> None:
    """选中（高亮）的行，实际计算出来的 text_style 不能带 bold。"""

    async def run() -> None:
        app = _ListApp()
        for theme in THEMES.values():
            app.register_theme(theme)
        app.theme = "dark"
        async with app.run_test() as pilot:
            view = app.query_one("#lv", ListView)
            view.focus()
            view.index = 1
            await pilot.pause()
            highlighted = view.children[1]
            assert not highlighted.styles.text_style.bold
            for child in highlighted.children:
                assert not child.styles.text_style.bold

    asyncio.run(run())
