from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from lead_radar.config import Settings
from lead_radar.db import Lead, RawPost, Reply, Source, create_schema, make_engine, make_sessionmaker
from lead_radar.outreach import contact_for_lead, find_contact, process_queue


_real_sleep = __import__("asyncio").sleep


async def _no_sleep(*_):
    await _real_sleep(0)


def test_find_contact():
    assert find_contact("Нужен бот. Писать @ivan_petrov или t.me/other_user") == "ivan_petrov"
    assert find_contact("Подробности: https://t.me/anna_k") == "anna_k"
    assert find_contact("Заказ из @it_zakazy, контакт @helper_bot", exclude={"it_zakazy"}) == ""
    assert find_contact("почта test@mail.ru, сайт t.me/s/chan") == ""
    assert find_contact("Без контакта") == ""


@pytest.fixture
async def db(tmp_path):
    engine = make_engine(f"sqlite+aiosqlite:///{tmp_path}/o.db")
    await create_schema(engine)
    sm = make_sessionmaker(engine)
    async with sm() as s:
        s.add(Source(id=1, kind="telegram", address="it_zakazy", title="IT заказы"))
        s.add(Lead(id=1, text="Нужен бот для записи. Пишите @anna_client", category="chatbot"))
        s.add(Lead(id=2, text="Нужен парсер, пишите в личку", category="parsing"))
        s.add(RawPost(id=1, source_id=1, external_id="1", text="x", text_hash="a", lead_id=1))
        s.add(RawPost(id=2, source_id=1, external_id="2", text="y", text_hash="b", lead_id=2, author="petr_group"))
        await s.commit()
    yield sm
    await engine.dispose()


async def test_contact_from_text_or_group_author(db):
    async with db() as s:
        assert await contact_for_lead(s, await s.get(Lead, 1)) == "anna_client"
        assert await contact_for_lead(s, await s.get(Lead, 2)) == "petr_group"


class FakeBot:
    def __init__(self):
        self.reports = []

    async def report_send(self, reply, ok, message):
        self.reports.append((ok, message))


class FakeTelethon:
    def __init__(self, error=None):
        self.sent, self.error = [], error

    async def send_message(self, to, text):
        if self.error:
            raise self.error
        self.sent.append((to, text))


class App:
    def __init__(self, sm, telethon, limit=20):
        self.sessionmaker, self.telethon, self.bot = sm, telethon, FakeBot()
        self.settings = Settings(send_daily_limit=limit)


async def queue(sm, lead_id=1, contact="anna_client", final="Здравствуйте! Сделаю бота."):
    async with sm() as s:
        r = Reply(lead_id=lead_id, draft="черновик", final=final, contact=contact, send_status="queued")
        s.add(r)
        await s.commit()
        return r.id


async def test_send_success_marks_lead_replied(db, monkeypatch):
    import lead_radar.outreach as o
    monkeypatch.setattr(o.asyncio, "sleep", _no_sleep)
    rid = await queue(db)
    app = App(db, FakeTelethon())
    assert await process_queue(app) == 1
    assert app.telethon.sent == [("anna_client", "Здравствуйте! Сделаю бота.")]
    async with db() as s:
        r = await s.get(Reply, rid)
        assert r.send_status == "sent" and r.sent_at is not None
        assert (await s.get(Lead, 1)).status == "replied"
    assert app.bot.reports[0][0] is True


async def test_daily_limit_and_no_account(db, monkeypatch):
    import lead_radar.outreach as o
    monkeypatch.setattr(o.asyncio, "sleep", _no_sleep)
    async with db() as s:
        s.add(Reply(lead_id=2, final="t", contact="x", send_status="sent", sent_at=datetime.now(UTC)))
        await s.commit()
    rid = await queue(db)
    app = App(db, FakeTelethon(), limit=1)
    assert await process_queue(app) == 0 and app.telethon.sent == []
    async with db() as s:
        r = await s.get(Reply, rid)
        assert r.send_status == "failed" and "лимит" in r.send_error
    rid2 = await queue(db)
    await process_queue(App(db, None))
    async with db() as s:
        assert "не подключён" in (await s.get(Reply, rid2)).send_error


async def test_peer_flood_reported(db, monkeypatch):
    import lead_radar.outreach as o
    from telethon import errors
    monkeypatch.setattr(o.asyncio, "sleep", _no_sleep)
    rid = await queue(db)
    app = App(db, FakeTelethon(errors.PeerFloodError(request=None)))
    await process_queue(app)
    async with db() as s:
        assert "ограничил" in (await s.get(Reply, rid)).send_error


async def test_bot_buttons_and_text_edit(db):
    from lead_radar.notify.telegram_bot import TelegramBot

    calls = []
    bot = TelegramBot(Settings(bot_token="t", notify_chat_id=42), None, db)

    async def fake_call(method, **payload):
        calls.append((method, payload))
        return {"message_id": 900}

    bot._call = fake_call
    async with db() as s:
        r = Reply(lead_id=1, final="старый текст", contact="anna_client", bot_message_id=555)
        s.add(r)
        await s.commit()
        rid = r.id
    cq = lambda data: {"id": "c", "data": data, "message": {"message_id": 555, "chat": {"id": 42}}}
    await bot._handle_callback(cq(f"x:{rid}:"))
    assert calls[-1][0] == "editMessageReplyMarkup" and "Да, отправить" in str(calls[-1][1])
    await bot._handle_message({"message_id": 7, "chat": {"id": 42}, "text": "Новый текст", "reply_to_message": {"message_id": 555}})
    await bot._handle_callback(cq(f"y:{rid}:"))
    async with db() as s:
        r = await s.get(Reply, rid)
        assert r.final == "Новый текст" and r.send_status == "queued"
    # чужой чат не может поставить в очередь
    await bot._handle_callback({"id": "c", "data": f"y:{rid}:", "message": {"message_id": 1, "chat": {"id": 1}}})
    assert calls[-1][1].get("text") == "Нет доступа"


async def test_migration_adds_new_columns(tmp_path):
    engine = make_engine(f"sqlite+aiosqlite:///{tmp_path}/m.db")
    async with engine.begin() as conn:
        await conn.execute(text("CREATE TABLE replies (id INTEGER PRIMARY KEY, lead_id INTEGER, draft TEXT)"))
    await create_schema(engine)
    async with engine.begin() as conn:
        cols = {row[1] for row in (await conn.execute(text("PRAGMA table_info(replies)"))).all()}
    assert {"contact", "send_status", "send_error", "bot_message_id"} <= cols
    await engine.dispose()


async def test_vk_lead_contact_only_from_telegram_link(db):
    async with db() as s:
        s.add(Source(id=2, kind="vk", address="search:бот"))
        s.add(Lead(id=3, text="Нужен бот, пишите @vk_person", category="chatbot"))
        s.add(Lead(id=4, text="Нужен бот, пишите @vk_person или t.me/tg_person", category="chatbot"))
        s.add(RawPost(id=3, source_id=2, external_id="v3", text="x", text_hash="c", lead_id=3, author="123"))
        s.add(RawPost(id=4, source_id=2, external_id="v4", text="x", text_hash="d", lead_id=4, author="456"))
        await s.commit()
        assert await contact_for_lead(s, await s.get(Lead, 3)) == ""
        assert await contact_for_lead(s, await s.get(Lead, 4)) == "tg_person"
