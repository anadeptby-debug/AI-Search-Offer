"""Дешёвый первый контур: ключевые слова до вызова модели.

Основа — filters.py из tg-lead-radar (MIT, © 2026 David Tirayan): поиск по основам слов
с начала слова, отсев рекламы и самопиара, вето на «чужую» роль в заголовке, отсев
вакансий в штат. Словари дополнены из work-parser (MIT, © 2026 pica105) и расширены
под профиль Anadept: в отличие от оригинала, сайты, приложения и фронтенд — наш профиль.
Добавлены маркеры «потребности» для бизнес-чатов, где заказ звучит как вопрос.

Главное правило: слова не должны терять заказы. Поэтому сразу отбрасывается только
помеченная реклама (erid, #реклама) и пустые посты. Самопиар, вакансии в штат и «чужие»
роли слова лишь замечают, а решает Claude. Для обычных каналов и чатов слова отвечают
на один вопрос — есть ли в посте IT-тема вообще. Строгий режим (`match().matched`)
используется только когда модель недоступна, и при поиске новых каналов.
"""

import re
from dataclasses import dataclass, field

CATEGORIES: dict[str, list[str]] = {
    "fix": ["почин", "исправ", "доработ", "доделать", "ошибк", "баг", "не работает",
            "перестал работа", "падает", "сломал", "поддержк сайт", "техподдержк", "обновить сайт"],
    "chatbot": ["бот", "чат-бот", "чатбот", "aiogram", "tg-бот", "телеграм-бот", "telegram-бот",
                "telegram bot", "телеграм бот", "тг бот", "mini app", "мини-приложени", "webapp",
                "whatsapp", "вотсап", "ватсап", "bot api", "salebot", "botmother", "max бот"],
    "ai": ["нейросет", "нейронк", "gpt", "chatgpt", "llm", "ии", "ии-", "ai", "искусственн интеллект",
           "openai", "claude", "gemini", "deepseek", "qwen", "yandexgpt", "gigachat", "распознаван",
           "whisper", "транскриб", "rag", "машинн обучен", "ml", "компьютерн зрени", "промпт"],
    "ai_agent": ["ai-агент", "ии-агент", "ai агент", "ии агент", "агент на", "ai agent", "ии-ассистент",
                 "ai-ассистент", "голосов ассистент", "голосов бот", "автоответчик", "ии-продав",
                 "ии-менеджер", "ai-менеджер"],
    "automation": ["автоматизац", "автоматизир", "скрипт", "рутин", "n8n", "make.com", "zapier",
                   "бизнес-процесс", "rpa", "поток заявок", "обработк заявок", "вручную", "руками",
                   "albato", "apimonster"],
    "integration": ["интеграц", "crm", "амо", "amocrm", "битрикс", "bitrix", "1с", "1c", "api",
                    "вебхук", "webhook", "google sheets", "гугл таблиц", "мойсклад", "getcourse",
                    "геткурс", "retailcrm", "yclients", "эквайринг", "платёжн", "платежн", "юкасс"],
    "parsing": ["парсер", "парсинг", "спарсить", "скрапинг", "сбор данных", "выгрузк", "мониторинг цен"],
    "analytics": ["дашборд", "dashboard", "аналитик", "отчёт", "отчет", "power bi", "datalens",
                  "looker", "excel", "таблиц", "bi-", "сквозн аналитик", "база данных", "баз данных",
                  "sql", "postgres", "mysql", "clickhouse"],
    "website": ["сайт", "лендинг", "landing", "интернет-магазин", "веб-сервис", "веб-приложени",
                "web-приложени", "wordpress", "tilda", "тильд", "битрикс-сайт", "бэкенд", "backend",
                "фронтенд", "frontend", "react", "vue", "next.js", "django", "fastapi", "laravel",
                "личный кабинет", "маркетплейс", "платформ", "верстк", "вёрстк", "html", "css",
                "opencart", "woocommerce", "insales", "shopify", "webflow", "вебсайт", "сервис для"],
    "app": ["приложени", "мобильн", "android", "ios", "flutter", "react native", "kotlin", "swift",
            "десктоп", "desktop", "pwa", "браузерн расширени", "расширение для chrome"],
    "devops": ["сервер", "хостинг", "деплой", "задеплоить", "docker", "linux", "vps", "vds", "devops",
               "kubernetes", "nginx", "домен", "ssl", "бэкап", "резервн копи", "облак", "администрир"],
    "dev": ["python", "питон", "разработчик", "программист", "разработк", "программирован", "it",
            "айти", "код", "github", "javascript", "typescript", "php", "java", "golang", "c#",
            "node", "unity", "тестировщик", "автотест", "qa", "техническ задани", "техзадани", "тз"],
}

