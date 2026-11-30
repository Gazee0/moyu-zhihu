"""统一的底部快捷键栏。

各页面照常写 BINDINGS，这里负责按固定顺序展示：页面之间只有「有哪些键」不同，
顺序永远一致（见 common.KEY_ORDER）。点某一项等同按下对应的键。
"""

from __future__ import annotations

from rich.cells import cell_len
from rich.text import Text
from textual import events
from textual.widgets import Static

from .common import KEY_ORDER


class ShortcutBar(Static):
    """按统一顺序渲染当前页面的按键提示，并支持鼠标点击。"""

    DEFAULT_CSS = """
    ShortcutBar {
        dock: bottom;
        height: 1;
        background: transparent;
    }
    """

    keys: list[str]
    # 每一项的点击命中区：(起始列, 结束列, action, action 所属节点)
    _hits: list[tuple[int, int, str, object]]

    def on_mount(self) -> None:
        self.keys = []
        self._hits = []
        self.screen.bindings_updated_signal.subscribe(self, self._refresh)
        self._refresh()

    def on_unmount(self) -> None:
        self.screen.bindings_updated_signal.unsubscribe(self)

    def _entries(self) -> list[tuple[str, str, str, str, object]]:
        """(key, key_display, description, action, namespace)：同一动作只留排序最靠前的键。"""
        by_action: dict[str, list[tuple[str, str, str, str, object]]] = {}
        for node, binding, enabled, _tooltip in self.screen.active_bindings.values():
            if not binding.show or not enabled:
                continue
            by_action.setdefault(binding.action, []).append(
                (
                    binding.key,
                    self.app.get_key_display(binding),
                    binding.description,
                    binding.action,
                    node,
                )
            )
        entries = [min(group, key=self._rank) for group in by_action.values()]
        return sorted(entries, key=self._rank)

    @staticmethod
    def _rank(entry: tuple[str, str, str, str, object]) -> tuple[int, str]:
        key = entry[0]
        try:
            return (KEY_ORDER.index(key), key)
        except ValueError:
            return (len(KEY_ORDER), key)

    def _key_style(self) -> str:
        """和 Textual 自带 Footer 一致：键用 $footer-key-foreground（主题 accent）。"""
        variables = getattr(self.app, "theme_variables", {}) or {}
        color = variables.get("footer-key-foreground") or self.app.current_theme.accent
        return f"bold {color}"

    def _refresh(self, *args: object) -> None:
        text = Text()
        self.keys = []
        self._hits = []
        key_style = self._key_style()
        column = 0
        for position, (_key, display, description, action, namespace) in enumerate(
            self._entries()
        ):
            if position:
                text.append("   ")
                column += 3
            start = column
            text.append(display, style=key_style)
            column += cell_len(display)
            if description:
                text.append(" " + description)
                column += 1 + cell_len(description)
            self.keys.append(display)
            self._hits.append((start, column, action, namespace))
        self.update(text)

    async def on_click(self, event: events.Click) -> None:
        """点底栏的某一项 = 按对应的键（整项都算命中区）。"""
        if event.button != 1:
            return
        for start, end, action, namespace in self._hits:
            if start <= event.x < end:
                event.stop()
                await self.app.run_action(action, namespace)
                return
