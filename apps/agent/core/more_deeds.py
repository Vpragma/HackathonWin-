"""Дела той же фразы, до которых в этом ходе не дошло: «заблокируй карту, поставь лимит 500 и переведи 100 себе».

Готовилось одно, об остальных помощник молчал. Код режет фразу на дела (у каждого свой глагол-просьба), сверяет их с
готовыми документами и о каждом несделанном говорит прямо: «Ещё просили: … Подготовить?» — с кнопками. Сам по этой фразе
больше ничего не готовит: следующее дело начинает человек. Ответ «нет» — ничего не делаем и не напоминаем.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.tools.context import Clarification
from apps.common.agent_response import Option
from apps.common.money import q

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Run

TOPIC = "leftover"
_VERB = (
    r"(?:заплат(?:и|ите|ить)|оплат(?:и|ите|ить)|перевед(?:и|ите)|перевести|отправ(?:ь|ьте|ить)|перечисл(?:и|ите|ить)|скинь(?:те)?|кинь(?:те)?|закинь(?:те)?|"
    r"переслать|перешл(?:и|ите)|пошл(?:и|ите)|послать|"
    r"за?блокир(?:уй|уйте|овать)|раз?блокир(?:уй|уйте|овать)|поставь(?:те)?|поставить|установ(?:и|ите|ить)|закаж(?:и|ите)|заказать|выстав(?:ь|ьте|и|ите|ить)|"
    r"напомн(?:и|ите)|напомнить|открой(?:те)?|открыть|полож(?:и|ите|ить)|пополн(?:и|ите|ить)|обменя(?:й|йте|ть)|купи(?:те|ть)?|прода(?:й|йте|ть)|"
    r"подн(?:ими|имите|ять)|увелич(?:ь|ьте|ить)|повыс(?:ь|ьте|ить)|сниз(?:ь|ьте|ить)|уменьш(?:и|ите|ить)|"
    r"погас(?:и|ите|ить)|подключ(?:и|ите|ить)|выплат(?:и|ите|ить)|начисл(?:и|ите|ить)|повтор(?:и|ите|ить))"
)
VERB_RE = re.compile(rf"(?<![а-я]){_VERB}(?![а-я])")
# перед глаголом дела — начало фразы, знак или союз: «…, и ещё поставь», «а потом переведи»
BEFORE_RE = re.compile(r"(?:^|[,;.!]\s*|\s-\s|(?<![а-я])(?:и|а|плюс|потом|затем|еще|также|заодно|после\s+этого)\s+)(?:(?:и|а|еще|также|заодно|потом|затем|пожалуйста|мне)\s+)*$")
TAIL_RE = re.compile(r"[\s,;.!-]*(?:(?:и|а|плюс|потом|затем|ещё|еще|также|заодно|после\s+этого)(?:\s+|$))*[\s,;.!-]*$", re.IGNORECASE)
# дело без суммы узнаётся по вещи: карта, справка, напоминание, налог, зарплата; «отправь на подпись» — не дело
THINGS = frozenset({"manage_card", "create_certificate_request", "create_reminder", "create_budget_payment", "create_salary_payment", "change_overdraft"})
YES_RE = re.compile(r"(?:ну\s+)?(?:да|ага|угу|давай(?:те)?|подготовь(?:те)?|готовь(?:те)?|делай(?:те)?|сделай(?:те)?|хорошо|ок|окей|конечно|так)(?:[\s,]+(?:да|все|оба|обе|подготовь(?:те)?|готовь(?:те)?|пожалуйста|давай(?:те)?|их|его|ее|остальное))*[\s.!]*")
NO_RE = re.compile(r"(?:(?:нет|не|неа|ничего|больше|уже|спасибо|пока|потом|позже|не\s*надо|не\s*нужно|надо|нужно|хватит|остальное|ничего\s+больше)[\s,.!]*)+")


def split(text: str) -> list[str]:
    """Фраза по делам: у каждого свой глагол-просьба. Глагола нет — пусто."""
    low = text.lower().replace("ё", "е")
    starts = [m.start() for m in VERB_RE.finditer(low) if BEFORE_RE.search(low[: m.start()])]
    ends = [*starts[1:], len(text)] if starts else []
    parts = [text[a:b] for a, b in zip(starts, ends, strict=True)]
    return [p for part in parts if (p := TAIL_RE.sub("", part).strip())]


def deeds(text: str) -> list[str]:
    """Дела фразы своими словами, по порядку. Меньше двух — фраза об одном деле."""
    parts = split(text)
    return parts if len(parts) >= 2 and "?" not in text else []


def _asked(deed: str) -> set[str]:
    """Какие операции просит дело. Не просьба о документе, отрицание, отмена — пусто."""
    from apps.agent.core import intent

    ops = set(intent.allowed_drafts(deed))
    if not ops or "cancel_document" in ops or re.search(r"(?<![а-я])не(?![а-я])", deed.lower()):
        return set()
    return ops if any(a > 0 for a in intent.user_amounts(deed)) or ops & THINGS else set()


def _is_it(deed: str, ops: set[str], op: str, doc: Any) -> bool:
    from apps.agent.core import intent

    if op not in ops:
        return False
    if op == "manage_card":
        action = str((doc.details or {}).get("action") or "")
        return (action == "set_limit") == ("лимит" in deed.lower())
    said = {q(a) for a in intent.user_amounts(deed) if a > 0}
    return not said or doc.amount is None or q(doc.amount) in said


def undone(text: str, made: list[tuple[str, Any]]) -> list[str]:
    """Дела фразы, для которых документа нет. `made` — (операция, документ) этого хода."""
    asked = [(d, ops) for d in deeds(text) if (ops := _asked(d))]
    if len(asked) < 2 or any(op.startswith("create_payment_batch") for op, _ in made):
        return []
    left, rest = list(made), []
    for deed, ops in asked:
        mine = next((m for m in left if _is_it(deed, ops, *m)), None)
        if mine is not None:
            left.remove(mine)
        else:
            rest.append((deed, ops))
    out = []
    for deed, ops in rest:
        # сумма посчитана иначе (валюта, «всё»), а дело то же: документ по нему есть
        same = next((m for m in left if m[0] in ops and m[0] != "manage_card"), None)
        if same is not None:
            left.remove(same)
        elif ops & {"manage_card"} and "лимит" in deed.lower() and not re.search("карт", deed, re.IGNORECASE):
            out.append(texts.t("leftover.card_limit", words=deed))  # «поставь лимит 500» рядом с картой — лимит карты
        else:
            out.append(deed)
    return out


def ask(run: Run) -> None:
    """Документ готов, а в той же фразе просили ещё: назвать это и спросить кнопками."""
    from apps.agent.core import intent
    from apps.agent.core.second import run_risk

    session = run.session
    kept = session.leftover if session.leftover_turn == run.turn or (run.qa and run.turn - session.leftover_turn <= 4) else []
    if run.clarification is None:
        session.leftover = []
    if run.error is not None or run.refusal is not None or run.clarification is not None or run.after_question is not None or not run.drafts:
        return
    if run.view.attachment is not None or run.view.replacing:
        return
    ops = [op for block, op in zip(run.summary_blocks, run.summary_block_ops, strict=False) if block and run_risk(op)]
    made = list(zip(ops, [d for d, _ in run.drafts], strict=False))
    rest = [*undone(run.root_message or run.raw_message or run.message, made), *kept][:4]
    if not rest:
        return
    for deed in rest:
        for amount in intent.user_amounts(deed):
            run.facts.money(texts.label("asked_sum"), amount, step=None, event=None, source="user")
    options = [Option(id=f"left{n}", label=d[:1].upper() + d[1:60], payload={"action": "say", "text": d}) for n, d in enumerate(rest, start=1)]
    options.append(Option(id="left_none", label=texts.t("leftover.none"), payload={"action": "keep"}))
    run.after_question = Clarification(
        topic=TOPIC,
        question=texts.t("leftover.ask", what=", ".join(f"«{d}»" for d in rest)),
        reason=texts.t("leftover.why"),
        options=options,
        operation=ops[0] if ops else "create_payment_draft",
    )
    run.log.emit("verification", "system", result_brief=f"дел во фразе больше, чем документов: не подготовлено {len(rest)}, спросили")


def answer(run: Run) -> str | None:
    """Ответ на «ещё просили … подготовить?»: слова дела — его и готовим; «» — человек отказался; None — ответ не об этом."""
    pending = run.session.pending
    if pending is None or pending.topic != TOPIC or run.direct is not None:
        return None
    said = (run.raw_message or run.message or "").strip()
    low = said.lower().replace("ё", "е")
    deeds_left = [str(o.payload["text"]) for o in pending.options if o.payload.get("text")]
    option = next((o for o in pending.options if o.id == run.request.option_id), None)
    if option is None:
        option = next((o for o in pending.options if o.label.lower().replace("ё", "е") == low.rstrip(" .!")), None)
    run.session.pending = None
    if option is not None and option.payload.get("action") == "keep" or option is None and NO_RE.fullmatch(low):
        return ""
    chosen = str(option.payload["text"]) if option is not None else deeds_left[0] if YES_RE.fullmatch(low) else None
    if chosen is None:
        return None
    run.session.leftover = [d for d in deeds_left if d != chosen]
    run.session.leftover_turn = run.turn
    return chosen
