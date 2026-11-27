"""图片下载与磁盘缓存（渲染交给终端图形协议）。"""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

import requests

from ..config import cache_dir

TIMEOUT = 10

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
    if url.startswith("file://"):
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
