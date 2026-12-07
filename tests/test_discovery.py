from datetime import UTC, datetime, timedelta

from lead_radar.collectors.base import Post
from lead_radar.discovery import channel_info, evaluate_posts, extract_mentions, parse_counter


def test_counter_and_title():
    html = ('<div class="tgme_channel_info_header_title"><span dir="auto">Заказы IT</span></div>'
            '<span class="counter_value">1.55K</span> <span class="counter_type">subscribers</span>')
    assert channel_info(html) == ("Заказы IT", 1550)
    assert parse_counter("2M") == 2_000_000 and parse_counter("191") == 191


def test_mentions_skip_bots_and_self():
    html = 'see https://t.me/it_zakazy and @Freelance_Chat, ask @order_hunter_bot, t.me/s/x, @me_admin'
    assert extract_mentions(html, own="it_zakazy") == {"freelance_chat"}


def test_evaluate_posts():
    now = datetime.now(UTC)
    posts = [Post(str(i), "Нужен телеграм-бот для записи клиентов, бюджет 20 000 ₽, срок неделя", published_at=now)
             for i in range(3)]
    posts += [Post(str(10 + i), "Сегодня отличная погода, гуляем в парке и пьём кофе с друзьями",
                   published_at=now - timedelta(days=1)) for i in range(3)]
    ev = evaluate_posts("x", posts, subscribers=1000)
    assert ev.posts == 6 and ev.lead_share == 0.5 and ev.good
    assert not evaluate_posts("y", posts[3:], subscribers=1000).good


def test_off_topic_channel_rejected():
    now = datetime.now(UTC)
    posts = [Post(str(i), "Ищем таргетолога, нужно настроить рекламу для сайта салона, оплата 15 000", published_at=now)
             for i in range(6)]
    assert not evaluate_posts("t", posts, title="Таверна Таргетолога | РАБОТА", subscribers=5000).good


def _chat_posts(days_ago=0.1, n=8):
    at = datetime.now(UTC) - timedelta(days=days_ago)
    return [Post(str(i), "Коллеги, кто чем пользуется для учёта остатков на складе, поделитесь опытом",
                 published_at=at) for i in range(n)]


def test_business_chat_is_good_without_orders():
    ev = evaluate_posts("biz", _chat_posts(), title="Бизнес чат | Предприниматели", subscribers=25000)
    ev.is_chat = True
    assert ev.lead_share == 0 and ev.business and ev.good and not ev.order_feed
    assert ev.kind_label == "бизнес-чат"
    # Канал, а не чат; маленький; молчит; чужая тема — не подходят
    ev.is_chat = False
    assert not ev.good
    small = evaluate_posts("s", _chat_posts(), title="Предприниматели", subscribers=300)
    small.is_chat = True
    stale = evaluate_posts("o", _chat_posts(days_ago=10), title="Предприниматели", subscribers=5000)
    stale.is_chat = True
    smm = evaluate_posts("m", _chat_posts(), title="SMM для бизнеса — вакансии", subscribers=5000)
    smm.is_chat = True
    assert not small.good and not stale.good and not smm.good


async def test_discover_auto_activates(tmp_path):
    import httpx
    from sqlalchemy import select

    from lead_radar.db import Source, create_schema, make_engine, make_sessionmaker
    from lead_radar.discovery import discover

    now = datetime.now(UTC).isoformat()
    order = "Нужен телеграм-бот для записи клиентов в салон, бюджет 30 000 ₽, срок неделя"
    preview = "".join(
        f'<div class="tgme_widget_message" data-post="neworders/{i}"><div class="tgme_widget_message_text">'
        f'{order} №{i}</div><time datetime="{now}"></time></div>' for i in range(1, 9))
    preview = ('<div class="tgme_channel_info_header_title"><span>Новые заказы</span></div>'
               '<span class="counter_value">2K</span> <span class="counter_type">subscribers</span>' + preview)
    known = '<div class="tgme_widget_message" data-post="seed/1">заказы в @neworders</div>'

    def handler(request):
        return httpx.Response(200, text=preview if request.url.path.endswith("/neworders") else known)

    engine = make_engine(f"sqlite+aiosqlite:///{tmp_path}/d.db")
    await create_schema(engine)
    sm = make_sessionmaker(engine)
    async with sm() as s:
        s.add(Source(kind="telegram", address="seed"))
        await s.commit()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        added = await discover(sm, client, auto_activate=True)
    assert [e.username for e in added] == ["neworders"]
    async with sm() as s:
        src = await s.scalar(select(Source).where(Source.address == "neworders"))
    assert src.status == "active" and src.order_feed and "лента заказов" in src.note
    await engine.dispose()
