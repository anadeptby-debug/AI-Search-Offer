import asyncio
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from lead_radar.app import active_sources, build_app, poll_source, seed_sources
from lead_radar.config import Settings
from lead_radar.db import Lead, Reply, Source
from lead_radar.replies import Draft


@pytest.fixture
async def app(tmp_path):
    app = await build_app(Settings(database_url=f"sqlite+aiosqlite:///{tmp_path}/radar.db",
                                   llm_enabled=False, bot_token="test", notify_chat_id=123),
                          with_telethon=False)
    yield app
    await app.close()
    await app.sessionmaker.kw["bind"].dispose()


async def test_seed_pauses_existing_exchanges_and_vk(app):
    async with app.sessionmaker() as session:
        session.add_all([
            Source(kind="kwork", address="41"), Source(kind="vk", address="search:бот"),
            Source(kind="fl", address="old", status="rejected"),
            Source(kind="telegram", address="custom", status="paused"),
        ])
        await session.commit()
    assert await seed_sources(app.sessionmaker) > 0
    assert await seed_sources(app.sessionmaker) == 0
    async with app.sessionmaker() as session:
        sources = (await session.scalars(select(Source))).all()
    assert {s.kind for s in sources if s.status == "active"} == {"telegram"}
    assert {s.kind: s.status for s in sources if s.kind != "telegram"} == {
        "kwork": "paused", "vk": "paused", "fl": "rejected",
    }
    assert next(s for s in sources if s.address == "custom").status == "paused"


async def test_non_telegram_is_never_polled_even_if_active(app):
    async with app.sessionmaker() as session:
        telegram = Source(kind="telegram", address="channel")
        exchange = Source(kind="kwork", address="41")
        session.add_all([telegram, exchange])
        await session.commit()
    assert set(app.collectors) == {"telegram"}
    assert [s.id for s in await active_sources(app, {"telegram", "kwork"})] == [telegram.id]
    collector = AsyncMock()
    app.collectors["kwork"] = collector
    assert (await poll_source(app, exchange)).collected == 0
    collector.fetch.assert_not_called()


async def test_button_generates_and_saves_draft(app, monkeypatch):
    from lead_radar import replies

    async with app.sessionmaker() as session:
        source = Source(kind="telegram", address="channel")
        session.add(source)
        await session.flush()
        lead = Lead(text="Нужен бот, писать @customer", first_source_id=source.id)
        session.add(lead)
        await session.commit()
    generate = AsyncMock(return_value=Draft(text="Текст отклика", score=95, voice="solo"))
    monkeypatch.setattr(replies, "draft_reply", generate)
    app.bot._call = AsyncMock(return_value={"message_id": 888})

    await app.bot._handle_callback({"id": "click", "data": f"d:{lead.id}:1",
                                    "message": {"chat": {"id": 123}, "message_id": 777}})
    await asyncio.gather(*app.bot._tasks)
    generate.assert_awaited_once()
    async with app.sessionmaker() as session:
        reply = (await session.scalars(select(Reply))).one()
        assert reply.final == "Текст отклика" and reply.bot_message_id == 888
        assert reply.contact == "customer" and reply.send_status == ""
    sent = app.bot._call.call_args_list[-1]
    assert sent.args == ("sendMessage",)
    assert sent.kwargs["reply_parameters"]["message_id"] == 777