# Слабые сигналы: в строгом режиме «чужая» тема их перебивает
WEAK_CATEGORIES = {"dev", "analytics", "website", "app", "devops"}
CORE_CATEGORIES = {"fix", "chatbot", "ai", "ai_agent", "automation", "integration", "parsing"}

# Помеченная реклама — единственное, что отбрасывается сразу и всегда
HARD_ADS = ["erid", "#реклама", "на правах рекламы", "реклама. "]

# Похоже на самопиар исполнителя. Только флаг: решает модель
# («меня зовут Анна, нужен сайт» — это заказчик)
SELF_PROMO = [
    "ищу работу", "ищу заказ", "ищу проект", "ищу себе", "ищу позици", "резюме", "#резюме",
    "предлагаю услуги", "предлагаю свои услуги", "мои услуги", "возьму заказ", "выполню ваш",
    "готов взяться", "открыт к предложени", "#ищуработу", "мы создаем", "мы создаём",
    "мы разрабатываем", "наша студия", "наша команда разрабат", "мы делаем сайты", "обо мне:",
    "мой опыт:", "меня зовут", "я начинающий", "мое портфолио", "моё портфолио", "#помогу",
    "сделаю сайт", "сделаю бота", "создам сайт", "создам бота", "разработаю",
]

# Похоже на рекламу курсов и розыгрышей. Только флаг («бот для розыгрышей» — это заказ)
AD_WORDS = [
    "промокод", "скидк", "розыгрыш", "вебинар", "бесплатный урок", "бесплатный курс", "интенсив",
    "марафон", "подписывайся", "подпишись", "запишись на курс", "набор на курс", "регистрируйся",
    "по ссылке в шапке", "заработок от", "пассивный доход",
]

# «Чужие» роли в заголовке. Только флаг
TOPIC_VETO = [
    "дизайнер", "логотип", "smm", "смм", "таргетолог", "таргетированн", "копирайт", "монтаж",
    "видеомонтаж", "маркетолог", "продажник", "менеджер по продаж", "озвучк", "иллюстратор",
    "моушн", "3d-модел", "сеошник", "ассистент", "рекрутер", "hr-", "эйчар", "контент-менеджер",
    "сценарист", "фотограф", "бухгалтер", "юрист", "переводчик", "оператор", "модератор",
    "менеджер маркетплейс", "менеджер по работе", "проджект", "специалист поддержки", "редактор",
    "отзыв", "рерайт", "ведение соцсет", "ручн", "наполнени карточ", "карточки товар",
    "заполнять характеристик", "лидоген", "поиск клиентов",
]

# Похоже на вакансию в штат (если нет признаков проектной работы). Только флаг
STAFF_MARKERS = [
    "в штат", "полная занятость", "по тк", "трудоустройств", "оклад", "фуллтайм", "фулл-тайм",
    "full-time", "fulltime", "испытательный срок", "соцпакет", "дмс", "график 5/2", "офис в",
    "релокац", "собеседован",
]
FREELANCE_MARKERS = [
    "фриланс", "проектн", "разов", "сдельн", "за задачу", "за проект", "подработк", "почасов",
    "бюджет", "тз", "техзадан", "под ключ", "срок",
]

# Явная потребность: «кто может сделать…», «посоветуйте…»
NEED_MARKERS = [
    "нужен", "нужна", "нужно", "нужны", "ищу разработчик", "ищу программист", "ищу исполнител",
    "ищем разработчик", "ищем исполнител", "ищем подрядчик", "ищу подрядчик", "кто может",
    "кто сможет", "кто делает", "кто занимается", "посоветуйте", "порекомендуйте", "подскажите",
    "хотим", "хочу", "требуется", "задача", "заказ", "сколько стоит", "во сколько обойдется",
    "можно ли автоматизир", "как автоматизир", "не успева", "теряем", "как вы справляетесь",
    "чем пользуетесь", "какой сервис", "не справля",
]


