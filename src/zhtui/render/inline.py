"""终端内联图片：按环境变量猜协议（sixel / Kitty TGP），不发查询序列。"""

from __future__ import annotations

import os
from typing import Literal

Protocol = Literal["sixel", "tgp"]

ITERM_SIXEL_VERSION = (3, 5)


def detect() -> Protocol | None:
    """返回当前终端可用的图形协议；不支持返回 None。"""
    program = os.environ.get("TERM_PROGRAM", "")
    version = os.environ.get("TERM_PROGRAM_VERSION", "")

    if program == "iTerm.app":
        return "sixel" if _at_least(version, ITERM_SIXEL_VERSION) else None
    if program == "ghostty" or os.environ.get("KITTY_WINDOW_ID"):
        return "tgp"
    if "sixel" in os.environ.get("TERM", "").lower():
        return "sixel"
    return None


def widget_class(protocol: Protocol):
    """按协议取 textual-image 的 Widget 类。"""
    from textual_image.widget import SixelImage, TGPImage

    return SixelImage if protocol == "sixel" else TGPImage


def describe(protocol: Protocol | None) -> str:
    return {"sixel": "Sixel", "tgp": "Kitty 图形协议"}.get(protocol or "", "不支持内联图片")


def _at_least(version: str, minimum: tuple[int, int]) -> bool:
    parts = version.split(".")
    try:
        major = int(parts[0])
        minor = int(parts[1]) if len(parts) > 1 else 0
    except (ValueError, IndexError):
        return False
    return (major, minor) >= minimum
