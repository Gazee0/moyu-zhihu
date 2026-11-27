"""业务接口：热榜（B2 第一条竖线），后续块继续往这里加。"""

from __future__ import annotations

from typing import Any

from .client import API_V4, BASE, ApiError, AuthError, Client, RiskBlocked
from .models import Answer, Author, Comment, HotItem, Question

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


ANSWER_INCLUDE = (
    "data[*].content,voteup_count,comment_count,created_time,updated_time,author,"
    "question.detail,question.title,question.answer_count,question.follower_count"
)


def fetch_answers(
    client: Client,
    qid: str,
    *,
    offset: int = 0,
    limit: int = 10,
    sort_by: str = "default",
) -> tuple[Question, list[Answer], bool]:
    """问题详情 + 回答列表。

    问题描述藏在回答列表的 `question.detail` 里——`/api/v4/questions/{id}` 已经
    被知乎收紧成 403 了，这里是实测可用的绕法。
    返回 (问题, 回答列表, 是否还有更多)。
    """
    data = client.get(
        f"{API_V4}/questions/{qid}/answers",
        params={
            "include": ANSWER_INCLUDE,
            "offset": offset,
            "limit": limit,
            "sort_by": sort_by,
        },
    )
    rows = data.get("data") if isinstance(data, dict) else None
    rows = rows if isinstance(rows, list) else []

    question = Question(qid=str(qid))
    answers: list[Answer] = []
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        meta = raw.get("question") if isinstance(raw.get("question"), dict) else {}
        if meta and not question.title:
            question.title = str(meta.get("title") or "")
            question.detail_html = str(meta.get("detail") or "")
            question.answer_count = _as_int(meta.get("answer_count"))
            question.follower_count = _as_int(meta.get("follower_count"))
        author = raw.get("author") if isinstance(raw.get("author"), dict) else {}
        answers.append(
            Answer(
                aid=str(raw.get("id") or ""),
                qid=str(qid),
                question_title=question.title,
                author=Author(
                    name=str(author.get("name") or "匿名用户"),
                    url_token=str(author.get("url_token") or ""),
                    headline=str(author.get("headline") or ""),
                ),
                content_html=str(raw.get("content") or ""),
                votes=_as_int(raw.get("voteup_count")),
                comments=_as_int(raw.get("comment_count")),
                created=_as_int(raw.get("created_time")),
                updated=_as_int(raw.get("updated_time")),
            )
        )

    paging = data.get("paging") if isinstance(data, dict) else None
    has_more = bool(paging.get("is_end") is False) if isinstance(paging, dict) else False
    return question, answers, has_more


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def fetch_comments(
    client: Client,
    aid: str,
    *,
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[Comment], bool]:
    """回答的一级评论（v4 接口）。

    为什么不用 v5：v5 字段更全（like_count、child_comment_count），但实测
    只返回约一半评论（73 条的总数只给 37 条），完整性更重要。
    v4 单页上限 20 条，也不支持排序参数，排序在前端做。
    """
    data = client.get(
        f"{API_V4}/answers/{aid}/comments",
        params={"limit": limit, "offset": offset},
    )
    rows = data.get("data") if isinstance(data, dict) else None
    rows = rows if isinstance(rows, list) else []
    comments = [c for c in (_comment_of(raw) for raw in rows if isinstance(raw, dict)) if c.cid]
    paging = data.get("paging") if isinstance(data, dict) else None
    has_more = bool(paging.get("is_end") is False) if isinstance(paging, dict) else False
    return comments, has_more


def fetch_comments_bulk(
    client: Client,
    aid: str,
    *,
    start: int = 0,
    pages: int = 10,
) -> tuple[list[Comment], bool]:
    """连拉多页（每页 20 条），供前端整体排序。"""
    comments: list[Comment] = []
    offset = start
    has_more = False
    for _ in range(max(1, pages)):
        batch, has_more = fetch_comments(client, aid, offset=offset, limit=20)
        if not batch:
            break
        comments.extend(batch)
        offset += len(batch)
        if not has_more:
            break
    return comments, has_more


def fetch_child_comments(
    client: Client,
    cid: str,
    *,
    limit: int = 20,
) -> tuple[list[Comment], bool]:
    """某条评论的回复。"""
    data = client.get(
        f"{API_V4}/comments/{cid}/child_comments",
        params={"limit": limit, "offset": 0},
    )
    rows = data.get("data") if isinstance(data, dict) else None
    rows = rows if isinstance(rows, list) else []
    replies = [c for c in (_comment_of(raw) for raw in rows if isinstance(raw, dict)) if c.cid]
    paging = data.get("paging") if isinstance(data, dict) else None
    has_more = bool(paging.get("is_end") is False) if isinstance(paging, dict) else False
    return replies, has_more


def _comment_of(raw: dict[str, Any]) -> Comment:
    author = raw.get("author") if isinstance(raw.get("author"), dict) else {}
    member = author.get("member") if isinstance(author.get("member"), dict) else {}
    name = str(member.get("name") or author.get("name") or "匿名用户")
    return Comment(
        cid=str(raw.get("id") or ""),
        author=name,
        content_html=str(raw.get("content") or ""),
        votes=_as_int(raw.get("like_count")) or _as_int(raw.get("vote_count")),
        created=_as_int(raw.get("created_time")),
        child_count=_as_int(raw.get("child_comment_count")),
    )
