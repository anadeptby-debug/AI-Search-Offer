"""Фриланс-биржи: FL.ru (RSS), Kwork (данные страницы), Freelance.ru (HTML), Freelancehunt (API).

Код написан с нуля. Какие страницы и поля брать — проверено на живых ответах площадок
24.11.2026. Weblancer и YouDo закрыты антибот-защитой (HTTP 403), поэтому их нет:
обходить защиту мы не стали.
"""

import json
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html import unescape

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .base import Post

MSK_OFFSET = "+03:00"


def _seen_filter(posts: list[Post], state: dict, keep: int = 500) -> list[Post]:
    """Биржи отдают ленту целиком: помним последние id, отдаём только новые."""
    seen = set(state.get("seen", []))
    fresh = [p for p in posts if p.external_id not in seen]
    state["seen"] = ([p.external_id for p in posts] + [s for s in state.get("seen", []) if s not in
                     {p.external_id for p in posts}])[:keep]
    return fresh


# ---------- FL.ru ----------

_FL_BUDGET = re.compile(r"\s*\(Бюджет:\s*([^)]*)\)\s*$")


def parse_fl_rss(xml_text: str) -> list[Post]:
    root = ET.fromstring(xml_text)
    posts = []
    for item in root.iter("item"):
        title = unescape((item.findtext("title") or "").strip())
        budget = ""
        m = _FL_BUDGET.search(title)
        if m:
            budget = m.group(1).strip()
            title = title[: m.start()].strip()
        link = (item.findtext("link") or "").strip()
        m_id = re.search(r"/projects/(\d+)", link)
        pub = item.findtext("pubDate")
        published = parsedate_to_datetime(pub) if pub else None
        posts.append(
            Post(
                external_id=m_id.group(1) if m_id else link,
                title=title,
                text=unescape(item.findtext("description") or "").strip(),
                url=link,
                published_at=published,
                extra={"budget_raw": budget, "category": (item.findtext("category") or "").strip()},
            )
        )
    return posts


class FLCollector:
    kind = "fl"

    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def fetch(self, address: str, state: dict) -> list[Post]:
        url = address if address.startswith("http") else "https://www.fl.ru/rss/all.xml"
        resp = await self.client.get(url)
        resp.raise_for_status()
        return _seen_filter(parse_fl_rss(resp.text), state)


# ---------- Kwork ----------

def parse_kwork_state(html: str) -> list[Post]:
    marker = "window.stateData="
    i = html.find(marker)
    if i < 0:
        return []
    data, _ = json.JSONDecoder().raw_decode(html[i + len(marker):])
    posts = []
    for w in data.get("wants") or []:
        want_id = str(w.get("id"))
        try:
            price = int(float(w.get("priceLimit") or 0)) or None
        except ValueError:
            price = None
        try:
            possible = int(w.get("possiblePriceLimit") or 0) or None
        except (TypeError, ValueError):
            possible = None
        created = w.get("date_create")
        published = None
        if created:
            try:
                published = datetime.fromisoformat(created.replace(" ", "T") + MSK_OFFSET)
            except ValueError:
                published = None
        posts.append(
            Post(
                external_id=want_id,
                title=(w.get("name") or "").strip(),
                text=unescape(re.sub(r"<[^>]+>", " ", w.get("description") or "")).strip(),
                url=f"https://kwork.ru/projects/{want_id}",
                published_at=published,
                author=((w.get("user") or {}).get("username") or ""),
                extra={
                    "budget_min": price,
                    "budget_max": possible if possible and price and possible > price else price,
                    "currency": "RUB",
                    "deadline": f"{w['max_days']} дн." if w.get("max_days") else "",
                    "category_id": w.get("category_id"),
                    "responses": _int(w.get("kwork_count")),
                },
            )
        )
    return posts


