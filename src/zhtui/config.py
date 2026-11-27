"""配置读写：单一 JSON 文件，原子写入，坏数据自动回退默认值。

路径可用环境变量 ZHTUI_CONFIG_DIR 覆盖（测试用）。
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

APP_NAME = "zhtui"

THEMES = ("dark", "light")
IMAGE_MODES = ("none", "thumb")
PAGE_SIZES = (10, 20, 30)

DEFAULT_THEME = "dark"
DEFAULT_IMAGE_MODE = "thumb"
DEFAULT_PAGE_SIZE = 20


def config_dir() -> Path:
    """配置目录，优先读环境变量（便于测试与多实例）。"""
    override = os.environ.get("ZHTUI_CONFIG_DIR")
    return Path(override) if override else Path.home() / ".config" / APP_NAME


def config_file() -> Path:
    return config_dir() / "config.json"


def cache_dir() -> Path:
    """缓存目录（图片、二维码等），可用 ZHTUI_CACHE_DIR 覆盖。"""
    override = os.environ.get("ZHTUI_CACHE_DIR")
    if override:
        return Path(override)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / APP_NAME
    return Path.home() / ".cache" / APP_NAME


@dataclass(slots=True)
class Config:
    """用户设置。只放**偏好**，不放登录凭证。"""

    theme: str = DEFAULT_THEME
    image_mode: str = DEFAULT_IMAGE_MODE
    page_size: int = DEFAULT_PAGE_SIZE
    seen_onboarding: bool = False
    read_marks: list[str] = field(default_factory=list)

    def normalized(self) -> "Config":
        """把越界/损坏的字段收敛回合法值，保证 UI 永远拿到可用设置。"""
        marks = self.read_marks if isinstance(self.read_marks, list) else []
        return replace(
            self,
            theme=self.theme if self.theme in THEMES else DEFAULT_THEME,
            image_mode=self.image_mode if self.image_mode in IMAGE_MODES else DEFAULT_IMAGE_MODE,
            page_size=self.page_size if self.page_size in PAGE_SIZES else DEFAULT_PAGE_SIZE,
            read_marks=[
                str(x)
                for x in marks
                if isinstance(x, (str, int)) and not isinstance(x, bool)
            ][-500:],
        )

    def with_mark(self, item_id: str) -> "Config":
        """返回一个把 item_id 标记为已读的新配置（保持最近 500 个）。"""
        marks = [x for x in self.read_marks if x != item_id] + [item_id]
        return replace(self, read_marks=marks[-500:])

    @classmethod
    def load(cls) -> "Config":
        """读配置文件。文件不存在、无权限、内容损坏都退回默认值，绝不抛异常。"""
        path = config_file()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        known = {f for f in cls.__dataclass_fields__}
        payload: dict[str, Any] = {k: v for k, v in raw.items() if k in known}
        try:
            cfg = cls(**payload)
        except TypeError:
            return cls()
        return cfg.normalized()

    def save(self) -> None:
        """原子写入：先写同目录临时文件，再 os.replace，避免断电/中断留半个 JSON。"""
        path = config_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        payload = json.dumps(asdict(self.normalized()), ensure_ascii=False, indent=2)
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, path)


def update_config(**changes: Any) -> Config:
    """读-改-写一步到位，返回落盘后的配置。"""
    cfg = replace(Config.load().normalized(), **changes)
    cfg.save()
    return cfg
