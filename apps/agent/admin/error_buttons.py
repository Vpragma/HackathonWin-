"""Каждая кнопка под ответом делает то, что на ней написано (docs/04, строка 8; запись человека 30.11, 19:05, А1).

Кнопка под ошибкой — не ответ на вопрос помощника: вопроса нет. Её исполняет код, а не модель: «Повторить» отправляет
прошлую просьбу ещё раз, «Позвать сотрудника» зовёт сотрудника, «Заплатить 4 870,40 BYN» — та же просьба с этой суммой,
«Показать список» и «Выбрать другой счёт» — вопрос с вариантами, из которых можно выбрать и продолжить, «Отменить» —
ничего не делаем. «Уточню запрос», «Исправить реквизиты», «Новый платёж» на экране ничего не шлют: ставят курсор, а
набранное приходит с номером кнопки — это ответ на тот же вопрос. Там, где кнопок нет (Telegram), работают их слова.

Сумму код берёт из своего же варианта, а не из слов, пришедших с экрана. Нажатие на устаревшую кнопку (разговор начат
заново, вопрос уже закрыт) — обычный ответ, а не «сообщение пустое». Подписывает всё равно человек.
"""

# ruff: noqa: E501  — длинные строки: пояснения к коду

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from apps.agent import texts
from apps.agent.core import intent
from apps.agent.core.sessions import TurnRecord
from apps.agent.llm.base import ToolCall
from apps.agent.tools.context import Clarification
from apps.agent.tools.money.reads import review_of
from apps.agent.tools.ops.counterparty import option_for
from apps.common.agent_response import ErrorInfo, Option
from apps.common.bank import EDITABLE_STATUSES, BankError
from apps.common.money import format_date, format_money
from apps.common.naming import clean_party_name

CURSOR = frozenset({"rephrase", "edit_requisites", "new_payment"})  # на экране ничего не шлют: курсор в поле
ONCE = frozenset({"reduce_amount", "cancel_draft"})  # второе нажатие второго документа не делает
ROWS = 9  # столько строк на странице списка, из которого выбирают; дальше — «Показать ещё»
UNSIGNED = ("get_document_status", {"only_unsigned": True})
# что не нашлось → чтение, которое показывает всё такое; получателей и документы показывает вопрос с вариантами
LISTS: dict[str, tuple[str, dict[str, Any]]] = {
    "invoice": ("list_incoming_invoices", {}), "account": ("get_balances", {}),
    "transaction": ("search_transactions", {"period": "месяц"}), "obligation": ("list_obligations", {}),
}  # fmt: skip
# не нашла операция → что показывать, когда в самой ошибке это не названо
ENTITY_OF = {
    "get_document_status": "document", "cancel_document": "document", "export_payment_iso": "document", "repeat_payment": "document",
    "list_incoming_invoices": "invoice", "list_obligations": "obligation", "create_budget_payment": "obligation",
    "create_own_transfer": "account", "create_deposit_request": "account", "search_transactions": "transaction",
}  # fmt: skip
NUMBER_RE = re.compile(r"№\s*(\d+)")
# кнопка под последней ошибкой, названная своими словами: в Telegram и голосом кнопок нет
WORDS = {
    "show_all": re.compile(r"(?:ну\s+|да,?\s+|давай\s+)?(?:покажи(?:те)?|показать|выведи|давай|дай)\s+(?:весь\s+|мне\s+)?список"),
    "other_account": re.compile(r"(?:выбери|выбрать|давай|возьми)?\s*(?:с\s+)?(?:друго(?:й|го)|иной)\s+сч[её]т\w*"),
    "cancel": re.compile(r"(?:отмена|отменяй|отменить|отбой|не\s+надо|не\s+нужно|передумал[аи]?)"),
    "rephrase": re.compile(r"(?:уточню|уточняю|уточнить)(?:\s+запрос)?"),
    "operator": re.compile(r"(?:позови|позвать|позовите|дай|дайте)\s+оператора"),
    "retry": re.compile(r"(?:повтори|повторить|повторите|ещё\s+раз|еще\s+раз|попробуй\s+(?:ещё|еще)(?:\s+раз)?)"),
}
QUERY_RE = re.compile(r"«([^»]+)»")
MORE_RE = re.compile(r"(?:покажи(?:те)?\s+)?(?:ещ[её]|дальше|остальн\w+)(?:\s+покажи(?:те)?)?")
# «2», «2)», «номер 2», «вариант два», «под номером 2»: вариант по номеру. У вопроса о сумме и о дне число — сам ответ
_SPOKEN_NUMBERS = {"один": 1, "одна": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6, "семь": 7, "восемь": 8, "девять": 9}
_NAMED = r"(?:под\s+)?(?:номер\w*|вариант\w*|пункт\w*|цифр\w+|кнопк\w+)"
OPTION_RE = re.compile(
    rf"(?:(?:давай|пусть|выбираю|беру|хочу|ну|тогда|это)\s+)?(?P<named>{_NAMED}\s*)?(?:№\s*)?(?P<n>\d{{1,2}}|{'|'.join(_SPOKEN_NUMBERS)})(?:\s*[.)])?"
    r"(?P<after>-?(?:й|я|е|ый|ой|ая|ое|ий|ю|ую))?(?:\s+(?P<tail>номер|вариант|пункт|кнопка))?"
)
NUMBER_IS_ANSWER = frozenset({"amount", "day", "new_limit"})


