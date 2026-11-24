"""Человеческие названия причин отсева (поле raw_posts.outcome)."""

from .pipeline.prefilter import REASON_LABELS

LLM_REASONS = {
    "spam": "спам",
    "ad": "реклама",
    "self_promo": "самопиар исполнителя",
    "vacancy": "вакансия в штат",
    "off_topic": "не по профилю",
    "no_tech_work": "нет технической работы",
    "none": "не заказ",
    "rejected": "не заказ",
}

REGIONS = {"UA": "Украина", "KZ": "Казахстан", "other": "другая страна"}

# Группы для фильтра в панели: префикс outcome → подпись
GROUPS = {
    "llm_": "Отсеяла модель",
    "words_": "Отсеяно по словам (модель была недоступна)",
    "prefilter_": "Отсеяно до модели",
    "region_": "Не наш регион",
}

NOT_REJECTED = ("lead", "lead_manual", "duplicate", "")


def reason_label(outcome: str) -> str:
    if outcome.startswith("llm_"):
        return "Модель: " + LLM_REASONS.get(outcome[4:], outcome[4:])
    if outcome.startswith("words_"):
        return "Без модели: " + REASON_LABELS.get(outcome[6:], outcome[6:])
    if outcome.startswith("prefilter_"):
        return "До модели: " + REASON_LABELS.get(outcome[10:], outcome[10:])
    if outcome.startswith("region_"):
        return "Регион: " + REGIONS.get(outcome[7:], outcome[7:])
    return {"lead": "заказ", "lead_manual": "возвращён вручную", "duplicate": "дубль"}.get(outcome, outcome)
