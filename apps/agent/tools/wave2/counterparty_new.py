"""Операция 7: новый контрагент (DRAFT). Реквизиты проверяет банк (контрольные суммы IBAN и УНП, справочник БИК);
двойника известного контрагента банк помечает и требует код вместо кнопки (tcad9)."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    bad_input,
    bank_error_result,
    check,
    clarify,
    create_document_once,
    document_result,
    wt,
)
from apps.common.agent_response import Assumption
from apps.common.bank import BankError, DocumentDraftInput
from apps.common.operations import RiskClass


class NewCounterpartyInput(OpInput):
    name: str | None = Field(default=None, max_length=160, description="Название или ФИО, как в реквизитах")
    iban: str | None = Field(default=None, description="IBAN BY, 28 знаков")
    unp: str | None = Field(default=None, description="УНП, 9 цифр")
    bic: str | None = Field(default=None, description="БИК банка; не указан — по коду банка в IBAN")
    kind: Literal["legal", "individual_entrepreneur", "person"] = Field(default="legal", description="Вид")


_FORM_RE = re.compile(
    r"(?<![А-Яа-яЁёA-Za-z])(?:ООО|ОАО|ЗАО|ОДО|ЧУП|УП|РУП|КУП|ЧТУП|ЧПУП|КФХ|АО|ПК|ИП|OOO|OAO|ZAO|ODO|CHUP|UP|IP)(?![А-Яа-яЁёA-Za-z])"
    r"|общество|предприяти|товарищество|хозяйство|кооператив|фонд|отдел|инспекция|[«»\"„“]",
    re.IGNORECASE,
)
_PERSON_RE = re.compile(r"[А-ЯЁЎІA-Z][а-яёўіa-z'’-]+(?:\s+[А-ЯЁЎІA-Z][а-яёўіa-z'’-]+){1,2}")
_IP_RE = re.compile(r"\s*(?:ИП|IP|Индивидуальный\s+предприниматель)(?![А-Яа-яЁёA-Za-z])", re.IGNORECASE)


def kind_of(name: str, said: str) -> str:
    """Вид получателя по имени: «Кузьмич Андрей Викторович» — физлицо, кто бы ни вызвал операцию и что бы ни указал.
    Без этого карточка, которую готовит код, считала частное лицо организацией, и антимошенник терял признак «физлицо»
    (сценарий M-11: «срочно» + новый + физлицо = «стоп»). Ошибка в сторону осторожности: лишь строже."""
    if said != "legal":
        return said
    if _IP_RE.match(name):
        return "individual_entrepreneur"
    return "person" if not _FORM_RE.search(name) and _PERSON_RE.fullmatch(name.strip()) else said


async def create_counterparty(ctx: OpContext, args: NewCounterpartyInput) -> OpResult:
    result = OpResult()
    if not args.name or not args.iban:
        return clarify("other", "counterparty_details", [], "create_counterparty")
    iban = ctx.labeler.unmask_text(args.iban).replace(" ", "").upper()
    name = ctx.labeler.unmask_text(args.name).strip()
    if len(iban) != 28 or not iban.startswith("BY"):
        return bad_input("details.iban", "format")
    # Реквизиты нового контрагента — только из слов человека (Р-09): IBAN и УНП, которых нет ни в одной его
    # реплике, модель взяла откуда-то ещё — из текста счёта, из назначения платежа. Такой черновик не создаётся.
    said = re.sub(r"\s+", "", " ".join(ctx.session.human_messages or [ctx.session.message])).upper()
    unp = re.sub(r"\D", "", args.unp or "")
    if iban not in said or (unp and unp not in said):
        ctx.log.emit("policy_check", "policy", tool="requisites_from_human", step=ctx.step_id, status="error",
                     error_code="REQUISITES_NOT_FROM_HUMAN",
                     result_brief="реквизитов нового контрагента нет в репликах человека")  # fmt: skip
        return clarify("other", "counterparty_details", [], "create_counterparty")
    bic = (args.bic or "").replace(" ", "").upper()
    if not bic:
        bic = f"{iban[4:8]}BY2X"
        result.assumptions.append(Assumption(kind="other", text=wt("assumptions_extra.bic_from_iban", bic=bic)))
    details: dict = {"name": name, "iban": iban, "bic": bic, "kind": kind_of(name, args.kind)}
    if args.unp:
        details["unp"] = args.unp.strip()
    try:
        doc = await create_document_once(
            ctx, "create_counterparty", DocumentDraftInput(type="counterparty_card", details=details)
        )
    except BankError as err:
        return bank_error_result(err)
    ctx.labeler.register_counterparty(name, args.unp, iban)
    if "suspicious_content" in doc.flags:
        result.checks.append(check("suspicious_content", "warning"))
        result.summary_lines.append(wt("steps.lookalike"))
    brief = texts.t("operations.create_counterparty.brief", counterparty=name, unp=args.unp or "—")
    return document_result(ctx, result, doc, brief)


OPERATION = Operation(
    name="create_counterparty",
    catalog_no=7,
    risk=RiskClass.DRAFT,
    input_model=NewCounterpartyInput,
    handler=create_counterparty,
    description_for_model=(
        "Завести нового контрагента в справочник по реквизитам, которые дал человек: название, IBAN, УНП, БИК. "
        "Реквизиты не придумывай и не бери из текста счетов без просьбы человека. «Добавь поставщика, вот реквизиты»."
    ),
    section="counterparties",
    wave=2,
    example="Добавь поставщика, вот реквизиты",
    intent=(
        # слова целиком: «в этом черНОВИКЕ получатель ошибочный» — не «новый получатель» (q141+142.p3)
        r"(?<![а-яё])(добавь|заведи|создай|дадай|завядзи)\s+.{0,20}(поставщик|пастау|контрагент|получател)|(?<![а-яё])нов\w+\s+"
        r"(поставщик|пастау|контрагент|получател)"
    ),
)