async def error_button(run: Any) -> bool:
    """Разобрать нажатие. True — ответ уже готов. Свой вопрос помощника с таким же вариантом важнее."""
    turns, pending, said = run.session.turns, run.session.pending, run.raw_message or run.message
    if run.direct is None and pending is not None and (page := _next_page(pending, run.request.option_id, said)) is not None:
        return await _more(run, pending, page)
    if run.direct is None and not run.request.option_id and pending is not None and (picked := _by_number(pending, said)):
        run.request = run.request.model_copy(update={"option_id": picked})  # дальше вариант разберёт ядро, как нажатый
        return False
    chosen = run.request.option_id or _spoken(turns, pending, said)
    if run.direct is None and not chosen and pending is None and review_of(said) is not None:
        # кнопка находки («Показать списания») шлёт готовую фразу: её ответ известен коду, модель не нужна
        return _read(run, "find_savings", {})
    if run.direct is not None or not chosen or _own(pending, turns, run.request.option_id, said):
        return False
    if chosen == "retry":
        last = next((t for t in reversed(turns) if t.user_message and t.option_id != "retry"), None)
        chosen, said = (last.option_id or "", last.user_message) if last is not None else ("", said)
        if chosen == "operator" or _offered(turns, chosen, said) is None:
            _say(run, said)
            return False
    if chosen == "operator":
        _say(run, said or texts.t("handoff.call_words"))
        return False
    found = _offered(turns, chosen, said)
    if found is None:
        return _stale(run, chosen, said)
    at, option = found
    error: ErrorInfo = turns[at].response.error  # type: ignore[union-attr, assignment]
    run.session.pending = None
    if chosen in CURSOR and said and not _same(said, option.label):
        _say(run, _continued(turns, at, chosen, said))
        return False
    if chosen in ONCE and (done := _prepared(turns[at + 1 :], option)):
        return _answer(run, "already", numbers=done)
    if chosen == "reduce_amount" and option.payload.get("counterparty_id") and option.payload.get("amount"):
        # кому и за что — из самого платежа: получатель и назначение могли быть ответами на вопросы, а не словами просьбы
        args = {k: str(option.payload[k]) for k in ("counterparty_id", "amount", "purpose", "from_account_id", "invoice_id") if option.payload.get(k)}
        run.request = run.request.model_copy(update={"option_id": None})
        run.view.resolved = dict(args)
        run.allowed_drafts = {"create_payment_draft"}
        run.resume_call, run.code_only = ToolCall(id=f"code_{run.turn}", name="create_payment_draft", arguments=args), True
        return False
    if chosen == "reduce_amount" and (again := _with_amount(_asked(turns, at), option)):
        _say(run, again)
        return False
    number = NUMBER_RE.search(" ".join([error.what, *error.done]))
    if chosen == "cancel_draft" and number:
        _say(run, texts.t("error_buttons.cancel_draft", number=number.group(1)))
        return False
    if chosen == "open_card" and (doc_id := str(option.payload.get("document_id") or "")):
        return await _open_card(run, doc_id)
    if chosen in ("check_status", "open_card"):
        return _read(run, *(("get_document_status", {"number": number.group(1)}) if number else UNSIGNED))
    if chosen == "show_all":
        return await _show_all(run, turns, at)
    if chosen == "other_account":
        return await _other_account(run, turns, at)
    if chosen == "fx_rates":
        return _read(run, "get_fx_rates", {})
    if chosen in ("cancel", "cancel_draft"):
        run.session.unfulfilled = set()
        return _answer(run, "", said=texts.t("clarify.stopped"))
    return _answer(run, _ask_key(chosen, error), label=option.label)


