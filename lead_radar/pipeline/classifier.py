"""Второй контур: Claude решает, заказ ли это, и заполняет поля.

Приёмы из tg-lead-radar (MIT): сначала модель разбирает задачу своими словами, потом
выносит вердикт; «опорные» поля (tech_work, employment) перепроверяют итоговый флаг.
Ответ — строго по JSON-схеме (structured outputs), поэтому парсинг не ломается.
"""

import asyncio
import json
import logging
from dataclasses import asdict, dataclass

import anthropic
import httpx

log = logging.getLogger(__name__)

CATEGORIES = [
    "website", "app", "chatbot", "ai", "ai_agent", "automation", "integration",
    "parsing", "analytics", "devops", "fix", "it_other", "other",
]
CATEGORY_LABELS = {
    "website": "Сайт / веб-сервис", "app": "Приложение", "chatbot": "Бот",
    "ai": "ИИ-решение", "ai_agent": "AI-агент", "automation": "Автоматизация",
    "integration": "Интеграция", "parsing": "Парсинг", "analytics": "Аналитика",
    "devops": "Серверы / DevOps", "fix": "Доработка / починка", "it_other": "Другое IT",
    "other": "Другое",
}
INTENTS = ["direct_order", "potential_need", "not_lead"]
INTENT_LABELS = {"direct_order": "Прямой заказ", "potential_need": "Потребность", "not_lead": "Не заказ"}
REJECTS = ["none", "spam", "ad", "self_promo", "vacancy", "off_topic", "no_tech_work"]

SCHEMA = {
    "type": "object",
    "properties": {
        "task": {"type": "string", "description": "Что нужно сделать, одной фразой своими словами"},
        "tech_work": {"type": "boolean"},
        "employment": {"type": "string", "enum": ["project", "staff", "not_order"]},
        "intent": {"type": "string", "enum": INTENTS},
        "reject_reason": {"type": "string", "enum": REJECTS},
        "category": {"type": "string", "enum": CATEGORIES},
        "region": {"type": "string", "enum": ["RU", "BY", "UA", "KZ", "other", "unknown"]},
        "budget_min": {"type": "integer", "description": "0, если не указан"},
        "budget_max": {"type": "integer", "description": "0, если не указан"},
        "currency": {"type": "string", "enum": ["RUB", "BYN", "USD", "EUR", "UAH", "KZT", ""]},
        "deadline": {"type": "string", "description": "Срок как в тексте или пустая строка"},
        "relevance": {"type": "integer", "description": "0-100: насколько задача в профиле исполнителя"},
        "commercial": {"type": "integer", "description": "0-100: готовность заплатить и ясность задачи"},
        "summary": {"type": "string", "description": "До 160 символов: суть заказа для карточки"},
    },
    "required": [
        "task", "tech_work", "employment", "intent", "reject_reason", "category", "region",
        "budget_min", "budget_max", "currency", "deadline", "relevance", "commercial", "summary",
    ],
    "additionalProperties": False,
}

SYSTEM_TEMPLATE = """Ты отбираешь заказы для исполнителя на русскоязычном рынке (Россия и Беларусь).

Профиль исполнителя:
{profile}

Тебе дают публикацию из Telegram, ВКонтакте или с фриланс-биржи. Разбери её и заполни поля
по порядку: сначала пойми задачу, потом выноси вердикт.

intent:
- direct_order — автор прямо ищет исполнителя или публикует задачу с оплатой;
- potential_need — автор описывает проблему или желание, которое решается услугами из профиля,
  но исполнителя явно не ищет («менеджеры тонут в заявках», «как связать сайт с CRM?»);
- not_lead — реклама, курсы, новости, резюме, самопиар исполнителей и студий, вакансия в штат,
  задача без технической работы.

tech_work — нужна ли техническая работа из профиля (код, боты, интеграции, no-code-сценарии,
парсинг, ИИ, сайты, приложения, аналитика). Ручной ввод данных, SMM, дизайн без разработки,
тексты, продажи — false.

employment — project (разовая или проектная работа), staff (вакансия в штат), not_order.

region — откуда заказчик, если видно по тексту, валюте, городу или площадке; иначе unknown.
Бюджет в BYN — Беларусь, в рублях без других признаков — RU.

relevance: 80-100 — точно наш профиль; 50-79 — частично; ниже 50 — мимо.
commercial: высокий, если есть бюджет, понятное ТЗ, сроки, контакт; низкий для расплывчатых
вопросов и «сделать бесплатно / за отзыв».

Не путай заказчика с исполнителем:
- заказчик тоже может представиться («Здравствуйте, меня зовут Анна, нужен сайт») — это заказ;
- «бот для розыгрышей», «бот с промокодами», «сайт для марафона», «интеграция с вебинарной
  платформой» — это заказы, хотя в них есть рекламные слова;
- not_lead — только когда автор сам продаёт свои услуги, курс или рекламирует что-то.
Любая задача из IT (код, сайты, боты, ИИ, автоматизация, интеграции, серверы, данные) — tech_work=true,
даже если она маленькая, странно сформулирована или бюджет низкий.

Сомневаешься между direct_order и not_lead при наличии технической задачи — выбирай
direct_order с умеренными оценками: потерянный заказ хуже лишней карточки.
Ничего не выдумывай: бюджет и срок — только если они есть в тексте."""


