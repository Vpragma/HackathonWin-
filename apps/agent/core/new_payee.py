"""Платёж по реквизитам, которых в справочнике нет (круг проверяющих 3, А27).

«Заплати 35 рублей на счёт BY72… за рекламу, ООО Реклама-Про, УНП 996200095» — не «контрагент не найден»: код спрашивает,
добавить ли получателя, готовит его карточку на подпись (операция 7), а после подписи, на «готово», — платёж на названную
сумму. Реквизиты — только из слов человека, проверяет их банк; и карточку, и платёж подписывает человек.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.core import intent, payees, wishes
from apps.agent.llm.base import ToolCall
from apps.agent.policy import fraud
from apps.agent.tools.context import Clarification
from apps.common.agent_response import Option
from apps.common.bank import BankError
from apps.common.money import format_money
from apps.common.requisites_check import compact, iban_checksum_ok, unp_checksum_ok

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Run

CARD = "create_counterparty"
PAY = "create_payment_draft"
SHOWN_IBAN_RE = re.compile(r"(?<![A-Za-zА-Яа-я0-9])BY\s?\d{2}(?:\s?[A-Za-z0-9]){24}(?![A-Za-z0-9])", re.IGNORECASE)
UNP_RE = re.compile(r"(?<!\d)\d{9}(?!\d)")
_END = r"(?=\s*(?:[,;.\n]|(?:унп|упн|сч[её]т|р/с|рахун|iban|бик|за|на|по)(?![а-яё])|BY\s?\d{2}|$))"
NAME_RE = re.compile(
    r"(?<![А-Яа-яЁё])(?P<name>(?:ООО|ОАО|ЗАО|ОДО|ЧУП|ЧТУП|ЧПУП|УП|ИП|ЧУО|КФХ|СООО|ИООО|РУП|КУП|ТАА|ААТ|ЗАТ|ПУП|ТДА)\s+(?:«[^»\n]{2,80}»|\"[^\"\n]{2,80}\"|[^,;\n]{2,80}?))" + _END,
    re.IGNORECASE,
)
SAID_RE = re.compile(r"(?i)(?:получател\w*|контрагент\w*|поставщик\w*|атрымальник\w*|пастаўшчык\w*)[\s:—-]+(?P<name>[^,;\n\d]{3,80}?)" + _END)
YES = r"(?<![а-я])(?:да|ага|угу|так)(?![а-я])|добав|давай|завед|созда|дадай|завядз|хочу|конечно"
NO = r"не\s+(?:надо|нужно|добавл|хочу|стоит)|(?<![а-я])(?:нет|неа|не)(?![а-я])|отмен|передумал"
READY_RE = re.compile(
    r"^(?:(?:да|ну|ок|окей|все|так|хорошо|отлично|теперь|давай|тогда)[\s,.!]+){0,3}"
    r"(?:готово|гатова|подписал[аи]?|подписано|падписа\w*|добавил[аи]?|добавлен\w*|карточк\w+\s+(?:подписал\w*|подписан\w*|готова)|"
    r"(?:подготовь|готовь|делай|сделай|давай|проводи)(?:те)?(?:\s+(?:теперь\s+)?(?:плат[еэ]ж|перевод|оплату))?|(?:за|о)?плати(?:те)?|переведи(?:те)?|плат[еэ]ж)"
    r"(?:[\s,]+(?:карточк\w+|ее|его|получател\w+|плат[еэ]ж|перевод|пожалуйста|теперь|уже|давай|можно|подготовь|готовь|делай)){0,3}[\s.!]*$"
)
TURNS = 8  # столько ходов «готово» после карточки ещё понятно


def requisites(text: str) -> dict[str, str] | None:
    """Счёт, название и УНП из слов человека; счёта BY из 28 знаков нет — None."""
    m = SHOWN_IBAN_RE.search(text)
    if m is None:
        return None
    rest = f"{text[: m.start()]} , {text[m.end() :]}"
    name = NAME_RE.search(rest) or SAID_RE.search(rest)
    unp = UNP_RE.search(rest)
    found = {"iban": compact(m.group(0)), "name": re.sub(r"\s+", " ", name.group("name")).strip(" ,.") if name else "",
             "unp": unp.group(0) if unp else ""}  # fmt: skip
    if found["name"].upper().startswith("ИП "):
        found["kind"] = "individual_entrepreneur"
    return {k: v for k, v in found.items() if v}


def _amount_and_rest(text: str) -> tuple[Any, str]:
    rest = UNP_RE.sub(" ", SHOWN_IBAN_RE.sub(" , ", text))
    amounts = list(dict.fromkeys(a for a in intent.user_amounts(rest) if a > 0))
    return (amounts[0] if len(amounts) == 1 else None), rest


def _bad(found: dict[str, str]) -> str:
    if not iban_checksum_ok(found["iban"]):
        return "bad_iban"
    return "bad_unp" if found.get("unp") and not unp_checksum_ok(found["unp"]) else ""


async def ask(run: Run) -> bool:
    """Просят заплатить по продиктованным реквизитам, а такого счёта в справочнике нет: вопрос с карточкой получателя."""
    text = run.raw_message or run.message
    found = requisites(text)
    if found is None or run.view.attachment is not None or fraud.scam_words(text):
        return False
    amount, rest = _amount_and_rest(text)
    if amount is None or PAY not in intent.allowed_drafts(text):
        return False
    if re.search(r"(?<![а-я])(?:найди|найти|есть\s+ли|провер\w*|чей|чья)(?![а-я])", text.lower()):
        return False
    try:
        book = await payees.book(run)
    except BankError:
        return False
    if any(compact(c.iban) == found["iban"] for c in book):
        return False  # такой счёт в справочнике есть: обычный платёж
    if not wishes.pay_clause(rest.lower().replace("ё", "е")):
        return False
    from apps.agent.llm.stub import parse_purpose

    if not found.get("name"):
        # названия нет: карточку готовить не по чему — просим прислать, а не «не нашёл контрагента по запросу BY…»
        run.allowed_drafts = set()
        run.facts.money(texts.label("amount"), amount, step=None, event=None, source="user")
        run.summary_lines = [texts.t("new_payee_flow.need_name", amount=format_money(amount))]
        run.summary_key, run.keep_template = "answer", True
        run.log.emit("verification", "system", result_brief="счёта нет в справочнике, название получателя не сказано: просим прислать")
        return True
    name, shown = found["name"], format_money(amount)
    if bad := _bad(found):
        # контрольные цифры не сходятся: такую карточку банк не примет — говорим сразу, а не после нажатия
        run.allowed_drafts = set()
        run.summary_lines = [texts.t(f"new_payee_flow.{bad}", counterparty=name)]
        run.summary_key, run.keep_template = "answer", True
        run.log.emit("policy_check", "policy", tool="requisites_check", status="error", error_code="REQUISITES_CHECKSUM",
                     result_brief="реквизиты нового получателя не проходят проверку: документ не готовится")  # fmt: skip
        return True
    run.session.labeler.register_counterparty(name, found.get("unp"), found["iban"])
    run.session.after_card = {"turn": run.turn, "iban": found["iban"], "name": name, "amount": f"{amount:.2f}",
                              "purpose": parse_purpose(rest) or ""}  # fmt: skip
    run.facts.money(texts.label("amount"), amount, step=None, event=None, source="user")
    run.allowed_drafts = set()
    run.clarification = Clarification(
        topic="ambiguous", operation=CARD, reason=texts.t("new_payee_flow.why"),
        question=texts.t("new_payee_flow.question", counterparty=name, amount=shown),
        options=[
            Option(id="add_payee", label=texts.t("new_payee_flow.add"),
                   payload={"action": "call", "operation": CARD, "args": dict(found), "match": YES}),
            Option(id="leave", label=texts.t("new_payee_flow.leave"), payload={"action": "cancel", "match": NO}),
        ],
    )  # fmt: skip
    run.log.emit("clarification", "system", result_brief="получателя с таким счётом в справочнике нет: предложена его карточка")
    return True


async def go_on(run: Run, low: str) -> bool:
    """«Готово» после карточки: получатель уже в справочнике — платёж готовит код (`run.resume_call`); ещё нет — так и
    сказано, ответ готов. True — реплика понята."""
    plan = run.session.after_card
    if plan is None or run.turn - plan["turn"] > TURNS or not READY_RE.match(low) or intent.user_amounts(run.message):
        return False
    try:
        cp = next((c for c in await run.gw.directory() if compact(c.iban) == plan["iban"]), None)
    except BankError:
        return False
    if cp is None:
        run.facts.money(texts.label("amount"), intent.user_amounts(plan["amount"].replace(".", ","))[0], step=None, event=None, source="user")
        run.summary_lines = [texts.t("new_payee_flow.unsigned", counterparty=plan["name"], amount=_money(plan))]
        run.summary_key, run.keep_template = "answer", True
        return True
    run.session.after_card = None
    args = {"counterparty_id": cp.id, "amount": plan["amount"]}
    run.allowed_drafts = {PAY}
    run.view.resolved = {**run.view.resolved, **({"purpose": plan["purpose"]} if plan["purpose"] else {})}  # сказано в самой просьбе
    run.resume_call = ToolCall(id=f"code_{run.turn}", name=PAY, arguments=args)
    run.log.emit("verification", "system", result_brief="карточка получателя подписана: платёж готовит код")
    return True


def _money(plan: dict[str, Any]) -> str:
    return format_money(intent.user_amounts(plan["amount"].replace(".", ","))[0])


def after(run: Run) -> None:
    """Карточка готова: строкой ниже — что после её подписи будет платёж."""
    plan = run.session.after_card
    if plan is None or not any(doc.type == "counterparty_card" for doc, _ in run.drafts):
        return
    run.facts.money(texts.label("amount"), intent.user_amounts(plan["amount"].replace(".", ","))[0], step=None, event=None, source="user")
    plan["turn"] = run.turn
    from apps.agent.tools.wave2.common import wt

    warned = wt("steps.lookalike")  # «похож на уже известного, но счёт другой» — важнее: остаётся на виду
    at = run.summary_lines.index(warned) + 1 if warned in run.summary_lines else 1
    run.summary_lines[at:at] = [texts.t("new_payee_flow.after", amount=_money(plan))]
