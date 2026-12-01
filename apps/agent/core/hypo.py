"""«А если …»: вопрос о том, что получится, отвечает расчёт чтением, а не документ (проверяющий с браузером, п. 36 и 40).

«Если все мои баксы продать, сколько выйдет» — курс банка на остаток валютного счёта; «сколько рублей надо, чтобы купить 100
евро» — то же по курсу продажи, и без счёта в евро; «сколько дадут на депозит, если положу 1000 на 3 месяца» — доход по
предложениям банка; «сколько платить в месяц, если взять 5000» — платёж по кредиту; «сколько выйдет, если закрыть кредит» —
сумма полного погашения на сегодня; «сколько спишется, если заплатить Ковалёву 500» — сумма и комиссия. Сумму и получателя
называет человек, считает код.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from decimal import Decimal
from typing import TYPE_CHECKING

from apps.agent import texts
from apps.agent.core import bank_caps, intent, payees, purposes, undo
from apps.agent.llm.base import ToolCall
from apps.agent.tools.money.common import mlabel
from apps.agent.tools.money.reads import asks_closing
from apps.common.bank import BankError

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Run

IF_RE = re.compile(r"(?<![а-я])(?:если|кали(?!\s+ласка)|кабы|а\s+вот\s+(?:прода|полож|возьм|заплач))")
HOW_MUCH_RE = re.compile(r"(?<![а-я])(?:сколько|скока|скок|кольки|какой|какая|что|чё|че|на\s+сколько)(?![а-я])")
DOLLAR_RE = re.compile(r"(?<![а-яa-z])(?:бакс\w*|доллар\w*|доляр\w*|далар\w*|даляр\w*|usd|\$)")
EURO_RE = re.compile(r"(?<![а-яa-z])(?:евро|еур\w*|eur|€)")
SELL_RE = re.compile(r"(?<![а-я])(?:прода\w*|сда(?:ть|м|ю)|обмен\w*|поменя\w*|перевест\w*\s+в\s+рубл|прада\w*)")
BUY_RE = re.compile(r"(?<![а-я])(?:куп(?:ить|лю|им)|покупк\w*|купиць)")
ALL_RE = re.compile(r"(?<![а-я])(?:все(?:\s+мои|\s+наши)?|всю|весь|усе)(?![а-я])")
DEPOSIT_RE = re.compile(r"(?<![а-я])(?:депозит\w*|вклад\w*|дэпазит\w*|полож(?:у|ить|им)|размест\w*|пакладу)")
CREDIT_RE = re.compile(r"(?<![а-я])(?:кредит\w*|займ\w*|заем\w*|крэдыт\w*|взять|возьму|возьмем)(?![а-я])")
MONTHLY_RE = re.compile(r"(?<![а-я])(?:плат[ией]\w*|платеж\w*|выплачива\w*|отдава\w*|погаша\w*)")
PAY_RE = re.compile(r"(?<![а-я])(?:за|о|у)?плат(?:ить|ил\w*|ю|им)|(?<![а-я])заплачу|(?<![а-я])(?:перев(?:ести|еду|едем)|отправ(?:ить|лю)|перечисл(?:ить|ю)|скинуть|скину)(?![а-я])")
ORDER_RE = re.compile(r"(?<![а-я])(?:подготовь|оформи|сделай|создай|положи|заплати|переведи|продай|купи|открой)(?:те)?(?![а-я])")
RUB_TO_FX_RE = re.compile(r"(?<![а-я])(?:рубл|руб(?![а-я])|белк)\w*\s+(?:\S+\s+){0,3}?(?:на|в)\s+(?:доллар|даляр|далар|бакс|евро|еура|валют|usd|eur)")
FULL_LOAN_RE = re.compile(r"(?<![а-я])(?:погас\w*|закр\w*|досрочн\w*)")
LOAN_RE = re.compile(r"(?<![а-я])(?:кредит\w*|займ\w*|заем\w*|крэдыт\w*)")
# «скока рублей надо чтоб купить 100 евро», «во сколько обойдутся 200 долларов»: расчёт покупки
NEED_RE = re.compile(
    r"(?<![а-я])(?:сколько|скока|скок|скольки|кольки)(?![а-я])(?:\s+\S+){0,4}?\s+(?:надо|нужно|понадоб\w*|потребу\w*|трэба|потратить|отдать)(?![а-я])"
    r"|(?<![а-я])во\s+сколько\s+(?:\S+\s+){0,3}?(?:обойд|встан|выйд|стан)\w*"
)
# «а че так много», «почему столько» сразу после ответа о кредите
WHY_MUCH_RE = re.compile(
    r"^(?:[а-я]{1,7}[\s,!]+){0,3}?(?:чего|че|чо|что|почему|с\s+чего|отчего|откуда|чаму|за\s+что|из\s+чего)(?:\s+(?:это|оно|вдруг|там))?\s+"
    r"(?:(?:столько|стока|стольки)|(?:так|такая|такой)\s+(?:много|дорого|дофига|большая|большой|сумма|набежало|выходит|получилось|получается|насчитали))(?:\s+[а-я]{1,12}){0,2}[?!.\s]*$"
    r"|^(?:(?:а|ну|и|ого|блин)[\s,!]+)?(?:чего\s+|что\s+|че\s+)?так\s+(?:много|дорого)[?!.\s]*$"
)


def currency_of(low: str) -> str | None:
    return "USD" if DOLLAR_RE.search(low) else "EUR" if EURO_RE.search(low) else None


def _loan_why(run: Run, low: str) -> str:
    """О чём спрашивают «а че так много»: о сумме закрытия или о ближайшем платеже. Не о кредите — пусто."""
    last = run.session.turns[-1].response if run.session.turns else None
    if last is None or run.session.last_read_op != "get_loan_info" or last.error is not None or not WHY_MUCH_RE.search(low):
        return ""
    if not any(s.operation == "get_loan_info" for s in last.steps):
        return ""
    return "why_closing" if any(f.label == mlabel("full_amount") for f in last.facts) else "why_payment"


async def _currency_balance(run: Run, code: str) -> Decimal | None:
    total = Decimal("0")
    for acc in await run.gw.list_accounts():
        if acc.currency.value == code and acc.kind != "deposit":
            total += (await run.gw.get_balance(acc.id)).available
    return total or None


def opened(run: Run) -> set[str]:
    """Какие документы открывает реплика: код этого слоя работает раньше, чем `run.allowed_drafts` заполнен."""
    return run.allowed_drafts or intent.allowed_drafts(run.message)


async def answer(run: Run, low: str) -> bool:
    """Расчёт по вопросу «а если»: True — операция чтения выбрана кодом. Прямая просьба рядом — обычный путь."""
    if why := _loan_why(run, low):
        run.allowed_drafts = set()
        run.resume_call = ToolCall(id=f"code_{run.turn}", name="get_loan_info", arguments={"about": why})
        run.code_only = True
        run.log.emit("verification", "system", result_brief="«почему так много» после ответа о кредите: состав суммы")
        return True
    fee = intent.fee_question(low)
    offer = bool(OFFER_ASK_RE.search(low)) and bool(DEPOSIT_TALK_RE.search(low))
    if offer and "create_deposit_order" in bank_caps.absent_ops(run):
        return False  # депозитов в этом банке нет: честный ответ со словами, что вместо них, даст `bank_caps.stopped`
    maybe = bool(IF_RE.search(low)) and bool(HOW_MUCH_RE.search(low)) and not intent.HYPO_DO_RE.search(low)
    if await _holds(run, low):
        return True
    asks = intent.about_payment(low)
    if asks is not None and opened(run) - intent.FEE_CLOSED:
        asks = None  # «если после платежа останется меньше 500, предупреди» — правило, а не расчёт
    if asks == "paid" and await _paid_before(run):
        return True
    hypo = fee or offer or maybe or asks in ("enough", "worth") or bool(intent.HYPO_RE.search(low))
    hypo = hypo or bool(NEED_RE.search(low) and currency_of(low)) or (bool(LOAN_RE.search(low)) and asks_closing(low))
    if not hypo or ORDER_RE.search(low) or run.view.attachment is not None or run.resume_call is not None:
        return False
    amounts = list(dict.fromkeys(a for a in intent.user_amounts(run.message) if a > 0))
    if len(amounts) > 1 or run.view.unsure_amount is not None:
        return False
    try:
        args = await _args(run, low, amounts[0] if amounts else None, fee=fee or asks is not None, offer=offer)
    except BankError:
        return False
    if args is None:
        return False
    name, arguments = args
    if (draft := _draft(name, arguments)) is not None:
        if draft[0] == "create_payment_draft" and (said := purposes.from_words([run.message], "")):
            draft[1]["purpose"] = texts.t("purpose_templates.from_words", words=said)  # «…за учёт» — и за что, «подготовь» помнит
        run.session.last_hypo = (run.turn, *draft)
    run.allowed_drafts = set()
    run.resume_call = ToolCall(id=f"code_{run.turn}", name=name, arguments=arguments)
    run.code_only = True
    run.log.emit("verification", "system", result_brief="вопрос «а если»: расчёт чтением, документа нет")
    return True


HOLDS_RE = re.compile(
    r"(?<![а-я])(?:сколько|скока|скок|кольки)\s+(?:[^\s.!?]+\s+){0,4}?(?:доллар|баксов|далар|долярау|евро|еура|валют)\w*[^.!?]{0,50}?(?:в|на|у)\s+(?:белорусск\w+\s+)?(?:рубл|руб(?![а-я])|byn)"
    r"|(?<![а-я])(?:мои|мае|моих)\s+(?:доллар|бакс|далар|евро|еура)\w*\s+(?:в|на|у)\s+(?:рубл|руб(?![а-я])|byn)"
)


async def _holds(run: Run, low: str) -> bool:
    """«Сколько у меня долларов и сколько это в рублях»: остаток валютного счёта по курсу, по которому банк её покупает."""
    code = "USD" if DOLLAR_RE.search(low) else "EUR" if EURO_RE.search(low) else None
    if code is None or run.resume_call is not None or intent.user_amounts(run.message) or not HOLDS_RE.search(low):
        return False
    if not re.search(r"(?<![а-я])(?:у\s+меня|у\s+мяне|мои|моих|мае|есть|лежит|на\s+сч[её]т)", low):
        return False  # «сколько стоит доллар в рублях» — вопрос о курсе, а не об остатке
    try:
        amount = await _currency_balance(run, code)
    except BankError:
        return False
    if not amount:
        return False
    run.allowed_drafts = set()
    run.resume_call = ToolCall(id=f"code_{run.turn}", name="get_fx_rates", arguments={"currency": code, "amount": f"{amount:.2f}", "side": "sell"})
    run.code_only = True
    run.log.emit("verification", "system", result_brief="остаток валюты в рублях: расчёт чтением, документа нет")
    return True


async def _paid_before(run: Run) -> bool:
    """«Я уже заплатил Бондарю 300?» — смотрим выписку, а не готовим платёж и не спрашиваем «за что»."""
    if run.view.attachment is not None or run.resume_call is not None or intent.several_asks(run.raw_message or run.message):
        return False
    try:
        found = {c.id: c for m in payees.mentions(run.message, await payees.book(run)) for c in m.cps}
    except BankError:
        return False
    if len(found) != 1:
        return False
    args: dict = {"query": next(iter(found.values())).name, "direction": "debit", "order": "latest"}  # ответ — дата и сумма, а не «операций: 3»
    amounts = list(dict.fromkeys(a for a in intent.user_amounts(run.message) if a > 0))
    if len(amounts) == 1:
        args["amount"] = f"{amounts[0]:.2f}"
    run.allowed_drafts = set()
    run.resume_call = ToolCall(id=f"code_{run.turn}", name="search_transactions", arguments=args)
    run.code_only = True
    run.log.emit("verification", "system", result_brief="вопрос «уже заплатил?»: выписка, документа нет")
    return True


DO_IT_RE = re.compile(
    r"^(?:(?:да|ну|ок|окей|хорошо|отлично|ладно|давай(?:те)?|тогда|супер)[\s,.!]+){0,3}(?:давай(?:те)?|подготовь(?:те)?|оформи(?:те)?|оформляй(?:те)?|сделай(?:те)?|подай(?:те)?|"
    r"создай(?:те)?|заплати(?:те)?|переведи(?:те)?|продай(?:те)?|купи(?:те)?|положи(?:те)?|открой(?:те)?|падрыхтуй\w*|аформи\w*)"
    r"(?:\s+(?:это|его|ее|заявку|платеж|депозит|вклад|обмен|конвертацию|документ|так|пожалуйста)){0,3}[\s.!]*$"
)


def _draft(name: str, args: dict) -> tuple[str, dict] | None:
    """Какой документ готовить, если человек скажет «подготовь»: та же сумма, тот же получатель."""
    if "topic" in args:
        return None  # ответили тарифом: ни суммы, ни получателя в расчёте не было
    if name == "get_fx_rates":
        return "create_fx_order", {"currency": args["currency"], "side": args["side"], "amount": args["amount"]}
    if name == "get_loan_info":
        return "create_loan_repayment", {"mode": "full"}
    if args["about"] == "deposit":
        return "create_deposit_order", {"amount": args["amount"], "term": args["term"]}
    if args["about"] == "credit":
        return "create_credit_request", {"kind": "credit", "submit": True}
    return "create_payment_draft", {"counterparty_id": args["counterparty_id"], "amount": args["amount"]}


def do_it(run: Run, low: str) -> bool:
    """«Подготовь заявку» сразу после расчёта: документ по его сумме. Слова с новой суммой — обычный путь."""
    last = run.session.last_hypo
    if last is None or run.turn - last[0] != 1 or not DO_IT_RE.match(low) or intent.user_amounts(run.message):
        return False
    _, name, args = last
    run.session.last_hypo = None
    run.allowed_drafts = {name}
    run.code_calls = [ToolCall(id=f"code_{run.turn}", name=name, arguments=dict(args))]
    run.log.emit("verification", "system", result_brief="«подготовь» после расчёта: документ по его сумме готовит код")
    return True


OTHER_BANK_RE = re.compile(r"(?<![а-я])(?:друг(?:о[йи]|ом|ого|им|ие)|чуж(?:о[йи]|ом|ого|им)|инш(?:ы|ага|ым))\s+банк")


# «что можете предложить», «якія ў вас умовы», «что посоветуете» — вопрос об условиях
OFFER_ASK_RE = re.compile(
    r"(?<![а-я])(?:что|чем|что-нибудь|што|какие|какой|какое|якия|яки|якое)\s+(?:[^\s.!?]+\s+){0,4}?(?:предлож\w*|предлага\w*|прапан\w*|посовет\w*|порекоменд\w*|параи\w*|услови\w*|умов\w*|вариант\w*|варыянт\w*)"
    r"|(?<![а-я])(?:предлож(?:и|ите)|прапануй(?:це)?|посовету(?:й|йте))(?![а-я])"
)
DEPOSIT_TALK_RE = re.compile(r"(?<![а-я])(?:депозит\w*|вклад(?!ыш)\w*|дэпазит\w*|под\s*процент\w*|пад\s*працэнт\w*)")


async def _args(run: Run, low: str, amount: Decimal | None, *, fee: bool = False, offer: bool = False) -> tuple[str, dict] | None:
    code = currency_of(low)
    need = bool(NEED_RE.search(low))
    if code is not None and (SELL_RE.search(low) or BUY_RE.search(low) or need):
        side = "buy" if (BUY_RE.search(low) or need) and not SELL_RE.search(low) else "sell"
        from apps.agent.core import expected

        side = expected.fx_side(low) or side  # «поменять рубли на доллары» — покупка, «евро в рубли» — продажа
        if RUB_TO_FX_RE.search(low):
            side = "buy"
        if amount is None and side == "sell" and (ALL_RE.search(low) or re.search(r"(?<![а-я])(?:мои|мае|остаток)", low)):
            amount = await _currency_balance(run, code)
        return ("get_fx_rates", {"currency": code, "amount": f"{amount:.2f}", "side": side}) if amount else None
    if LOAN_RE.search(low) and asks_closing(low):
        return "get_loan_info", {"about": "closing"}
    if amount is None or FULL_LOAN_RE.search(low):
        return None
    said = {"amount": f"{amount:.2f}", "term": (run.raw_message or run.message)[:200]}
    if (offer or DEPOSIT_RE.search(low)) and not re.search(r"(?<![а-я])кредит", low):
        return "get_tariffs_and_limits", {"about": "deposit", **said}
    if CREDIT_RE.search(low) and (MONTHLY_RE.search(low) or re.search(r"(?<![а-я])(?:кредит|крэдыт)", low)):
        return "get_tariffs_and_limits", {"about": "credit", **said}
    if fee and OTHER_BANK_RE.search(low):
        # «…ковалёву в другой банк, сколько вы берёте за такой перевод» — тариф другого банка, а не расчёт по справочнику
        return "get_tariffs_and_limits", {"topic": texts.t("plain.fee_other_bank"), "include_limits": False}
    if PAY_RE.search(low) or fee:
        found = {c.id: c for m in payees.mentions(run.message, await payees.book(run)) for c in m.cps}
        if not found and (pay := PAY_RE.search(low)) is not None:
            # «если я заплачу пчёлке 100»: по словарю имён «Пчёлка-Учёт» не видна, её найдёт банк — по словам сразу после глагола
            for word in undo.payee_words(low[pay.end() :]):
                found = {f.counterparty.id: f.counterparty for f in await run.gw.search_counterparties(word) if f.score >= 0.85}
                if found:
                    break
        if len(found) == 1:
            return "get_tariffs_and_limits", {"about": "payment", "amount": said["amount"], "counterparty_id": next(iter(found))}
    return None