async def _open_card(run: Any, doc_id: str) -> bool:
    """«Открыть карточку»: карточка того самого документа. Подписан или исполнен — что с ним сейчас."""
    try:
        doc = await run.gw.get_document(doc_id)
    except BankError:
        return _read(run, *UNSIGNED)
    if doc.status not in EDITABLE_STATUSES:
        return _read(run, "get_document_status", {"document_id": doc_id})
    run.reopen = doc
    return _answer(run, "open_card", number=doc.number)


# --- разбор нажатия --------------------------------------------------------------------------------------------------
def _same(a: str, b: str) -> bool:
    """Одна и та же подпись: экран шлёт её с обычными пробелами, в тексте они неразрывные."""
    return " ".join(a.split()).lower() == " ".join(b.split()).lower()


def _own(pending: Any, turns: list[TurnRecord], chosen: str | None, said: str) -> bool:
    """Вариант текущего вопроса — его разберёт ядро. Тот же номер со словами прежнего вопроса — не он."""
    option = next((o for o in pending.options if o.id == chosen), None) if pending is not None and chosen else None
    if option is None:
        return False
    return not said or _same(option.label, said) or _asked_with(turns, chosen or "", said) is None


def _spoken(turns: list[TurnRecord], pending: Any, said: str) -> str:
    """Слова вместо нажатия: «показать список» под ошибкой; набранное после «Уточню запрос» — ответ на неё."""
    last = turns[-1] if turns else None
    if last is None or last.response is None or not said:
        return ""
    shown = last.response.error.next if last.response.error is not None else []
    if last.response.kind == "answer":
        shown = last.response.options
    plain = " ".join(said.lower().split()).strip(" .!?,")
    pressed = next((o.id for o in shown if _same(o.label, said) or (o.id in WORDS and WORDS[o.id].fullmatch(plain))), "")
    if pressed or pending is not None or last.response.kind != "answer" or last.response.steps:
        return pressed
    before = _pressed(turns, len(turns) - 1)
    return before if before in CURSOR else ""


def _pressed(turns: list[TurnRecord], at: int) -> str:
    """Какая кнопка под ошибкой привела к ходу: нажатая или написанная словами."""
    error = turns[at - 1].response.error if at and turns[at - 1].response is not None else None  # type: ignore[union-attr]
    words = next((o.id for o in error.next if _same(o.label, turns[at].user_message)), "") if error is not None else ""
    return turns[at].option_id or words


def _offered(turns: list[TurnRecord], chosen: str, said: str) -> tuple[int, Option] | None:
    """Под какой ошибкой была эта кнопка: с той же подписью, а если такой нет — под последней с этим вариантом."""
    found = [(i, o) for i, t in enumerate(turns) if t.response is not None and t.response.error is not None
             for o in t.response.error.next if o.id == chosen]  # fmt: skip
    return next((x for x in reversed(found) if _same(x[1].label, said)), found[-1] if found else None)


def _asked_with(turns: list[TurnRecord], chosen: str, said: str) -> tuple[int, Option] | None:
    """Прежний вопрос, у которого был этот вариант с этой подписью."""
    found = [(i, o) for i, t in enumerate(turns) if t.response is not None
             for o in t.response.options if o.id == chosen and _same(o.label, said)]  # fmt: skip
    return found[-1] if found else None


