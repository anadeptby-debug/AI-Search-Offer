from pathlib import Path

from lead_radar.collectors.exchanges import _seen_filter, parse_fl_rss, parse_freelance_ru, parse_kwork_state
from lead_radar.collectors.telegram_web import parse_preview

F = Path(__file__).parent / "fixtures"


def test_fl_rss():
    posts = parse_fl_rss((F / "fl.xml").read_text(encoding="utf-8"))
    assert len(posts) == 3
    p = posts[0]
    assert p.external_id.isdigit() and p.url.startswith("https://www.fl.ru/projects/")
    assert "Бюджет" not in p.title and p.published_at is not None
    assert "budget_raw" in p.extra


def test_kwork_state():
    posts = parse_kwork_state((F / "kwork.html").read_text(encoding="utf-8"))
    assert len(posts) == 3
    p = posts[0]
    assert p.url == f"https://kwork.ru/projects/{p.external_id}"
    assert p.title and p.extra["currency"] == "RUB" and p.extra["budget_min"]
    assert p.published_at.utcoffset().total_seconds() == 3 * 3600


def test_freelance_ru():
    posts = parse_freelance_ru((F / "freelance_ru.html").read_text(encoding="utf-8"))
    assert len(posts) == 3
    assert all(p.url.startswith("https://freelance.ru/task/view/") for p in posts)
    assert all(p.title and p.published_at for p in posts)


def test_telegram_preview():
    posts = parse_preview((F / "tg.html").read_text(encoding="utf-8"))
    assert posts and all(p.url.startswith("https://t.me/") and p.text for p in posts)


def test_seen_filter_returns_only_new():
    posts = parse_fl_rss((F / "fl.xml").read_text(encoding="utf-8"))
    state: dict = {}
    assert len(_seen_filter(posts, state)) == 3
    assert _seen_filter(posts, state) == []
