"""Управление из пульта банка внутри хода (docs/20, часть 1): стоп-кран, выключенные операции, пределы, списки.

Ядро спрашивает пульт на каждом ходу (`orch.controls`), поэтому изменённое действует сразу и во всех каналах: чат банка,
Telegram и вход для других ИИ идут через один и тот же ход. Ничего, кроме запрета, отсюда не делается: разрешить лишнее
пульт не может — классы операций, подпись человека и проверки банка от него не зависят.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from apps.agent.admin.controls import Block
from apps.agent.explain.errors import explain_agent_error
from apps.agent.llm.base import LLMMessage, LLMRequest, ToolCall
from apps.agent.llm.stub import StubProvider
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation
from apps.common.agent_response import AgentErrorCode
from apps.common.bank import BankError
from apps.common.money import parse_amount
from apps.common.operations import RiskClass

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run


def block(run: Run, why: Block, op_name: str | None) -> None:
    """Банк остановил операцию: понятная ошибка клиенту и запись в журнале, какое правило сработало."""
    run.error = explain_agent_error(why.code, why.values)
    run.log.emit(
        "policy_check", "policy", tool="bank_controls", status="error", error_code=why.code,
        input={"operation": op_name} if op_name else None, result_brief=run.error.what,
    )  # fmt: skip


async def stopped(orch: Orchestrator, run: Run) -> bool:
    """До модели. Стоп-кран первой ступени: помощник только отвечает на вопросы. Выключенная операция: помощник честно
    говорит, что сейчас этого не делает, — без обращения к модели и к банку."""
    client = run.ident.client_id
    calls = [c for c in (run.resume_call, run.direct, *(run.code_calls or [])) if c is not None]
    wanted = {c.name for c in calls} or set(run.allowed_drafts)
    drafts = {n for n in wanted if _risk(orch, n) is RiskClass.DRAFT}
    if orch.controls.stop_level == 1 and (drafts or run.expected is not None):
        run.session.pending = None
        block(run, Block("DRAFTS_STOPPED"), None)
        return True
    off = orch.controls.op_off_names(client)
    if not off:
        return False
    named: set[str] = set()
    if calls:
        named = {calls[0].name} & off
    elif drafts:
        named = drafts if drafts <= off else set()
    elif run.expected is not None:
        named = {"create_payment_draft"} & off
    elif (probe := await _rules_pick(orch, run)) in off:
        named = {probe}
    if not named:
        return False
    run.session.pending = None
    off_operation(orch, run, sorted(named)[0])
    return True


def off_operation(orch: Orchestrator, run: Run, name: str) -> None:
    op = orch.registry.get(name)
    values = {"operation": op.title if op is not None else name}
    block(run, Block(AgentErrorCode.OPERATION_DISABLED.value, values), name)


def _risk(orch: Orchestrator, name: str) -> RiskClass | None:
    op = orch.registry.get(name)
    return op.risk if op is not None else None


async def _rules_pick(orch: Orchestrator, run: Run) -> str:
    """Какую операцию чтения выбрали бы встроенные правила — чтобы честно назвать выключенную."""
    reads = {o.name for o in orch.registry.operations.values() if o.risk is RiskClass.READ}
    specs = [o.tool_spec() for o in orch.registry.operations.values() if o.name in reads]
    req = LLMRequest(messages=[LLMMessage(role="user", content=run.masked_message or run.message)], tools=specs)
    try:
        resp = await StubProvider().complete(req)
    except Exception:  # noqa: BLE001 — правила не смогли: решает модель, как обычно
        return ""
    return next((c.name for c in resp.tool_calls or [] if c.name != "make_plan"), "")


def before(orch: Orchestrator, run: Run, op: Operation, call: ToolCall) -> Block | None:
    """Перед операцией: выключена, стоп-кран, предел по сумме, названной в вызове."""
    client = run.ident.client_id
    if not orch.controls.op_on(op.name, client):
        return Block(AgentErrorCode.OPERATION_DISABLED.value, {"operation": op.title})
    if op.risk is not RiskClass.DRAFT:
        return None
    if orch.controls.stop_level >= 1 and op.name != "cancel_document":
        return Block("DRAFTS_STOPPED")
    if op.name == "cancel_document":
        return None  # отменить свой документ можно всегда: это не новая операция, а отказ от старой
    given = call.arguments.get("amount")
    amount = parse_amount(str(given)) if given not in (None, "") else None
    return orch.controls.amount_block(op.name, op.title, amount, client, orch.clock.today())


async def after(orch: Orchestrator, run: Run, op: Operation, result: OpResult, ctx: OpContext) -> Block | None:
    """После подготовки: сумма самого документа и запрещённые получатели. Не прошёл — черновик отменяется: документа,
    который банк запретил, в очереди на подпись не остаётся."""
    doc = result.document
    if doc is None or op.name == "cancel_document":
        return None
    client, today = run.ident.client_id, orch.clock.today()
    amount = doc.amount if _byn(doc) else None
    why: Block | None = None
    payees = [(doc.payee.unp, doc.payee.iban, doc.payee.name)] if doc.payee is not None else []
    for p in (doc.details or {}).get("payees") or []:
        payees.append((str(p.get("unp") or ""), str(p.get("iban") or ""), str(p.get("name") or "")))
    for unp, iban, name in payees:
        if orch.controls.payee_blocked(unp, iban):
            why = Block("PAYEE_BLOCKED", {"payee": name})
            break
    why = why or orch.controls.amount_block(op.name, op.title, amount, client, today)
    if why is None:
        orch.controls.count_draft(client, today, amount)
        return None
    try:
        await ctx.gw.cancel_draft(doc.id, idempotency_key=f"bank_rule_{doc.id}_{run.trace_id}")
    except BankError as err:
        run.log.emit("error", "system", tool="cancel_draft", step=ctx.step_id, status="error",
                     error_code=err.code.value, result_brief=err.message or err.code.value)  # fmt: skip
    return why


def _byn(doc: Any) -> bool:
    return str(getattr(doc.currency, "value", doc.currency)) == "BYN"


def trusted(orch: Orchestrator, unp: str | None, iban: str | None) -> bool:
    return orch.controls.payee_trusted(unp, iban)
