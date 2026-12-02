"""Возможности банка внутри хода: что банк умеет, чего в нём нет и что он требует от платежа.

Помощник не знает, какой перед ним банк: он спрашивает переходник (`connector.capabilities`) и действует по ответу.
Механизм один на все банки, настоящие и будущие:

1. Операция, которой банк не умеет, модели не предлагается (`without_absent`) и не исполняется, кто бы её ни позвал
   (`refused`). На прямую просьбу помощник отвечает честно: «депозитов в этом банке нет», что говорит об этом банк и
   что есть вместо (`stopped`). Документа при этом не появляется.
2. Поле, без которого банк не примет платёж, помощник заполняет сам — из слов назначения, счёта на оплату, слов
   человека или прошлого платежа этому же получателю (`FieldFiller`). Не понял — один вопрос с вариантами банка.
3. Документы называются так, как их называет банк (`wording`), и банк — своим именем (`attach`).

Сведений о возможностях нет (переходник их не описывает) — ничего не запрещается: последнее слово за банком.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи и таблицы

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.core import bank_rules, english, intent, wishes
from apps.agent.llm.base import ToolCall
from apps.agent.tools.context import Clarification, OpResult
from apps.common.agent_response import Assumption, Option, ResponseView, ViewItem
from apps.common.bank import BankError, BankErrorCode, Counterparty, DocStatus, PaymentDraftInput
from apps.common.bank_caps import BankCapabilities, BankFeature, FieldChoice, RequiredField
from apps.common.operations import RiskClass
from apps.common.settings import Settings

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run
    from apps.agent.gateway.journaled import JournaledGateway

# Какая возможность банка нужна операции. Операций, которых здесь нет, хватает в любом банке: счета, платежи, выписка.
FEATURE_OF: dict[str, str] = {
    "create_deposit_order": "deposits",
    "create_fx_order": "fx",
    "get_fx_rates": "fx",
    "get_loan_info": "credits",
    "create_loan_repayment": "credits",
    "create_credit_request": "credit_request",
    "get_overdraft": "overdraft",
    "change_overdraft": "overdraft",
    "create_salary_payment": "salary",
    "create_payment_batch": "batch",
    "create_batch_from_file": "batch",
    "schedule_payment": "schedules",
    "get_acquiring_income": "acquiring",
    "create_certificate_request": "certificates",
    "compare_cards": "cards",
    "order_card": "cards",
    "change_tariff_plan": "tariff_plans",
    "create_budget_payment": "budget",
}
# Просьба о том, чего в банке нет, на которую отвечает другая операция этого же банка: (операция, слова просьбы).
SAME_TOPIC: dict[str, tuple[str, str]] = {"create_credit_request": ("get_overdraft", r"овердрафт|оверадрафт")}
# О чём говорят слова: нужно, когда в реплике два дела и одно из них банк не умеет.
TOPICS: dict[str, str] = {
    "deposits": r"депозит|дэпази[тц]|(?<![а-я])вклад(?!ыш)",
    "fx": r"(?<![а-я])валют|доллар|даляр|(?<![а-я])евро(?![а-я])|(?<![а-я])бакс|(?<![a-z])(?:usd|eur)(?![a-z])",
    "credits": r"(?<![а-я])кредит(?!ор|ов?к)|крэды[тц]",
}
# Овердрафт к счёту: вопрос и просьба сменить лимит понятны коду целиком, модель для них не нужна.
OVERDRAFT_RE = re.compile(r"овердрафт|оверадрафт|авердрафт|аувердрафт|оввердрафт")
OVERDRAFT_ASK_RE = re.compile(
    r"(?:сколько|скока|кольки|какой|який|яки|информаци\w*|инфармацы\w*|узнать|даведацца|расскаж\w*|возможно|остал\w*|использов\w*|доступ\w*|покажи|пакажы|есть\s+ли|что\s+(?:там\s+)?(?:с|по))"
    r"[^.!?]{0,40}(?:овердрафт|оверадрафт|авердрафт)|(?:овердрафт|оверадрафт|авердрафт)\w*\s+(?:сколько|есть|остал\w*|доступ\w*)"
    r"|(?:уйти|уходить|выйти|пайсци)\s+в\s+минус"
)
OVERDRAFT_OFF_RE = re.compile(r"(?<![а-я])(?:отключ\w*|выключ\w*|убер\w*|убрать|закр(?:ой|ыть)\w*|адключ\w*)")
PAY_WORDS_RE = re.compile(
    r"(?<![а-я])(?:(?:за|о)плат\w*|перевед\w*|перевест\w*|перечисл\w*|отправ\w*|(?:за|пере|с)?кинь)"
)
# «переведи 500 на депозит», «заплати по кредиту» — глагол платежа, но речь о самом продукте банка, а не о получателе
TARGET_RE = re.compile(
    PAY_WORDS_RE.pattern
    + r"\s+(?:(?!(?:и|а|потом|затем|еще)\s)\S+\s+){0,3}?(?:(?:на|во?|под|по|за)\s+(?:(?!(?:и|а)\s)\S+\s+)?)?"
    + r"(?:(?:депозит|дэпазит|вклад|кредит|крэдыт)(?:а|у|ом|е|ы|ов|ам)?|процент(?:ы|ов|ам)?)(?![а-я-])"
)


# свой кредит: «когда платёж по кредиту», «закрыть кредит раньше срока», «у меня кредит в вашем банке» — не просьба его выдать
OWN_LOAN_RE = re.compile(
    r"(?<![а-я])(?:плат[её]ж\w*|платить|плачу|погас\w*|погаш\w*|закр\w*|досрочн\w*|график\w*|долг\w*|остал\w*|внести|взнос\w*|выплат\w*|процент\w*|плацеж\w*|плаціць|плациць|пагас\w*|"
    r"закры\w*|датэрмінов\w*)\s+(?:\S+\s+){0,6}?(?:кредит|крэдыт|займ|заем)|"
    r"(?:кредит|крэдыт|займ|заем)\w*\s+(?:\S+\s+){0,8}?(?:плат[её]ж\w*|платить|погас\w*|погаш\w*|закр\w*|досрочн\w*|раньше|график\w*|остал\w*|внести|взнос\w*|выплат\w*|плацеж\w*|пагас\w*)|"
    r"(?:у\s+меня|мой|моего|моему|моим|мае|мой)\s+(?:\S+\s+){0,2}?(?:кредит|крэдыт|займ|заем)|(?:next|loan)\s+payment|pay\s+off\s+(?:my\s+)?loan|close\s+(?:my\s+)?loan"
)


# --- подключение к ходу ----------------------------------------------------------------------------------------------
async def attach(orch: Orchestrator, gw: JournaledGateway, inner: Any, bank: str | None) -> None:
    """Узнать возможности банка и назвать его своим именем. Банк не ответил — ход идёт как обычно."""
    gw.caps = await orch.connector.capabilities(inner, bank)
    texts.use_bank_name(gw.caps.bank.name or orch.connector.display_name(bank))


def known(run: Run) -> None:
    """Овердрафт к счёту: что просит человек, коду понятно сразу. Операции есть не в каждом банке: нет — честный ответ
    даст `stopped`, есть — вызывает код. Сумму лимита берём только из слов человека."""
    low = english.low_of(run.message)
    if not (OVERDRAFT_RE.search(low) or OVERDRAFT_ASK_RE.search(low)) or PAY_WORDS_RE.search(low):
        return
    if {"change_overdraft", "create_credit_request"} <= run.allowed_drafts and "change_overdraft" in absent_ops(run):
        # «нужен овердрафт, какие условия?» там, где его подключают по заявке: условия заявки полезнее, чем «нет»
        run.allowed_drafts = {"create_credit_request"}
        run.resume_call = ToolCall(id=f"code_{run.turn}", name="create_credit_request", arguments={"kind": "overdraft"})
        return
    if "change_overdraft" in run.allowed_drafts:
        # «подними овердрафт до 5 000» — лимит счёта, а не платёж на 5 000 и не лимит карты
        run.allowed_drafts = {"change_overdraft"}
        # речь о деньгах, поэтому «четыре тысячи» — сумма, хотя слова «рублей» нет
        said = intent.user_amounts(intent.normalize_money(run.raw_message or run.message, about_money=True)[0])
        args: dict[str, Any] = {"new_limit": f"{said[0]:.2f}"} if len(said) == 1 else {}
        if not said and OVERDRAFT_OFF_RE.search(low):
            args = {"off": True}
        run.resume_call = ToolCall(id=f"code_{run.turn}", name="change_overdraft", arguments=args)
    elif OVERDRAFT_ASK_RE.search(low) and not run.allowed_drafts and run.resume_call is None:  # стоимость за срок уже считают
        run.resume_call = ToolCall(id=f"code_{run.turn}", name="get_overdraft", arguments={})
        run.code_only = True


def caps_of(run: Run) -> BankCapabilities:
    return getattr(run.gw, "caps", None) or BankCapabilities()


def bank_name(orch: Orchestrator, run: Run) -> str:
    return caps_of(run).bank.name or orch.connector.display_name(run.ident.bank or None)


def settings_for(orch: Orchestrator, run: Run) -> Settings:
    """Настройки для операции: название банка — того, в который вошёл человек."""
    name = bank_name(orch, run)
    if name == orch.settings.bank_name:
        return orch.settings
    return orch.settings.model_copy(update={"bank_name": name})


# --- чего в банке нет -------------------------------------------------------------------------------------------------
def absent_ops(run: Run) -> dict[str, BankFeature]:
    """Операции, которых этот банк не умеет: имя операции → возможность, которой нет."""
    caps = caps_of(run)
    out: dict[str, BankFeature] = {}
    for name, key in FEATURE_OF.items():
        found = caps.feature(key)
        if found is not None and not found.available:
            out[name] = found
    return out


def available(caps: BankCapabilities, name: str) -> bool:
    key = FEATURE_OF.get(name)
    return key is None or caps.has(key)


# Операции одного банка: сделаны под его устройство (несколько счетов, варианты счёта получателя) и вызываются кодом
# для него. Остальным банкам модель их не видит: там работают общие операции, и поведение там не меняется.
BANK_ONLY: dict[str, str] = {
    "tz_money": "tz", "tz_payments": "tz", "tz_forecast": "tz", "tz_payment": "tz", "tz_favorite": "tz", "tz_spending": "tz", "tz_open": "tz",
}  # fmt: skip


# Общие операции, у которых в банке из ТЗ есть своя замена: модели там предлагается замена — она знает про несколько
# счетов клиента и про варианты счёта получателя.
TZ_INSTEAD: dict[str, str] = {
    "get_balances": "tz_money", "forecast_balance": "tz_forecast", "create_payment_draft": "tz_payment",
    "repeat_payment": "tz_payment",
}  # fmt: skip


def foreign_ops(bank: str | None) -> set[str]:
    """Операции других банков — их нет в наборе этого хода."""
    return {name for name, home in BANK_ONLY.items() if home != (bank or "")}


def without_absent(run: Run, names: set[str]) -> set[str]:
    return names - set(absent_ops(run))


def bank_in(name: str) -> str:
    """«Банк Вежа» → «В Банке Вежа»; название без слова «Банк» — «В банке „…“»."""
    return f"В Банке {name[5:]}" if name.startswith("Банк ") else f"В банке «{name}»"


def _say(orch: Orchestrator, run: Run, missing: list[BankFeature]) -> None:
    """Честный ответ: чего в банке нет, что об этом говорит банк и что у него есть вместо. Текст собирает код."""
    caps = caps_of(run)
    first = missing[0]
    head = texts.t(
        "bank_caps.absent", bank_in=bank_in(bank_name(orch, run)), what=first.genitive or first.title.lower()
    )
    note = first.note if first.note and not re.search(r"\d", first.note) else ""
    offers = [f for f in (caps.feature(key) for key in first.instead) if f is not None and f.available and f.offer]
    if (run.ident.bank or "") == "tz":
        # банк из ТЗ: «Депозиты в прототипе не подключены.» — первой фразой, дальше «Вот с чем помогу:» и кнопки
        many = first.title.split()[0][-1:] in ("ы", "и")
        head = texts.t("bank_caps.absent_tz_many" if many else "bank_caps.absent_tz_one", what=first.title)
        from apps.agent.core import offtopic

        run.summary_lines = [head, texts.t("offtopic.offer")]
        run.extra_options = offtopic.buttons(run)
        run.summary_key, run.keep_template, run.keep_lines, run.absent_said = "answer", True, 2, True
        run.session.pending = None
        run.log.emit(
            "policy_check", "policy", tool="bank_capabilities", status="warning", error_code="NOT_IN_BANK",
            input={"features": [f.key for f in missing]}, result_brief=f"раздела «{first.title}» в прототипе нет",
        )  # fmt: skip
        return
    own_loan = first.key == "credits" and bool(OWN_LOAN_RE.search(english.low_of(run.message)))
    if own_loan:
        # «когда платёж по кредиту?»: сначала ответ на вопрос, потом — что здесь есть вместо
        note = texts.t("bank_caps.own_loan")
    run.summary_lines = [f"{head} {note}".strip()]
    if offers:
        line = texts.t("bank_caps.offers", items=", ".join(f.offer for f in offers))
        if first.key == "overdraft" and any(f.key == "credit_request" for f in offers):
            line = f"{line} {texts.t('bank_caps.overdraft_next')}"
        run.summary_lines.append(line)
        run.layout = ResponseView(
            items=[
                ViewItem(
                    key=f.key, title_text=f.offer[:1].upper() + f.offer[1:],
                    action_label=texts.t("bank_caps.ask"), action_text=f.ask,
                )
                for f in offers
                if f.ask
            ]
        )  # fmt: skip
    run.summary_key = "answer"
    run.keep_template = True
    run.absent_said = True
    run.session.pending = None
    run.log.emit(
        "policy_check", "policy", tool="bank_capabilities", status="warning", error_code="NOT_IN_BANK",
        input={"features": [f.key for f in missing]},
        result_brief=f"возможности «{first.title}» у банка нет: документа нет, отвечаем честно",
    )  # fmt: skip


async def stopped(orch: Orchestrator, run: Run) -> bool:
    """До модели: человек просит ровно то, чего в банке нет, — отвечает код, без модели и без документа."""
    absent = absent_ops(run)
    if not absent:
        return False
    calls = [c for c in (run.resume_call, run.direct, *(run.code_calls or [])) if c is not None]
    wanted = {c.name for c in calls} or set(run.allowed_drafts)
    drafts = {n for n in wanted if _risk(orch, n) is RiskClass.DRAFT}
    named: set[str] = set()
    if calls:
        named = {calls[0].name} & set(absent)
    elif drafts:
        named = drafts if drafts <= set(absent) else _only_wish(run, absent, drafts)
        named = named or await _about_absent(run, absent, drafts)
    elif run.expected is None:
        probe = await bank_rules._rules_pick(orch, run)
        named = {probe} & set(absent) if probe else _topic_ops(run, absent)
    if not named:
        return False
    if _same_topic(orch, run, named, absent):
        return False  # в этом банке на тот же вопрос отвечает другая операция
    _say(orch, run, [absent[n] for n in sorted(named)])
    return True


def _only_wish(run: Run, absent: dict[str, BankFeature], drafts: set[str]) -> set[str]:
    """«Положи 1 000 на депозит»: словами похоже и на платёж, но просьба одна — о том, чего в банке нет. Два дела или
    платёж с похожим словом в назначении («за депозитную ячейку») сюда не попадают: их разбирает ход как обычно."""
    low = intent.spoken(run.message)
    if len(intent.user_amounts(run.message)) > 1:
        return set()
    if PAY_WORDS_RE.search(low):
        return _topic_ops(run, absent) if TARGET_RE.search(low) else set()
    asked = wishes.wished(run.raw_message or run.message) & drafts
    return asked if asked <= set(absent) else set()


OWN_OBJECT_RE = re.compile(
    r"(?<![а-я])(?:на|с|со)\s+(?:мой\s+|наш\s+|расчетн\w*\s+|текущ\w*\s+)*(?:счет|рахунак)|(?<![а-я])(?:бабк|деньг|остат|сумм|его|ее|их|одним|досрочн)"
)


async def _about_absent(run: Run, absent: dict[str, BankFeature], drafts: set[str]) -> set[str]:
    """«Закинуть бабки на депозит», «нужен кредит, закиньте 5 000 на счёт», «хочу закрыть его досрочно одним платежом»: речь
    только о том, чего в банке нет, получатель не назван — глагол платежа тут про сам продукт."""
    if drafts - set(absent) - {"create_payment_draft", "create_own_transfer", "schedule_payment"}:
        return set()
    low = english.low_of(run.message)
    if not drafts & set(absent) and (intent.user_amounts(run.message) or intent.STRICT_PAY_RE.search(low)):
        return set()  # «ці выплачаны мой чарговы платёж па крэдыце» платежом не просят; «заплати 100 по кредиту» — просят
    topics = {key for key, rx in TOPICS.items() if re.search(rx, low)}
    if len(topics) != 1 or not any(f.key in topics for f in absent.values()) or intent.NEW_IBAN_RE.search(run.message.upper()):
        return set()
    topic = TOPICS[next(iter(topics))]
    for part in intent.clauses(low):
        pays = PAY_WORDS_RE.search(part) or re.search(r"(?<![а-я])(?:за|с|пере|под)?кин(?:у|ь)", part)
        if pays and not re.search(r"(?<![а-я])(?:на|во?|под|по)\s+(?:\S+\s+){0,2}?(?:" + topic + r")\w{0,3}(?![а-я])", part) and not OWN_OBJECT_RE.search(part):
            return set()  # «…и заплати за свет 50» — второе дело
    from apps.agent.core import payees

    try:
        if payees.mentions(run.message, await payees.book(run)):
            return set()
    except BankError:
        return set()
    return {name for name, f in absent.items() if f.key in topics}


def _topic_ops(run: Run, absent: dict[str, BankFeature]) -> set[str]:
    """«Какие есть депозиты?», «а вклады у вас есть?» — вопрос о том, чего в банке нет: операцию правила не узнали, но
    речь только об этом. Два дела в реплике сюда не попадают."""
    if intent.several_asks(run.raw_message or run.message):
        return set()
    low = english.low_of(run.message)
    topics = {key for key, rx in TOPICS.items() if re.search(rx, low)}
    return {name for name, f in absent.items() if f.key in topics}


def _same_topic(orch: Orchestrator, run: Run, named: set[str], absent: dict[str, BankFeature]) -> bool:
    for name in sorted(named):
        other, words = SAME_TOPIC.get(name, ("", ""))
        if other and other not in absent and orch.registry.get(other) is not None:
            if re.search(words, intent.spoken(run.message)):
                run.resume_call = ToolCall(id=f"code_{run.turn}", name=other, arguments={})
                run.code_only = True
                run.allowed_drafts = run.allowed_drafts - named
                return True
    return False


def refused(orch: Orchestrator, run: Run, name: str) -> bool:
    """Операция, которой в банке нет, не исполняется, кто бы её ни позвал: модель, код или внешняя программа."""
    found = absent_ops(run).get(name)
    if found is None:
        return False
    if run.drafts or run.summary_lines:
        _mention(run, [found])
    else:
        _say(orch, run, [found])
    return True


def _mention(run: Run, missing: list[BankFeature]) -> None:
    for f in missing:
        note = f" {f.note}" if f.note and not re.search(r"\d", f.note) else ""
        line = texts.t("bank_caps.also_absent", what=f.genitive or f.title.lower()) + note
        if line not in run.summary_lines:
            # второй строкой: предел длины ответа уносит последние строки под спойлер, а об этом человек просил
            run.summary_lines.insert(min(1, len(run.summary_lines)), line)
    run.keep_template = True


def finish(orch: Orchestrator, run: Run) -> None:
    """В реплике было и то, чего в банке нет («заплати … и положи 500 на депозит»): одно сделано, о другом говорим."""
    if run.refusal is not None:
        run.refusal = run.refusal.model_copy(update={"text": about(run, run.refusal.text)})
    if run.model_text:
        run.model_text = about(run, run.model_text)
    if run.refusal is not None or run.error is not None or run.clarification is not None or not run.steps:
        return
    absent = absent_ops(run)
    asked = [absent[n] for n in sorted(run.allowed_drafts) if n in absent]
    if not asked and not (run.code_only and (run.ident.bank or "") == "tz"):
        low = intent.spoken(run.message)
        by_key = {f.key: f for f in absent.values()}
        asked = [by_key[k] for k, rx in TOPICS.items() if k in by_key and re.search(rx, low)]
    said = " ".join(run.summary_lines).lower()
    unique = {f.genitive or f.title: f for f in asked}
    left = [f for f in unique.values() if (f.genitive or f.title.lower()) not in said]
    if left and (run.summary_lines or run.drafts):
        _mention(run, left)


def _risk(orch: Orchestrator, name: str) -> RiskClass | None:
    op = orch.registry.get(name)
    return op.risk if op is not None else None


def prompt_note(run: Run) -> str:
    """Подсказка модели — только когда речь о том, чего в банке нет: остальным ходам она не нужна."""
    low = intent.spoken(run.message)
    by_key = {f.key: f for f in absent_ops(run).values()}
    missing = [by_key[k].genitive or by_key[k].title for k, rx in TOPICS.items() if k in by_key and re.search(rx, low)]
    from apps.agent.core import tz_talk

    if not missing:
        return tz_talk.note(run)
    return tz_talk.note(run) + (
        f"\n\nВ этом банке нет: {'; '.join(missing)}. Операций для этого нет — не обещай и не советуй другой банк; "
        "об этом человеку скажет код. Остальное из просьбы выполняй как обычно."
    )


def about(run: Run, text: str) -> str:
    """Помощник не обещает того, чего в этом банке нет: из готового текста («курсы», «условия депозитов банка»)
    уходят слова, за которыми стоит возможность, которой у банка нет. Слова — в texts, рядом с самими текстами."""
    caps = caps_of(run)
    for key, pieces in texts.node("bank_caps.about_words").items():
        if not key.startswith("_") and not caps.has(key):
            for piece in pieces:
                text = re.sub(r"\s?" + re.escape(piece) + r"(?![а-яё])", "", text)
    return text


# --- как банк называет свои документы ---------------------------------------------------------------------------------
def wording(run: Run, text: str) -> str:
    """«черновик платёжного поручения» → «черновик платёжной инструкции», если банк называет документ так."""
    caps = caps_of(run)
    title, genitive = caps.documents.get("payment_order"), caps.documents_genitive.get("payment_order")
    if not text or not title or not genitive:
        return text
    return text.replace("платёжного поручения", genitive).replace("Платёжное поручение", title)


# --- обязательные поля платежа ----------------------------------------------------------------------------------------
class FieldNeeded(Exception):
    """Банк требует поле, которого нет ни в словах человека, ни в данных: один вопрос с вариантами банка."""

    def __init__(self, required: RequiredField, bank: str) -> None:
        self.required = required
        self.bank = bank
        super().__init__(required.field)

    def result(self, operation: str) -> OpResult:
        options = [
            Option(
                id=f"o{n}",
                label=texts.t("bank_caps.field.option", code=c.code, title=c.title),
                payload={self.required.field: c.code},
            )
            for n, c in enumerate(self.required.choices, start=1)
        ]
        question = texts.t("bank_caps.field.question", field=_lower(self.required.title))
        return OpResult(
            status="clarification",
            brief=question,
            clarification=Clarification(
                topic=self.required.field,
                question=question,
                reason=texts.t("bank_caps.field.why", bank=self.bank, field=_lower(self.required.title)),
                options=options,
                operation=operation,
            ),
        )


def _lower(text: str) -> str:
    return text[:1].lower() + text[1:]


# Общие слова назначения: сами по себе говорят мало, поэтому уступают точным («услуги связи» — связь, а не услуги).
WEAK = (
    "услуг",
    "работ",
    "товар",
    "материал",
    "обслуживан",
    "перевод",
    "взнос",
    "возврат",
    "помещени",
    "кабинет",
    "прочее",
    "прочие",
)


@dataclass(frozen=True)
class Choice:
    code: str
    title: str
    why: str  # откуда взято — для журнала


def pick(choices: list[FieldChoice], text: str | None) -> FieldChoice | None:
    """Вариант по словам текста: точное слово раньше общего, из равных — то, что сказано первым. Слов нет — None."""
    low = intent.spoken(text or "")
    best: tuple[int, int, FieldChoice] | None = None
    for choice in choices:
        for word in choice.words:
            m = re.search(r"(?<![а-яa-z])" + re.escape(word.lower().replace("ё", "е")), low)
            if m is None:
                continue
            rank = (1 if word in WEAK else 0, m.start())
            if best is None or rank < best[:2]:
                best = (*rank, choice)
    return best[2] if best else None


def without_name(text: str, name: str) -> str:
    """Реплика без слов названия получателя: «связь» в «Нить-Связь» — не «за связь» (круг проверяющих 2)."""
    out = intent.spoken(text or "")
    for word in re.findall(r"[а-яa-z]{3,}", intent.spoken(name)):
        out = re.sub(r"(?<![а-яa-z])" + re.escape(word[: max(3, len(word) - 1)]) + r"[а-яa-z]*", " ", out)
    return out


class FieldFiller:
    """Подставляет в платёж поля, которые требует банк. Живёт на одном ходе; операции о нём не знают: каждый вызов
    банка с платежом проходит через обёртку шлюза (`JournaledGateway`)."""

    def __init__(self, orch: Orchestrator, run: Run) -> None:
        self.orch = orch
        self.run = run
        self.known: dict[tuple[str, str], Choice] = {}
        self.payees: dict[str, Counterparty | None] = {}

    def _required(self) -> RequiredField | None:
        return next((f for f in caps_of(self.run).required_fields if f.field == "purpose_code" and f.choices), None)

    async def fill(self, name: str, draft: PaymentDraftInput, gw: JournaledGateway) -> PaymentDraftInput:
        required = self._required()
        if required is None or draft.purpose_code or draft.obligation_id:
            return draft
        payee = await self._payee(draft, gw)
        if payee is not None and payee.kind == "budget":
            return draft  # платёж в бюджет: код ставит сам банк, «Услуги и работы» к налогу не относится
        key = (draft.counterparty_id, draft.purpose)
        choice = self.known.get(key) or await self._choose(required, draft, gw)
        if choice is None:
            return draft
        self.known[key] = choice
        if name == "create_payment_draft":
            self._assume(choice)
        return draft.model_copy(update={"purpose_code": choice.code})

    def _assume(self, choice: Choice) -> None:
        text = texts.t("assumptions.purpose_code", purpose_code=choice.code, purpose_code_name=choice.title)
        if all(a.text != text for a in self.run.assumptions):
            self.run.assumptions.append(Assumption(kind="purpose_code", text=text))
        self.run.log.emit(
            "policy_check", "policy", tool="required_field", status="ok", input={"field": "purpose_code", "value": choice.code},
            result_brief=f"код назначения {choice.code} — {choice.why}",
        )  # fmt: skip

    async def _choose(self, required: RequiredField, draft: PaymentDraftInput, gw: JournaledGateway) -> Choice | None:
        said = self.run.view.resolved.get("purpose_code")
        by_code = {c.code: c for c in required.choices}
        if said in by_code:
            return Choice(said, by_code[said].title, "выбрал человек")
        found = pick(required.choices, draft.purpose)
        if found is not None and not self._only_invoice_words(draft.purpose):
            return Choice(found.code, found.title, "по словам назначения")
        if draft.invoice_id and (by_invoice := pick(required.choices, await self._invoice_text(draft, gw))):
            return Choice(by_invoice.code, by_invoice.title, "по счёту на оплату")
        if found is not None:
            return Choice(found.code, found.title, "по словам назначения")
        if "purpose" in self.run.fix:
            return None  # назначение сменили: ни прежние слова, ни прошлый платёж к нему не относятся — спросит банк
        mine = [m for m in (self.run.view.human_messages or [])[-2:] if m] or [self.run.message]
        payee = await self._payee(draft, gw)
        for message in reversed(mine):
            if by_words := pick(required.choices, without_name(message, payee.name if payee is not None else "")):
                return Choice(by_words.code, by_words.title, "по словам человека")
        last = await self._last_code(draft.counterparty_id, gw)
        if last in by_code:
            return Choice(last, by_code[last].title, "как в прошлом платеже этому получателю")
        return None

    @staticmethod
    def _only_invoice_words(purpose: str) -> bool:
        """«Оплата по счёту № 1184 от 18.11.2026» — о сути платежа ни слова."""
        rest = re.sub(r"оплат\w*|сч[её]т\w*|по|от|№|без|ндс|в т\. ч\.|[\d.,%/№-]+", " ", purpose.lower())
        return not re.search(r"[а-я]{4,}", rest)

    @staticmethod
    async def _invoice_text(draft: PaymentDraftInput, gw: JournaledGateway) -> str:
        try:
            rows = await gw.list_invoices("incoming", counterparty_id=draft.counterparty_id)
        except BankError:
            return ""
        return next((i.description for i in rows if i.id == draft.invoice_id), "")

    async def _payee(self, draft: PaymentDraftInput, gw: JournaledGateway) -> Counterparty | None:
        if draft.counterparty_id not in self.payees:
            try:
                self.payees[draft.counterparty_id] = await gw.get_counterparty(draft.counterparty_id)
            except BankError:
                self.payees[draft.counterparty_id] = None
        return self.payees[draft.counterparty_id]

    @staticmethod
    async def _last_code(counterparty_id: str, gw: JournaledGateway) -> str | None:
        try:
            docs = await gw.list_documents(limit=200)
        except BankError:
            return None
        mine = [
            d for d in docs
            if d.fields is not None and d.fields.counterparty_id == counterparty_id and d.fields.purpose_code
            and d.status in (DocStatus.EXECUTED, DocStatus.ACCEPTED, DocStatus.SIGNED)
        ]  # fmt: skip
        return max(mine, key=lambda d: d.created_at).fields.purpose_code if mine else None  # type: ignore[union-attr]

    def needed(self, err: BankError) -> FieldNeeded | None:
        """Банк отказал: не хватает обязательного поля. Вопрос задаёт код, варианты — из данных банка."""
        required = self._required()
        if required is None or err.code is not BankErrorCode.INVALID_REQUISITES or err.field != required.field:
            return None
        return FieldNeeded(required, bank_name(self.orch, self.run))
