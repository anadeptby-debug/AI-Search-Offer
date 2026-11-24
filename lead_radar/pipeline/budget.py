"""Бюджет из текста. Регулярные выражения цен и диапазонов — по мотивам kwork_offer.py
из work-parser (MIT, © 2026 pica105), дополнены валютами РФ и Беларуси, «к»/«тыс».
Используется как подсказка: окончательные поля заполняет модель.
"""

import re
from dataclasses import dataclass

_CURRENCY = {
    "₽": "RUB", "руб": "RUB", "р.": "RUB", "rub": "RUB", "&#8381;": "RUB",
    "byn": "BYN", "бел": "BYN", "br": "BYN",
    "$": "USD", "usd": "USD", "долл": "USD",
    "€": "EUR", "eur": "EUR", "евро": "EUR",
    "грн": "UAH", "uah": "UAH", "₴": "UAH",
    "тенге": "KZT", "₸": "KZT", "kzt": "KZT",
}
_CUR_RE = r"(₽|руб\w*|р\.|rub|byn|бел\.?\s*руб\w*|br|\$|usd|долл\w*|€|eur|евро|грн|uah|₴|тенге|₸|kzt)"
_NUM = r"(\d[\d\s.,]*\d|\d)\s*(к|k|тыс\.?|т\.р\.?)?"

_RANGE_RE = re.compile(rf"(?:от\s*)?{_NUM}\s*{_CUR_RE}?\s*(?:до|-|–|—)\s*{_NUM}\s*{_CUR_RE}?", re.IGNORECASE)
_PRICE_RE = re.compile(rf"{_NUM}\s*{_CUR_RE}", re.IGNORECASE)
_LABEL_RE = re.compile(rf"(?:бюджет|цена|стоимость|оплата|гонорар|price|budget)[:\s]*(?:до\s*|от\s*)?{_NUM}", re.IGNORECASE)


@dataclass(frozen=True)
class Budget:
    min: int | None = None
    max: int | None = None
    currency: str = ""


def _currency(raw: str | None) -> str:
    if not raw:
        return ""
    raw = raw.lower().strip()
    if raw.startswith("бел"):
        return "BYN"
    for key, code in _CURRENCY.items():
        if raw.startswith(key):
            return code
    return ""


def _amount(num: str, mult: str | None) -> int | None:
    cleaned = re.sub(r"[\s]", "", num)
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", cleaned):
        cleaned = re.sub(r"[.,]", "", cleaned)
    cleaned = cleaned.replace(",", ".")
    try:
        value = float(cleaned)
    except ValueError:
        return None
    if mult and mult.lower().rstrip(".") in ("к", "k", "тыс", "т.р"):
        value *= 1000
    return int(value) if 10 <= value <= 50_000_000 else None


def extract_budget(text: str) -> Budget:
    m = _RANGE_RE.search(text)
    if m and (m.group(3) or m.group(6) or re.search(r"бюджет|цена|стоимость|оплата", text, re.IGNORECASE)):
        a, b = _amount(m.group(1), m.group(2)), _amount(m.group(4), m.group(5))
        cur = _currency(m.group(6)) or _currency(m.group(3))
        if a and b and a < b:
            return Budget(a, b, cur)
    m = _PRICE_RE.search(text)
    if m:
        a = _amount(m.group(1), m.group(2))
        if a:
            return Budget(a, a, _currency(m.group(3)))
    m = _LABEL_RE.search(text)
    if m:
        a = _amount(m.group(1), m.group(2))
        if a:
            return Budget(a, a, "")
    return Budget()
