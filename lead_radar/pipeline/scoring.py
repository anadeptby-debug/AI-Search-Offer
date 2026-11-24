"""Итоговый скор 0-100: релевантность, коммерческий потенциал, свежесть, бюджет, вес источника.
Веса — простая формула; правятся здесь, а позже подстраиваются по оценкам 👍/👎."""

from datetime import UTC, datetime

# Примерный курс для сравнения бюджетов между валютами (только для скоринга)
TO_RUB = {"RUB": 1, "BYN": 28, "USD": 90, "EUR": 98, "UAH": 2.2, "KZT": 0.18, "": 1}


def freshness(published_at: datetime | None, now: datetime | None = None) -> float:
    """1.0 — только что, 0 — старше трёх суток."""
    if published_at is None:
        return 0.6
    now = now or datetime.now(UTC)
    if published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=UTC)
    hours = max(0.0, (now - published_at).total_seconds() / 3600)
    return max(0.0, 1 - hours / 72)


def budget_points(amount: int | None, currency: str) -> float:
    if not amount:
        return 0.0
    rub = amount * TO_RUB.get(currency, 1)
    if rub >= 100_000:
        return 10
    if rub >= 30_000:
        return 7
    if rub >= 10_000:
        return 4
    if rub >= 3_000:
        return 1
    return -5  # «бот за 500 рублей»


def competition_points(responses: int | None) -> float:
    """Мало откликов — выше шанс. Идея сортировки по числу откликов — из freelance-order-catcher."""
    if responses is None:
        return 0.0
    if responses == 0:
        return 6
    if responses <= 3:
        return 3
    if responses >= 30:
        return -10
    if responses >= 15:
        return -5
    return 0.0


def score(*, relevance: int, commercial: int, intent: str, published_at: datetime | None,
          budget: int | None, currency: str, source_weight: float = 1.0, now: datetime | None = None,
          responses: int | None = None) -> int:
    base = 0.55 * relevance + 0.30 * commercial
    base += 10 * freshness(published_at, now)
    base += budget_points(budget, currency)
    base += competition_points(responses)
    if intent == "potential_need":
        base -= 8  # потребность ценна, но до заказа ещё далеко
    base *= max(0.3, min(1.5, source_weight))
    return int(max(0, min(100, round(base))))
