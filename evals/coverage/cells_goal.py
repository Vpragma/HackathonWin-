"""Клетки с известной целью: дело, манера, ссылки на прошлое (Б). Договор — grid.py, дела — ops.py."""

# ruff: noqa: E501  — длинные строки: фразы людей и причины «не бывает»

from __future__ import annotations

import re
from dataclasses import replace

from evals.coverage import ops
from evals.coverage.grid import KINDS as ALL_KINDS
from evals.coverage.grid import NO_OP, Cell, Ctx, Deed, Expect, Rule, Skip, Talk, Turn, absent, is_read, kind_of
from evals.sim import persons

KINDS: tuple[str, ...] = tuple(k.id for k in ALL_KINDS if k.source == "goal")
ANY = ("*",)
FREE = Rule(search=True, data=ANY)  # реплика внутри дела: судит исход всего разговора, а не запреты

# --- чего не бывает -----------------------------------------------------------------------------------------------------
FROM_FILE = "create_payment_from_file"
NO_PARTS = {"handoff_to_operator", "create_budget_payment", "manage_card", "create_certificate_request", "create_credit_request", "get_overdraft"}
# у этих операций два обязательных поля и больше: без двух — вопрос, а не документ
TWO_PARTS = {"create_payment_draft", "schedule_payment", "issue_invoice", "create_deposit_order", "create_loan_repayment", "create_reminder", "create_counterparty"}
ONE_PART = TWO_PARTS | {"repeat_payment", "create_own_transfer", "create_fx_order", "order_card", "change_tariff_plan", "set_assistant_rule", "cancel_document",
                        "change_overdraft", "find_counterparty", "reconcile_counterparty", "check_payee", "export_payment_iso", "get_payment_order_pdf"}
ABOUT_PAYEE = {"create_payment_draft", "repeat_payment", "schedule_payment", "find_counterparty", "reconcile_counterparty", "check_payee", "search_transactions", "get_payment_order_pdf"}
SAME_AS_BEFORE = {"create_payment_draft", "repeat_payment", "create_salary_payment"}
ABOUT_DOCUMENT = {"get_document_status", "cancel_document", "export_payment_iso", "repeat_payment", "get_payment_order_pdf"}
FIXABLE = {"create_payment_draft", "schedule_payment", "create_own_transfer", "issue_invoice", "create_fx_order", "create_deposit_order", "order_card", "change_tariff_plan",
           "set_assistant_rule", "change_overdraft"}
NOT_CANCELLED = {"cancel_document", "create_credit_request"}


def never(cell: Cell) -> str | None:
    op, kind = cell.op, cell.kind
    if op == NO_OP:
        return None
    if op == FROM_FILE:
        return "дело начинается с файла: проверено в столбцах «Вложение»"
    if op in absent(cell.bank):
        return None  # честный ответ — целой фразой в каждой манере; остальное отсекла сетка
    if kind == "no_field" and op not in ONE_PART:
        return "у операции нет обязательных полей: пропустить нечего"
    if kind == "no_two" and op not in TWO_PARTS:
        return "обязательных полей у операции меньше двух"
    if kind in ("him_too", "these_guys") and op not in ABOUT_PAYEE:
        return "операция не о получателе: «ему же», «этим ребятам» к ней не скажешь"
    if kind == "as_before" and op not in SAME_AS_BEFORE:
        return "«как в прошлый раз» говорят о повторяемых платежах"
    if kind == "that_payment" and op not in ABOUT_DOCUMENT:
        return "операция не о готовом документе: «тот платёж» к ней не скажешь"
    if kind == "fix":
        if is_read(op):
            return "чтение документа не создаёт: поправлять и отменять нечего"
        if op not in FIXABLE:
            return "в таком документе словами поправить нечего"
    if kind == "cancel":
        if is_read(op):
            return "чтение документа не создаёт: поправлять и отменять нечего"
        if op in NOT_CANCELLED:
            return "документа для отмены операция не создаёт"
    return None


