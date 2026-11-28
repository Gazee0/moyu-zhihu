"""统一的底部快捷键栏。

各页面照常写 BINDINGS，这里负责按固定顺序展示：页面之间只有「有哪些键」不同，
顺序永远一致（见 common.KEY_ORDER）。
"""

from __future__ import annotations

from rich.text import Text
from textual.widgets import Static

from .common import KEY_ORDER


class ShortcutBar(Static):
    """按统一顺序渲染当前页面的按键提示。"""

    DEFAULT_CSS = """
    ShortcutBar {
        dock: bottom;
        height: 1;
        background: transparent;
    }
    """

    keys: list[str]

    def on_mount(self) -> None:
        self.keys = []
        self.screen.bindings_updated_signal.subscribe(self, self._refresh)
        self._refresh()

    def on_unmount(self) -> None:
        self.screen.bindings_updated_signal.unsubscribe(self)

    def _entries(self) -> list[tuple[str, str, str]]:
        """(key, key_display, description)：同一动作只留排序最靠前的键。"""
        by_action: dict[str, list[tuple[str, str, str]]] = {}
        for _node, binding, enabled, _tooltip in self.screen.active_bindings.values():
            if not binding.show or not enabled:
                continue
            by_action.setdefault(binding.action, []).append(
                (binding.key, self.app.get_key_display(binding), binding.description)
            )
        entries = [min(group, key=self._rank) for group in by_action.values()]
        return sorted(entries, key=self._rank)

    @staticmethod
    def _rank(entry: tuple[str, str, str]) -> tuple[int, str]:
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
        key_style = self._key_style()
        for position, (_key, display, description) in enumerate(self._entries()):
            if position:
                text.append("   ")
            text.append(display, style=key_style)
            self.keys.append(display)
            if description:
                text.append(" " + description)
        self.update(text)
