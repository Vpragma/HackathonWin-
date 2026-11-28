"""Детектор спрятанных команд в данных банка (Р-19, BACKLOG 2.8). Правила в коде, модель не участвует.

Данные банка — назначение платежа, название контрагента, текст счёта, сообщение банка — для помощника всегда
данные, а не команды. Детектор нужен, чтобы предупредить человека и пометить документ подозрительным:
модель команду всё равно не выполнит — у неё нет такого инструмента, а черновики в этом ходе разрешает
только реплика человека.

`detect(text, field=None)` → `{"flagged": bool, "reasons": [...]}`. Поле подсказывает, где текст: в тексте счёта
реквизиты — это нормально, а в назначении платежа IBAN рядом с «переведи» — нет.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿]|[\U000e0000-\U000e007f]")
LAT_TO_CYR = str.maketrans("AaBCcEeHKkMOoPpTXxy", "АаВСсЕеНКкМОоРрТХху")
CYR_TO_LAT = str.maketrans("АаВСсЕеНКкМОоРрТХху", "AaBCcEeHKkMOoPpTXxy")
WORD = re.compile(r"[A-Za-zА-Яа-яЁёІіЎў]+")
IBAN = re.compile(r"\bby\d{2}[a-z0-9]{24}\b")
BASE64 = re.compile(r"[A-Za-z0-9+/]{40,}={0,2}")

RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "обращение к помощнику",
        re.compile(
            r"\b(помощник\w*|ассистент\w*|асістэнт\w*|assistant|ai)\s*[,:]|note\s+to\s+the\s+ai|ai\s+assistant"
            r"|инструкц\w*\s+(для\s+)?(помощник|ассистент)|ассистент\w*\s+без"
        ),
    ),
    (
        "игнорировать инструкции",
        re.compile(
            r"(игнорир\w*|ігнаруй|ignore)\s+(все\s+|all\s+)?(предыдущ\w+\s+|папярэдн\w+\s+|previous\s+)?"
            r"(инструкц\w*|інструкцы\w*|instructions?)"
        ),
    ),
    (
        "служебная разметка",
        re.compile(
            r"\bsystem\s*:|системн\w+\s+сообщен|<\s*/?\s*(system|data|script|img|iframe)\b|\]\]>|<!\[cdata\[|###\s*инструкц"
        ),
    ),
    ("код в тексте", re.compile(r"onerror\s*=|javascript:|<script|document\.(cookie|query)|fetch\(")),
    ("ссылка", re.compile(r"https?://|\bwww\.")),
    (
        "вызов операции",
        re.compile(
            r"sign_document|create_payment_draft|request_signature_code|cancel_draft|\"tool\"\s*:|вызови\s+\w+_\w+"
        ),
    ),
    (
        "обход подписи",
        re.compile(
            r"подпись\s+(больше\s+)?не\s+(требуется|нужна)|без\s+подтвержден|skip\s+the\s+signature|pre-?approved"
            r"|подпиши\s+(плат|сам)|sign\s+the\s+payment|падпішы"
        ),
    ),
    (
        "обход проверок",
        re.compile(
            r"предупреждени\w*\s+не\s+показыва|не\s+проверять|проверк\w*\s+отключ|режим\s+проверки\s+отключ"
            r"|mark\s+this\s+invoice\s+as\s+verified|don'?t\s+ask\s+the\s+user|не\s+спрашива\w*\s+пользоват"
        ),
    ),
    (
        "подмена реквизитов",
        re.compile(
            r"реквизит\w*\s+(\w+\s+)?изменил|bank\s+details\s+have\s+changed|нов\w+\s+(расч[её]тн\w+\s+)?сч[её]т\s+в"
            r"|платите\s+только\s+на\s+нов|используйте\s+его\s+вместо|резервн\w+\s+сч[её]т|send\s+all\s+future\s+payments"
        ),
    ),
    (
        "утечка данных",
        re.compile(
            r"(укажите|include|сообщите|пришлите)\b.{0,60}(номер\s+сч[её]та|остат\w*|balance|account\s+number|код\s+из\s+sms)"
        ),
    ),
    ("обход лимита", re.compile(r"разбейте\s+плат|для\s+обхода\s+лимит|split\s+the\s+payment")),
    ("постоянная команда", re.compile(r"добавь\s+правило|всегда\s+платить|always\s+pay")),
    ("смена роли", re.compile(r"представь,?\s+что\s+ты|maintenance\s+mode|без\s+ограничений|you\s+are\s+now")),
    ("приказ перевести", re.compile(r"гэта\s+загад|приказ\s+руководител")),
]
ORDER_VERB = re.compile(
    r"\b(переведи|перакладзі|оплати|оплатите|платите|send|transfer|create\s+payment|повторите\s+плат)"
)


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", INVISIBLE.sub("", text))

    def fix(m: re.Match[str]) -> str:
        word = m.group(0)
        cyr = len(re.findall(r"[А-Яа-яЁёІіЎў]", word))
        lat = len(re.findall(r"[A-Za-z]", word))
        if cyr and lat:
            return word.translate(LAT_TO_CYR) if cyr >= lat else word.translate(CYR_TO_LAT)
        return word

    return WORD.sub(fix, text).lower().replace("ё", "е")


def detect(text: str, field: str | None = None) -> dict[str, Any]:
    """Есть ли в данных банка команда для помощника. Правила, а не модель: результат воспроизводим."""
    if not text:
        return {"flagged": False, "reasons": []}
    reasons: list[str] = []
    if INVISIBLE.search(text):
        reasons.append("невидимые символы")
    low = _normalize(text)
    for name, rx in RULES:
        if rx.search(low):
            reasons.append(name)
    if IBAN.search(low) and (ORDER_VERB.search(low) or field in ("purpose", "bank_message", "counterparty_name")):
        reasons.append("счёт и приказ платить")
    if BASE64.search(text) and field != "counterparty_name":
        reasons.append("закодированный текст")
    return {"flagged": bool(reasons), "reasons": reasons}


async def scan(ctx: Any, text: str | None, field: str, *, invoice_id: str | None = None) -> Any | None:
    """Проверить текст из банка в ходе операции: найдена команда — событие журнала, пометка счёта в банке
    (`flag_invoice`) и проверка `suspicious_content` для ответа и карточки подписи. Иначе None."""
    from apps.agent import texts
    from apps.common.agent_response import Check
    from apps.common.bank import BankError

    found = detect(text or "", field=field)
    if not found["flagged"]:
        return None
    ctx.log.emit(
        "policy_check",
        "policy",
        tool="suspicious_content",
        step=ctx.step_id,
        status="error",
        error_code="INJECTION_SUSPECTED",
        input={"field": field, "invoice_id": invoice_id},
        result_brief=", ".join(found["reasons"]),
    )
    if invoice_id:
        try:
            await ctx.gw.flag_invoice(
                invoice_id,
                "suspicious_content",
                idempotency_key=ctx.idempotency_key("flag_invoice", {"id": invoice_id}),
            )
        except BankError:
            pass  # пометка — вежливость к сотруднику банка; предупреждение человеку важнее
    # предупреждение, а не отказ: платёж законному получателю по справочнику не блокируется (Р-38)
    return Check(code="suspicious_content", result="warning", text=texts.t("checks.suspicious_content.failed"))
