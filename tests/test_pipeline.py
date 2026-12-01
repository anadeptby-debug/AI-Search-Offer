from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from lead_radar.collectors.base import Post
from lead_radar.config import Settings
from lead_radar.db import Lead, RawPost, Source, create_schema, make_engine, make_sessionmaker
from lead_radar.pipeline.classifier import Verdict
from lead_radar.pipeline.process import Pipeline


class FakeClassifier:
    model = "fake"

    def __init__(self):
        self.calls = 0

    async def classify(self, text, hint="", examples=""):
        self.examples = examples
        self.calls += 1
        if "дизайн" in text.lower():
            return Verdict(intent="not_lead", reject_reason="off_topic", tech_work=False, employment="project")
        return Verdict(task="бот", tech_work=True, employment="project", intent="direct_order",
                       category="chatbot", region="RU", relevance=90, commercial=80, summary="Бот для записи")


@pytest.fixture
async def env():
    settings = Settings(database_url="sqlite+aiosqlite:///:memory:", notify_min_score=50)
    engine = make_engine(settings.database_url)
    await create_schema(engine)
    sm = make_sessionmaker(engine)
    async with sm() as s:
        s.add_all([Source(id=1, kind="telegram", address="a", title="Канал А", order_feed=True),
                   Source(id=2, kind="kwork", address="all", title="Kwork", order_feed=True)])
        await s.commit()
    sent = []

    async def notifier(lead, source):
        sent.append(lead.id)

    clf = FakeClassifier()
    yield Pipeline(settings, sm, clf, notifier), sm, clf, sent
    await engine.dispose()


def post(pid, text, hours=1):
    return Post(external_id=pid, text=text, url=f"https://t.me/a/{pid}",
                published_at=datetime.now(UTC) - timedelta(hours=hours))


TEXT = "Нужен телеграм-бот для записи клиентов в барбершоп с оплатой онлайн, бюджет 40 000 ₽"


async def test_lead_created_and_notified(env):
    pipe, sm, clf, sent = env
    st = await pipe.process(1, [post("1", TEXT)])
    assert st.new_leads == 1 and len(sent) == 1
    async with sm() as s:
        lead = (await s.execute(select(Lead))).scalar_one()
        assert lead.budget_min == 40000 and lead.currency == "RUB" and lead.score >= 50


async def test_cross_source_duplicate_merged(env):
    pipe, sm, clf, sent = env
    await pipe.process(1, [post("1", TEXT)])
    st = await pipe.process(2, [Post(external_id="k1", title="Новый проект", text=TEXT + " #kwork",
                                     url="https://kwork.ru/projects/1")])
    assert st.duplicates == 1 and clf.calls == 1 and len(sent) == 1
    async with sm() as s:
        assert len((await s.execute(select(Lead))).scalars().all()) == 1
        assert len((await s.execute(select(RawPost).where(RawPost.lead_id.is_not(None)))).scalars().all()) == 2


async def test_refetch_is_ignored(env):
    pipe, *_ = env
    await pipe.process(1, [post("1", TEXT)])
    st = await pipe.process(1, [post("1", TEXT)])
    assert st.new_leads == 0 and st.duplicates == 0


async def test_llm_rejection_and_cache(env):
    pipe, sm, clf, sent = env
    text = "Нужен дизайн упаковки для чая и разработка сайта-визитки под него"
    await pipe.process(1, [post("1", text)])
    await pipe.process(2, [Post(external_id="x", text=text)])
    assert clf.calls == 1 and sent == []


async def test_rejected_text_is_rechecked_not_skipped(env):
    pipe, sm, clf, _ = env
    text = "Нужен дизайн упаковки для чая и разработка сайта-визитки под него"
    await pipe.process(1, [post("1", text)])
    await pipe.process(2, [Post(external_id="x", text=text)])
    async with sm() as s:
        outcomes = [r.outcome for r in (await s.execute(select(RawPost))).scalars()]
    assert outcomes == ["llm_off_topic", "llm_off_topic"] and clf.calls == 1  # второй раз — из кэша


async def test_old_posts_not_notified(env):
    pipe, sm, clf, sent = env
    st = await pipe.process(1, [post("1", TEXT, hours=100)])
    assert st.new_leads == 1 and sent == []