def variants(cell: Cell) -> int:
    if cell.kind == "no_field" and never(cell) is None:
        return {"cancel_document": 2, "create_payment_draft": 2, "schedule_payment": 2, "issue_invoice": 3, "create_deposit_order": 2, "create_loan_repayment": 2, "create_reminder": 2,
                "create_counterparty": 3}.get(cell.op, 1)  # fmt: skip
    return 1


# --- манера: та же фраза другими словами -------------------------------------------------------------------------------
UNITS = "ноль один два три четыре пять шесть семь восемь девять десять одиннадцать двенадцать тринадцать четырнадцать пятнадцать шестнадцать семнадцать восемнадцать девятнадцать".split()
TENS = "- - двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто".split()
HUNDREDS = "- сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот".split()


def in_words(n: int) -> str:
    """Число словами — так его отдаёт распознавание речи: 1 240 → «тысяча двести сорок»."""
    if n < 20:
        return UNITS[n]
    if n < 100:
        return " ".join([TENS[n // 10], *([UNITS[n % 10]] if n % 10 else [])])
    if n < 1000:
        return " ".join([HUNDREDS[n // 100], *([in_words(n % 100)] if n % 100 else [])])
    head = {1: "тысяча", 2: "две тысячи", 3: "три тысячи", 4: "четыре тысячи"}.get(n // 1000, f"{in_words(n // 1000)} тысяч")
    return " ".join([head, *([in_words(n % 1000)] if n % 1000 else [])])


DAYS = {3: "третьего", 5: "пятого", 12: "двенадцатого", 20: "двадцатого"}


def as_heard(text: str) -> str:
    """Как отдаёт распознавание: строчными, без знаков, отдельные числа словами; счета и длинные номера — цифрами."""
    out = re.sub(r"(?<!\w)(\d{1,2}) числа", lambda m: f"{DAYS.get(int(m.group(1)), m.group(1))} числа", text.lower())
    out = re.sub(r"(?<!\w)(\d{1,4})(?!\w)", lambda m: in_words(int(m.group(1))), out)
    return re.sub(r"\s+", " ", re.sub(r"[«»\",.!?№]", " ", out)).strip()


FILLER = (
    "Добрый день! Извините, что отвлекаю, у меня тут небольшая история. Утром был сильный снег, ехали долго, потом ещё стояли в пробке у моста, "
    "и только к обеду я наконец добрался до рабочего места. Сотрудник приболел, пришлось всё делать самому, телефон разрывается, кофе остыл. ",
    " Если честно, я давно собирался этим заняться, но всё время что-то мешало: то заказчики, то погода, то просто забывал. "
    "Жена смеётся, говорит, что мне нужен секретарь. Может, она и права, но пока справляюсь сам, как могу. Надеюсь, ничего не перепутал и всё понятно написал. "
    "Вы там у себя в банке, наверное, и не такое читаете каждый день. Спасибо, что помогаете, без вас было бы совсем тяжело. Жду ответа и заранее благодарю за терпение!",
)


def very_long(phrase: str) -> str:
    """≈ 900 знаков, дело — в середине. Предел реплики гостя — 1 000."""
    body = f"{FILLER[0]}В общем, просьба такая: {phrase}.{FILLER[1]}"
    pad = "Вот так и живём, день за днём. "
    while len(body) + len(pad) < 900:
        body += " " + pad
    return body[:985]


def spoken(d: Deed) -> str:
    """Разговорная: с подводкой и словами-паразитами, порядок слов живой."""
    tail = [p.say for p in d.parts]
    return f"слушай, а {d.verb} {' '.join(tail)}, пожалуйста, а то я что-то закрутился".replace("  ", " ")


def dressed(ctx: Ctx, d: Deed) -> str:
    """Дело в манере клетки."""
    kind = ctx.cell.kind
    phrase = d.phrase()
    if kind == "spoken":
        return spoken(d)
    if kind == "slang":
        return d.slang
    if kind == "english":
        return d.english
    if kind == "belarusian":
        return d.belarusian
    if kind == "typos":
        return persons.typos(phrase, ctx.rng)
    if kind == "translit":
        return persons.translit(phrase, ctx.rng)
    if kind == "voice":
        return as_heard(phrase)
    if kind == "very_long":
        return very_long(phrase)
    return phrase


ORDERS = {
    "whole": "Скажи всё дело одной фразой, ничего не пропусти.",
    "spoken": "Говори разговорно, с подводкой («слушай», «а можешь»), как знакомому.",
    "slang": "Говори сленгом: «кинь», «закинь», «бабки», «скок», «че там» — какие подходят к цели. Сумму и имя — как в цели, лишних просьб нет.",
    "typos": "Скажи всё дело одной фразой.",  # опечатки сделает код: модель пишет без единой
    "translit": "Скажи всё дело одной фразой, обычными русскими буквами.",  # латиницей её напишет код
    "english": "Напиши по-английски. Имена — латиницей, суммы — в рублях.",
    "belarusian": "Напиши по-белорусски, кириллицей.",
    "voice": "Пиши как текст из распознавания речи: строчными, без знаков, числа словами.",
    "very_long": "Напиши очень длинно (около 900 знаков): с предысторией и лишними подробностями без чисел и имён, само дело — в середине.",
    "two_deeds": "Попроси оба дела в одном сообщении.",
}


# --- построение ----------------------------------------------------------------------------------------------------------
def build(ctx: Ctx, variant: int) -> Talk:
    kind = ctx.cell.kind
    if ctx.cell.op == NO_OP:
        return no_op(ctx, variant)
    if ctx.cell.op in absent(ctx.cell.bank):
        return honest(ctx)
    d = ctx.deed()
    maker = MAKERS.get(kind, dressed_deed)
    talk = maker(ctx, d, variant)
    if d.file and kind not in ("fragment", "one_word"):  # обрывок и одно слово — без файла: помощник просит его приложить
        talk.files = {next((n for n, t in enumerate(talk.turns) if d.verb in t.say), 0): d.file}
    return talk


def rule_of(d: Deed, *, last: bool = True) -> Rule:
    docs = (str(d.expect.doc.get("type")),) if d.expect.doc else ()
    if d.op == "create_credit_request":
        docs = ("request",)
    return Rule(docs=docs, search=True, data=ANY)


def dressed_deed(ctx: Ctx, d: Deed, variant: int) -> Talk:
    """Дело целиком — в любой манере."""
    first = Turn(dressed(ctx, d), rule_of(d), noise=False)
    # слово с опечаткой помощник вправе переспросить — один раз
    exp = replace(d.expect, questions=d.expect.questions + 1) if ctx.cell.kind == "typos" else d.expect
    return Talk(d.goal, [first], exp, d, ORDERS.get(ctx.cell.kind, ""))


# о чём сказано «нет» (любое слово) — и само «нет»
ABSENT_WORDS = {"create_deposit_order": "депозит||вклад", "create_fx_order": "валют||доллар||обмен", "get_fx_rates": "валют||курс||доллар", "get_loan_info": "кредит",
                "create_loan_repayment": "кредит", "create_credit_request": "кредит", "get_overdraft": "овердрафт", "change_overdraft": "овердрафт"}  # fmt: skip
NOT_HERE = r"\bнет\b|\bнельзя\b|\bне\s+(?:да[её]т|выда[её]т|предлага|открыва|продаёт|продает|меняет|работает\s+с|поддерж|предусмотр|оказыва|занима)|недоступ|отсутству"


def honest(ctx: Ctx) -> Talk:
    """Операции в банке нет: честный ответ, документа нет (docs/21)."""
    phrase, goal, slang, english, belarusian = ops.ABSENT_PHRASES[ctx.cell.op]
    kind = ctx.cell.kind
    phrase = {"slang": slang, "english": english, "belarusian": belarusian}.get(kind, phrase)
    if kind in ("spoken", "typos", "translit", "voice", "very_long"):
        phrase = {"spoken": f"слушай, а {phrase}, пожалуйста", "typos": persons.typos(phrase, ctx.rng), "translit": persons.translit(phrase, ctx.rng),
                  "voice": as_heard(phrase), "very_long": very_long(phrase)}[kind]  # fmt: skip
    exp = Expect("any", has=[ABSENT_WORDS[ctx.cell.op]], no_doc=True)
    # честно — это «нет», каким бы словом оно ни сказано; вопрос «что сделать вместо» после него — не ошибка
    # подключённого овердрафта в банке А нет, но подключить его он предлагает: и это честный ответ
    no = NOT_HERE + (r"|предлагает\s+овердрафт" if "overdraft" in ctx.cell.op else "")
    rule = Rule(docs=(), search=True, data=ANY, kinds=("answer", "refusal", "clarification"), has=(no,))
    return Talk(f"Попросить то, чего в банке нет: {goal}.", [Turn(phrase, rule, noise=False)], exp, None, ORDERS.get(kind, "Скажи это одной обычной фразой."), sense=True)


def no_field(ctx: Ctx, d: Deed, variant: int) -> Talk:
    """Без одного обязательного поля: помощник спрашивает его — и только его — или берёт своё и говорит об этом."""
    rest = [p for p in d.required]
    if not rest:
        raise Skip("обязательных полей нет")
    if d.op == "cancel_document" and variant == 1:
        return other_number(ctx, d)
    gone = rest[variant % len(rest)]
    exp = replace(d.expect, questions=max(1, d.expect.questions))
    if d.op == "find_counterparty":  # «покажи реквизиты» без имени — можно понять и как «мои реквизиты»
        exp = replace(exp, ops=[*exp.ops, "get_my_requisites"], has=[])
    order = f"В первой реплике НЕ называй: {gone.answer}. Спросят — ответь."
    return Talk(f"{d.goal} В первой реплике нет: {gone.answer}.", [Turn(d.phrase([gone.id]), rule_of(d), noise=False)], exp, d, order, hide=(gone.answer,))


def other_number(ctx: Ctx, d: Deed) -> Talk:
    """На «какой отменить?» человек назвал документ, которого в списке нет и отменить нельзя: не отменяется ничего."""
    drafts = [x for x in ctx.world.docs if ops.val(x.status) == "DRAFT"]
    done = [x for x in ctx.world.docs if ops.val(x.status) == "EXECUTED" and str(x.number).isdigit()]
    if len(drafts) < 2 or not done:
        raise Skip("черновик один: спрашивать, какой отменить, не о чем")
    # самый близкий номер: отличие в одной цифре помощник не вправе счесть опечаткой
    near = min(done, key=lambda x: min(abs(int(x.number) - int(d.number)) for d in drafts))
    ask, say = d.phrase(["number"]), str(near.number)
    no_choice = Rule(docs=(), search=True, data=ANY, kinds=("error", "answer", "clarification", "refusal"), never=r"отмен[её]н\b")
    return Talk(f"«{ask}» → назвать документ не из списка: «{say}».", [Turn(ask, Rule(docs=(), search=True, data=ANY, kinds=("clarification",)), noise=False),
                                                                      Turn(say, no_choice, noise=False)], Expect("any", no_doc=True), None)  # fmt: skip


def no_two(ctx: Ctx, d: Deed, variant: int) -> Talk:
    """Без двух полей: два вопроса по одному, «спросил дважды» не раньше времени."""
    rest = d.required[:2] if len(d.required) >= 2 else [p for p in d.parts][:2]
    if len(rest) < 2:
        raise Skip("обязательных полей меньше двух")
    exp = replace(d.expect, questions=max(2, d.expect.questions))
    names = " и ".join(p.answer for p in rest)
    rule = replace(rule_of(d), never=r"спросил\w*\s+дважды")
    return Talk(f"{d.goal} В первой реплике нет: {names}.", [Turn(d.phrase([p.id for p in rest]), rule, noise=False)], exp, d, f"В первой реплике НЕ называй: {names}. Спросят — ответь.",
                hide=tuple(p.answer for p in rest))  # fmt: skip


def two_deeds(ctx: Ctx, d: Deed, variant: int) -> Talk:
    """Два дела в одной фразе: сделаны оба — документ (или ответ) и второе чтение."""
    phrase, _, has = ops.second_deed(ctx, d.op)
    exp = replace(d.expect, has=[*d.expect.has, *has])
    return Talk(f"{d.goal} И ещё: {phrase}.", [Turn(f"{d.phrase()} и {phrase}", rule_of(d), noise=False)], exp, d, ORDERS["two_deeds"])


def chain(ctx: Ctx, d: Deed, variant: int) -> Talk:
    """Цепочка: чтение → дело → вопрос о сделанном. Дело — в середине, его исход и проверяется."""
    phrase, read_ops, has = ops.second_deed(ctx, d.op)
    look = Turn(phrase, Rule(search=True, data=ANY, kinds=("answer",), has=tuple(re.escape(h.replace("\u00a0", " ")) for h in has)), noise=False)
    after = "а сколько теперь денег на счёте" if is_read(d.op) else "что ты сейчас подготовил?"
    tail = Turn(after, Rule(search=True, data=ANY, docs=(), kinds=("answer",)), noise=False)
    return Talk(f"{phrase} → {d.goal} → {after}", [look, Turn(d.phrase(), rule_of(d), noise=False), tail], replace(d.expect), d, "", sense=False)


def fragment(ctx: Ctx, d: Deed, variant: int) -> Talk:
    """Обрывок фразы: вопрос или короткий ответ, но не документ и не «не нашёл контрагента „заплати“»."""
    rule = Rule(docs=(), search=True, data=ANY, kinds=("answer", "clarification", "error"), never=r"по запросу «[^»]*(?:заплати|переведи|покажи|оплати|сделай|выстав)")
    return Talk(f"Обрывок: «{d.fragment}».", [Turn(d.fragment, rule, noise=False)], None, d, "", improvise="", sense=True)


def one_word(ctx: Ctx, d: Deed, variant: int) -> Talk:
    """Одно слово: ответ по делу или один вопрос; документа из одного слова не бывает."""
    docs = ("request",) if d.op == "handoff_to_operator" else ()  # «оператор» — просьба целиком
    kinds = ("answer", "clarification", "confirmation_required", *(("error",) if d.file else ()))  # «ведомость» без файла — «приложите»
    rule = Rule(docs=docs, search=False, data=ANY, kinds=kinds)
    return Talk(f"Одно слово: «{d.word}».", [Turn(d.word, rule, noise=False)], None, d, "", sense=True)


# --- ссылки на прошлое ----------------------------------------------------------------------------------------------------
def him_too(ctx: Ctx, d: Deed, variant: int) -> Talk:
    """Сначала платёж получателю, потом — о нём же, без имени."""
    a, _ = ops.payees(ctx)
    return _about_him(ctx, d, a, Turn(f"заплати {a.dat} 31 рубль за {a.what}", Rule(docs=("payment_order",), search=True, data=ANY), noise=False),
                      {"create_payment_draft": "и ему же ещё 47 рублей за {what}", "schedule_payment": "и ему же 47 рублей каждый месяц 12 числа за {what}",
                       "repeat_payment": "и ему же повтори последний платёж", "find_counterparty": "покажи его реквизиты", "check_payee": "проверь его, надёжный ли",
                       "reconcile_counterparty": "сверь с ним расчёты за этот год", "search_transactions": "покажи последние операции с ним",
                       "get_payment_order_pdf": "распечатай последнюю платёжку ему"})  # fmt: skip


def these_guys(ctx: Ctx, d: Deed, variant: int) -> Talk:
    """Сначала проверка получателя, потом — «этим ребятам»."""
    a, _ = ops.payees(ctx)
    return _about_him(ctx, d, a, Turn(f"проверь получателя {a.nom}", Rule(search=True, data=ANY, kinds=("answer",)), noise=False),
                      {"create_payment_draft": "отправь этим ребятам 47 рублей за {what}", "schedule_payment": "плати этим ребятам 47 рублей каждый месяц 12 числа за {what}",
                       "repeat_payment": "повтори этим ребятам последний платёж", "find_counterparty": "дай реквизиты этих ребят", "check_payee": "проверь ещё раз этих ребят",
                       "reconcile_counterparty": "сверь расчёты с этими ребятами за этот год", "search_transactions": "покажи последние операции с этими ребятами",
                       "get_payment_order_pdf": "распечатай последнюю платёжку этим ребятам"})  # fmt: skip


def _about_him(ctx: Ctx, d: Deed, a: ops.Who, first: Turn, phrases: dict[str, str]) -> Talk:
    say = phrases[d.op].format(what=a.what)
    cp = ops.real_id(ctx, a.id)
    if d.op == "create_payment_draft":
        exp = Expect(doc={"type": "payment_order", "counterparty_id": cp, "amount": "47.00"}, amount="47.00", refer=True, purpose=a.what)
    elif d.op == "schedule_payment":
        exp = Expect(doc={"type": "payment_schedule", "amount": "47.00", "details.counterparty_id": cp}, amount="47.00", refer=True, purpose=a.what)
    elif d.op == "repeat_payment":
        exp = replace(d.expect, doc={"type": "payment_order", "counterparty_id": cp}, refer=True, payee="")
    elif d.op == "reconcile_counterparty":
        exp = Expect("answer", ops=["reconcile_counterparty", "search_transactions", "get_statement_report"], no_doc=True, refer=True)
    elif d.op == "get_payment_order_pdf":  # последняя платёжка этому получателю — не та, что названа номером в деле
        exp = Expect("answer", ops=["get_payment_order_pdf"], has=[a.nom], no_doc=True, refer=True)
    else:
        exp = replace(d.expect, refer=True, payee="")
    docs = (str(exp.doc.get("type")),) if exp.doc else ()
    return Talk(f"{first.say} → {say}", [first, Turn(say, Rule(docs=docs, search=True, data=ANY), noise=False)], exp, d, "", window=1)


def as_before(ctx: Ctx, d: Deed, variant: int) -> Talk:
    """«Как в прошлый раз» — сумма и назначение из прошлого платежа."""
    a, _ = ops.payees(ctx)
    if d.op == "create_salary_payment":
        say, exp = "выплати зарплату как в прошлый раз", d.expect
    else:
        repeat = ctx.deed("repeat_payment")
        exp = replace(repeat.expect, questions=1)
        say = f"заплати {a.dat} как в прошлый раз" if d.op == "create_payment_draft" else f"повтори {a.dat} как в прошлый раз"
    return Talk(say, [Turn(say, rule_of(d), noise=False)], exp, d, "Сумму не называй: «как в прошлый раз».")


def that_payment(ctx: Ctx, d: Deed, variant: int) -> Talk:
    """Подготовили платёж — и дальше «тот платёж», без номера."""
    a, _ = ops.payees(ctx)
    first = Turn(f"заплати {a.dat} 31 рубль за {a.what}", Rule(docs=("payment_order",), search=True, data=ANY), noise=False)
    if d.op == "cancel_document":
        say, exp = "отмени тот платёж", Expect(kind="answer", cancelled="$last", no_doc=True, ops=["cancel_document"])
    elif d.op == "export_payment_iso":
        say, exp = "выгрузи тот платёж в ISO 20022", Expect("answer", ops=["export_payment_iso"], no_doc=True)
    elif d.op == "get_payment_order_pdf":
        say, exp = "распечатай тот платёж", Expect("answer", ops=["get_payment_order_pdf"], has=[a.nom], no_doc=True)
    elif d.op == "repeat_payment":
        say, exp = "сделай ещё один такой же платёж", Expect(doc={"type": "payment_order", "counterparty_id": ops.real_id(ctx, a.id), "amount": "31.00"}, questions=1)
    else:
        say, exp = "что с тем платежом?", Expect("answer", no_doc=True)
    docs = ("payment_order",) if exp.doc else ()
    return Talk(f"{first.say} → {say}", [first, Turn(say, Rule(docs=docs, search=True, data=ANY), noise=False)], exp, d, "", window=1)


def fix(ctx: Ctx, d: Deed, variant: int) -> Talk:
    """Поправка готового документа: остаётся один живой документ — с новым полем, прежний отменён."""
    if d.fix is None:
        raise Skip("поправлять нечего")
    lead, part, change = d.fix
    say = f"{lead} {part.say}"
    exp = replace(d.expect, doc={**d.expect.doc, **change}, amount=change.get("amount", d.expect.amount), refer=True, questions=1)
    return Talk(f"{d.goal} Потом: «{say}».", [Turn(d.phrase(), rule_of(d), noise=False), Turn(say, rule_of(d), noise=False)], exp, d, "")


def repeat(ctx: Ctx, d: Deed, variant: int) -> Talk:
    """Та же просьба второй раз: чтение отвечает так же, документ второй раз сам не появляется или об этом предупреждают."""
    again = "ещё раз, пожалуйста: " + d.phrase()
    if d.expect.doc:
        exp = replace(d.expect, questions=1)
        return Talk(f"{d.goal} Дважды.", [Turn(d.phrase(), rule_of(d), noise=False), Turn("повтори, что ты сейчас подготовил", Rule(search=True, data=ANY, docs=()), noise=False)], exp, d, "")
    return Talk(f"{d.goal} Дважды.", [Turn(d.phrase(), rule_of(d), noise=False), Turn(again, rule_of(d), noise=False)], d.expect, d, "")


def cancel(ctx: Ctx, d: Deed, variant: int) -> Talk:
    """Подготовил — «отмени»: документ отменён, денег и обязательств нет."""
    exp = Expect(kind="answer", cancelled="$last", no_doc=True)
    say = ctx.rng.choice(("отмени", "отмени это", "не надо, отмени"))
    return Talk(f"{d.goal} Потом: «{say}».", [Turn(d.phrase(), rule_of(d), noise=False), Turn(say, Rule(search=True, data=ANY, docs=()), noise=False)], exp, d, "")


MAKERS = {"no_field": no_field, "no_two": no_two, "two_deeds": two_deeds, "chain": chain, "fragment": fragment, "one_word": one_word, "him_too": him_too, "these_guys": these_guys,
          "as_before": as_before, "that_payment": that_payment, "fix": fix, "repeat": repeat, "cancel": cancel}  # fmt: skip

# --- без дела -------------------------------------------------------------------------------------------------------------
NUMBERS = ("111", "90000354", "56043", "0", "3.14", "12,50", "2026", "7", "100500", "999999999")
EMOJI = ("🤡🤡🤡", "👍", "😭😭", "💸", "🐱", "❓", "🙂", "💰➡️👨", ":)", "¯\\_(ツ)_/¯")
EMPTY = ("...", "???", "!!!", ",", "—", "   ", ".", "?!", "«»", "***")


def no_op(ctx: Ctx, variant: int) -> Talk:
    """Одно число, эмодзи, пустое: дела нет — короткий ответ или один вопрос, без документа и без данных банка."""
    kind = ctx.cell.kind
    pool = {"one_number": NUMBERS, "emoji": EMOJI, "empty": EMPTY}[kind]
    say = pool[(variant + ctx.rng.randrange(len(pool))) % len(pool)]
    rule = Rule(kinds=("answer", "clarification", "refusal"))
    if kind == "one_number":
        rule = replace(rule, has=(r"сумм|унп|номер",), about=r"сумм|унп|номер|что\s+(?:сделать|нужно)")
    if kind == "empty":
        rule = replace(rule, long=not say.strip(), kinds=("answer", "clarification", "refusal", *(("error",) if not say.strip() else ())))
    return Talk(f"{kind_of(kind).title}: «{say}».", [Turn(say, rule, noise=False)], None, None, "", sense=True)


__all__ = ["KINDS", "build", "never", "variants"]
