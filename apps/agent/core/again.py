"""Второй документ о том же: точный повтор, замена или ещё один (круг проверяющих 2, п. 37; отчёт Б, п. 12; карта покрытия, 6).

«Продай все баксы» (№ 176 на 1 250) → «ну продай 200» оставляло две заявки, вместе больше, чем есть на счёте; одна и та же
фраза пять раз давала три платежа. Молча двух документов об одном деле не остаётся:

- точный повтор (тот же получатель и сумма, та же ведомость, те же счета) — «такой документ уже ждёт подписи, подготовить ещё
  один?». Назначения названы и разные — это два дела;
- тот же вид на то же место (валюта, вклад, кредит, перевод себе, лимит карты и овердрафта) с другой суммой: слово-поправка
  («ну», «нет», «лучше», «давай») — замена, прежний отменяется и назван; «ещё», «вторую», «отдельно» — ещё один; неясно — вопрос.

Сторож стоит у шлюза банка: через него идёт каждый черновик, кто бы его ни готовил — код, правила или модель. Сравниваются
документы этого разговора, которые ещё ждут подписи. Прямой вызов чужой программы и поправка («нет, 350») — не в счёт.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.core import purposes
from apps.agent.core.references import spoken
from apps.agent.tools.context import Clarification, OpContext, OpResult
from apps.agent.tools.ops import cancel_target
from apps.common.agent_response import Option
from apps.common.bank import EDITABLE_STATUSES, BankError, DocStatus, Document
from apps.common.money import format_money

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run
    from apps.agent.gateway.journaled import JournaledGateway

CREATES = frozenset({"create_payment_draft", "create_document"})
KEEP = 12  # сколько последних документов разговора помнить
FREE_TEXT = frozenset({"purpose", "purpose_code", "execute_on", "urgent"})
MORE_RE = re.compile(
    r"(?<![а-я])(?:еще|яшчэ|также|тоже|таксама|отдельн\w+|дополнительн\w+|втор(?:ой|ую|ое)|нов(?:ый|ую|ое)|друг(?:ой|ую|ое)|плюс|снова|повтори\w*|паутар\w*|заново|опять|"
    r"(?:столько|стольки|такой|такую|такое|то|тот|ту)\s+же?)(?![а-я])|^(?:ну\s+)?и(?:\s+еще)?\s"
)
# замена — только явная поправка: «давай быстрее», «ну», «кинь давай» заменой не бывают (круг 3, Н14) — о них вопрос
FIX_RE = re.compile(
    r"^(?:(?:ладно|хорошо|ок|окей|слушай|знаешь|а|да|так|блин|ну|давай)[\s,.!]+)*(?:не|нет|неа|ой|лучше|хотя|стоп|погоди\w*|подожди\w*|вместо)(?![а-я])"
    r"|(?<![а-я])(?:лучше|вместо|заместо|передумал\w*|поменя(?:й|йте|ть)|измени(?:те|ть)?|исправ(?:ь|ьте|ить)|замени(?:те|ть)?|не\s+\d[\d\s,.]*\S*\s*,?\s+а|все-?\s?таки|только|всего(?:\s+лишь)?)(?![а-я])"
)
REPLACE_SAID = re.compile(r"(?<![а-я])(?:замен\w*|вместо|поменя\w*|исправ\w*|(?:перв|стар|прежн|т)\w+\s+(?:отмени\w*|убери\w*|удали\w*|не\s+(?:нуж|над)\w*)|(?:отмени\w*|убери\w*|удали\w*)\s+(?:перв|стар|прежн|т)\w+|только\s+(?:эт|нов)\w+)")
MORE_SAID = re.compile(r"(?<![а-я])(?:еще|яшчэ|обе|оба|вторую|второй|отдельн\w*|не\s+замен\w*|остав\w*\s+(?:об|перв|стар|прежн)\w*|нуж\w+\s+(?:об|дв)\w*)")
YES_RE = re.compile(r"^(?:(?:да|ага|угу|так|ок|окей|конечно|давай\w*|верно|нужен|нужно|нужна|надо|подготов\w*|сделай\w*|готовь|хочу|пожалуйста|трэба|еще|один|раз)[\s,.!]*)+$")
NO_RE = re.compile(r"^(?:(?:нет|не|неа|не-а|не\s+надо|не\s+нужно|не\s+нужен|не\s+трэба|хватит|достаточно|этого|этот|эта|остав\w*|отмена|отбой|передумал\w*|спасибо|случайно|ошиб\w*)[\s,.!]*)+$")


ONE_MORE_RE = re.compile(r"(?<![а-я])(?:еще|яшчэ|также|тоже|таксама|отдельн\w+|дополнительн\w+|втор(?:ой|ую|ое)|плюс)(?![а-я])")
# явная поправка получателя или платежа целиком: «не, …», «стоп, это савицкому», «…, а не стройдреву», «не ему»
INSTEAD_RE = re.compile(
    r"^(?:(?:ладно|слушай|блин|ну|а|да)[\s,.!]+)*(?:не|нет|неа|ой|стоп|погоди\w*|подожди\w*|ошиб\w*|перепутал\w*)(?![а-я])|(?<![а-я])а\s+не\s+[а-я]{3,}|(?<![а-я])не\s+[а-я]{3,}[\s,]+а\s|"
    r"(?<![а-я])не\s+(?:ему|ей|им|тому|той|туда)(?![а-я])|(?<![а-я])(?:вместо|перепутал\w*|ошиб(?:ся|лась)|не\s+тому|не\s+туда)(?![а-я])"
)
THANKS_RE = re.compile(r"^(?:нет|не|неа)[\s,.!]+(?:спасибо|все\s+(?:верно|так|правильно|хорошо)|дзякуй|норм\w*|окей|ок)(?![а-я])")


@dataclass
class Made:
    """Документ, подготовленный в этом разговоре: что ушло в банк и какими словами просили."""

    call: str
    payload: dict[str, Any]
    words: str
    turn: int
    operation: str = ""  # каким вызовом помощника подготовлен: по нему «Изменить» готовит новый (apps/agent/core/change.py)
    args: dict[str, Any] = field(default_factory=dict)


class AskAgain(Exception):
    """Документ о том же уже ждёт подписи: один вопрос вместо молчаливого второго."""

    def __init__(self, doc: Document, same: bool) -> None:
        self.doc, self.same = doc, same
        super().__init__(doc.number)

    def result(self, operation: str, ctx: OpContext) -> OpResult:
        doc = self.doc
        if doc.payee is not None:
            ctx.labeler.register_counterparty(doc.payee.name, doc.payee.unp, doc.payee.iban)
        ctx.facts.text(texts.label("doc_number"), doc.number, step=ctx.step_id, event=ctx.gw.last_event_id)
        if doc.amount is not None:
            ctx.facts.money(texts.label("doc_amount"), doc.amount, doc.currency, step=ctx.step_id, event=ctx.gw.last_event_id)
        more = Option(id="o1", label=texts.t("again.more"), payload={"again": "more"})
        if self.same:
            options = [more, Option(id="o2", label=texts.t("again.leave"), payload={"action": "leave", "document_number": doc.number})]
        else:
            replace = Option(id="o1", label=texts.t("again.replace", number=doc.number), payload={"again": "replace"})
            options = [replace, more.model_copy(update={"id": "o2"})]
        kind = "same" if self.same else "other"
        question = texts.t(f"again.{kind}", document=cancel_target.row(doc))
        return OpResult(
            status="clarification", brief=question,
            clarification=Clarification(topic="other", question=question, reason=texts.t(f"again.{kind}_why"), options=options, operation=operation),
        )  # fmt: skip


class Guard:
    """Сторож одного хода: каждый черновик перед отправкой в банк сравнивается с документами этого разговора."""

    def __init__(self, orch: Orchestrator, run: Run) -> None:
        self.orch, self.run = orch, run

    def words(self) -> str:
        run = self.run
        return spoken(" . ".join(x for x in (run.root_message or run.raw_message or run.message, *(a for _, a in run.qa)) if x)).strip()

    async def before(self, name: str, draft: Any, gw: JournaledGateway) -> None:
        run = self.run
        decided = run.view.resolved.get("again")
        if run.direct is not None or run.view.replacing or decided == "more":
            return
        payload = draft.model_dump(mode="json")
        words = self.words()
        for doc_id, made in list(reversed(run.session.made.items())):
            if made.turn >= run.turn or made.call != name:
                continue
            exact = same(made, payload, words)
            if not exact and (slot(made.payload) is None or slot(made.payload) != slot(payload)):
                continue
            try:
                doc = await gw.get_document(doc_id)
            except BankError:
                continue
            if doc.status not in EDITABLE_STATUSES:
                continue
            if decided == "replace":
                run.replaced = doc
                return
            if MORE_RE.search(words):
                return
            if not exact and FIX_RE.search(words):
                run.replaced = doc
                return
            raise AskAgain(doc, exact)
        if name == "create_payment_draft":
            run.replaced = await self._corrected(words, draft, gw)

    async def _corrected(self, words: str, draft: Any, gw: JournaledGateway) -> Document | None:
        """«не, аренду гурко павлу повтори», «50 это савицкому, а не стройдреву» следом за карточкой: новый платёж — вместо
        прежнего, кто бы его ни готовил — код или модель (круг 3, А5)."""
        ask = self.run.session.last_ask
        if ask is None or self.run.turn - ask.turn != 1 or ONE_MORE_RE.search(words) or not INSTEAD_RE.search(words) or THANKS_RE.search(words):
            return None
        try:
            doc = await gw.get_document(ask.document_id)
        except BankError:
            return None
        same_payee = doc.fields is not None and doc.fields.counterparty_id == draft.counterparty_id
        if doc.status not in EDITABLE_STATUSES or doc.type != "payment_order" or same_payee and doc.amount == draft.amount:
            return None
        return doc

    def after(self, name: str, draft: Any, doc: Any) -> None:
        made = self.run.session.made
        made[doc.id] = Made(name, draft.model_dump(mode="json"), self.words(), self.run.turn)
        while len(made) > KEEP:
            made.pop(next(iter(made)))


def slot(payload: dict[str, Any]) -> tuple[Any, ...] | None:
    """Место, которое занимает документ: второй на то же место — замена, если человек не просил ещё один."""
    kind, d = payload.get("type"), payload.get("details") or {}
    if kind == "fx_order":
        return ("fx_order", tuple(sorted(str(payload.get(k)) for k in ("from_account_id", "to_account_id"))))
    if kind == "deposit_order":
        return ("deposit_order",)
    if kind == "own_transfer":
        return ("own_transfer", d.get("kind"), payload.get("to_account_id"))
    if kind == "loan_repayment":
        return ("loan_repayment", d.get("loan_id"))
    if kind == "card_action":
        return ("card_action", d.get("action"), d.get("card_id"))
    if kind == "request" and str(d.get("kind") or "") in ("overdraft", "credit", "overdraft_limit"):
        return ("request", d.get("kind"))
    return None


def same(made: Made, payload: dict[str, Any], words: str) -> bool:
    """Точный повтор: совпало всё, кроме назначения и даты. Назначения названы и разные — это два дела."""
    if _bones(made.payload) != _bones(payload):
        return False
    if "counterparty_id" not in payload:
        return True
    if spoken(str(made.payload.get("purpose") or "")) == spoken(str(payload.get("purpose") or "")):
        return False  # совпало и назначение: второй такой банк не примет, помощник покажет прежний
    old, new = (purposes.from_words([w]) for w in (made.words, words))
    return not (old and new and spoken(old).strip(" .") != spoken(new).strip(" ."))


def _bones(payload: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in payload.items() if k not in FREE_TEXT and v not in (None, "", [], {})}
    items = (out.get("details") or {}).get("items")
    if isinstance(items, list):
        keys = ("counterparty_id", "employee_id", "amount")
        out["details"] = {"items": sorted(str([i.get(k) for k in keys]) for i in items if isinstance(i, dict))}
    return out


async def drop_replaced(run: Run, ctx: OpContext, result: OpResult) -> None:
    """Новый документ готов — прежний отменяется и назван в ответе."""
    doc, run.replaced = run.replaced, None
    if doc is None or result.document is None or doc.id == result.document.id:
        return
    try:
        gone = await ctx.gw.cancel_draft(doc.id, idempotency_key=ctx.idempotency_key("cancel_document", {"document_id": doc.id}))
        # банк без отмены (банк из ТЗ) документ только очищает: пустая запись остаётся — так и сказано
        kept = getattr(gone, "status", None) is not DocStatus.CANCELLED or bool((getattr(gone, "details", None) or {}).get("cleared"))
        key = "again.cleared" if kept else "again.replaced"
        run.dropped.append(doc.id)
    except BankError:
        key = "again.not_replaced"
    if doc.id in run.dropped and doc.amount is not None:
        # строка повтора «такой же черновик уже ждёт: № 161» — о нём же, а его больше нет
        gone = texts.t("repeat_short.pending", doc_number=doc.number, amount=format_money(doc.amount))
        result.summary_lines = [x for x in result.summary_lines if x != gone]
    ev = ctx.gw.last_event_id
    ctx.facts.text(texts.label("doc_number"), doc.number, step=ctx.step_id, event=ev)
    amount = ""
    if doc.amount is not None:
        ctx.facts.money(texts.label("doc_amount"), doc.amount, doc.currency, step=ctx.step_id, event=ev)
        amount = format_money(doc.amount, doc.currency)
    line = texts.t(key, number=doc.number, amount=amount) if amount else texts.t(f"{key}_plain", number=doc.number)
    result.summary_lines.insert(min(1, len(result.summary_lines)), line)


_LEAD = r"(?:(?:ну|нет|не|а|да|и|лучше|давай(?:те)?|тогда|тады|хотя|ой|ладно|пусть|окей|ок|слушай|пожалуйста|только|всего|просто)[\s,.!]+)*"
_SUM = r"(?:на\s+)?(?P<sum>\d[\d\s]*(?:[.,]\d{1,2})?)\s*(?:byn|руб\w*|р\.?|usd|eur|долл\w*|долар\w*|далар\w*|бакс\w*|евро|еуро)?"
_VERBS = {
    "create_fx_order": r"прода(?:й|йте|ть|м|ю)|прадай(?:це)?|купи(?:те|ть)?|куплю|обменя(?:й|йте|ть)|поменя(?:й|йте|ть)",
    "create_deposit_order": r"полож(?:и|ите|ить|у)|положим|отлож(?:и|ите|ить)|размест(?:и|ите|ить)|откро(?:й|йте)|пакладзи(?:це)?",
    "create_own_transfer": r"перевед(?:и|ите)|перевести|перекинь|скинь|кинь|вывед(?:и|ите)|вывести|перавядзи(?:це)?",
    "create_loan_repayment": r"внес(?:и|ите|ти)|погас(?:и|ите|ить)|закинь|заплати(?:те)?|пагаси(?:це)?",
    "manage_card": r"постав(?:ь|ьте|ить)|сделай(?:те)?|установи(?:те|ть)?|подним(?:и|ите)|сниз(?:ь|ьте)",
    "change_overdraft": r"постав(?:ь|ьте|ить)|сделай(?:те)?|увелич(?:ь|ьте)|уменьш(?:и|ите)|подним(?:и|ите)|сниз(?:ь|ьте)",
}


def follow(text: str, operation: str) -> Decimal | None:
    """«ну продай 200» следом за заявкой на обмен: то же дело с другой суммой. Что с прежним — решит сторож: замена или вопрос."""
    verbs = _VERBS.get(operation)
    if verbs is None or "?" in text:
        return None
    m = re.fullmatch(rf"{_LEAD}(?:{verbs})\s+{_SUM}[\s.!]*", spoken(text).strip())
    if m is None:
        return None
    from apps.agent.core import intent

    said = [a for a in intent.user_amounts(m.group("sum")) if a > 0]
    return said[0] if len(said) == 1 else None


def repeated(text: str, before: str) -> bool:
    """Та же реплика слово в слово (знаки и регистр не в счёт): повтор просьбы — не ответ на вопрос."""
    said, was = (re.findall(r"[а-яa-z0-9]+", spoken(x or "")) for x in (text, before))
    return bool(said) and said == was


def reply(text: str, pending: Any) -> str | None:
    """Ответ словами на вопрос «заменить или ещё один?» / «подготовить ещё один?» — какой это вариант."""
    by = {str(o.payload.get("again") or o.payload.get("action")): o.id for o in pending.options}
    if "more" not in by:
        return None
    low = spoken(text).strip()
    if len(low.split()) > 8 or "?" in text:
        return None
    if "replace" in by:
        if MORE_SAID.search(low):
            return by["more"]
        return by["replace"] if REPLACE_SAID.search(low) or re.match(r"^(?:да|ага|угу)[\s.!]*$", low) else None
    if YES_RE.match(low):
        return by["more"]
    return by.get("leave") if NO_RE.match(low) else None
