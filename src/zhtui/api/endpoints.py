"""知乎接口封装：热榜、推荐、问答、评论、文章。"""

from __future__ import annotations

from typing import Any

from .client import API_V4, BASE, ApiError, AuthError, Client, RiskBlocked
from .models import Answer, Article, Author, Comment, FeedItem, HotItem, Moment, Question, to_int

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
    "data[*].content,is_collapsed,collapse_reason,"
    "voteup_count,comment_count,favlists_count,created_time,updated_time,author,"
    "question.detail,question.title,question.answer_count,question.follower_count"
)


FEEDS_INCLUDE = (
    "data[*].content,data[*].is_collapsed,data[*].collapse_reason,"
    "data[*].voteup_count,data[*].comment_count,data[*].favlists_count,"
    "data[*].created_time,data[*].updated_time,data[*].author,"
    "data[*].question.title,data[*].question.detail"
)

# 阅读页的排序：default=网页的「默认排序」，created=网页的「按时间」
SORT_ORDERS = {"default": "default", "created": "updated", "updated": "updated"}


def _fetch_question_info(client: Client, qid: str) -> Question:
    """问题标题/描述/回答总数：借回答列表的第一条拿 question.* 和 paging.totals。"""
    data = client.get(
        f"{API_V4}/questions/{qid}/answers",
        params={"include": ANSWER_INCLUDE, "limit": 1, "offset": 0, "sort_by": "default"},
    )
    rows = data.get("data") if isinstance(data, dict) else None
    first = rows[0] if isinstance(rows, list) and rows else {}
    meta = first.get("question") if isinstance(first.get("question"), dict) else {}
    paging = data.get("paging") if isinstance(data, dict) else {}
    return Question(
        qid=str(qid),
        title=str(meta.get("title") or ""),
        detail_html=str(meta.get("detail") or ""),
        answer_count=to_int(meta.get("answer_count")) or to_int((paging or {}).get("totals")),
        follower_count=to_int(meta.get("follower_count")),
    )


def _feed_next(client: Client) -> dict[tuple[str, str], str]:
    cache = getattr(client, "_feed_next", None)
    if cache is None:
        cache = {}
        client._feed_next = cache
    return cache


def fetch_answers(
    client: Client,
    qid: str,
    *,
    offset: int = 0,
    limit: int = 10,
    sort_by: str = "default",
) -> tuple[Question, list[Answer], bool]:
    """问题详情 + 回答列表。

    顺手用网页真正的列表接口：`/questions/{qid}/feeds?order=default|updated`。
    `/questions/{qid}/answers` 的默认排序和网页不一致（网页的「默认排序」来自
    feeds），所以这里两份都用：feeds 出回答，answers 只拿问题信息和总数。
    翻页靠 `paging.next` 游标（feeds 不支持 offset），按顺序取下一页。
    返回 (问题, 回答列表, 是否还有更多)。
    """
    order = SORT_ORDERS.get(sort_by, "default")
    cache = _feed_next(client)
    key = (str(qid), order)

    question = Question(qid=str(qid))
    if offset == 0:
        question = _fetch_question_info(client, qid)
        cache.pop(key, None)
        data = client.get(
            f"{API_V4}/questions/{qid}/feeds",
            params={"offset": 0, "limit": limit, "order": order, "include": FEEDS_INCLUDE},
        )
    else:
        cursor = cache.get(key)
        if not cursor:
            return question, [], False
        data = client.get(cursor)

    rows = data.get("data") if isinstance(data, dict) else None
    rows = rows if isinstance(rows, list) else []
    answers: list[Answer] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        target = row.get("target") if isinstance(row.get("target"), dict) else None
        if not target:
            continue
        answers.append(_answer_of(target, qid=str(qid), question_title=question.title))

    paging = data.get("paging") if isinstance(data, dict) else {}
    next_url = (paging or {}).get("next") if isinstance(paging, dict) else None
    if next_url:
        cache[key] = str(next_url)
    return question, answers, bool(next_url)