def _stem_pattern(stem: str) -> re.Pattern[str]:
    # Каждое слово — основа: «поток заявок» ловит и «потоком заявок».
    # Короткие латинские аббревиатуры (ai, ml, it, qa…) и «ии», «тз» — только целым словом.
    words = stem.split()
    exact = len(words) == 1 and len(stem) <= 3 and stem.replace("#", "").isalnum()
    body = r"\s+".join(re.escape(w) + ("" if exact else r"\w*") for w in words)
    return re.compile(r"(?<!\w)" + body + (r"(?!\w)" if exact else ""), re.IGNORECASE)


def _compile(stems: list[str]) -> list[re.Pattern[str]]:
    return [_stem_pattern(s) for s in stems]


_CAT = {cat: _compile(stems) for cat, stems in CATEGORIES.items()}
_HARD_ADS = [re.compile(re.escape(s), re.IGNORECASE) for s in HARD_ADS]
_SELF_PROMO = _compile(SELF_PROMO)
_AD_WORDS = _compile(AD_WORDS)
_VETO = _compile(TOPIC_VETO)
_STAFF = _compile(STAFF_MARKERS)
_FREELANCE = _compile(FREELANCE_MARKERS)
_NEED = _compile(NEED_MARKERS)
_HASHTAG_LINE = re.compile(r"(?:#[\w_]+[\s,]*)+", re.UNICODE)
_DIGEST_MARKER = "подборка заказов"

REASON_LABELS = {
    "empty": "пустой или слишком короткий пост",
    "ad": "помеченная реклама (erid, #реклама)",
    "nomatch": "нет IT-темы",
    "self_promo": "похоже на самопиар исполнителя",
    "ads": "похоже на рекламу курсов",
    "veto": "в заголовке не IT-роль",
    "staff": "похоже на вакансию в штат",
    "noneed": "чат: нет явной потребности",
}


@dataclass(frozen=True)
class MatchResult:
    categories: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    need: bool = False
    flags: tuple[str, ...] = ()  # self_promo / ads / veto / staff — подозрения, решает модель
    hard: str = ""  # empty / ad — отбрасывается всегда

    @property
    def topic(self) -> bool:
        """Есть ли IT-тема хоть в каком-то виде."""
        return bool(self.categories)

    @property
    def rejected(self) -> str:
        """Причина отказа в строгом режиме (без модели)."""
        if self.hard:
            return self.hard
        if self.flags:
            return self.flags[0]
        return "" if self.categories else "nomatch"

    @property
    def matched(self) -> bool:
        return not self.rejected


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
        return MatchResult(hard="empty")
    if any(p.search(text) for p in _HARD_ADS):
        return MatchResult(hard="ad")
    first_line = text.split("\n", 1)[0]
    scan = first_line if _DIGEST_MARKER in first_line.lower() else text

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

    flags: list[str] = []
    if any(p.search(text) for p in _SELF_PROMO):
        flags.append("self_promo")
    if any(p.search(text) for p in _AD_WORDS):
        flags.append("ads")
    title = title_zone(scan)
    strong = [c for c in categories if c not in WEAK_CATEGORIES]
    if (not _core(title) and any(p.search(title) for p in _VETO)) or (
            categories and not strong and any(p.search(scan) for p in _VETO)):
        flags.append("veto")
    if any(p.search(text) for p in _STAFF) and not any(p.search(text) for p in _FREELANCE):
        flags.append("staff")
    need = any(p.search(text) for p in _NEED)
    return MatchResult(categories=categories, keywords=keywords, need=need, flags=tuple(flags))


def passes(text: str, *, order_feed: bool, chat: bool) -> tuple[bool, MatchResult]:
    """Пропустить ли пост к модели.

    Лента заказов (биржа, канал заказов): всё, кроме пустого и помеченной рекламы.
    Обычный канал и чат: всё, где есть IT-тема. Самопиар, вакансии и чужие роли решает модель.
    """
    result = match(text)
    if result.hard:
        return False, result
    if order_feed:
        return True, result
    return result.topic, result


def strict_passes(result: MatchResult, *, order_feed: bool, chat: bool) -> bool:
    """Строгий режим для работы без модели: никаких подозрений, а в чате — ещё и явная потребность."""
    if not result.matched:
        return False
    return not (chat and not order_feed and not result.need)