async def test_feedback_reaches_classifier(env):
    pipe, sm, clf, _ = env
    await pipe.process(1, [post("1", TEXT)])
    async with sm() as s:
        lead = (await s.execute(select(Lead))).scalar_one()
        lead.rating = 1
        await s.commit()
    await pipe.process(1, [post("2", "Нужно сделать парсер маркетплейса Wildberries с выгрузкой в Excel, бюджет 20к")])
    assert "Бот для записи" in clf.examples


def test_competition_affects_score():
    from lead_radar.pipeline.scoring import score

    base = dict(relevance=80, commercial=70, intent="direct_order", published_at=None, budget=None, currency="")
    assert score(**base, responses=0) > score(**base) > score(**base, responses=40)


async def test_legacy_auto_draft_setting_does_not_generate(env, monkeypatch):
    from unittest.mock import AsyncMock, Mock

    from lead_radar.db import Reply
    from lead_radar.notify.telegram_bot import TelegramBot

    monkeypatch.setenv("AUTO_DRAFT_MIN_SCORE", "1")
    pipe, sm, _, _ = env
    settings = Settings(bot_token="test", notify_chat_id=123)
    bot = TelegramBot(settings, None, sm)
    bot._call = AsyncMock(return_value={"message_id": 777})
    bot.schedule_draft = Mock()
    pipe.settings = settings
    pipe.notifier = bot.notify

    st = await pipe.process(1, [post("1", TEXT)])
    assert st.new_leads == 1 and st.notified == 1
    bot.schedule_draft.assert_not_called()
    async with sm() as session:
        assert (await session.execute(select(Reply))).scalars().all() == []

    await bot._handle_callback({"id": "click", "data": "d:1:1",
                                "message": {"chat": {"id": 123}, "message_id": 777}})
    bot.schedule_draft.assert_called_once_with(1, 777)


async def test_busy_telegram_session_does_not_crash(tmp_path, monkeypatch):
    import sqlite3

    import lead_radar.collectors.telegram_user as tu
    from lead_radar.app import build_app

    class LockedClient:
        async def connect(self):
            raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(tu, "make_client", lambda *a: LockedClient())
    s = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path}/b.db", tg_api_id=1, tg_api_hash="x", llm_enabled=False)
    app = await build_app(s)
    assert app.session_busy and app.telethon is None
    assert type(app.collectors["telegram"]).__name__ == "TelegramWebCollector"
    await app.close()


async def test_only_fresh_orders_notified(env):
    pipe, sm, clf, sent = env
    assert pipe.settings.notify_max_age_hours == 6
    await pipe.process(1, [post("f1", "Нужен телеграм бот для записи клиентов, бюджет 20000", hours=2)])
    await pipe.process(1, [post("f2", "Нужен парсер сайта конкурентов в таблицу, оплата сразу", hours=10)])
    assert len(sent) == 1  # десятичасовой заказ сохранён, но без уведомления
    async with sm() as s:
        assert len((await s.execute(select(Lead))).scalars().all()) == 2


def test_freshness_window_and_unknown_date():
    pipe = Pipeline(Settings(notify_max_age_hours=3), None, None, None)
    now = datetime.now(UTC)
    assert pipe.is_fresh(now - timedelta(hours=2), now)
    assert not pipe.is_fresh(now - timedelta(hours=4), now)
    assert pipe.is_fresh(None, now)
    assert Pipeline(Settings(notify_max_age_hours=0), None, None, None).is_fresh(now - timedelta(hours=40), now)


async def test_any_region_source(env):
    pipe, sm, clf, sent = env
    async with sm() as s:
        s.add(Source(id=3, kind="telegram", address="Itmankz", title="IT биржа СНГ", order_feed=True))
        await s.commit()

    async def kz(text, hint="", examples=""):
        return Verdict(task="сайт", tech_work=True, employment="project", intent="direct_order",
                       category="website", region="KZ", relevance=90, commercial=80, summary="Сайт")
    clf.classify = kz
    await pipe.process(1, [post("k1", "Нужен сайт для компании в Алматы, бюджет 300000 тенге")])
    await pipe.process(3, [post("k2", "Нужен лендинг для студии в Астане, бюджет 200000 тенге")])
    async with sm() as s:
        outcomes = {r.external_id: r.outcome for r in (await s.execute(select(RawPost))).scalars()}
    assert outcomes["k1"] == "region_KZ" and outcomes["k2"] == "lead"
