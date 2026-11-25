"""Портфолио — единственный источник фактов для откликов и для Mini App.

Данные лежат в `portfolio.json`. Правило: только настоящие проекты и проверенные цифры.
Модель ссылается на опыт ТОЛЬКО отсюда; если подходящего кейса нет, отклик опирается на план
решения. `kind`: client — проект для клиента, own — свой проект, demo — демо без клиента.
`solo=true` — проект можно показывать в личном портфолио и в откликах «от себя»; проекты команды
используются только в откликах от лица команды. `solutions` — предложения по востребованным
темам (без утверждений о прошлых проектах), на них ведут ссылки из откликов «от себя».
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

DATA_PATH = Path(__file__).with_name("portfolio.json")


@dataclass(frozen=True)
class Case:
    id: str
    title: str
    summary: str
    facts: list[str]           # проверенные цифры и факты — модель цитирует только их
    stack: str
    categories: set[str]       # категории классификатора, к которым кейс подходит
    keywords: list[str] = field(default_factory=list)
    url: str = ""
    kind: str = "client"
    solo: bool = False


def load(path: Path = DATA_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _cases(data: dict) -> list[Case]:
    return [
        Case(id=c["id"], title=c["title"], summary=c["summary"], facts=c.get("facts", []), stack=c.get("stack", ""),
             categories=set(c.get("categories", [])), keywords=c.get("keywords", []), url=c.get("url", ""),
             kind=c.get("kind", "client"), solo=bool(c.get("solo", False)))
        for c in data.get("cases", [])
    ]


CASES: list[Case] = _cases(load())
SOLUTIONS: list[dict] = load().get("solutions", [])

# Служебные поля для подбора кейса — в открытое портфолио не отдаём
_PRIVATE = {"keywords", "categories"}


def public_portfolio() -> dict:
    data = load()
    return {"profile": data["profile"],
            "cases": [{k: v for k, v in c.items() if k not in _PRIVATE} for c in data["cases"] if c.get("solo")],
            "solutions": [{k: v for k, v in s.items() if k not in _PRIVATE} for s in data.get("solutions", [])]}


def pick_solution(text: str) -> dict | None:
    """Решение из портфолио, ближайшее к заказу (для ссылки в отклике «от себя»)."""
    low = text.lower()
    best = max(((sum(1 for k in s.get("keywords", []) if k in low), s) for s in SOLUTIONS),
               key=lambda x: x[0], default=(0, None))
    return best[1] if best[0] >= 2 else None


def pick_cases(category: str, text: str, limit: int = 1, solo_only: bool = False) -> list[Case]:
    """Подходящие кейсы: нужно хотя бы два совпадения по ключевым словам, категория — бонус.
    Лучше отклик без кейса, чем с кейсом не к месту («мобильная игра» ≠ приложение для сканера в 1С)."""
    low = text.lower()
    scored = []
    for case in CASES:
        if solo_only and not case.solo:
            continue
        hits = sum(1 for k in case.keywords if k in low)
        if hits >= 2:
            scored.append((hits + (2 if category in case.categories else 0), case))
    scored.sort(key=lambda x: -x[0])
    return [c for _, c in scored[:limit]]
