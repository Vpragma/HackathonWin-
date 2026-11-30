"""Проверка получателя по реестрам: общее для платежа и для операции 35 (пункт 4.1).

Без обвинений: «в реестре есть запись» — решает человек. Платёж проверка не блокирует. Реестр не ответил —
так и говорим: «не удалось проверить», а не «всё в порядке».

Проверка входит в каждый платёж контрагенту, кто бы его ни подготовил: новый, повтор, регулярный, пакет, по файлу
(`guard`, зовёт его ядро). «Признаков обмана не нашли» — только когда реестры спрошены и чисты (круг проверяющих 2).
"""

# ruff: noqa: E501  — длинные строки: описания и тексты

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from apps.agent import texts
from apps.agent.gateway.payee_registry import RegistryUnavailable
from apps.agent.tools.context import OpContext, OpResult
from apps.common.agent_response import Check, RegistryCheck
from apps.common.bank import EDITABLE_STATUSES, BankError, Counterparty, Document
from apps.common.money import format_date, q

RESULT_OF_LEVEL = {"green": "passed", "yellow": "warning", "red": "failed"}
CODE = "payee_registry"
PAYEE_DOCS = frozenset({"payment_order", "payment_schedule", "payment_batch"})
# реестры — об организациях и ИП: у физлица записей нет, а бюджет проверять незачем
NOT_IN_REGISTRY = frozenset({"budget", "person"})
BATCH_LIMIT = 30  # столько получателей пакета проверяем


async def registry_check(ctx: OpContext, cp: Counterparty, *, quiet: bool = False) -> RegistryCheck | None:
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
    if not quiet:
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


@dataclass(frozen=True)
class Guard:
    """Итог проверки получателей документа: `clean` — спросили, чисто; `found` — запись есть; `unknown` — реестр не
    ответил; `none` — проверять по реестрам нечего (бюджет, физлицо, перевод себе). `stop` — запись красная, а получатель
    новый или сумма необычно большая: это уже признак обмана, а не только предупреждение."""

    state: str = "none"
    stop: str | None = None
    finding: str = ""


def _strange(ctx: OpContext, cp: Counterparty, amount: Decimal | None) -> bool:
    usual = cp.usual_amount
    big = bool(usual and amount is not None and amount > q(usual * ctx.settings.policy_unusual_factor))
    return bool(cp.is_new) or not cp.payments_count or big


async def _payees(ctx: OpContext, doc: Document) -> list[tuple[Counterparty, Decimal | None]]:
    """Получатели документа и сколько каждому: один у платежа и регулярного, все — у пакета."""
    details = doc.details or {}
    if doc.type == "payment_batch":
        pairs = [(str(i.get("counterparty_id") or ""), q(str(i.get("amount") or 0))) for i in details.get("items") or []]
    elif doc.type == "payment_schedule":
        pairs = [(str(details.get("counterparty_id") or ""), doc.amount)] if details.get("action") != "cancel" else []
    else:
        pairs = [(doc.fields.counterparty_id if doc.fields else "", doc.amount)]
    largest: dict[str, Decimal | None] = {}
    for cp_id, amount in pairs:
        if cp_id and (largest.get(cp_id) is None or (amount or 0) > (largest[cp_id] or 0)):
            largest[cp_id] = amount
    out = []
    for cp_id, amount in list(largest.items())[:BATCH_LIMIT]:
        cp = await ctx.gw.get_counterparty(cp_id)
        if cp.unp and cp.kind not in NOT_IN_REGISTRY:
            out.append((cp, amount))
    return out


def _batch_check(found: list[tuple[Counterparty, RegistryCheck | None]]) -> Check:
    """Проверка пакета — одной строкой: в «Почему так?» и в карточке важна запись, а не то, чья проверка была последней."""
    bad = [(cp, r) for cp, r in found if r is not None and r.level != "green"]
    if bad:
        worst = min(bad, key=lambda x: x[1].level != "red")[1]
        rows = "; ".join(f"{cp.name} — {r.reasons[0].finding if r.reasons else ''}".strip(" —") for cp, r in bad)
        text = texts.t("checks.payee_registry.yellow_many", rows=rows)
        return Check(code=CODE, result=RESULT_OF_LEVEL[worst.level], text=text, source="registry", registry=worst)  # type: ignore[arg-type]
    clean = [r for _, r in found if r is not None]
    if len(clean) < len(found):
        return registry_check_item(None)
    text = texts.t("checks.payee_registry.green_many", source=short_source(texts.t("registry.registries.egr")),
                   date=format_date(clean[0].checked_at.date()))  # fmt: skip
    return Check(code=CODE, result="passed", text=text, source="registry", registry=clean[0])


async def guard(ctx: OpContext, result: OpResult, doc: Document) -> Guard:
    """Проверить получателей документа по реестрам, если операция этого ещё не сделала, и дописать проверку в карточку."""
    if ctx.payee_registry is None or doc.type not in PAYEE_DOCS:
        return Guard()
    try:
        who = await _payees(ctx, doc)
    except BankError:
        return Guard("unknown")
    known = [c for c in result.checks if c.code == CODE]
    names: list[str] = []
    if not known and who:
        if len(who) == 1 and doc.type != "payment_batch":
            known = [registry_check_item(await registry_check(ctx, who[0][0]))]
        else:
            got = await asyncio.gather(*(registry_check(ctx, cp, quiet=True) for cp, _ in who))
            known = [_batch_check([(cp, r) for (cp, _), r in zip(who, got, strict=True)])]
            names = [cp.name for (cp, _), r in zip(who, got, strict=True) if r is not None and r.level != "green"]
        result.checks += known
    if not known:
        return Guard()
    bad = next((c for level in ("failed", "warning") for c in known if c.result == level), None)
    if bad is not None:
        finding = bad.text.split(". ")[0].strip(" .")
        if names:  # в ответе — коротко, подробности в проверках карточки: суммы пакета должны остаться на виду
            finding = texts.t("registry.batch_short", names=", ".join(names[:3]))
        strange = any(_strange(ctx, cp, amount) for cp, amount in who)
        return Guard("found", bad.text if bad.result == "failed" and strange else None, finding)
    return Guard("unknown" if any(c.result == "not_checked" for c in known) else "clean")


async def stored_document_checks(gw: Any, registry: Any, doc: Document, settings: Any) -> list[Check]:
    """Проверка получателя для страницы подписи: документ подготовлен не в чате, журнала запроса у него нет."""
    if doc.status not in EDITABLE_STATUSES:
        return []
    quiet = SimpleNamespace(emit=lambda *a, **k: None)
    ctx: Any = SimpleNamespace(gw=gw, payee_registry=registry, settings=settings, log=quiet, step_id=None)
    result = OpResult()
    await guard(ctx, result, doc)
    if not result.checks:
        return []
    code = "not_prepared"
    note = texts.t("step_results.not_from_chat")
    return [*result.checks, Check(code=code, result="not_checked", text=texts.t(f"checks.{code}.not_checked"), note=note, source="policy")]


def registry_check_item(found: RegistryCheck | None) -> Check:
    result, text = registry_text(found)
    return Check(code="payee_registry", result=result, text=text, source="registry", registry=found)  # type: ignore[arg-type]
