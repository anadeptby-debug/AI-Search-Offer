"""Простой текстовый вызов модели (для откликов): OpenRouter или напрямую Anthropic."""

import asyncio

import anthropic
import httpx

from .config import Settings

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


class LLMError(RuntimeError):
    pass


async def complete(settings: Settings, http: httpx.AsyncClient, model: str, system: str, user: str,
                   max_tokens: int = 4096, effort: str = "medium") -> str:
    if settings.llm_provider == "openrouter":
        if not settings.openrouter_api_key:
            raise LLMError("Не задан OPENROUTER_API_KEY")
        payload = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "reasoning": {"effort": effort},
        }
        headers = {"Authorization": f"Bearer {settings.openrouter_api_key}", "X-Title": "Lead Radar"}
        for attempt in range(3):
            resp = await http.post(OPENROUTER_URL, json=payload, headers=headers, timeout=180)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                await asyncio.sleep(2 ** attempt * 3)
                continue
            if resp.status_code >= 400:
                raise LLMError(f"OpenRouter {resp.status_code}: {resp.text[:300]}")
            break
        data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        if message.get("refusal"):
            raise LLMError(f"Модель отказалась: {message['refusal']}")
        if choice.get("finish_reason") == "length":
            raise LLMError("Ответ модели обрезан по max_tokens")
        content = message.get("content") or ""
        if isinstance(content, list):
            content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        return content.strip()

    client = anthropic.AsyncAnthropic()
    response = await client.messages.create(
        model=model, max_tokens=max_tokens, system=system,
        messages=[{"role": "user", "content": user}], output_config={"effort": effort},
    )
    if response.stop_reason == "refusal":
        raise LLMError("Модель отказалась")
    if response.stop_reason == "max_tokens":
        raise LLMError("Ответ модели обрезан по max_tokens")
    return "".join(b.text for b in response.content if b.type == "text").strip()