@dataclass
class Verdict:
    task: str = ""
    tech_work: bool = False
    employment: str = "not_order"
    intent: str = "not_lead"
    reject_reason: str = "none"
    category: str = "other"
    region: str = "unknown"
    budget_min: int = 0
    budget_max: int = 0
    currency: str = ""
    deadline: str = ""
    relevance: int = 0
    commercial: int = 0
    summary: str = ""

    @property
    def is_lead(self) -> bool:
        if self.intent == "not_lead" or not self.tech_work:
            return False
        if self.employment == "staff":
            return False
        if self.employment == "not_order" and self.intent == "direct_order":
            return False
        return True

    @classmethod
    def from_dict(cls, data: dict) -> "Verdict":
        known = {k: data[k] for k in cls.__dataclass_fields__ if k in data}
        v = cls(**known)
        v.relevance = max(0, min(100, int(v.relevance)))
        v.commercial = max(0, min(100, int(v.commercial)))
        return v

    def to_dict(self) -> dict:
        return asdict(self)


def feedback_block(positive: list[str], negative: list[str]) -> str:
    """Оценки владельца как примеры для модели. Идея — из freelance-monitor-bot: последние
    понравившиеся и отклонённые заказы подсказывают, что ценить выше, а что ниже."""
    lines = []
    if positive:
        lines.append("Владелец отметил как подходящие (похожие оценивай выше):")
        lines += [f"- {t}" for t in positive]
    if negative:
        lines.append("Владелец отметил как неподходящие (похожие оценивай ниже):")
        lines += [f"- {t}" for t in negative]
    return "\n".join(lines)


class LLMRefused(RuntimeError):
    pass


class Classifier:
    def __init__(self, client: anthropic.AsyncAnthropic, model: str, profile: str, effort: str = "low",
                 fallbacks: bool = True):
        self.client = client
        self.model = model
        self.effort = effort
        self.fallbacks = fallbacks
        self.system = SYSTEM_TEMPLATE.format(profile=profile)

    def _user_prompt(self, text: str, source_hint: str, examples: str = "") -> str:
        prefix = f"{examples}\n\n" if examples else ""
        return f"{prefix}Источник: {source_hint}\n\nТекст публикации:\n{text[:12000]}"

    async def classify(self, text: str, source_hint: str = "", examples: str = "") -> Verdict:
        kwargs = dict(
            model=self.model,
            max_tokens=2048,
            system=[{"type": "text", "text": self.system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": self._user_prompt(text, source_hint, examples)}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": SCHEMA}},
        )
        if self.fallbacks:
            response = await self.client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
            )
        else:
            response = await self.client.messages.create(**kwargs)
        if response.stop_reason == "refusal":
            raise LLMRefused(getattr(response.stop_details, "category", None) or "refusal")
        if response.stop_reason == "max_tokens":
            raise RuntimeError("Ответ модели обрезан по max_tokens")
        raw = next((b.text for b in response.content if b.type == "text"), "")
        return Verdict.from_dict(json.loads(raw))


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


class OpenRouterClassifier(Classifier):
    """Тот же классификатор через OpenRouter (формат Chat Completions).

    Схема ответа передаётся как response_format json_schema со strict, а
    provider.require_parameters=true не даёт OpenRouter молча отправить запрос туда,
    где структурированный ответ не поддерживается: такой запрос завершится ошибкой.
    """

    def __init__(self, client: httpx.AsyncClient, api_key: str, model: str, profile: str, effort: str = "low"):
        self.http = client
        self.api_key = api_key
        self.model = model
        self.effort = effort
        self.system = SYSTEM_TEMPLATE.format(profile=profile)

    def _payload(self, text: str, source_hint: str, examples: str) -> dict:
        return {
            "model": self.model,
            "max_tokens": 2048,
            "messages": [
                {"role": "system", "content": self.system},
                {"role": "user", "content": self._user_prompt(text, source_hint, examples)},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "lead_verdict", "strict": True, "schema": SCHEMA},
            },
            "reasoning": {"effort": self.effort},
            "provider": {"require_parameters": True},
        }

    async def classify(self, text: str, source_hint: str = "", examples: str = "") -> Verdict:
        if not self.api_key:
            raise RuntimeError("Не задан OPENROUTER_API_KEY")
        headers = {"Authorization": f"Bearer {self.api_key}", "X-Title": "Lead Radar"}
        payload = self._payload(text, source_hint, examples)
        for attempt in range(3):
            resp = await self.http.post(OPENROUTER_URL, json=payload, headers=headers, timeout=120)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                await asyncio.sleep(2 ** attempt * 3)
                continue
            if resp.status_code >= 400:
                raise RuntimeError(f"OpenRouter {resp.status_code}: {resp.text[:300]}")
            break
        data = resp.json()
        if data.get("error"):
            raise RuntimeError(f"OpenRouter: {data['error']}")
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        if message.get("refusal") or choice.get("finish_reason") == "refusal":
            raise LLMRefused(str(message.get("refusal") or "refusal"))
        if choice.get("finish_reason") == "length":
            raise RuntimeError("Ответ модели обрезан по max_tokens")
        content = message.get("content") or ""
        if isinstance(content, list):  # некоторые провайдеры отдают части
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        return Verdict.from_dict(json.loads(content))


def make_classifier(settings, http: httpx.AsyncClient) -> Classifier:
    if settings.llm_provider == "openrouter":
        return OpenRouterClassifier(http, settings.openrouter_api_key, settings.llm_model,
                                    settings.profile_text, settings.llm_effort)
    return Classifier(anthropic.AsyncAnthropic(), settings.llm_model, settings.profile_text,
                      settings.llm_effort, settings.llm_fallbacks)
