"""Публичные каналы Telegram без ключей: превью https://t.me/s/<username>.

Парсер перенесён из tg-lead-radar (MIT, © 2026 David Tirayan, см. THIRD_PARTY_NOTICES.md)
и адаптирован под общий формат Post. Чаты и группы такого превью не имеют — для них
нужен сборщик telegram_user.
"""

import re
from datetime import datetime
from html.parser import HTMLParser

import httpx

from .base import Post


class _PreviewParser(HTMLParser):
    """Текст и время каждого .tgme_widget_message[data-post]."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.posts: list[dict] = []
        self._div_depth = 0
        self._widget: dict | None = None
        self._widget_depth = 0
        self._text_parts: list[str] | None = None
        self._text_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        if tag == "br":
            if self._text_parts is not None:
                self._text_parts.append("\n")
            return
        if tag == "time":
            if self._widget is not None and attr.get("datetime"):
                self._widget["published"] = attr["datetime"]
            return
        if tag != "div":
            return
        self._div_depth += 1
        classes = (attr.get("class") or "").split()
        data_post = attr.get("data-post") or ""
        if "tgme_widget_message" in classes and data_post:
            channel, _, raw_id = data_post.partition("/")
            self._widget = (
                {"channel": channel, "msg_id": int(raw_id), "text": "", "published": ""}
                if raw_id.isdigit()
                else None
            )
            self._widget_depth = self._div_depth
            self._text_parts = None
        elif self._widget is not None and "tgme_widget_message_text" in classes and self._text_parts is None:
            self._text_parts = []
            self._text_depth = self._div_depth

    def handle_endtag(self, tag: str) -> None:
        if tag != "div":
            return
        if self._text_parts is not None and self._div_depth == self._text_depth:
            raw = "".join(self._text_parts)
            lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.split("\n")]
            assert self._widget is not None
            self._widget["text"] = "\n".join(line for line in lines if line)
            self._text_parts = None
        if self._widget is not None and self._div_depth == self._widget_depth:
            if self._widget["text"]:
                self.posts.append(self._widget)
            self._widget = None
        self._div_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._text_parts is not None:
            self._text_parts.append(data)


def parse_preview(html: str) -> list[Post]:
    parser = _PreviewParser()
    parser.feed(html)
    posts = []
    for w in parser.posts:
        published = None
        if w["published"]:
            try:
                published = datetime.fromisoformat(w["published"])
            except ValueError:
                published = None
        posts.append(
            Post(
                external_id=str(w["msg_id"]),
                text=w["text"],
                url=f"https://t.me/{w['channel']}/{w['msg_id']}",
                published_at=published,
            )
        )
    return posts


class TelegramWebCollector:
    kind = "telegram_web"

    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def fetch(self, address: str, state: dict) -> list[Post]:
        username = address.lstrip("@")
        resp = await self.client.get(f"https://t.me/s/{username}")
        resp.raise_for_status()
        posts = parse_preview(resp.text)
        last = int(state.get("last_id", 0))
        fresh = [p for p in posts if int(p.external_id) > last]
        if posts:
            state["last_id"] = max(int(p.external_id) for p in posts)
        return fresh
