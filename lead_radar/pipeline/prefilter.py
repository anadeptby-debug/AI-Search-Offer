"""Дешёвый первый контур: ключевые слова до вызова модели.

Основа — filters.py из tg-lead-radar (MIT, © 2026 David Tirayan): поиск по основам слов
с начала слова, отсев рекламы и самопиара, вето на «чужую» роль в заголовке, отсев
вакансий в штат. Словари дополнены из work-parser (MIT, © 2026 pica105) и расширены
под профиль Anadept: в отличие от оригинала, сайты, приложения и фронтенд — наш профиль.
Добавлены маркеры «потребности» для бизнес-чатов, где заказ звучит как вопрос.
"""

import re
from dataclasses import dataclass, field

CATEGORIES: dict[str, list[str]] = {
    "fix": ["почин", "исправ", "доработ", "доделать", "ошибк", "баг", "не работает",
            "перестал работа", "падает", "сломал", "поддержк сайт"],
    "chatbot": ["бот", "чат-бот", "чатбот", "aiogram", "tg-бот", "телеграм-бот", "telegram-бот",
                "telegram bot", "телеграм бот", "тг бот", "mini app", "мини-приложени", "webapp",
                "whatsapp", "вотсап", "ватсап", "bot api"],
    "ai": ["нейросет", "gpt", "chatgpt", "llm", "ии-", "искусственн интеллект", "openai", "claude",
           "распознаван", "whisper", "транскриб", "rag", "машинн обучен", "ml-", "компьютерн зрени"],
    "ai_agent": ["ai-агент", "ии-агент", "ai агент", "ии агент", "агент на", "ai agent", "ии-ассистент",
                 "ai-ассистент", "голосов ассистент", "автоответчик"],
    "automation": ["автоматизац", "автоматизир", "скрипт", "рутин", "n8n", "make.com", "zapier",
                   "бизнес-процесс", "rpa", "поток заявок", "обработк заявок", "вручную", "руками"],
    "integration": ["интеграц", "crm", "амо", "amocrm", "битрикс", "bitrix", "1с", "1c", "api",
                    "вебхук", "webhook", "google sheets", "гугл таблиц", "мойсклад", "getcourse",
                    "геткурс", "retailcrm", "yclients"],
    "parsing": ["парсер", "парсинг", "спарсить", "скрапинг", "сбор данных", "выгрузк", "мониторинг цен"],
    "analytics": ["дашборд", "dashboard", "аналитик", "отчёт", "отчет", "power bi", "datalens",
                  "looker", "excel", "таблиц", "bi-", "сквозн аналитик"],
    "website": ["сайт", "лендинг", "landing", "интернет-магазин", "веб-сервис", "веб-приложени",
                "web-приложени", "wordpress", "tilda", "тильд", "битрикс-сайт", "бэкенд", "backend",
                "фронтенд", "frontend", "react", "vue", "next.js", "django", "fastapi", "laravel",
                "личный кабинет", "маркетплейс", "платформ"],
    "app": ["приложени", "мобильн", "android", "ios", "flutter", "react native", "kotlin", "swift"],
    "python": ["python", "питон", "разработчик", "программист", "разработк"],
}

# Слабые сигналы: в одиночку проходят, но «чужая» тема их перебивает
WEAK_CATEGORIES = {"python", "analytics", "website", "app"}
CORE_CATEGORIES = {"fix", "chatbot", "ai", "ai_agent", "automation", "integration", "parsing"}

# Самопиар исполнителей, резюме
ANTI = [
    "ищу работу", "ищу заказ", "ищу проект", "ищу себе", "ищу позици", "резюме", "#резюме",
    "предлагаю услуги", "предлагаю свои услуги", "мои услуги", "возьму заказ", "выполню ваш",
    "готов взяться", "открыт к предложени", "#ищуработу", "мы создаем", "мы создаём",
    "мы разрабатываем", "наша студия", "наша команда разрабат", "мы делаем сайты", "обо мне:",
    "мой опыт:", "меня зовут", "я начинающий", "мое портфолио", "моё портфолио", "#помогу",
    "сделаю сайт", "сделаю бота", "создам сайт", "создам бота", "разработаю",
]

# Реклама, курсы, розыгрыши
ADS = [
    "erid", "#реклама", "промокод", "скидк", "розыгрыш", "вебинар", "бесплатный урок",
    "бесплатный курс", "интенсив", "марафон", "подписывайся", "подпишись", "запишись на курс",
    "набор на курс", "регистрируйся", "по ссылке в шапке", "заработок от", "пассивный доход",
]

# Чужие роли: в заголовке решают безусловно (если нет сильного сигнала)
TOPIC_VETO = [
    "дизайнер", "логотип", "smm", "смм", "таргетолог", "таргетированн", "копирайт", "монтаж",
    "видеомонтаж", "маркетолог", "продажник", "менеджер по продаж", "озвучк", "иллюстратор",
    "моушн", "3d-модел", "сеошник", "ассистент", "рекрутер", "hr-", "эйчар", "контент-менеджер",
    "сценарист", "фотограф", "бухгалтер", "юрист", "переводчик", "оператор", "модератор",
    "менеджер маркетплейс", "менеджер по работе", "проджект", "специалист поддержки", "редактор",
    "отзыв", "рерайт", "ведение соцсет", "ручн", "наполнени карточ", "карточки товар",
    "заполнять характеристик", "лидоген", "поиск клиентов",
]