def _answer_of(raw: dict, *, qid: str = "", question_title: str = "") -> Answer:
    """把接口里的单条回答 JSON 转成 Answer。"""
    author = raw.get("author") if isinstance(raw.get("author"), dict) else {}
    question = raw.get("question") if isinstance(raw.get("question"), dict) else {}
    return Answer(
        aid=str(raw.get("id") or ""),
        qid=str(question.get("id") or qid),
        question_title=str(question.get("title") or question_title),
        author=Author(
            name=str(author.get("name") or "匿名用户"),
            url_token=str(author.get("url_token") or ""),
            headline=str(author.get("headline") or ""),
        ),
        content_html=str(raw.get("content") or ""),
        collapsed=raw.get("is_collapsed") in (True, "true", "True", 1),
        collapse_reason=str(raw.get("collapse_reason") or ""),
        votes=to_int(raw.get("voteup_count")),
        comments=to_int(raw.get("comment_count")),
        favlists=to_int(raw.get("favlists_count")),
        created=to_int(raw.get("created_time")),
        updated=to_int(raw.get("updated_time")),
    )


ANSWER_DETAIL_INCLUDE = (
    "content,voteup_count,comment_count,favlists_count,created_time,updated_time,author,question"
)


def fetch_answer(client: Client, aid: str) -> Answer | None:
    """单条回答（推荐流经常不带正文，进阅读页时用它补齐）。"""
    data = client.get(f"{API_V4}/answers/{aid}", params={"include": ANSWER_DETAIL_INCLUDE})
    return _answer_of(data, qid="") if isinstance(data, dict) else None


ARTICLE_API = "https://zhuanlan.zhihu.com/api/articles"


def fetch_article(client: Client, article_id: str) -> Article | None:
    """单篇专栏文章。

    注意：`/api/v4/articles/{id}` 对网页 cookie 是 403（和 `/questions/{id}` 一样），
    专栏自己的接口是能用的，返回 title/content/author/voteup_count/created。
    """
    data = client.get(f"{ARTICLE_API}/{article_id}")
    return Article.from_raw(data, article_id) if isinstance(data, dict) else None


COMMENT_HEADERS = {
    "x-requested-with": "fetch",
    "x-zse-93": "101_3_3.0",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}


def fetch_comments(
    client: Client,
    aid: str,
    *,
    limit: int = 20,
    cursor: str | None = None,
    kind: str = "answer",
    order_by: str = "score",
) -> tuple[list[Comment], str | None, int]:
    """一级评论（v5 接口）。

    注意两点：
    - `offset` 是游标（形如 `5_11625638253_0`），首页不能传 0，否则返回空数组；
      后续页直接请求 `paging.next`。
    - `counts.total_counts` 统计的是**根评论 + 回复**，不是根评论数。

    返回 (评论, 下一页游标或 None, 总计数)。
    """
    if cursor:
        data = client.get(cursor, headers=COMMENT_HEADERS)
    else:
        data = client.get(
            f"{API_V4}/comment_v5/{kind}s/{aid}/root_comment",
            params={"order_by": order_by, "limit": limit},
            headers=COMMENT_HEADERS,
        )
    return _parse_comment_page(data)


def fetch_comments_bulk(
    client: Client,
    aid: str,
    *,
    pages: int = 5,
    kind: str = "answer",
    order_by: str = "score",
) -> tuple[list[Comment], str | None, int]:
    """把根评论批量拉下来（每页 20 条，接口按热度排序，前端不再重排）。

    kind 决定评论挂在什么内容上：answer → /comment_v5/answers/{id}/…，
    article → /comment_v5/articles/{id}/…。
    """
    comments: list[Comment] = []
    cursor: str | None = None
    total = 0
    for _ in range(max(1, pages)):
        batch, cursor, total = fetch_comments(
            client, aid, cursor=cursor, kind=kind, order_by=order_by
        )
        if not batch:
            break
        comments.extend(batch)
        if not cursor:
            break
    return comments, cursor, total


def fetch_child_comments(
    client: Client,
    cid: str,
    *,
    limit: int = 20,
    cursor: str | None = None,
) -> tuple[list[Comment], str | None, int]:
    """某条评论的回复（v5）。返回 (回复, 下一页游标或 None, 总计数)。"""
    if cursor:
        data = client.get(cursor, headers=COMMENT_HEADERS)
    else:
        data = client.get(
            f"{API_V4}/comment_v5/comment/{cid}/child_comment",
            params={"order_by": "score", "limit": limit},
            headers=COMMENT_HEADERS,
        )
    return _parse_comment_page(data)


