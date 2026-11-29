"""Проверка получателя по реестрам: общее для платежа и для операции 35 (пункт 4.1).

Без обвинений: «в реестре есть запись» — решает человек. Платёж проверка не блокирует. Реестр не ответил —
так и говорим: «не удалось проверить», а не «всё в порядке».
"""

from __future__ import annotations

from apps.agent import texts
from apps.agent.gateway.payee_registry import RegistryUnavailable
from apps.agent.tools.context import OpContext
from apps.common.agent_response import Check, RegistryCheck
from apps.common.bank import Counterparty
from apps.common.money import format_date

RESULT_OF_LEVEL = {"green": "passed", "yellow": "warning", "red": "failed"}


async def registry_check(ctx: OpContext, cp: Counterparty) -> RegistryCheck | None:
    """Результат проверки по реестрам или None, если проверить не удалось (нет УНП, реестр не ответил)."""
    registry = ctx.payee_registry
    if registry is None or not cp.unp:
        return None
    try:
        found = await registry.check(cp.unp)
    except RegistryUnavailable as err:
        ctx.log.emit("policy_check", "policy", tool="payee_registry", step=ctx.step_id, status="error",
                     error_code="REGISTRY_UNAVAILABLE", result_brief=str(err)[:200])  # fmt: skip
        return None
    ctx.log.emit("policy_check", "policy", tool="payee_registry", step=ctx.step_id,
                 result_brief=f"уровень {found.level}, записей: {len(found.reasons)}")  # fmt: skip
    return found


def short_source(registry_name: str) -> str:
    """Короткое название реестра для строки «Источник»: полное уже названо в самой причине."""
    full = texts.node("registry.registries") if texts.has("registry.registries") else {}
    for code, name in full.items() if isinstance(full, dict) else []:
        if name == registry_name:
            return texts.t_or(f"registry.registries_short.{code}", registry_name)
    return registry_name


def registry_text(found: RegistryCheck | None) -> tuple[str, str]:
    """(результат проверки, текст для карточки): причина, источник и дата — словами из texts/."""
    if found is None:
        return "not_checked", texts.t("checks.payee_registry.not_checked")
    date = format_date(found.checked_at.date())
    if found.level == "green" or not found.reasons:
        source = short_source(found.reasons[0].registry if found.reasons else texts.t("registry.registries.egr"))
        return "passed", texts.t("checks.payee_registry.green", source=source, date=date)
    first = found.reasons[0]
    finding = first.finding[:1].upper() + first.finding[1:]
    return RESULT_OF_LEVEL[found.level], texts.t(
        f"checks.payee_registry.{found.level}",
        reason=finding,
        source=short_source(first.registry),
        date=first.as_of or date,
    )


def registry_check_item(found: RegistryCheck | None) -> Check:
    result, text = registry_text(found)
    return Check(code="payee_registry", result=result, text=text, source="registry", registry=found)  # type: ignore[arg-type]
