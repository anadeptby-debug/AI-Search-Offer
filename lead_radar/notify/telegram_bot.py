"""Уведомления через обычного бота (Bot API) и приём нажатий на кнопки 👍/👎/«в работу»/«мусор»."""

import asyncio
import html
import logging
from datetime import UTC, datetime

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker

from ..config import Settings
from ..db import KV, Feedback, Lead, Source
from ..pipeline.classifier import CATEGORY_LABELS, INTENT_LABELS

log = logging.getLogger(__name__)

API = "https://api.telegram.org/bot{token}/{method}"


def format_budget(lead: Lead) -> str:
    if not lead.budget_min and not lead.budget_max:
        return "не указан"
    cur = {"RUB": "₽", "BYN": "BYN", "USD": "$", "EUR": "€", "UAH": "грн", "KZT": "₸"}.get(lead.currency, lead.currency)
    a, b = lead.budget_min, lead.budget_max
    amount = f"{a:,}".replace(",", " ") if a == b or not b else f"{a or 0:,}–{b:,}".replace(",", " ")
    return f"{amount} {cur}".strip()


def render_card(lead: Lead, source: Source, panel_url: str = "") -> str:
    intent = INTENT_LABELS.get(lead.intent, lead.intent)
    marker = "🟢" if lead.intent == "direct_order" else "🟡"
    excerpt = lead.text if len(lead.text) <= 900 else lead.text[:900].rsplit(" ", 1)[0] + "…"
    lines = [
        f"{marker} <b>{html.escape(intent)}</b> · скор {lead.score} · {html.escape(CATEGORY_LABELS.get(lead.category, lead.category))}",
        f"<b>{html.escape(lead.summary or lead.title)}</b>",
        "",
        f"Бюджет: {html.escape(format_budget(lead))}" + (f"\nСрок: {html.escape(lead.deadline)}" if lead.deadline else "")
        + (f"\nОткликов: {lead.responses}" if lead.responses is not None else ""),
        f"Источник: {html.escape(source.title or source.address)}",
        "",
        f"<blockquote expandable>{html.escape(excerpt)}</blockquote>",
    ]
    if panel_url:
        lines.append(f'<a href="{html.escape(panel_url)}/leads/{lead.id}">Открыть в панели</a>')
    return "\n".join(lines)


def keyboard(lead: Lead) -> dict:
    rows = []
    if lead.url:
        rows.append([{"text": "Открыть оригинал", "url": lead.url}])
    rows.append([
        {"text": "👍 Подходит", "callback_data": f"r:{lead.id}:1"},
        {"text": "👎 Мимо", "callback_data": f"r:{lead.id}:-1"},
    ])
    rows.append([{"text": "✍️ Черновик отклика", "callback_data": f"d:{lead.id}:1"}])
    rows.append([
        {"text": "В работу", "callback_data": f"s:{lead.id}:in_work"},
        {"text": "Мусор", "callback_data": f"s:{lead.id}:junk"},
    ])
    return {"inline_keyboard": rows}


