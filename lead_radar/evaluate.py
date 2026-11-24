"""Проверка качества отбора на размеченном наборе (идея eval из tg-lead-radar, MIT).

Формат файла — JSONL, по строке на пример:
  {"text": "...", "label": "lead" | "need" | "junk", "order_feed": true, "chat": false}
label: lead — прямой заказ, need — потребность, junk — не заказ.
Считает полноту (сколько заказов нашли) и точность (сколько найденного — заказы).
"""

import json
from pathlib import Path

import anthropic

from .config import get_settings
from .pipeline.classifier import Classifier
from .pipeline.prefilter import passes, strict_passes


async def run_eval(path: str, use_llm: bool = True) -> None:
    s = get_settings()
    cases = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    classifier = None
    if use_llm:
        classifier = Classifier(anthropic.AsyncAnthropic(), s.llm_model, s.profile_text, s.llm_effort,
                                s.llm_fallbacks)
    tp = fp = fn = tn = 0
    misses = []
    for case in cases:
        positive = case["label"] in ("lead", "need")
        ok, match = passes(case["text"], order_feed=case.get("order_feed", False), chat=case.get("chat", False))
        predicted = ok
        reason = f"префильтр: {match.rejected or 'нет маркера потребности'}" if not ok else ""
        if ok and classifier is None:
            # без модели решают слова в строгом режиме (как в рабочем режиме)
            predicted = strict_passes(match, order_feed=case.get("order_feed", False), chat=case.get("chat", False))
            reason = "" if predicted else f"слова: {match.rejected}"
        if ok and classifier is not None:
            verdict = await classifier.classify(case["text"], "eval")
            predicted = verdict.is_lead
            reason = f"модель: {verdict.intent}/{verdict.reject_reason} rel={verdict.relevance}"
        if positive and predicted:
            tp += 1
        elif positive:
            fn += 1
            misses.append(("пропущен", case["text"][:90], reason))
        elif predicted:
            fp += 1
            misses.append(("лишний", case["text"][:90], reason))
        else:
            tn += 1
    recall = tp / (tp + fn) if tp + fn else 0
    precision = tp / (tp + fp) if tp + fp else 0
    print(f"Примеров: {len(cases)}. Полнота: {recall:.0%}. Точность: {precision:.0%}. "
          f"(TP={tp} FP={fp} FN={fn} TN={tn})")
    for kind, text, reason in misses:
        print(f"  [{kind}] {text!r} — {reason}")