def _prepared(later: list[TurnRecord], option: Option) -> str:
    """Эту кнопку уже нажали, и документ по ней есть: номера документов, иначе пусто."""
    numbers = [p.document_number for t in later if t.option_id == option.id and _same(t.user_message, option.label) and t.response is not None
               for p in t.response.pending_actions]  # fmt: skip
    return ", ".join(dict.fromkeys(numbers))


def _stale(run: Any, chosen: str, said: str) -> bool:
    """Вариант вопроса, который уже закрыт, или кнопка из разговора, которого больше нет: обычный ответ, а не «пустое»."""
    turns = run.session.turns
    run.session.pending = None
    found = _asked_with(turns, chosen, said)
    if chosen == "restart":
        return _answer(run, "", said=texts.t("clarify.restart_done"))
    if found is None:
        return _answer(run, "stale")
    at, option = found
    if done := _prepared(turns[at + 1 :], option):
        return _answer(run, "already", numbers=done)
    action = option.payload.get("action")
    if action in ("write", "other", "restart"):
        return _answer(run, "stale")
    _say(run, ", ".join([*_asked(turns, at), option.label]))
    return False


def _by_number(pending: Any, said: str) -> str:
    """Вариант текущего вопроса, названный номером: «2», «вариант 2», «158» — номер документа из варианта."""
    options = [o for o in pending.options if o.payload.get("action") not in ("write", "other", "more")]
    plain = " ".join(said.lower().split()).strip(" .!")
    if not options or not plain:
        return ""
    if re.fullmatch(r"(?:№\s*|номер\s+)?\d{1,12}", plain) and all("document_id" in o.payload for o in options):
        digits = re.sub(r"\D", "", plain)
        same = [o.id for o in options if re.match(rf"№\s*{digits}(?!\d)", o.label)]
        if len(same) == 1:
            return same[0]
    m = OPTION_RE.fullmatch(plain)
    if m is None or (not m.group("named") and not m.group("tail") and any(NUMBER_IS_ANSWER & set(o.payload) for o in options)):
        return ""
    n = int(m.group("n")) if m.group("n").isdigit() else _SPOKEN_NUMBERS[m.group("n")]
    return options[n - 1].id if 1 <= n <= len(options) else ""


def _next_page(pending: Any, chosen: str | None, said: str) -> int | None:
    """Нажато или написано «Показать ещё» — с какой строки показывать дальше."""
    option = next((o for o in pending.options if o.payload.get("action") == "more"), None)
    if option is None:
        return None
    words = not chosen and (_same(said, option.label) or MORE_RE.fullmatch(" ".join(said.lower().split()).strip(" .!")))
    return int(option.payload["offset"]) if chosen == option.id or words else None


async def _more(run: Any, pending: Any, offset: int) -> bool:
    """Следующая страница того же списка: это не новый вопрос — счёт уточнений не растёт."""
    asked = pending.root or pending.message
    run.rounds = max(pending.rounds - 1, 0)
    run.qa = list(pending.qa)
    if pending.topic == "reference":
        return await _documents(run, asked, pending.operation, offset)
    return await _payees(run, asked, pending.operation, pending.call_args, offset)


# --- что делает нажатие ------------------------------------------------------------------------------------------------
def _say(run: Any, said: str) -> None:
    """Нажатие — то же, что реплика этими словами: дальше её разбирают ядро и модель, как любую другую."""
    run.request = run.request.model_copy(update={"option_id": None})
    run.raw_message = said
    run.message, run.money_words = intent.normalize_money(said)
    run.masked_message = run.view.message = run.message
    run.view.human_messages[-1:] = [run.message]


def _answer(run: Any, key: str, *, said: str = "", **values: Any) -> bool:
    """Ответ из текстов: ни модели, ни банка."""
    run.request = run.request.model_copy(update={"option_id": None})
    run.summary_lines = [said or texts.t(f"error_buttons.{key}", **values)]
    run.summary_key, run.keep_template = "answer", True
    run.log.emit("verification", "system", result_brief="кнопка под ответом: ответ из текстов, без модели")
    return True


