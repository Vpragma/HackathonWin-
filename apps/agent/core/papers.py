"""Бумаги от банка: выписка файлом и «где моя справка» (круг проверяющих 2, п. 31 и 33).

«Сделай выписку за ноябрь» — файл; «а файлом скачать где» — тот же файл ещё раз; «и где моя справка» — последняя заказанная
справка с кнопкой. Что показать, выбирает код по словам человека и данным банка: модель на такие реплики отвечала рассказом
без кнопки. Ни один документ отсюда не готовится. Непонятное и просьбу о нескольких делах код не трогает.
"""

# ruff: noqa: E501  — длинные строки: признаки слов человека

from __future__ import annotations

import re
from typing import Any

from apps.agent.core import intent
from apps.agent.core.references import spoken as S
from apps.agent.llm.base import ToolCall
from apps.common.bank import BankError, Document

EXPORT, STATUS = "export_statement", "get_document_status"

STATEMENT_RE = re.compile(r"(?<![а-я])(?:выписк|виписк)")
_MAKE = (
    r"(?:сделай\w*|сделать|подготов\w*|сформир\w*|выгруз\w*|скинь\w*|кинь\w*|пришл\w*|отправь\w*|скача\w*|дай\w*|нужн\w*|хочу|можно|получить|зрабі\w*|зраби\w*|трэба|падрыхту\w*|сохран\w*)"
)
MAKE_RE = re.compile(rf"(?<![а-я]){_MAKE}(?![а-я])")
# из чего может состоять просьба об обычной выписке: глагол, «выписку», период, счёт, файл, вежливые слова — и ничего больше
PLAIN_WORD_RE = re.compile(
    rf"^(?:{_MAKE}|выписк\w*|виписк\w*|пожалуйста|плиз|мне|а|и|ну|так|давай\w*|по|за|с|со|на|от|до|в|во|для|из|счет\w*|рахунк\w*|расчетн\w*|основн\w*|рублев\w*|"
    r"январ\w*|феврал\w*|март\w*|апрел\w*|ма[йяе]|июн\w*|июл\w*|август\w*|сентябр\w*|октябр\w*|ноябр\w*|декабр\w*|квартал\w*|месяц\w*|недел\w*|год\w*|полгод\w*|полугоди\w*|дн[яеи]\w*|день|"
    r"прошл\w*|последн\w*|эт\w*|тот|том|текущ\w*|весь|всю|все|начал\w*|конц\w*|перв\w*|втор\w*|трет\w*|четверт\w*|три|два|две|шесть|полтора|пару|"
    r"файл\w*|документ\w*|excel|эксел\w*|ексел\w*|xlsx|таблиц\w*|бухгалтер\w*|бухгалтери\w*|г|год|\d{1,4}(?:[./-]\d{1,2}){0,2}(?:[./-]\d{2,4})?)$"
)
# «а файлом скачать где», «в экселе можно?», «как сохранить» — о файле, который уже сделали
FILE_RE = re.compile(r"(?<![а-я])(?:файл\w*|скача\w*|сохран\w*|эксел\w*|ексел\w*|пдф|кнопк\w*)|(?<![a-z])(?:excel|xlsx|pdf)")
ABOUT_FILE_RE = re.compile(r"(?<![а-я])(?:где|как|куда|можно|дай|скинь|пришли|нужен|нужна|хочу|не\s+вижу|не\s+наш\w*|нет|давай|получить|скача\w*)(?![а-я])")
OTHER_RE = re.compile(r"(?<![а-я])(?:плат[её]ж\w*|платежк\w*|оплат\w*|заплат\w*|перев[ео]д\w*|счет\w*\s+на\s+оплат\w*|ведомост\w*|фото|снимок|договор\w*|паспорт\w*)")

CERT_RE = re.compile(r"(?<![а-я])(?:справк|даведк)")
WHERE_RE = re.compile(
    r"(?<![а-я])(?:где|дзе|куда|готов\w*|гатов\w*|скача\w*|не\s+вижу|не\s+пришл\w*|не\s+наш\w*|забрать|как\s+(?:получить|открыть|посмотреть)|покажи\w*\s+(?:мою|готовую)|открой\w*|когда\s+(?:будет|придет|готов\w*))(?![а-я])"
)
# «где заказать справку», «где взять справку об остатке» — справки ещё нет, её и просят
ORDER_RE = re.compile(r"(?<![а-я])(?:заказ\w*|взять|оформ\w*|нужн\w*|надо|трэба|сколько\s+стоит|цена)")


def plain_statement(text: str) -> bool:
    """Вся реплика — просьба об обычной выписке за период («сделай выписку за ноябрь»), без отбора и других дел."""
    low = S(text)
    if not (STATEMENT_RE.search(low) and MAKE_RE.search(low)):
        return False
    found = re.findall(r"[a-zа-яё]+|\d[\d./-]*", low)
    return all(PLAIN_WORD_RE.match(w.rstrip(".-/")) for w in found)


def about_file(text: str) -> bool:
    """«а файлом скачать где» — короткий вопрос о файле; платёж, ведомость и счёт на оплату — другое дело."""
    low = S(text)
    return bool(
        len(low.split()) <= 8 and FILE_RE.search(low) and ABOUT_FILE_RE.search(low) and not OTHER_RE.search(low)
        and not intent.user_amounts(text)
    )  # fmt: skip


def about_certificate(text: str) -> bool:
    """«и где моя справка», «справка готова?» — о справке, которую уже заказали."""
    low = S(text)
    return bool(len(low.split()) <= 10 and CERT_RE.search(low) and WHERE_RE.search(low) and not ORDER_RE.search(low))


async def last_certificate(run: Any) -> Document | None:
    """Последняя справка этого человека: документы спрашивает банк по его пропуску."""
    try:
        docs = await run.gw.list_documents(limit=100)
    except BankError:
        return None
    found = [d for d in docs if d.type == "request" and str((d.details or {}).get("kind") or "").startswith("certificate")]
    found = [d for d in found if d.status.value not in ("CANCELLED", "EXPIRED")]
    return max(found, key=lambda d: d.created_at, default=None)


def _call(run: Any, name: str, args: dict[str, Any]) -> None:
    run.resume_call = ToolCall(id=f"code_{run.turn}", name=name, arguments=args)
    run.allowed_drafts, run.code_only = set(), True


async def route(run: Any) -> None:
    """Реплика о бумаге: операцию чтения вызывает код. Иначе — ничего не меняет."""
    text = run.raw_message or run.message
    if run.resume_call is not None or run.view.attachment is not None or run.qa or intent.several_asks(text):
        return
    if plain_statement(text):
        _call(run, EXPORT, {"period": text[:60]})
        return
    if about_certificate(text) and (doc := await last_certificate(run)) is not None:
        _call(run, STATUS, {"document_id": doc.id})
        return
    if not about_file(text):
        return
    # о каком файле речь — о том, что просили последним: выписка или справка
    for said in reversed(run.view.human_messages[:-1]):
        low = S(said)
        if STATEMENT_RE.search(low):
            _call(run, EXPORT, {"period": said[:60]})
            return
        if CERT_RE.search(low):
            if (doc := await last_certificate(run)) is not None:
                _call(run, STATUS, {"document_id": doc.id})
            return