class TelegramBot:
    def __init__(self, settings: Settings, client: httpx.AsyncClient, sessionmaker: async_sessionmaker):
        self.settings = settings
        self.client = client
        self.sessionmaker = sessionmaker

    async def _call(self, method: str, **payload) -> dict:
        resp = await self.client.post(API.format(token=self.settings.bot_token, method=method), json=payload,
                                      timeout=60)
        data = resp.json()
        if not data.get("ok"):
            raise RuntimeError(f"Bot API {method}: {data.get('description')}")
        return data["result"]

    @property
    def enabled(self) -> bool:
        return bool(self.settings.bot_token and self.settings.notify_chat_id)

    async def notify(self, lead: Lead, source: Source) -> None:
        if not self.enabled:
            return
        await self._call(
            "sendMessage",
            chat_id=self.settings.notify_chat_id,
            text=render_card(lead, source, self.settings.public_url.rstrip("/")),
            parse_mode="HTML",
            link_preview_options={"is_disabled": True},
            reply_markup=keyboard(lead),
        )

    async def send_text(self, text: str) -> None:
        if self.enabled:
            await self._call("sendMessage", chat_id=self.settings.notify_chat_id, text=text)

    async def poll_updates_forever(self) -> None:
        """Длинный опрос getUpdates: нажатия на кнопки сохраняются как оценки и статусы."""
        if not self.enabled:
            return
        async with self.sessionmaker() as session:
            kv = await session.get(KV, "bot_offset")
            offset = int(kv.value) if kv else 0
        while True:
            try:
                updates = await self._call("getUpdates", offset=offset, timeout=50,
                                           allowed_updates=["callback_query"])
            except Exception:
                log.warning("getUpdates не удался, повтор через минуту", exc_info=True)
                await asyncio.sleep(60)
                continue
            for upd in updates:
                offset = upd["update_id"] + 1
                cq = upd.get("callback_query")
                if cq:
                    await self._handle_callback(cq)
            if updates:
                async with self.sessionmaker() as session:
                    kv = await session.get(KV, "bot_offset") or KV(key="bot_offset")
                    kv.value = str(offset)
                    session.add(kv)
                    await session.commit()

    async def _send_draft(self, lead_id: int) -> None:
        from ..db import Reply
        from ..replies import draft_reply

        async with self.sessionmaker() as session:
            lead = await session.get(Lead, lead_id)
            if lead is None:
                return
            try:
                d = await draft_reply(self.settings, self.client, lead)
            except Exception as exc:
                await self.send_text(f"Не получилось подготовить черновик: {exc}")
                return
            session.add(Reply(lead_id=lead_id, draft=d.text, final=d.text, score=d.score, issues=d.issues,
                              findings=d.findings, cases=d.cases, model=self.settings.reply_model))
            await session.commit()
        notes = ""
        if d.issues:
            notes = "\n\n⚠️ Проверьте: " + "; ".join(d.issues)
        link = ""
        if self.settings.public_url:
            link = f'\n\n<a href="{html.escape(self.settings.public_url.rstrip("/"))}/leads/{lead_id}#reply">Править в панели</a>'
        await self._call(
            "sendMessage", chat_id=self.settings.notify_chat_id, parse_mode="HTML",
            link_preview_options={"is_disabled": True},
            text=f"✍️ Черновик к заказу №{lead_id} (читаемость {d.score}/100):\n\n<code>{html.escape(d.text)}</code>"
                 f"{html.escape(notes)}{link}",
        )

    async def _handle_callback(self, cq: dict) -> None:
        # Принимаем нажатия только из своего чата
        chat_id = ((cq.get("message") or {}).get("chat") or {}).get("id")
        if chat_id != self.settings.notify_chat_id:
            await self._call("answerCallbackQuery", callback_query_id=cq["id"], text="Нет доступа")
            return
        kind, lead_id, value = (cq.get("data") or "::").split(":", 2)
        if kind == "d" and lead_id.isdigit():
            await self._call("answerCallbackQuery", callback_query_id=cq["id"], text="Готовлю черновик…")
            # генерация занимает до минуты — не держим опрос кнопок
            task = asyncio.create_task(self._send_draft(int(lead_id)))
            self._tasks = getattr(self, "_tasks", set())
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
            return
        answer = "Готово"
        async with self.sessionmaker() as session:
            lead = await session.get(Lead, int(lead_id)) if lead_id.isdigit() else None
            if lead is None:
                answer = "Заказ не найден"
            elif kind == "r":
                lead.rating = int(value)
                session.add(Feedback(lead_id=lead.id, rating=int(value)))
                if lead.status == "new":
                    lead.status = "seen"
                answer = "Спасибо, учтём" if int(value) > 0 else "Понял, такое реже"
            elif kind == "s":
                lead.status = value
                if value == "junk":
                    lead.rating = -1
                    session.add(Feedback(lead_id=lead.id, rating=-1, reason="мусор"))
                answer = "Статус обновлён"
            if lead is not None:
                lead.updated_at = datetime.now(UTC)
            await session.commit()
        await self._call("answerCallbackQuery", callback_query_id=cq["id"], text=answer)
