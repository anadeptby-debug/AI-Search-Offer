"""ВКонтакте через официальный API.

Адрес источника:
  wall:<короткое имя или id группы>  — стена сообщества (подойдёт сервисный ключ приложения);
  search:<запрос>                    — поиск по всем открытым постам (newsfeed.search,
                                       нужен токен пользователя).
"""

from datetime import UTC, datetime

import httpx

from .base import Post

API = "https://api.vk.com/method/"
VERSION = "5.199"


class VKError(RuntimeError):
    pass


class VKCollector:
    kind = "vk"

    def __init__(self, client: httpx.AsyncClient, token: str):
        self.client = client
        self.token = token

    async def _call(self, method: str, **params) -> dict:
        if not self.token:
            raise VKError("Не задан VK_TOKEN")
        resp = await self.client.post(API + method, data={**params, "access_token": self.token, "v": VERSION})
        resp.raise_for_status()
        data = resp.json()
        if "error" in data:
            raise VKError(data["error"].get("error_msg", "VK API error"))
        return data["response"]

    async def fetch(self, address: str, state: dict) -> list[Post]:
        mode, _, value = address.partition(":")
        if mode == "wall":
            return await self._wall(value, state)
        if mode == "search":
            return await self._search(value, state)
        raise VKError(f"Неизвестный адрес VK-источника: {address}")

    async def _wall(self, group: str, state: dict) -> list[Post]:
        params = {"count": 50}
        if group.lstrip("-").isdigit():
            params["owner_id"] = f"-{group.lstrip('-')}"
        else:
            params["domain"] = group
        resp = await self._call("wall.get", **params)
        posts = [_to_post(item) for item in resp.get("items", []) if item.get("text")]
        last = int(state.get("last_ts", 0))
        fresh = [p for p in posts if p.published_at and p.published_at.timestamp() > last]
        if posts:
            state["last_ts"] = int(max(p.published_at.timestamp() for p in posts if p.published_at))
        return fresh

    async def _search(self, query: str, state: dict) -> list[Post]:
        params = {"q": query, "count": 100}
        if state.get("last_ts"):
            params["start_time"] = int(state["last_ts"]) + 1
        resp = await self._call("newsfeed.search", **params)
        posts = [_to_post(item) for item in resp.get("items", []) if item.get("text")]
        if posts:
            state["last_ts"] = int(max(p.published_at.timestamp() for p in posts if p.published_at))
        return posts


def _to_post(item: dict) -> Post:
    owner, pid = item.get("owner_id"), item.get("id")
    return Post(
        external_id=f"{owner}_{pid}",
        text=(item.get("text") or "").strip(),
        url=f"https://vk.com/wall{owner}_{pid}",
        author=str(item.get("from_id") or ""),
        published_at=datetime.fromtimestamp(item["date"], UTC) if item.get("date") else None,
    )
