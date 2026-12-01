from types import SimpleNamespace

import pytest
from telethon import errors

from lead_radar.db import create_schema, make_engine, make_sessionmaker
from lead_radar.join import join_all


class FakeClient:
    def __init__(self, joined=(), private=()):
        self.joined, self.private, self.calls = set(joined), set(private), []

    async def get_entity(self, name):
        if name in self.private:
            raise ValueError("no such")
        return SimpleNamespace(username=name, left=name not in self.joined)

    async def __call__(self, request):
        self.calls.append(request.channel.username)
        self.joined.add(request.channel.username)


@pytest.fixture
async def sm(tmp_path):
    engine = make_engine(f"sqlite+aiosqlite:///{tmp_path}/j.db")
    await create_schema(engine)
    yield make_sessionmaker(engine)
    await engine.dispose()


async def no_sleep(_):
    return None


async def test_join_respects_daily_limit_and_skips_members(sm):
    client = FakeClient(joined={"b"}, private={"x"})
    r = await join_all(client, sm, ["a", "b", "x", "c", "d"], limit=2, sleep=no_sleep, report=lambda *_: None)
    assert r["joined"] == ["a", "c"] and r["already"] == ["b"] and r["failed"][0][0] == "x"
    # второй запуск в тот же день: лимит уже исчерпан
    r2 = await join_all(client, sm, ["d"], limit=2, sleep=no_sleep, report=lambda *_: None)
    assert r2["joined"] == [] and client.calls == ["a", "c"]


async def test_join_stops_on_flood_wait(sm):
    class Flood(FakeClient):
        async def __call__(self, request):
            raise errors.FloodWaitError(request=None, capture=120)

    r = await join_all(Flood(), sm, ["a", "b"], limit=10, sleep=no_sleep, report=lambda *_: None)
    assert r["failed"] == [("a", "FloodWait 120 с")] and r["joined"] == []
