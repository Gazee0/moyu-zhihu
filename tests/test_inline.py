"""终端图形能力探测。"""

from __future__ import annotations

import pytest

from zhtui.render import inline


def clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("TERM_PROGRAM", "TERM_PROGRAM_VERSION", "KITTY_WINDOW_ID", "TERM"):
        monkeypatch.delenv(key, raising=False)


def test_iterm2_new_enough_uses_sixel(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_env(monkeypatch)
    monkeypatch.setenv("TERM_PROGRAM", "iTerm.app")
    monkeypatch.setenv("TERM_PROGRAM_VERSION", "3.5.14")
    assert inline.detect() == "sixel"


def test_iterm2_old_is_unsupported(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_env(monkeypatch)
    monkeypatch.setenv("TERM_PROGRAM", "iTerm.app")
    monkeypatch.setenv("TERM_PROGRAM_VERSION", "3.4.20")
    assert inline.detect() is None


def test_kitty_uses_tgp(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_env(monkeypatch)
    monkeypatch.setenv("KITTY_WINDOW_ID", "1")
    assert inline.detect() == "tgp"


def test_ghostty_uses_tgp(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_env(monkeypatch)
    monkeypatch.setenv("TERM_PROGRAM", "ghostty")
    assert inline.detect() == "tgp"


def test_plain_terminal_unsupported(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_env(monkeypatch)
    monkeypatch.setenv("TERM", "xterm-256color")
    assert inline.detect() is None


def test_describe() -> None:
    assert inline.describe("sixel") == "Sixel"
    assert "不支持" in inline.describe(None)
