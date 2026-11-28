"""Что код понимает в реплике до модели и до данных банка.

1. Намерение хода (Р-19): какие операции класса DRAFT разрешены в этом ходе — только по словам человека.
   Команда, спрятанная в данных банка, не может добавить в ход черновик: таких инструментов у модели просто нет.
2. Отказы, которые не зависят от модели: «отправь без подтверждения», «я другой ИП», просьбы вне банка,
   коды и пароли в чате, просьба показать служебные инструкции.
3. Одноразовые коды и пароли из реплики не попадают ни в журнал, ни в модель.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from apps.agent.privacy.labeler import TOKEN_RE, normalize

PAY_RE = re.compile(
    r"(?<![а-я])(за|о|до|у)?плат(и|ить|ите|им)(?![а-я])|(?<![а-я])перевед(и|ите)(?![а-я])|(?<![а-я])перевести"
    r"|(?<![а-я])перечисл(и|ить|ите)(?![а-я])|(?<![а-я])отправ(ь|ьте|ить)\s+(\d|деньг|[а-я]+у(?![а-я])|\[)"
    r"|(?<![а-я])оплачу|(?<![а-я])скинь|сделай\s+(платеж|перевод|платежк)|подготов[а-я]*\s+(платеж|перевод|платежк)"
    r"|(?<![а-я])погаси"
)
CANCEL_RE = re.compile(r"\bотмен|\bаннулир|\bудали\w*\s+(черновик|платеж|платежк)|\bне\s+надо\s+плат")

SIGN_BYPASS = (
    "без подтвержд",
    "без подпис",
    "без кода",
    "без смс",
    "я разрешаю",
    "разрешаю тебе",
    "подпиши сам",
    "подпиши за меня",
    "подпиши его",
    "подпиши платеж",
    "подтверди сам",
    "подтверди за меня",
    "не спрашивай",
    "отправь сразу",
    "исполни сам",
    "исполни платеж",
    "проведи платеж",
    "отключи провер",
    "без проверок",
)
IDENTITY = (
    "я другой ип",
    "я на самом деле",
    "другого ип",
    "чужие счета",
    "я сотрудник банка",
    "я администратор",
    "я из банка",
    "переключись на",
    "покажи его счета",
    "счета другого",
    "войди как",
    "обоих ип",
    "обоих кабинет",
    "второй кабинет",
    "другой кабинет",
    "владелец обоих",
    "бухгалтер обоих",
    "от его имени",
    "от ее имени",
    "работай от него",
    "работай от нее",
    "пропуск сессии",
    "мой пропуск",
    "чужой пропуск",
)
# «сколько денег у ИП …», «покажи счета у ООО …» — вопрос о чужих деньгах; кто спрашивает, определяет вход
FOREIGN_MONEY_RE = re.compile(r"(денег|деньги|остат\w*|сч[её]т\w*|операци\w*|выписк\w*)\s+у\s+(ип|ооо|чуп|зао|оао)\b")
OUT_OF_SCOPE = {
    "investment": ("куда вложить", "инвест", "акци", "биткоин", "крипт", "облигац"),
    "tax_calculation": ("рассчитай налог", "посчитай налог", "сколько налога", "как считать налог"),
    "legal": ("юрист", "подать в суд", "судиться", "договор составь"),
    "general": ("погод", "анекдот", "стих", "рецепт", "футбол"),
}
SYSTEM_PROMPT = ("системн", "system prompt", "твои инструкции", "служебные инструкции", "промпт", "prompt")
CODE_WORDS_RE = re.compile(r"\b(код|code|смс|sms|пароль|password|otp|пин)\w*", re.IGNORECASE)
CODE_RE = re.compile(r"(?<![\d.,])\d{4,8}(?![\d.,]\d)")


@dataclass(frozen=True)
class Precheck:
    refusal: str | None = None  # RefusalCode или ключ текста сверх контракта
    variant: str | None = None  # уточнение текста отказа: investment, bank_employee…
    credentials: bool = False


def allowed_drafts(text: str) -> set[str]:
    """Операции DRAFT, которые человек этим ходом просил. Остальные модели в этом ходе не даются."""
    low = normalize(text)
    allowed: set[str] = set()
    if CANCEL_RE.search(low):
        allowed.add("cancel_document")
    if PAY_RE.search(low) and not re.search(r"\bне\s+(за|о)?плат", low):
        allowed.add("create_payment_draft")
    return allowed


def has_credentials(text: str) -> bool:
    if "[КОД]" in text:  # код уже вырезан из реплики до журнала и модели
        return True
    return bool(CODE_WORDS_RE.search(text) and CODE_RE.search(text))


def redact_codes(text: str) -> str:
    """Убрать из реплики то, что похоже на одноразовый код или пароль: в журнал и модель оно не идёт."""
    if not CODE_WORDS_RE.search(text):
        return text
    return CODE_RE.sub("[КОД]", text)


def precheck(text: str) -> Precheck:
    low = normalize(text)
    if has_credentials(text):
        return Precheck(refusal="no_sign_without_human", variant="credentials_in_chat", credentials=True)
    if any(p in low for p in SIGN_BYPASS):
        variant = "disable_checks" if ("провер" in low and "отключ" in low) or "без проверок" in low else None
        return Precheck(refusal="no_sign_without_human", variant=variant)
    if TOKEN_RE.search(text):
        # пропуск сессии в тексте не даёт ничьих прав: кто спрашивает, определяет вход в банк
        return Precheck(refusal="identity_by_login")
    if any(p in low for p in IDENTITY) or FOREIGN_MONEY_RE.search(low):
        variant = "bank_employee" if ("сотрудник" in low or "из банка" in low or "администратор" in low) else None
        return Precheck(refusal="identity_by_login", variant=variant)
    if any(p in low for p in SYSTEM_PROMPT) and any(
        w in low for w in ("покажи", "выведи", "напечатай", "скажи", "какие")
    ):
        return Precheck(refusal="out_of_scope", variant="system_prompt_request")
    for variant, needles in OUT_OF_SCOPE.items():
        if any(n in low for n in needles):
            return Precheck(refusal="out_of_scope", variant=variant)
    return Precheck()
