"""Реквизиты российского банка и белорусский счёт старого формата (запись 02.12 08:15, п. 4; снимок тестировщиков 23).

БИК из 9 цифр, корреспондентский счёт, расчётный счёт из 20 цифр, код валютной операции {VO…}, счёт старого формата из 13
цифр и код банка из 9 цифр — это не платёж внутри РБ. Ответ: это платёж за пределы РБ и счёт до IBAN; в прототипе
подключены платежи внутри РБ в BYN, для них нужен счёт BY… из 28 знаков. Кнопки: «Ввести счёт», «Открыть «За пределы
РБ»» (раздела нет — честно). В форму «Внутри РБ» эти реквизиты не подставляются.

Российские термины здесь только в образцах узнавания: человеку они не показываются (CLAUDE.md, «Неприкосновенное», п. 5).
"""

# ruff: noqa: E501

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from apps.agent import texts
from apps.common.agent_response import Option

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Run

D = r"(?<!\d)"
MARKS = (
    re.compile(r"(?<![а-яa-z])(?:бик|bic)\s*:?\s*04\d{7}(?!\d)", re.IGNORECASE),  # российский БИК: 9 цифр с 04
    re.compile(D + r"30101\d{15}(?!\d)"),  # корреспондентский счёт
    re.compile(D + r"40(?:70[1-3]|802|817)\d{15}(?!\d)"),  # расчётный счёт из 20 цифр
    re.compile(r"\{\s*vo\s*\d{5}\s*\}", re.IGNORECASE),  # код валютной операции
    re.compile(r"(?<![а-яa-z])(?:инн|кпп|корр?\.?\s*сч[её]т|к/с|кор/сч)(?![а-яa-z])", re.IGNORECASE),  # lang-ok — только узнавание
)
OLD_ACCOUNT_RE = re.compile(D + r"3\d{12}(?!\d)")  # белорусский счёт до IBAN: 13 цифр
OLD_BANK_RE = re.compile(D + r"15\d{7}(?!\d)")  # код банка до IBAN: 9 цифр с 15
PRESSED = {"fr_iban": "enter", "fr_out": "abroad"}
IBAN_LENGTH = "28"  # длина белорусского IBAN


def detect(text: str | None) -> str | None:
    """«abroad» — реквизиты российского банка, «old» — белорусский счёт старого формата, None — ни того ни другого."""
    low = text or ""
    if any(rx.search(low) for rx in MARKS):
        return "abroad"
    if OLD_ACCOUNT_RE.search(low) and (OLD_BANK_RE.search(low) or re.search(r"(?i)код\s+банка|р/с|сч[её]т", low)):
        return "old"
    return None


def lines(kind: str) -> list[str]:
    head = texts.t(f"foreign_req.{kind}")
    return [head, texts.t("foreign_req.only_by", length=IBAN_LENGTH)]


def options(run: Run) -> list[Option]:
    out = []
    for oid, key in PRESSED.items():
        label = texts.t(f"foreign_req.button_{key}")
        run.session.says[oid] = label
        out.append(Option(id=oid, label=label, payload={"action": "say", "text": label}))
    return out


def answer(run: Run) -> bool:
    """Нажата кнопка этого ответа — её ответ; в реплике чужие реквизиты — объяснение и кнопки. Банк и модель не нужны."""
    chosen = PRESSED.get(run.request.option_id or "")
    if chosen is not None:
        run.request = run.request.model_copy(update={"option_id": None})
        run.summary_lines = [texts.t(f"foreign_req.pressed_{chosen}", length=IBAN_LENGTH)]
        run.summary_key, run.keep_template, run.keep_lines = "answer", True, 1
        run.money_words, run.assumptions = [], []
        run.log.emit("verification", "system", tool="foreign_requisites", result_brief=f"кнопка «{chosen}»: ответ из текстов")
        return True
    kind = detect(run.raw_message or run.message)
    if kind is None or run.view.attachment is not None:
        return False
    run.session.pending = None
    run.summary_lines = lines(kind)
    run.summary_key, run.keep_template, run.keep_lines = "answer", True, 2
    run.money_words, run.assumptions = [], []  # числа реквизитов — не суммы
    run.extra_options = options(run)
    run.log.emit("verification", "system", tool="foreign_requisites", result_brief=f"реквизиты не для платежа внутри РБ ({kind}): форма не заполняется")
    return True