def _parse_comment_page(data: Any) -> tuple[list[Comment], str | None, int]:
    rows = data.get("data") if isinstance(data, dict) else None
    rows = rows if isinstance(rows, list) else []
    comments = [c for c in (_comment_of(raw) for raw in rows if isinstance(raw, dict)) if c.cid]
    paging = data.get("paging") if isinstance(data, dict) else None
    cursor = None
    if isinstance(paging, dict) and not paging.get("is_end"):
        cursor = paging.get("next") or None
    counts = data.get("counts") if isinstance(data, dict) else None
    total = to_int(counts.get("total_counts")) if isinstance(counts, dict) else 0
    return comments, cursor, total


def _comment_of(raw: dict[str, Any]) -> Comment:
    author = raw.get("author") if isinstance(raw.get("author"), dict) else {}
    member = author.get("member") if isinstance(author.get("member"), dict) else {}
    name = str(member.get("name") or author.get("name") or "匿名用户")

    reply_to = ""
    target = raw.get("reply_to_author")
    if isinstance(target, dict):
        target_member = target.get("member") if isinstance(target.get("member"), dict) else {}
        reply_to = str(target_member.get("name") or target.get("name") or "")

    return Comment(
        cid=str(raw.get("id") or ""),
        author=name,
        content_html=str(raw.get("content") or ""),
        votes=to_int(raw.get("like_count")) or to_int(raw.get("vote_count")),
        created=to_int(raw.get("created_time")),
        child_count=to_int(raw.get("child_comment_count")),
        reply_to=reply_to,
        reply_to_id=str(raw.get("reply_comment_id") or ""),
    )


FEED_RECOMMEND = f"{BASE}/api/v3/feed/topstory/recommend"

FEED_HEADERS = {
    "referer": f"{BASE}/",
    "x-requested-with": "fetch",
    "x-api-version": "3.0.53",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}


def fetch_recommend(
    client: Client,
    *,
    next_url: str | None = None,
    limit: int = 10,
) -> tuple[list[FeedItem], str | None]:
    """推荐流。返回 (条目, 下一页地址)。

    首页带 `desktop=true` 拿网页版的数据；翻页直接用返回的 `paging.next`
    （带 after_id / session_token，别自己拼参数）。
    """
    if next_url:
        data = client.get(next_url, headers=FEED_HEADERS)
    else:
        data = client.get(
            FEED_RECOMMEND,
            params={"limit": limit, "desktop": "true"},
            headers=FEED_HEADERS,
        )

    rows = data.get("data") if isinstance(data, dict) else None
    rows = rows if isinstance(rows, list) else []
    items = [item for item in (FeedItem.from_raw(raw) for raw in rows if isinstance(raw, dict)) if item]

    paging = data.get("paging") if isinstance(data, dict) else None
    has_more = isinstance(paging, dict) and not paging.get("is_end")
    nxt = (paging.get("next") or None) if has_more else None
    return items, nxt


MOMENTS = f"{BASE}/api/v3/moments"
MOMENTS_HEADERS = {
    "referer": f"{BASE}/follow",
    "x-requested-with": "fetch",
    "x-api-version": "3.0.53",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}


def fetch_moments(
    client: Client,
    *,
    next_url: str | None = None,
    limit: int = 10,
) -> tuple[list[Moment], str | None]:
    """关注流（网页 zhihu.com/follow 的那份时间线）。返回 (动态列表, 下一页)。"""
    if next_url:
        data = client.get(next_url, headers=MOMENTS_HEADERS)
    else:
        data = client.get(
            MOMENTS,
            params={"limit": limit, "desktop": "true"},
            headers=MOMENTS_HEADERS,
        )
    rows = data.get("data") if isinstance(data, dict) else None
    rows = rows if isinstance(rows, list) else []
    items = [item for item in (Moment.from_raw(raw) for raw in rows if isinstance(raw, dict)) if item]
    paging = data.get("paging") if isinstance(data, dict) else {}
    cursor = (paging or {}).get("next") if isinstance(paging, dict) else None
    return items, str(cursor) if cursor else None
