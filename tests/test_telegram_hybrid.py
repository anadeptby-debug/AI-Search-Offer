import time

from lead_radar.collectors.base import Post
from lead_radar.collectors.telegram_hybrid import HybridTelegramCollector


class FakeWeb:
    def __init__(self, posts):
        self.posts, self.calls = posts, 0

    async def fetch(self, address, state):
        self.calls += 1
        if self.posts:
            state["last_id"] = 10
        return list(self.posts)


class FakeAccount:
    def __init__(self):
        self.calls = 0

    async def fetch(self, address, state):
        self.calls += 1
        return [Post("1", "из группы")]


async def test_channel_goes_through_web_only():
    web, acc = FakeWeb([Post("10", "пост канала")]), FakeAccount()
    c, state = HybridTelegramCollector(web, acc), {}
    assert len(await c.fetch("chan", state)) == 1 and state["via"] == "web"
    web.posts = []
    assert await c.fetch("chan", state) == [] and acc.calls == 0  # нет новых постов — аккаунт не трогаем


async def test_group_goes_through_account_with_interval():
    web, acc = FakeWeb([]), FakeAccount()
    c, state = HybridTelegramCollector(web, acc, account_interval=300), {}
    assert len(await c.fetch("group", state)) == 1 and state["via"] == "account"
    assert await c.fetch("group", state) == [] and acc.calls == 1  # раньше интервала — пропуск
    state["account_next"] = time.time() - 1
    await c.fetch("group", state)
    assert acc.calls == 2 and web.calls == 1  # для группы веб больше не пробуем


async def test_no_account_skips_groups():
    c, state = HybridTelegramCollector(FakeWeb([]), None), {}
    assert await c.fetch("group", state) == []
