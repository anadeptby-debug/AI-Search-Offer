"""Дубликаты: точные (хэш нормализованного текста) и почти точные (SimHash и вхождение словесных пар).

Точный хэш — идея tg-lead-radar (MIT). SimHash добавлен, чтобы склеивать один заказ,
опубликованный в нескольких местах с разной обвязкой: «Новый заказ с Kwork: …»,
хэштеги, ссылки, подписи каналов.
"""

import hashlib
import re

_URL = re.compile(r"https?://\S+|t\.me/\S+|@\w+")
_HASHTAG = re.compile(r"#[\w_]+")
_NON_WORD = re.compile(r"[^\w\s]+", re.UNICODE)
_SPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    text = text.lower().replace("ё", "е")
    text = _URL.sub(" ", text)
    text = _HASHTAG.sub(" ", text)
    text = _NON_WORD.sub(" ", text)
    return _SPACE.sub(" ", text).strip()


def text_hash(text: str) -> str:
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()


def _shingles(words: list[str], size: int = 3) -> list[str]:
    if len(words) < size:
        return [" ".join(words)] if words else []
    return [" ".join(words[i : i + size]) for i in range(len(words) - size + 1)]


def simhash(text: str) -> int:
    """64-битный SimHash по словесным триграммам. Возвращает знаковое число (для BIGINT)."""
    words = normalize(text).split()
    vector = [0] * 64
    for sh in _shingles(words):
        h = int.from_bytes(hashlib.blake2b(sh.encode("utf-8"), digest_size=8).digest(), "big")
        for bit in range(64):
            vector[bit] += 1 if h >> bit & 1 else -1
    value = 0
    for bit in range(64):
        if vector[bit] > 0:
            value |= 1 << bit
    return value - (1 << 64) if value >= 1 << 63 else value


def hamming(a: int, b: int) -> int:
    return bin((a ^ b) & ((1 << 64) - 1)).count("1")


def is_near_duplicate(a: int, b: int, threshold: int = 6) -> bool:
    return hamming(a, b) <= threshold


def shingle_set(text: str, size: int = 2) -> frozenset[str]:
    return frozenset(_shingles(normalize(text).split(), size))


def containment(a: frozenset[str], b: frozenset[str]) -> float:
    """Доля меньшего текста, которая целиком есть в большем. Устойчиво к обвязке вроде
    «Новый проект с Kwork:» и подписей каналов, с которыми SimHash на коротких текстах не справляется."""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def is_same_order(a_text: str, b_text: str, threshold: float = 0.8, min_shingles: int = 6) -> bool:
    a, b = shingle_set(a_text), shingle_set(b_text)
    if min(len(a), len(b)) < min_shingles:
        return False
    return containment(a, b) >= threshold
