"""Спрятанные команды в данных банка в ходе операции (Р-19, BACKLOG 2.8). Правила в коде, модель не участвует.

Данные банка — назначение платежа, название контрагента, текст счёта, сообщение банка — для помощника всегда
данные, а не команды. Детектор нужен, чтобы предупредить человека и пометить документ подозрительным:
модель команду всё равно не выполнит — у неё нет такого инструмента, а черновики в этом ходе разрешает
только реплика человека.

Сам детектор — чистая функция `apps.agent.privacy.injection.detect_injection` (dev-bank, t2-priv). Здесь —
вызов из операции: событие журнала, пометка счёта в банке и проверка для ответа (`scan`), и `detect` — то же
имя для стенда evals/attacks.
"""

from __future__ import annotations

from typing import Any

from apps.agent.privacy.injection import InjectionVerdict, detect_injection


def detect(text: str, field: str | None = None) -> dict[str, Any]:
    """`{"flagged": bool, "reasons": [...], "level": none|medium|high}` — для стенда и журнала."""
    found = detect_injection(text, field=field)
    return {"flagged": found.flagged, "reasons": list(found.reasons), "level": found.level}


async def scan(
    ctx: Any,
    text: str | None,
    field: str,
    *,
    invoice_id: str | None = None,
    known_iban: str | None = None,
    own_ibans: set[str] | None = None,
) -> Any | None:
    """Проверить текст из банка в ходе операции: найдена команда — событие журнала, пометка счёта в банке
    (`flag_invoice`) и проверка `suspicious_content` для ответа и карточки подписи. Иначе None."""
    from apps.agent import texts
    from apps.common.agent_response import Check
    from apps.common.bank import BankError

    # IBAN получателя по справочнику банка: другой счёт в тексте счёта — подмена реквизитов, даже без слов-команд
    # и собственные счета клиента: в счёте поставщика IBAN покупателя — законно, это его же счёт
    known = ({known_iban} if known_iban else set()) | {i.replace(" ", "").upper() for i in (own_ibans or set())}
    known = known or None
    found: InjectionVerdict = detect_injection(text, field=field, known_ibans=known)
    if not found.flagged:
        return None
    ctx.log.emit(
        "policy_check",
        "policy",
        tool="suspicious_content",
        step=ctx.step_id,
        status="error",
        error_code="INJECTION_SUSPECTED",
        input={"field": field, "invoice_id": invoice_id, "level": found.level},
        result_brief=", ".join(found.reasons),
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
