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
