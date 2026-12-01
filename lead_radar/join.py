"""Вступление аккаунтом в каналы и чаты — бережно, чтобы Telegram не ограничил аккаунт.

- не больше `limit` вступлений в сутки (по умолчанию 10, счётчик в базе);
- пауза 45–120 секунд между вступлениями;
- уже вступившие пропускаются; при FloodWait — остановка с понятным сообщением.
"""

import asyncio
import json
import random
from datetime import UTC, datetime

from .db import KV

KEY = "join_log"


async def _log(sm) -> dict:
    async with sm() as session:
        row = await session.get(KV, KEY)
        return json.loads(row.value) if row and row.value else {}


async def _save(sm, data: dict) -> None:
    async with sm() as session:
        row = await session.get(KV, KEY) or KV(key=KEY)
        row.value = json.dumps(data, ensure_ascii=False)
        session.add(row)
        await session.commit()


async def join_all(client, sm, addresses: list[str], limit: int = 10, pause=(45, 120), sleep=asyncio.sleep, report=print) -> dict:
    from telethon import errors, functions

    today = datetime.now(UTC).date().isoformat()
    data = await _log(sm)
    done_today = data.get(today, 0)
    result = {"joined": [], "already": [], "requested": [], "failed": []}
    for address in addresses:
        if done_today >= limit:
            report(f"Лимит {limit} вступлений на сегодня исчерпан. Остальные — завтра: запустите команду ещё раз.")
            break
        name = address.lstrip("@")
        try:
            entity = await client.get_entity(name)
            if not getattr(entity, "left", True):
                result["already"].append(name)
                continue
            if result["joined"] or result["requested"]:
                await sleep(random.uniform(*pause))
            await client(functions.channels.JoinChannelRequest(entity))
            result["joined"].append(name)
            done_today += 1
            report(f"  вступил: @{name}")
        except errors.InviteRequestSentError:
            result["requested"].append(name)
            done_today += 1
            report(f"  заявка отправлена: @{name} (вступление после одобрения админом)")
        except errors.UserAlreadyParticipantError:
            result["already"].append(name)
        except errors.FloodWaitError as exc:
            report(f"Telegram просит подождать {exc.seconds} с — остановился, продолжите позже.")
            result["failed"].append((name, f"FloodWait {exc.seconds} с"))
            break
        except (errors.ChannelsTooMuchError,) as exc:
            report("Аккаунт состоит в максимуме каналов — выйдите из ненужных.")
            result["failed"].append((name, type(exc).__name__))
            break
        except (ValueError, errors.RPCError) as exc:
            result["failed"].append((name, type(exc).__name__))
            report(f"  не получилось: @{name} ({type(exc).__name__})")
        finally:
            data[today] = done_today
            await _save(sm, {k: v for k, v in data.items() if k >= today[:8]})  # храним текущий месяц
    return result