class KworkCollector:
    kind = "kwork"
    pages = 2

    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def fetch(self, address: str, state: dict) -> list[Post]:
        # address: «all» или id рубрики Kwork (параметр c= в адресе биржи; 41 — «Программирование и IT»)
        params = {} if address in ("", "all") else {"c": address}
        posts: list[Post] = []
        for page in range(1, self.pages + 1):
            resp = await self.client.get("https://kwork.ru/projects", params={**params, "page": page})
            resp.raise_for_status()
            posts += parse_kwork_state(resp.text)
        return _seen_filter(posts, state, keep=1000)


# ---------- Freelance.ru ----------

_DATE_RE = re.compile(r"(\d{2})\.(\d{2})\.(\d{4})\s+(\d{2}):(\d{2})")


def parse_freelance_ru(html: str) -> list[Post]:
    tree = HTMLParser(html)
    posts = []
    for card in tree.css("article.task-card"):
        link = card.css_first("a.task-card__title-link")
        if link is None:
            continue
        href = link.attributes.get("href") or ""
        m = re.search(r"/task/view/(\d+)", href)
        if not m:
            continue
        desc_node = card.css_first(".task-card__desc")
        desc = desc_node.text(separator="\n").strip() if desc_node else ""
        budget_node = card.css_first(".task-card__budget")
        budget = budget_node.text(strip=True) if budget_node else ""
        published = None
        for item in card.css(".task-card__foot-item"):
            dm = _DATE_RE.search(item.attributes.get("title") or "")
            if dm:
                d, mo, y, h, mi = dm.groups()
                published = datetime.fromisoformat(f"{y}-{mo}-{d}T{h}:{mi}:00{MSK_OFFSET}")
                break
        chips = [c.text(strip=True) for c in card.css(".task-chip") if not c.text(strip=True).startswith("+")]
        responses = None
        for item in card.css(".task-card__foot-item"):
            if item.css_first(".fa-comments") is not None:
                responses = _int(item.text(strip=True))
        posts.append(
            Post(
                external_id=m.group(1),
                title=(link.attributes.get("title") or link.text()).strip(),
                text=desc,
                url=f"https://freelance.ru{href}",
                published_at=published,
                extra={"budget_raw": budget, "category": ", ".join(chips), "responses": responses},
            )
        )
    return posts


class FreelanceRuCollector:
    kind = "freelance_ru"

    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def fetch(self, address: str, state: dict) -> list[Post]:
        resp = await self.client.get("https://freelance.ru/task")
        resp.raise_for_status()
        return _seen_filter(parse_freelance_ru(resp.text), state)


# ---------- Freelancehunt ----------

def parse_freelancehunt(payload: dict) -> list[Post]:
    posts = []
    for p in payload.get("data") or []:
        a = p.get("attributes") or {}
        budget = a.get("budget") or {}
        published = None
        if a.get("published_at"):
            try:
                published = datetime.fromisoformat(a["published_at"])
            except ValueError:
                published = None
        posts.append(
            Post(
                external_id=str(p.get("id")),
                title=(a.get("name") or "").strip(),
                text=(a.get("description") or "").strip(),
                url=((p.get("links") or {}).get("self") or {}).get("web", ""),
                published_at=published,
                extra={
                    "budget_min": budget.get("amount"),
                    "budget_max": budget.get("amount"),
                    "currency": budget.get("currency") or "",
                    "category": ", ".join(s.get("name", "") for s in a.get("skills") or []),
                    "responses": _int(a.get("bid_count")),
                },
            )
        )
    return posts


class FreelancehuntCollector:
    """Публичный API v2. Заказчики в основном из Украины, поэтому по умолчанию источник на паузе."""

    kind = "freelancehunt"

    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def fetch(self, address: str, state: dict) -> list[Post]:
        resp = await self.client.get("https://api.freelancehunt.com/v2/projects")
        resp.raise_for_status()
        return _seen_filter(parse_freelancehunt(resp.json()), state)


def _int(value) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def now() -> datetime:
    return datetime.now(UTC)
