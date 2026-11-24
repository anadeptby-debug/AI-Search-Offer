import json

import httpx
import pytest

from lead_radar.config import Settings
from lead_radar.pipeline.classifier import LLMRefused, OpenRouterClassifier, make_classifier

VERDICT = {
    "task": "бот", "tech_work": True, "employment": "project", "intent": "direct_order", "reject_reason": "none",
    "category": "chatbot", "region": "RU", "budget_min": 40000, "budget_max": 40000, "currency": "RUB",
    "deadline": "", "relevance": 90, "commercial": 80, "summary": "Бот для записи",
}


def client_with(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_request_and_parse():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers["authorization"]
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop",
                                                      "message": {"content": json.dumps(VERDICT)}}]})

    clf = OpenRouterClassifier(client_with(handler), "key", "anthropic/claude-haiku-5.5", "профиль")
    v = await clf.classify("Нужен бот", "telegram", "примеры")
    assert v.is_lead and v.budget_min == 40000
    body = seen["body"]
    assert seen["auth"] == "Bearer key" and body["model"] == "anthropic/claude-haiku-5.5"
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["provider"]["require_parameters"] is True
    assert "примеры" in body["messages"][1]["content"]


async def test_retry_then_refusal():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"refusal": "нет"}}]})

    clf = OpenRouterClassifier(client_with(handler), "key", "m", "профиль")
    clf_sleep = __import__("asyncio").sleep
    import lead_radar.pipeline.classifier as mod
    mod.asyncio.sleep = lambda *_: clf_sleep(0)
    try:
        with pytest.raises(LLMRefused):
            await clf.classify("текст")
    finally:
        mod.asyncio.sleep = clf_sleep
    assert calls["n"] == 2


def test_factory_default_is_openrouter_haiku():
    clf = make_classifier(Settings(openrouter_api_key="k"), httpx.AsyncClient())
    assert isinstance(clf, OpenRouterClassifier) and clf.model == "anthropic/claude-haiku-5.5"
