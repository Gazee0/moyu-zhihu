"""接口返回的原始 JSON → dataclass。

原则：字段缺失一律给默认值，绝不让"某个字段没了"炸掉整个列表。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def _compact(value: float) -> str:
    """整数就不带小数点：91.0 万写成 91万，而不是 91.0万。"""
    if value >= 100 or float(value).is_integer():
        return f"{value:.0f}"
    return f"{value:.1f}"


def format_count(n: int) -> str:
    """12345 → 1.2万；9100000 → 910万；1.2e9 → 12亿。"""
    if n < 0:
        return ""
    if n < 10000:
        return str(n)
    if n < 100000000:
        return f"{_compact(n / 10000)}万"
    return f"{_compact(n / 100000000)}亿"


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def to_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


@dataclass(slots=True)
class HotItem:
    """热榜条目。两个接口的形态不一样，统一到这里。"""

    qid: str
    title: str
    heat: str = ""
    pv: int = 0
    answers: int = 0
    followers: int = 0
    excerpt: str = ""
    image_url: str = ""

    @classmethod
    def from_rank(cls, raw: dict[str, Any]) -> "HotItem | None":
        """`/api/v4/creators/rank/hot` 的形态：question + reaction。"""
        question = raw.get("question")
        if not isinstance(question, dict):
            return None
        reaction = raw.get("reaction") if isinstance(raw.get("reaction"), dict) else {}
        pv = to_int(reaction.get("new_pv"))
        heat = _text(raw.get("detail_text")) or (f"{format_count(pv)} 热度" if pv else "")
        item = cls(
            qid=str(question.get("id") or ""),
            title=_text(question.get("title")) or _text(question.get("highlight_title")),
            heat=heat,
            pv=pv,
            answers=to_int(reaction.get("new_answer_num")),
            followers=to_int(reaction.get("new_follow_num")),
        )
        return item if item.qid and item.title else None

    @classmethod
    def from_billboard(cls, raw: dict[str, Any]) -> "HotItem | None":
        """`/api/v3/feed/topstory/hot-lists/total` 的条目。

        有两种形态：
        - **区块形态**（带 `x-api-version` 等网页头时）：target 里只有
          title_area / excerpt_area / image_area / metrics_area / link，
          id 在 row.card_id（`Q_123`），回答数在 row.feed_specific；
        - **基础形态**：target 上直接带 id / title / answer_count。
        两者都归一到这里。
        """
        target = raw.get("target")
        if not isinstance(target, dict):
            return None

        def area(name: str) -> dict[str, Any]:
            block = target.get(name)
            return block if isinstance(block, dict) else {}

        feed = raw.get("feed_specific") if isinstance(raw.get("feed_specific"), dict) else {}
        title = (
            _text(area("title_area").get("text"))
            or _text(target.get("title"))
            or _text(target.get("excerpt"))
        )
        excerpt = _text(area("excerpt_area").get("text")) or _text(target.get("excerpt"))
        heat = _text(area("metrics_area").get("text")) or _text(raw.get("detail_text"))

        item = cls(
            qid=_qid_of(raw, target),
            title=title,
            heat=heat,
            answers=to_int(target.get("answer_count")) or to_int(feed.get("answer_count")),
            followers=to_int(target.get("follower_count")),
            excerpt=excerpt,
            image_url=_text(area("image_area").get("url")),
        )
        return item if item.qid and item.title else None


def _qid_of(raw: dict[str, Any], target: dict[str, Any]) -> str:
    """问题 id 可能在 card_id（Q_123）、target.id 或 target.link.url 里。"""
    card = _text(raw.get("card_id"))
    if card.startswith("Q_"):
        return card[2:]
    direct = target.get("id")
    if direct not in (None, ""):
        return str(direct)
    link = target.get("link")
    if isinstance(link, dict):
        url = _text(link.get("url"))
        if "/question/" in url:
            tail = url.split("/question/", 1)[1].split("?")[0].strip("/")
            if tail:
                return tail
    return ""


@dataclass(slots=True)
class FeedItem:
    """推荐流条目（回答或文章）。"""

    kind: str = "answer"        # answer | article
    item_id: str = ""
    qid: str = ""
    title: str = ""
    author: str = ""
    excerpt: str = ""
    votes: int = 0
    comments: int = 0
    favlists: int = 0
    created: int = 0
    image_url: str = ""
    url: str = ""
    content_html: str = ""

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.item_id}"

    @classmethod
    def from_raw(cls, raw: dict[str, Any]) -> "FeedItem | None":
        target = raw.get("target")
        if not isinstance(target, dict):
            return None
        kind = str(target.get("type") or "")
        if kind not in ("answer", "article"):
            return None

        item_id = str(target.get("id") or "")
        if not item_id:
            return None
        author = target.get("author") if isinstance(target.get("author"), dict) else {}
        question = target.get("question") if isinstance(target.get("question"), dict) else {}

        if kind == "answer":
            qid = str(question.get("id") or "")
            title = _text(question.get("title"))
            url = f"https://www.zhihu.com/question/{qid}/answer/{item_id}"
        else:
            qid = ""
            title = _text(target.get("title"))
            url = f"https://zhuanlan.zhihu.com/p/{item_id}"

        item = cls(
            kind=kind,
            item_id=item_id,
            qid=qid,
            title=title or _text(target.get("excerpt")) or "(无标题)",
            author=_text(author.get("name")) or "匿名用户",
            excerpt=_text(target.get("excerpt")) or _text(target.get("excerpt_new")),
            votes=to_int(target.get("voteup_count")),
            comments=to_int(target.get("comment_count")),
            favlists=to_int(target.get("favorite_count") or target.get("favlists_count")),
            created=to_int(target.get("created_time")),
            image_url=_text(target.get("thumbnail")) or _text(target.get("image_url")),
            url=url,
            content_html=_text(target.get("content")),
        )
        return item if item.title else None


@dataclass(slots=True)
class Author:
    name: str = "匿名用户"
    url_token: str = ""
    headline: str = ""


@dataclass(slots=True)
class Question:
    qid: str = ""
    title: str = ""
    detail_html: str = ""
    answer_count: int = 0
    follower_count: int = 0
    visit_count: int = 0
    topics: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Answer:
    aid: str = ""
    qid: str = ""
    question_title: str = ""
    author: Author = field(default_factory=Author)
    content_html: str = ""
    votes: int = 0
    comments: int = 0
    favlists: int = 0
    collapsed: bool = False
    collapse_reason: str = ""
    created: int = 0
    updated: int = 0


@dataclass(slots=True)
class Comment:
    cid: str = ""
    author: str = "匿名用户"
    content_html: str = ""
    votes: int = 0
    created: int = 0
    child_count: int = 0
    reply_to: str = ""          # 回复给谁（知乎"回复 @某某"）
    reply_to_id: str = ""       # 被回复评论的 id（用来查对方昵称）
    children: list["Comment"] = field(default_factory=list)


@dataclass(slots=True)
class Article:
    """知乎专栏文章（zhuanlan.zhihu.com/p/<id>）。"""

    article_id: str
    title: str = ""
    author: Author = field(default_factory=Author)
    content_html: str = ""
    votes: int = 0
    comments: int = 0
    favlists: int = 0
    created: int = 0
    updated: int = 0
    url: str = ""

    @classmethod
    def from_raw(cls, raw: dict[str, Any], article_id: str = "") -> "Article | None":
        if not isinstance(raw, dict):
            return None
        ident = str(raw.get("id") or article_id or "")
        if not ident:
            return None
        author = raw.get("author") if isinstance(raw.get("author"), dict) else {}
        return cls(
            article_id=ident,
            title=_text(raw.get("title")),
            author=Author(
                name=_text(author.get("name")) or "匿名用户",
                url_token=_text(author.get("url_token")),
                headline=_text(author.get("headline")),
            ),
            content_html=_text(raw.get("content")),
            votes=to_int(raw.get("voteup_count")),
            comments=to_int(raw.get("comment_count")),
            favlists=to_int(raw.get("favlists_count") or raw.get("favorite_count")),
            created=to_int(raw.get("created_time") or raw.get("created")),
            updated=to_int(raw.get("updated_time") or raw.get("updated")),
            url=f"https://zhuanlan.zhihu.com/p/{ident}",
        )


@dataclass(slots=True)
class Moment:
    """关注流的一条动态（别人赞同/发布了回答或文章）。"""

    moment_id: str = ""
    action: str = ""            # 「弗兰克扬赞同了回答」
    created: int = 0
    kind: str = "answer"        # answer | article
    item_id: str = ""
    qid: str = ""
    title: str = ""
    author: str = ""
    headline: str = ""
    excerpt: str = ""
    votes: int = 0
    comments: int = 0
    content_html: str = ""
    url: str = ""

    @classmethod
    def from_raw(cls, raw: dict[str, Any]) -> "Moment | None":
        target = raw.get("target") if isinstance(raw.get("target"), dict) else {}
        kind = str(target.get("type") or "")
        if kind not in ("answer", "article"):
            return None
        item_id = str(target.get("id") or "")
        if not item_id:
            return None
        author = target.get("author") if isinstance(target.get("author"), dict) else {}
        question = target.get("question") if isinstance(target.get("question"), dict) else {}
        if kind == "answer":
            qid = str(question.get("id") or "")
            title = _text(question.get("title"))
            url = f"https://www.zhihu.com/question/{qid}/answer/{item_id}"
        else:
            qid = ""
            title = _text(target.get("title"))
            url = f"https://zhuanlan.zhihu.com/p/{item_id}"
        return cls(
            moment_id=str(raw.get("id") or item_id),
            action=_text(raw.get("action_text")),
            created=to_int(raw.get("created_time")),
            kind=kind,
            item_id=item_id,
            qid=qid,
            title=title or _text(target.get("excerpt")) or "(无标题)",
            author=_text(author.get("name")) or "匿名用户",
            headline=_text(author.get("headline")),
            excerpt=_text(target.get("excerpt")) or _text(target.get("excerpt_new")),
            votes=to_int(target.get("voteup_count")),
            comments=to_int(target.get("comment_count")),
            content_html=_text(target.get("content")),
            url=url,
        )
