from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from lead_radar import bait
from lead_radar.collectors.base import Post
from lead_radar.config import Settings
from lead_radar.db import Lead, RawPost, Reply, Source, create_schema, make_engine, make_sessionmaker
from lead_radar.notify.telegram_bot import TelegramBot
from lead_radar.pipeline.classifier import Verdict
from lead_radar.pipeline.process import Pipeline

# Реальный ответ «заказчика»-приманки на отклик
OBSION = (
    "привет, по портфолио вижу, что с вордпрессом работаешь плотно, это как раз то, что нужно) по заказу "
    "всё актуально, карта страниц это правильный заход. на платформе опыт и работы заполняешь один раз, "
    "и нейронка по ним сама пишет отклики, так этот заказ и следующие брать проще. этот откроется сразу "
    "без подписок, дальше тоже бесплатно, и каждый заказ там заранее разобран нейросетью с тиром. понимаю, "
    "что по сути прорекламировал свой бот, но это не фейк, а реальный заказ, у OBSION Клиенты фейков не "
    "бывает)\n\nhttps://t.me/ObsionClientCombainBot?start=op_dktzu2t5fzsw"
)


def test_bait_reply_detection():
    assert bait.is_bait_reply(OBSION)
    assert bait.is_bait_reply("Заказ тут: t.me/ZakazyBot?start=ref123")
    assert bait.is_bait_reply("Это не фейк, все заказы в t.me/orders_hub_bot")
    # Настоящие заказчики
    assert not bait.is_bait_reply("Здравствуйте! Да, актуально. Нужен сайт-визитка, дизайн есть в Figma")
    assert not bait.is_bait_reply("Вот мой бот t.me/my_shop_bot, нужно доработать оплату, бесплатно не надо")
    assert not bait.is_bait_reply("Нужна нейросеть в боте, бесплатно не предлагать")


class Clf:
    model = "fake"

    async def classify(self, text, hint="", examples=""):
        return Verdict(task="сайт", tech_work=True, employment="project", intent="direct_order",
                       category="website", region="RU", relevance=90, commercial=80, summary="Сайт")


@pytest.fixture
async def env():
    settings = Settings(database_url="sqlite+aiosqlite:///:memory:", notify_min_score=0, bot_token="t",
                        notify_chat_id=1)
    engine = make_engine(settings.database_url)
    await create_schema(engine)
    sm = make_sessionmaker(engine)
    async with sm() as s:
        s.add(Source(id=1, kind="telegram", address="chat", title="Чат", state={"megagroup": True}))
        await s.commit()
    yield settings, sm, Pipeline(settings, sm, Clf())
    await engine.dispose()


def post(pid, text, author="client1"):
    return Post(external_id=pid, text=text, author=author, url=f"https://t.me/chat/{pid}",
                published_at=datetime.now(UTC) - timedelta(minutes=5))


ORDERS = [
    "Нужен сайт на WordPress для стоматологии, бюджет 50 000 ₽",
    "Требуется телеграм-бот для записи в салон красоты с оплатой",
    "Нужен парсер цен с маркетплейсов в Google Sheets раз в сутки",
    "Ищу разработчика: интеграция amoCRM с сайтом на Tilda",
    "Нужно мобильное приложение для доставки еды, Flutter",
]


async def outcomes(sm):
    async with sm() as s:
        return [r.outcome for r in (await s.execute(select(RawPost).order_by(RawPost.id))).scalars()]


async def test_blocked_author_and_contact(env):
    _, sm, pipe = env
    async with sm() as s:
        await bait.block(s, "@Bait_Guy", "тест")
        await s.commit()
    await pipe.process(1, [post("1", ORDERS[0], author="bait_guy"),
                           post("2", ORDERS[1] + ". Пишите @BAIT_GUY", author="other"),
                           post("3", ORDERS[2], author="real_client")])
    assert await outcomes(sm) == ["bait_blocked", "bait_blocked", "lead"]


async def test_serial_author_rejected(env):
    _, sm, pipe = env
    await pipe.process(1, [post(str(i), t, author="reseller") for i, t in enumerate(ORDERS)])
    assert await outcomes(sm) == ["lead", "lead", "lead", "bait_serial", "bait_serial"]


async def test_bot_start_link_in_chat(env):
    _, sm, pipe = env
    await pipe.process(1, [post("1", ORDERS[0] + " Подробнее: t.me/OrdersBot?start=x1")])
    assert await outcomes(sm) == ["bait_botlink"]


class FakeBot:
    def __init__(self):
        self.texts = []

    async def send_text(self, text):
        self.texts.append(text)


class FakeApp:
    def __init__(self, sm):
        self.sessionmaker, self.bot = sm, FakeBot()


async def test_incoming_bait_reply_blocks_author(env):
    _, sm, pipe = env
    async with sm() as s:
        s.add(Lead(id=1, text="Нужен сайт", status="replied"))
        s.add(Reply(lead_id=1, final="Здравствуйте!", contact="DR_client", send_status="sent",
                    sent_at=datetime.now(UTC)))
        await s.commit()
    app = FakeApp(sm)
    assert await bait.handle_incoming(app, "stranger", OBSION) == ""
    assert await bait.handle_incoming(app, "dr_client", "Да, актуально, когда созвонимся?") == "reply"
    assert await bait.handle_incoming(app, "dr_client", OBSION) == "bait"
    assert "приманка" in app.bot.texts[-1]
    async with sm() as s:
        assert "dr_client" in await bait.blocked(s)
        lead = await s.get(Lead, 1)
        assert lead.status == "junk" and lead.rating == -1
    # Новые заказы этого автора больше не приходят
    await pipe.process(1, [post("9", ORDERS[3], author="DR_client")])
    assert (await outcomes(sm))[-1] == "bait_blocked"


async def test_bait_button(env):
    settings, sm, _ = env
    async with sm() as s:
        s.add(Lead(id=5, text="Нужен бот, пишите @fake_client"))
        await s.commit()
    bot = TelegramBot(settings, None, sm)
    calls = []

    async def call(method, **payload):
        calls.append((method, payload))
        return {}
    bot._call = call
    await bot._handle_callback({"id": "q", "data": "b:5:", "message": {"chat": {"id": 1}, "message_id": 7}})
    assert "fake_client" in calls[-1][1]["text"]
    async with sm() as s:
        assert "fake_client" in await bait.blocked(s)
        assert (await s.get(Lead, 5)).status == "junk"
