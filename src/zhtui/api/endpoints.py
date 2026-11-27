"""业务接口：热榜（B2 第一条竖线），后续块继续往这里加。"""

from __future__ import annotations

from typing import Any

from .client import API_V4, BASE, ApiError, AuthError, Client, RiskBlocked
from .models import HotItem

HOT_RANK = f"{API_V4}/creators/rank/hot"
HOT_BILLBOARD = f"{BASE}/api/v3/feed/topstory/hot-lists/total"

# 带这些头才会返回 title_area / excerpt_area / image_area 等区块
HOT_HEADERS = {
    "referer": f"{BASE}/hot",
    "x-requested-with": "fetch",
    "x-api-version": "3.0.76",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}


def fetch_hot(client: Client, limit: int = 50) -> list[HotItem]:
    """热榜（与 zhihu.com/hot 网页一致的全站榜单）。

    主接口 `hot-lists/total` 就是网页版那个榜，带「914 万热度」这类文案；
    失败时退回创作者热榜（另一套排序，字段也不同）。
    登录失效与风控要原样抛出，不能当成"接口坏了"去走备用。
    """
    try:
        data = client.get(
            HOT_BILLBOARD, params={"limit": limit, "desktop": "true"}, headers=HOT_HEADERS
        )
        items = _collect(data, HotItem.from_billboard)
        if items:
            return items
    except (AuthError, RiskBlocked):
        raise
    except ApiError:
        pass

    data = client.get(HOT_RANK, params={"domain": 0, "limit": limit})
    return _collect(data, HotItem.from_rank)


def _collect(data: Any, parser) -> list[HotItem]:
    if not isinstance(data, dict):
        return []
    rows = data.get("data")
    if not isinstance(rows, list):
        return []
    items: list[HotItem] = []
    seen: set[str] = set()
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        item = parser(raw)
        if item and item.qid not in seen:
            seen.add(item.qid)
            items.append(item)
    return items