# Работа в штат: отсекаем, если нет признаков проектной работы
STAFF_MARKERS = [
    "в штат", "полная занятость", "по тк", "трудоустройств", "оклад", "фуллтайм", "фулл-тайм",
    "full-time", "fulltime", "испытательный срок", "соцпакет", "дмс", "график 5/2", "офис в",
    "релокац", "собеседован",
]
FREELANCE_MARKERS = [
    "фриланс", "проектн", "разов", "сдельн", "за задачу", "за проект", "подработк", "почасов",
    "бюджет", "тз", "техзадан", "под ключ", "срок",
]

# Скрытая потребность в бизнес-чатах: «кто может сделать…», «посоветуйте…»
NEED_MARKERS = [
    "нужен", "нужна", "нужно", "нужны", "ищу разработчик", "ищу программист", "ищу исполнител",
    "ищем разработчик", "ищем исполнител", "ищем подрядчик", "ищу подрядчик", "кто может",
    "кто сможет", "кто делает", "кто занимается", "посоветуйте", "порекомендуйте", "подскажите",
    "хотим", "хочу", "требуется", "задача", "заказ", "сколько стоит", "во сколько обойдется",
    "можно ли автоматизир", "как автоматизир", "не успева", "теряем", "как вы справляетесь",
    "чем пользуетесь", "какой сервис",
]


def _stem_pattern(stem: str) -> re.Pattern[str]:
    # Каждое слово — основа: «поток заявок» ловит и «потоком заявок»
    words = [re.escape(w) + r"\w*" for w in stem.split()]
    return re.compile(r"(?<!\w)" + r"\s+".join(words), re.IGNORECASE)


def _compile(stems: list[str]) -> list[re.Pattern[str]]:
    return [_stem_pattern(s) for s in stems]


_CAT = {cat: _compile(stems) for cat, stems in CATEGORIES.items()}
_ANTI = _compile(ANTI + ADS)
_VETO = _compile(TOPIC_VETO)
_STAFF = _compile(STAFF_MARKERS)
_FREELANCE = _compile(FREELANCE_MARKERS)
_NEED = _compile(NEED_MARKERS)
_HASHTAG_LINE = re.compile(r"(?:#[\w_]+[\s,]*)+", re.UNICODE)
_DIGEST_MARKER = "подборка заказов"


@dataclass(frozen=True)
class MatchResult:
    categories: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    need: bool = False
    rejected: str = ""  # anti / veto / staff / empty / nomatch

    @property
    def matched(self) -> bool:
        return bool(self.categories) and not self.rejected


def title_zone(text: str) -> str:
    """Заголовок и идущие за ним строки из одних хэштегов."""
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    if not lines:
        return ""
    zone = [lines[0]]
    for line in lines[1:]:
        if not _HASHTAG_LINE.fullmatch(line):
            break
        zone.append(line)
    return "\n".join(zone)


def _core(fragment: str) -> bool:
    return any(p.search(fragment) for cat in CORE_CATEGORIES for p in _CAT[cat])


def match(text: str) -> MatchResult:
    if not text or len(text.strip()) < 15:
        return MatchResult(rejected="empty")
    if any(p.search(text) for p in _ANTI):
        return MatchResult(rejected="anti")
    first_line = text.split("\n", 1)[0]
    scan = first_line if _DIGEST_MARKER in first_line.lower() else text

    title = title_zone(scan)
    if not _core(title) and any(p.search(title) for p in _VETO):
        return MatchResult(rejected="veto")

    keywords: list[str] = []
    hits: dict[str, int] = {}
    for cat, patterns in _CAT.items():
        n = 0
        for p in patterns:
            m = p.search(scan)
            if m:
                n += 1
                keywords.append(m.group(0).lower())
        if n:
            hits[cat] = n
    order = list(CATEGORIES)
    categories = sorted(hits, key=lambda c: (-hits[c], order.index(c)))
    if not categories:
        return MatchResult(rejected="nomatch")

    strong = [c for c in categories if c not in WEAK_CATEGORIES]
    if not strong and any(p.search(scan) for p in _VETO):
        return MatchResult(rejected="veto")
    if any(p.search(text) for p in _STAFF) and not any(p.search(text) for p in _FREELANCE):
        return MatchResult(rejected="staff")
    need = any(p.search(text) for p in _NEED)
    return MatchResult(categories=categories, keywords=keywords, need=need)


def passes(text: str, *, order_feed: bool, chat: bool) -> tuple[bool, MatchResult]:
    """Решение первого контура.

    order_feed — лента заказов (биржа или канал заказов): там почти всё — заказы, поэтому
    модели отдаём всё, кроме явной рекламы и самопиара.
    chat — живой чат: заказ там звучит как вопрос, поэтому нужна тема И маркер потребности.
    """
    result = match(text)
    if result.rejected in ("anti", "empty"):
        return False, result
    if order_feed:
        return result.rejected != "staff", result
    if not result.matched:
        return False, result
    if chat and not result.need:
        return False, result
    return True, result
