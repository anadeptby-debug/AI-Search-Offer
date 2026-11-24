"""Черновики откликов.

Порядок (идея конвейера — из freelance-order-catcher: черновик → детерминированная
проверка → не больше одной переделки; правила черновика — по мотивам tg-lead-radar, MIT):

1. Подбираем кейс из portfolio.py — только реальные проекты.
2. Модель пишет черновик: что нужно заказчику, как сделаем, один вопрос.
3. Проверка без модели: длина, один вопрос, штампы, цифры только из заказа и кейса,
   «опыт» без кейса. Плюс линтер Humanizer_RU (MIT, © 2026 comol): канцелярит, пустые
   зачины, обёртки чат-бота, ритм — оценка 0–100.
4. Если что-то не так — одна переделка по инструкции редактора Humanizer_RU
   (`build_brief`) с находками линтера и проверки.
5. Черновик сохраняется с оценкой и замечаниями. Отправляет человек.
"""

import re
from dataclasses import dataclass, field

import httpx
from humanizer_ru import lint_text
from humanizer_ru.brief import build_brief

from .config import Settings
from .db import Lead
from .llm import complete
from .portfolio import Case, pick_cases

MIN_LEN, MAX_LEN = 250, 900
MIN_SCORE = 80

BANNED = [
    "богатый опыт", "большой опыт", "многолетний опыт", "индивидуальный подход", "в кратчайшие сроки",
    "команда профессионалов", "качественно и в срок", "под ключ по доступной цене", "гарантируем",
    "готов приступить немедленно", "буду рад сотрудничеству", "с уважением", "имеем опыт",
]
EXPERIENCE = re.compile(r"(?<!\w)(делали|сделали|реализовали|внедрили|разработали|наш(?:ем|их)? (?:проект|кейс)|"
                        r"у нас был|в прошлом проекте|аналогичн\w* проект)", re.IGNORECASE)
NUMBER = re.compile(r"\d[\d\s]*(?:[.,]\d+)?")

SYSTEM = """Ты пишешь от лица команды Anadept короткий отклик на заказ. Отклик читает заказчик, который
за минуту выбирает исполнителя из десятка откликов.

О нас: {profile}

Правила:
- 4–6 предложений, до 800 знаков, живым русским языком, без канцелярита и самолюбования; без списков и заголовков,
  можно разбить на два коротких абзаца.
- Приветствие не длиннее «Здравствуйте!», дальше сразу по делу.
- Первое предложение — своими словами, что нужно заказчику и как мы это сделаем, по его тексту.
- Затем 1–2 предложения плана: из каких шагов работа и что заказчик получит в конце.
- Опыт: упоминай ТОЛЬКО кейс из блока «Наш кейс» и только его факты и цифры, и только если он прямо
  помогает убедить в этой задаче; слабая связь — не упоминай вовсе. Если блока нет — не
  упоминай прошлые проекты вообще и не пиши про «опыт»: убеждай пониманием задачи и планом.
- Ровно один уточняющий вопрос по задаче — то, что реально влияет на решение (не «расскажите подробнее»).
- Цену и срок не называй; если заказчик спрашивает о них — скажи, что назовём после ответа на вопрос.
- Не обещай гарантий и не выдумывай цифр, имён и названий, которых нет в заказе или кейсе.
- Без штампов: «богатый опыт», «индивидуальный подход», «в кратчайшие сроки», «команда профессионалов»,
  «качественно и в срок», «буду рад сотрудничеству».
- Ссылку на кейс добавь одну, в конце, только если блок «Наш кейс» есть и в нём есть ссылка.
- В ответе только текст отклика, без кавычек и пояснений."""


@dataclass
class Draft:
    text: str
    score: int
    issues: list[str] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)
    cases: list[str] = field(default_factory=list)
    rewritten: bool = False

    @property
    def ok(self) -> bool:
        return not self.issues and self.score >= MIN_SCORE


