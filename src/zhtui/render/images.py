"""把图片画进终端：下载 → 缩放 → 半块字符 + 真彩色。

每个字符用 `▀`：上半像素做前景色、下半像素做背景色。图片不要求像素级精确，
字形占不满半格也只会有轻微色带，不影响观感。

磁盘缓存按 URL 哈希，内存缓存按 (url, 宽, 高)。
"""

from __future__ import annotations

import hashlib
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path

import requests
from PIL import Image
from rich.text import Text

from ..config import cache_dir

TIMEOUT = 10
MAX_MEMORY = 40

_lock = threading.Lock()
_memory: "OrderedDict[tuple[str, int, int], Text]" = OrderedDict()

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/145.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.zhihu.com/",
    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
}


def cache_path(url: str) -> Path:
    """缓存路径；缓存目录不可写时退到系统临时目录。"""
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()
    for base in (cache_dir() / "img", Path(tempfile.gettempdir()) / "zhtui-img"):
        try:
            base.mkdir(parents=True, exist_ok=True)
            return base / f"{digest}.img"
        except OSError:
            continue
    return Path(tempfile.gettempdir()) / f"zhtui-{digest}.img"


def fetch(url: str) -> Path | None:
    """下载到磁盘缓存；失败返回 None（调用方静默降级）。"""
    if url.startswith("file://"):  # 本地图片（测试/调试用）
        local = Path(url[7:])
        return local if local.exists() else None
    path = cache_path(url)
    if path.exists() and path.stat().st_size > 0:
        return path
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(resp.content)
        tmp.replace(path)
        return path
    except Exception:
        return None


def to_text(url: str, cols: int, max_rows: int = 12) -> Text | None:
    """渲染成 cols 列、最多 max_rows 行。失败返回 None。"""
    cols = max(4, cols)
    max_rows = max(1, max_rows)
    key = (url, cols, max_rows)
    with _lock:
        cached = _memory.get(key)
        if cached is not None:
            _memory.move_to_end(key)
            return cached

    path = fetch(url)
    if path is None:
        return None

    try:
        with Image.open(path) as image:
            image = image.convert("RGB")
            width, height = image.size
            if not width or not height:
                return None
            # 一个字符 = 1 像素宽 × 2 像素高；按字符高约为宽 2 倍还原比例
            pixel_height = max(2, round(cols * height / width))
            rows = min(max_rows, max(1, pixel_height // 2))
            pixel_height = rows * 2
            image = image.resize((cols, pixel_height), Image.LANCZOS)
            art = Text(no_wrap=True)
            for y in range(0, pixel_height, 2):
                for x in range(cols):
                    top = image.getpixel((x, y))
                    bottom = image.getpixel((x, y + 1))
                    art.append("▀", style=_style(top, bottom))
                if y + 2 < pixel_height:
                    art.append("\n")
    except Exception:
        return None

    with _lock:
        _memory[key] = art
        _memory.move_to_end(key)
        while len(_memory) > MAX_MEMORY:
            _memory.popitem(last=False)
    return art


def _style(top, bottom) -> str:
    return f"#{top[0]:02x}{top[1]:02x}{top[2]:02x} on #{bottom[0]:02x}{bottom[1]:02x}{bottom[2]:02x}"
