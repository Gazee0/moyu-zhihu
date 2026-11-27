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


def _int(value: Any) -> int:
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

    @classmethod
    def from_rank(cls, raw: dict[str, Any]) -> "HotItem | None":
        """`/api/v4/creators/rank/hot` 的形态：question + reaction。"""
        question = raw.get("question")
        if not isinstance(question, dict):
            return None
        reaction = raw.get("reaction") if isinstance(raw.get("reaction"), dict) else {}
        pv = _int(reaction.get("new_pv"))
        heat = _text(raw.get("detail_text")) or (f"{format_count(pv)} 热度" if pv else "")
        item = cls(
            qid=str(question.get("id") or ""),
            title=_text(question.get("title")) or _text(question.get("highlight_title")),
            heat=heat,
            pv=pv,
            answers=_int(reaction.get("new_answer_num")),
            followers=_int(reaction.get("new_follow_num")),
        )
        return item if item.qid and item.title else None

    @classmethod
    def from_billboard(cls, raw: dict[str, Any]) -> "HotItem | None":
        """`/api/v3/feed/topstory/hot-lists/total` 的形态：target。"""
        target = raw.get("target")
        if not isinstance(target, dict):
            return None
        pv = 0
        detail = _text(raw.get("detail_text"))
        author = target.get("author") if isinstance(target.get("author"), dict) else {}
        item = cls(
            qid=str(target.get("id") or ""),
            title=_text(target.get("title")) or _text(target.get("excerpt")),
            heat=detail,
            pv=pv,
            answers=_int(target.get("answer_count")),
            followers=_int(target.get("follower_count")),
            excerpt=_text(target.get("excerpt")),
        )
        _ = author
        return item if item.qid and item.title else None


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
    children: list["Comment"] = field(default_factory=list)
