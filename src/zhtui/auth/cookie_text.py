"""把粘贴进来的 Cookie 文本解析成字典（Cookie 头 / curl / JSON）。"""

from __future__ import annotations

import json
import re

_CURL_COOKIE_PATTERNS = (
    # curl -b '...' / --cookie '...'
    re.compile(r"(?:--cookie|-b)\s+(['\"])(?P<value>.*?)\1", re.DOTALL),
    # curl -H 'cookie: ...' / --header "Cookie: ..."
    re.compile(
        r"(?:--header|-H)\s+(['\"])\s*cookie:\s*(?P<value>.*?)\1",
        re.DOTALL | re.IGNORECASE,
    ),
    # 直接是 "cookie: ..." 一行
    re.compile(r"cookie:\s*(?P<value>[^\r\n]+)", re.IGNORECASE),
)


def parse_cookie_text(raw: str) -> dict[str, str]:
    """解析 `a=1; b=2`、`Cookie: …`、curl 命令、JSON 这几种常见粘贴格式。"""
    text = raw.strip()
    if not text:
        return {}

    if text.startswith("{"):
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if isinstance(data, dict):
            inner = data.get("cookies")
            if isinstance(inner, dict):
                return {str(k): str(v) for k, v in inner.items()}
            return {
                str(k): str(v)
                for k, v in data.items()
                if isinstance(v, (str, int, float))
            }

    header = text
    for pattern in _CURL_COOKIE_PATTERNS:
        match = pattern.search(text)
        if match:
            header = match.group("value")
            break

    return _split_cookie_header(header)


def _split_cookie_header(header: str) -> dict[str, str]:
    cookies: dict[str, str] = {}
    for part in re.split(r"[;\n]", header):
        part = part.strip().strip("'\"")
        if not part or "=" not in part:
            continue
        name, _, value = part.partition("=")
        name = name.strip().strip("'\"")
        value = value.strip().strip("'\"")
        # 名字里出现空白说明这是被截断的 URL / 参数，不是 cookie
        if not name or re.search(r"\s", name) or name.lower().startswith("host"):
            continue
        cookies[name] = value
    return cookies
