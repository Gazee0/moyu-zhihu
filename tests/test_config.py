"""配置模块测试：默认值、往返、坏数据回退、原子写。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from zhtui.config import (
    DEFAULT_IMAGE_MODE,
    DEFAULT_PAGE_SIZE,
    DEFAULT_THEME,
    Config,
    config_file,
    update_config,
)


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("ZHTUI_CONFIG_DIR", str(tmp_path))
    return tmp_path


def test_defaults_when_missing() -> None:
    cfg = Config.load()
    assert cfg.theme == DEFAULT_THEME
    assert cfg.image_mode == DEFAULT_IMAGE_MODE
    assert cfg.page_size == DEFAULT_PAGE_SIZE
    assert cfg.read_marks == []


def test_roundtrip(tmp_path: Path) -> None:
    cfg = Config(theme="light", image_mode="thumb", page_size=30)
    cfg.save()
    assert json.loads(config_file().read_text())["theme"] == "light"
    loaded = Config.load()
    assert (loaded.theme, loaded.image_mode, loaded.page_size) == ("light", "thumb", 30)


def test_invalid_values_fall_back() -> None:
    config_file().write_text(
        json.dumps({"theme": "neon", "image_mode": "hologram", "page_size": 999}),
        encoding="utf-8",
    )
    cfg = Config.load()
    assert cfg.theme == DEFAULT_THEME
    assert cfg.image_mode == DEFAULT_IMAGE_MODE
    assert cfg.page_size == DEFAULT_PAGE_SIZE


def test_corrupt_file_does_not_raise() -> None:
    config_file().write_text("{not json", encoding="utf-8")
    assert Config.load().theme == DEFAULT_THEME


def test_unknown_keys_ignored() -> None:
    config_file().write_text(
        json.dumps({"theme": "light", "future_option": True}), encoding="utf-8"
    )
    assert Config.load().theme == "light"


def test_save_is_atomic_no_tmp_left(tmp_path: Path) -> None:
    Config(theme="light").save()
    assert config_file().exists()
    assert not list(tmp_path.glob("*.tmp"))


def test_update_config_persists(tmp_path: Path) -> None:
    cfg = update_config(page_size=10)
    assert cfg.page_size == 10
    assert Config.load().page_size == 10


def test_with_mark_dedupes_and_keeps_recent() -> None:
    cfg = Config(read_marks=[f"q{i}" for i in range(500)])
    marked = cfg.with_mark("q10")
    assert marked.read_marks[-1] == "q10"
    assert marked.read_marks.count("q10") == 1
    assert len(marked.read_marks) == 500


def test_read_marks_wrong_type_falls_back_to_list() -> None:
    config_file().write_text(json.dumps({"read_marks": "not-a-list"}), encoding="utf-8")
    assert Config.load().read_marks == []


def test_read_marks_keeps_strings_and_ints_only() -> None:
    config_file().write_text(
        json.dumps({"read_marks": [1, "a", None, True, {"x": 1}]}), encoding="utf-8"
    )
    assert Config.load().read_marks == ["1", "a"]