def _read(run: Any, name: str, args: dict[str, Any]) -> bool:
    """Чтение, которое исполняет кнопку, вызывает код."""
    run.request = run.request.model_copy(update={"option_id": None})
    run.resume_call, run.code_only = ToolCall(id=f"code_{run.turn}", name=name, arguments=dict(args)), True
    return False


def _ask(run: Any, asked: str, *, topic: str, question: str, options: list[Option], operation: str, args: dict[str, Any] | None = None,
         more: int | None = None) -> bool:  # fmt: skip
    """Вопрос с вариантами о той же просьбе: выбор продолжит её, как ответ на любой вопрос помощника. `more` — есть ещё
    строки, начиная с этой."""
    if more is not None:
        options = [*options, Option(id="more", label=texts.t("error_buttons.more"), payload={"action": "more", "offset": more})]
    _say(run, asked)
    run.masked_message = run.session.labeler.mask_text(run.message)
    run.allowed_drafts = intent.allowed_drafts(run.message)
    run.root_message = run.message
    if args is not None:
        run.clarify_call = ToolCall(id=f"ask_{run.turn}", name=operation, arguments=args)
    run.clarification = Clarification(
        topic=topic, question=texts.t(f"error_buttons.{question}"), reason="", operation=operation,
        options=[*options, Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"})],
    )  # fmt: skip
    run.log.emit("clarification", "system", result_brief="кнопка под ответом: вопрос с вариантами")
    return True


def _failed_operation(turn: TurnRecord) -> str:
    """Операция, которая кончилась этой ошибкой."""
    steps = turn.response.steps if turn.response is not None else []
    return next((s.operation for s in reversed(steps) if s.status == "error" and s.operation), "")


async def _show_all(run: Any, turns: list[TurnRecord], at: int) -> bool:
    """«Показать список»: то, что не нашлось, — строками, из которых можно выбрать и продолжить ту же просьбу."""
    error, operation = turns[at].response.error, _failed_operation(turns[at])  # type: ignore[union-attr]
    named = {k: v for k, v in texts.node("objects").items() if k != "_about" and f" {v} " in f" {error.what} "}
    what = max(named, key=lambda k: len(named[k])) if named else ENTITY_OF.get(operation, "counterparty")
    if what in LISTS:
        return _read(run, *LISTS[what])
    asked = ", ".join(_asked(turns, at))
    if what == "document":
        return await _documents(run, asked, operation)
    search = operation in ("", "find_counterparty")
    query = QUERY_RE.search(error.what)
    return await _payees(
        run, asked, operation or "find_counterparty", {"query": query.group(1) if query else asked[:100]} if search else None
    )


async def _payees(run: Any, asked: str, operation: str, args: dict[str, Any] | None, offset: int = 0) -> bool:
    try:
        book = await run.gw.directory()
    except BankError:
        return _answer(run, "show_all")
    book = sorted(book, key=lambda c: c.last_payment_at.isoformat() if c.last_payment_at is not None else "", reverse=True)
    if operation == "issue_invoice":
        # счёт выставляют покупателю: сначала те, кому мы сами не платили, и никогда — ФСЗН, налоговая, личная карта
        book = sorted((c for c in book if c.kind not in ("budget", "person")), key=lambda c: c.payments_count or 0)
    options = []
    for n, cp in enumerate(book[offset : offset + ROWS], start=1):
        cp = cp.model_copy(update={"name": clean_party_name(cp.name)[0]})
        run.session.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
        options.append(option_for(cp, n))
    if not options:
        return _answer(run, "show_all")
    return _ask(
        run, asked, topic="counterparty", question="choose_payee", options=options, operation=operation, args=args,
        more=offset + ROWS if len(book) > offset + ROWS else None,
    )  # fmt: skip


async def _documents(run: Any, asked: str, operation: str, offset: int = 0) -> bool:
    cancels = operation == "cancel_document"
    try:
        docs = [d for d in await run.gw.list_documents() if not cancels or d.status in EDITABLE_STATUSES]
    except BankError:
        return _answer(run, "no_documents")
    docs.sort(key=lambda d: d.created_at, reverse=True)
    options = []
    for n, doc in enumerate(docs[offset : offset + ROWS], start=1):
        payee = clean_party_name(doc.payee.name)[0] if doc.payee is not None else ""
        if doc.payee is not None:
            run.session.labeler.register_counterparty(doc.payee.name, doc.payee.unp, doc.payee.iban)
        what = [format_money(doc.amount, doc.currency) if doc.amount is not None else "", payee or (doc.title or "")]
        label = " — ".join([f"№ {doc.number}", ", ".join(x for x in what if x)]).strip(" —")
        hint = f"{texts.t_or(f'doc_status.{doc.status.value}.label', '')}, {format_date(doc.created_at.date())}".strip(", ")
        options.append(Option(id=f"o{n}", label=label, hint=hint, payload={"document_id": doc.id}))
    if not options:
        return _answer(run, "no_documents")
    name = "cancel_document" if cancels else "get_document_status"
    return _ask(
        run, asked, topic="reference", question=f"choose_{'cancel' if cancels else 'document'}", options=options, operation=name, args={},
        more=offset + ROWS if len(docs) > offset + ROWS else None,
    )  # fmt: skip


async def _other_account(run: Any, turns: list[TurnRecord], at: int) -> bool:
    """«Выбрать другой счёт»: счета, с которых эту сумму можно заплатить; таких нет — так и сказано, с остатками."""
    error, operation = turns[at].response.error, _failed_operation(turns[at])  # type: ignore[union-attr]
    facts = turns[at].response.facts if turns[at].response is not None else []  # type: ignore[union-attr]
    need = next((Decimal(f.value.replace("\xa0", "").replace(" ", "").replace(",", ".")) for f in reversed(facts)
                 if f.label == texts.label("total") and re.fullmatch(r"[\d\xa0 ]+(?:,\d\d)?", f.value)), None)  # fmt: skip
    try:
        accounts = await run.gw.list_accounts()
        rows = [(a, a.balance or await run.gw.get_balance(a.id)) for a in accounts if a.status == "active"]
    except BankError:
        return _read(run, *LISTS["account"])
    mine = [(a, b) for a, b in rows if a.currency == "BYN" and a.kind == "current" and a.title not in error.what]
    fits = [(a, b) for a, b in mine if need is None or b.available >= need]
    options = []
    for n, (acc, bal) in enumerate(fits, start=1):
        label = texts.t("clarify.account.option", account=acc.title, available=format_money(bal.available, bal.currency))
        run.facts.money(texts.label("available_on", account=acc.title), bal.available, bal.currency, step=None, event=run.gw.last_event_id)
        options.append(Option(id=f"o{n}", label=label, payload={"from_account_id": acc.id}))
    if options:
        return _ask(run, ", ".join(_asked(turns, at)), topic="account", question="choose_account", options=options, operation=operation or "create_payment_draft")
    lines = [texts.t("error_buttons.no_account")]
    for acc, bal in rows:
        run.facts.money(texts.label("available_on", account=acc.title), bal.available, bal.currency, step=None, event=run.gw.last_event_id)
        lines.append(texts.t("clarify.account.option", account=acc.title, available=format_money(bal.available, bal.currency)))
    _answer(run, "no_account")
    run.summary_lines = lines
    return True


# --- та же просьба, но иначе --------------------------------------------------------------------------------------------
def _asked(turns: list[TurnRecord], at: int) -> list[str]:
    """Просьба, которая кончилась этим ходом: первая реплика и ответы на вопросы помощника по порядку."""
    turn, pressed = turns[at], _pressed(turns, at)
    if pressed == "retry":
        before = next((i for i in range(at - 1, -1, -1) if turns[i].user_message and turns[i].option_id != "retry"), None)
        return _asked(turns, before) if before is not None else []
    if pressed == "reduce_amount" and (found := _offered(turns[:at], "reduce_amount", turn.user_message)):
        again = _with_amount(_asked(turns, found[0]), found[1])
        return [again] if again else []
    if pressed in CURSOR and (found := _offered(turns[:at], pressed, "")):
        return [_continued(turns[:at], found[0], pressed, turn.user_message)]
    if pressed in ("show_all", "other_account") and (found := _offered(turns[:at], pressed, turn.user_message)):
        return _asked(turns[:at], found[0])
    said = [turn.user_message]
    while at and (asked := turns[at - 1].response) is not None and asked.kind == "clarification":
        at -= 1
        if _pressed(turns, at) in ("show_all", "other_account"):
            return [*_asked(turns, at), *said]
        said.insert(0, turns[at].user_message)
    return said


def _amounts(text: str) -> list[tuple[re.Match[str], Decimal]]:
    real = intent.user_amounts(text)
    found = [(m, Decimal(f"{re.sub('[ \xa0]', '', m.group(2))}.{m.group(3) or 0}")) for m in intent.USER_AMOUNT_RE.finditer(text)]
    return [(m, value) for m, value in found if value in real]


def _put_amount(said: list[str], amount: Decimal) -> str:
    """Та же просьба с другой суммой; суммы в ней не было — с этой. Сумм несколько — пусто: какую менять, код не угадывает."""
    parts = [intent.normalize_money(x)[0] for x in said]
    found = [(i, m) for i, part in enumerate(parts) for m, _ in _amounts(part)]
    new = f"{amount:.2f}".replace(".", ",")
    if not found:
        return f"{', '.join(parts)}, {new} BYN" if parts else ""
    if len(found) != 1:
        return ""
    i, m = found[0]
    parts[i] = parts[i][: m.start(2)] + new + parts[i][m.end() :]
    return ", ".join(parts)


def _with_amount(said: list[str], option: Option) -> str:
    offered = intent.user_amounts(option.label)
    return _put_amount(said, offered[0]) if len(offered) == 1 else ""


def _continued(turns: list[TurnRecord], at: int, chosen: str, typed: str) -> str:
    """Набранное после «Уточню запрос», «Исправить реквизиты», «Новый платёж» — вместе с просьбой, которую оно уточняет.
    Написано новое дело целиком — только оно."""
    error: ErrorInfo = turns[at].response.error  # type: ignore[union-attr, assignment]
    if chosen == "new_payment":
        return typed if intent.allowed_drafts(typed) else texts.t("error_buttons.pay", words=typed)
    if intent.new_request(typed):
        return typed
    said = _asked(turns, at)
    asked = ", ".join(said)
    if chosen == "edit_requisites":
        amounts = intent.user_amounts(intent.normalize_money(typed, about_money=True)[0])
        if _about_amount(error) and len(amounts) == 1:
            return _put_amount(said, amounts[0]) or f"{asked}, {typed}"
        return f"{asked}, {typed}"
    query = QUERY_RE.search(error.what)
    wrong = query.group(1) if query else ""
    if wrong and wrong.lower() in asked.lower() and len(wrong) < len(asked) - 2:
        return re.sub(re.escape(wrong), lambda _: typed, asked, count=1, flags=re.IGNORECASE)
    numbers = re.findall(r"\d+", asked)
    if re.fullmatch(r"(?:№|номер)?\s*\d+", typed.strip().lower()) and len(numbers) == 1:
        new = re.sub(r"\D", "", typed)
        # «статус платежа 156» → «158»: номер документа; у поиска получателя число — УНП, а не номер
        about_document = ENTITY_OF.get(_failed_operation(turns[at])) == "document"
        return re.sub(rf"(?:№\s*)?{numbers[0]}", f"№ {new}" if about_document else new, asked, count=1)
    return f"{asked} {typed}" if asked else typed


def _about_amount(error: ErrorInfo) -> bool:
    return (error.field or "") == "amount" or texts.t("requisite_fields.amount") in error.what


def _ask_key(chosen: str, error: ErrorInfo) -> str:
    return "edit_amount" if chosen == "edit_requisites" and _about_amount(error) else chosen