def _case_block(cases: list[Case]) -> str:
    if not cases:
        return ""
    c = cases[0]
    facts = "\n".join(f"- {f}" for f in c.facts)
    link = f"\nСсылка: {c.url}" if c.url else ""
    return f"Наш кейс: {c.title}\n{c.summary}\nФакты (цитировать можно только их):\n{facts}\nСтек: {c.stack}{link}"


def _lead_block(lead: Lead) -> str:
    budget = ""
    if lead.budget_min or lead.budget_max:
        budget = f"\nБюджет: {lead.budget_min or ''}–{lead.budget_max or ''} {lead.currency}"
    deadline = f"\nСрок: {lead.deadline}" if lead.deadline else ""
    return f"Заказ:\n{lead.text[:6000]}{budget}{deadline}"


def check(text: str, lead: Lead, cases: list[Case]) -> tuple[list[str], int, list[str]]:
    """Проверка без модели. Возвращает (замечания, оценка линтера, находки линтера)."""
    issues = []
    if len(text) < MIN_LEN:
        issues.append(f"слишком коротко: {len(text)} символов (нужно от {MIN_LEN})")
    if len(text) > MAX_LEN:
        issues.append(f"слишком длинно: {len(text)} символов (нужно до {MAX_LEN})")
    questions = text.count("?")
    if questions != 1:
        issues.append(f"вопросов {questions}, нужен ровно один")
    low = text.lower()
    for phrase in BANNED:
        if phrase in low:
            issues.append(f"штамп «{phrase}»")
    allowed = f"{lead.text} {lead.deadline} {lead.budget_min} {lead.budget_max} " + " ".join(c.summary + " " + " ".join(c.facts) + " " + c.url for c in cases)
    allowed_digits = {re.sub(r"\D", "", n) for n in NUMBER.findall(allowed)}
    for n in NUMBER.findall(text):
        digits = re.sub(r"\D", "", n)
        if digits and digits not in allowed_digits:
            issues.append(f"цифра «{n.strip()}» не из заказа и не из кейса")
    if not cases and EXPERIENCE.search(text):
        issues.append(f"упомянут прошлый опыт («{EXPERIENCE.search(text).group(0)}»), а подходящего кейса нет")
    report = lint_text(text, genre="letter")
    findings = [f"{f.title}: «{f.excerpt}» → {f.advice}" for f in report.findings if f.level != "note"]
    if report.errors:
        issues.append("линтер нашёл артефакты чат-бота")
    return issues, report.score, findings


async def draft_reply(settings: Settings, http: httpx.AsyncClient, lead: Lead) -> Draft:
    cases = pick_cases(lead.category, lead.text)
    system = SYSTEM.format(profile=settings.profile_text)
    user = "\n\n".join(x for x in (_lead_block(lead), _case_block(cases)) if x) + "\n\nНапиши отклик."
    text = await complete(settings, http, settings.reply_model, system, user, effort="medium")
    text = text.strip().strip('"«»')
    issues, score, findings = check(text, lead, cases)
    rewritten = False
    if issues or score < MIN_SCORE:
        report = lint_text(text, genre="letter")
        brief = build_brief(text, report, mode="careful")
        extra = "\n".join(f"- {i}" for i in issues)
        fix = (f"{brief}\n\nДополнительно исправь (это обязательные требования к отклику):\n{extra}\n"
               f"Требования к отклику — те же, что в исходном задании; факты брать только из заказа и кейса.\n\n"
               f"{user}\n\nВерни ТОЛЬКО исправленный текст отклика, без раздела «что изменено».")
        text = await complete(settings, http, settings.reply_model, system, fix, effort="medium")
        text = text.split("\n---", 1)[0].strip().strip('"«»')
        issues, score, findings = check(text, lead, cases)
        rewritten = True
    return Draft(text=text, score=score, issues=issues, findings=findings, cases=[c.id for c in cases],
                 rewritten=rewritten)
