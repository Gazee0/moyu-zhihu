"""热榜：字段解析、备用接口回退、错误语义。"""

from __future__ import annotations

import pytest

from zhtui.api.client import ApiError, AuthError, RiskBlocked
from zhtui.api.endpoints import fetch_hot
from zhtui.api.models import HotItem, format_count


class FakeClient:
    """按顺序返回预设结果；元素是异常就直接抛。"""

    def __init__(self, *responses) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, dict | None]] = []

    def get(self, url: str, params: dict | None = None, headers: dict | None = None):
        self.calls.append((url, params))
        if not self.responses:
            raise AssertionError("多余请求")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


RANK_PAYLOAD = {
    "data": [
        {
            "question": {"id": 111, "title": "第一个问题"},
            "reaction": {"new_pv": 25655, "new_answer_num": 59, "new_follow_num": 5},
        },
        {
            "question": {"id": 222, "title": "第二个问题"},
            "reaction": {"new_pv": 9100000},
        },
        {"question": {"id": 111, "title": "第一个问题"}},  # 重复，应被去掉
        {"reaction": {"new_pv": 1}},  # 没 question，跳过
    ]
}

BILLBOARD_PAYLOAD = {
    "data": [
        {
            "detail_text": "910 万热度",
            "target": {
                "id": 333,
                "title": "榜单问题",
                "answer_count": 1200,
                "follower_count": 3400,
                "excerpt_area": {"text": "这是摘要正文"},
                "image_area": {"url": "https://pic1.zhimg.com/v2-abc_720w.webp"},
                "metrics_area": {"text": "910 万热度"},
            },
        },
        {"detail_text": "", "target": {"id": 444, "excerpt": "只有摘要"}},
    ]
}


def test_format_count() -> None:
    assert format_count(0) == "0"
    assert format_count(999) == "999"
    assert format_count(12345) == "1.2万"
    assert format_count(910000) == "91万"
    assert format_count(9100000) == "910万"
    assert format_count(120000000) == "1.2亿"


def test_from_rank_builds_heat_text() -> None:
    item = HotItem.from_rank(RANK_PAYLOAD["data"][0])
    assert item is not None
    assert item.qid == "111"
    assert item.title == "第一个问题"
    assert item.pv == 25655
    assert item.answers == 59
    assert item.heat == "2.6万 热度"


def test_from_rank_rejects_incomplete() -> None:
    assert HotItem.from_rank({}) is None
    assert HotItem.from_rank({"question": {"id": 1}}) is None  # 没标题


def test_from_billboard_reads_areas() -> None:
    item = HotItem.from_billboard(BILLBOARD_PAYLOAD["data"][0])
    assert item is not None
    assert item.qid == "333"
    assert item.heat == "910 万热度"
    assert item.answers == 1200
    assert item.followers == 3400
    assert item.excerpt == "这是摘要正文"
    assert item.image_url.endswith("_720w.webp")


def test_from_billboard_without_areas() -> None:
    item = HotItem.from_billboard({"target": {"id": 1, "title": "标题", "excerpt": "兜底摘要"}})
    assert item is not None
    assert item.title == "标题"
    assert item.excerpt == "兜底摘要"
    assert item.image_url == ""


def test_fetch_hot_uses_billboard_first() -> None:
    """主接口必须是网页版那个全站榜单。"""
    client = FakeClient(BILLBOARD_PAYLOAD)
    items = fetch_hot(client)
    assert [i.qid for i in items] == ["333", "444"]
    assert items[0].heat == "910 万热度"
    assert len(client.calls) == 1
    assert "hot-lists/total" in client.calls[0][0]


def test_fetch_hot_falls_back_to_creator_rank() -> None:
    client = FakeClient(ApiError("boom", status=500), RANK_PAYLOAD)
    items = fetch_hot(client)
    assert [i.qid for i in items] == ["111", "222"]
    assert items[0].heat == "2.6万 热度"
    assert len(client.calls) == 2


def test_fetch_hot_does_not_mask_auth_errors() -> None:
    client = FakeClient(AuthError("expired", status=401))
    with pytest.raises(AuthError):
        fetch_hot(client)
    assert len(client.calls) == 1


def test_fetch_hot_does_not_mask_risk_control() -> None:
    client = FakeClient(RiskBlocked("blocked", status=403))
    with pytest.raises(RiskBlocked):
        fetch_hot(client)


def test_fetch_hot_handles_empty_payload() -> None:
    client = FakeClient({"data": []}, {"data": []})
    assert fetch_hot(client) == []


def test_fetch_hot_ignores_non_dict_rows() -> None:
    client = FakeClient({"data": ["x", None, 3]}, {"data": []})
    assert fetch_hot(client) == []


RICH_BILLBOARD = {
    "data": [
        {
            "card_id": "Q_2109172404547228699",
            "feed_specific": {"answer_count": 143},
            "target": {
                "title_area": {"text": "区块形态的标题"},
                "excerpt_area": {"text": "区块形态的摘要正文，可能比较长。"},
                "image_area": {"url": "https://pic1.zhimg.com/v2-abc_720w.webp"},
                "metrics_area": {"text": "707 万热度"},
                "link": {"url": "https://www.zhihu.com/question/2109172404547228699"},
            },
        }
    ]
}


def test_from_billboard_rich_shape() -> None:
    """网页版请求头下 target 只有 *_area 与 link，没有 id/title。"""
    item = HotItem.from_billboard(RICH_BILLBOARD["data"][0])
    assert item is not None
    assert item.qid == "2109172404547228699"  # 从 card_id 取
    assert item.title == "区块形态的标题"
    assert item.excerpt.startswith("区块形态的摘要")
    assert item.image_url.endswith("_720w.webp")
    assert item.heat == "707 万热度"
    assert item.answers == 143  # 从 feed_specific 取


def test_qid_falls_back_to_link() -> None:
    raw = {
        "target": {
            "title_area": {"text": "标题"},
            "link": {"url": "https://www.zhihu.com/question/999888"},
        }
    }
    item = HotItem.from_billboard(raw)
    assert item is not None and item.qid == "999888"


def test_fetch_hot_parses_rich_billboard() -> None:
    client = FakeClient(RICH_BILLBOARD)
    items = fetch_hot(client)
    assert len(items) == 1
    assert items[0].excerpt
