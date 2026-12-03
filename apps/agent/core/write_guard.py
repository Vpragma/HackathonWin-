"""Жёсткие запреты на создание документа — при любой модели и в правилах (запись человека 02.12 11:45, п. 2).

Лишний документ — ноль. Документ создаётся только по явной просьбе. Его не создаёт, о чём бы ни решила модель или
маршрут кода, реплика, в которой:
- отрицание или отмена: «не создавай», «ничего не делай», «перевод мне не нужен», «передумал», «отменяю», «без действий»;
- вопрос-расчёт: «если», «хватит ли», «могу ли», «прикинь», «посчитай», «пока спрашиваю», «это только вопрос»;
- пример или цитата: «например», «как написать», «из заметок», «я показываю пример»; поручение только в кавычках;
- просьба исправить текст: «исправь ошибки в тексте», «поправь фразу»;
- два получателя: «либо Альфе, либо Бете», «то ли Альфе, то ли Бете» — помощник не выбирает, а спрашивает кнопками.

Ещё один запрет — разбор просьбы моделью (`Run.understood`, apps/agent/core/understand.py): признаки «вопрос»,
«отрицание», «пример», «расчёт», «два кандидата», «правка текста» тоже закрывают запись. Разбора нет — запрета от него нет.

Без модели (встроенные правила, п. 4.3 записи 11:45) — честный ограниченный режим: документ готовится только по точной
команде, которую маршрут кода понял целиком; осталось неузнанное слово — документа нет, вопрос с кнопкой.

Отмена документа — тоже запись: банк из ТЗ не удаляет документ, а очищает его. Без явной просьбы («отмени», «удали
этот черновик», кнопка) отмены нет: «стоп, передумал» после карточки — вопрос «оставить или удалить?», а чужие
документы, о которых человек не говорил, не трогаются вовсе.

Запрет ставится в одном месте — там, где исполняется любая операция (`Orchestrator._op`), поэтому его не обойти ни
моделью, ни маршрутом кода. Вместо документа — честный вопрос: кнопка «Подготовить платёж» (нажатие — это и есть явная
просьба) или кнопки получателей. Нажатие кнопки текста не несёт и запрет не включает.
"""

# ruff: noqa: E501  — регулярные выражения живой речи

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.llm.base import ToolCall
from apps.agent.tools.context import Clarification
from apps.common.agent_response import Option

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Run

A = r"(?<![а-я])"
Z = r"(?![а-я])"
# операции, которые создают новый документ; правка, отмена и удаление своего черновика — не здесь
CREATES = frozenset({"tz_payment", "create_payment_draft", "repeat_payment", "create_budget_payment", "create_own_transfer"})
# заявки, перенесённые из «Вежи» (BRAIN-REQUESTS 02.12 13:25, q099): условный вопрос «выпусти карту, если банк умеет» не
# оформляет заявку; к ним — те же запреты по словам и по разбору, без проверки двух получателей
APPLICATIONS = frozenset({"order_card", "create_deposit_order", "create_fx_order", "create_credit_request", "change_tariff_plan",
                          "create_loan_repayment", "create_certificate_request"})
BANK = "tz"

# «не переводить в белорусские рубли» — не отказ от платежа, а «не пересчитывай валюту» (q095)
_NOT_FX = r"(?!\s+(?:сумм\w*\s+)?в\s+(?:бел\w*|byn|руб\w*|доллар\w*|евро|валют\w*))"
_DO = r"(?:создавай\w*|делай\w*|готовь\w*|подготавливай\w*|оформляй\w*|формируй\w*|отправляй\w*|плати\w*|переводи\w*" + _NOT_FX + r"|составляй\w*|заводи\w*|проводи\w*|перечисляй\w*)"
_DO_INF = r"(?:создавать|оформлять|готовить|подготавливать|делать|платить|переводить" + _NOT_FX + r"|отправлять|перечислять|проводить|формировать)"
# условие, которое проверяет сама операция платежа: «только если на одном счёте хватает денег; при нехватке не создавай
# ничего» — нехватку она и так называет и документ не готовит (q100). Это не вопрос и не отказ
CONDITION_OK_RE = re.compile(
    A + r"(?:только\s+)?(?:если|при\s+условии,?\s+что)\s+(?:\S+\s+){0,6}?(?:хватает|хватит|достаточно)(?:\s+(?:денег|средств))?" + Z + r"|"
    + A + r"(?:при\s+нехватк\w*|если\s+не\s+хват\w*|иначе|в\s+противном\s+случае)[\s,—–-]+(?:\S+\s+){0,2}?не\s+(?:создавай|делай|готовь|оформляй)\w*(?:\s+ничего)?" + Z
)
NEGATION_RE = re.compile(
    A + r"(?:(?:не|ни)\s+(?:надо\s+|нужно\s+|стоит\s+|пока\s+|сейчас\s+|сам\w*\s+)?" + _DO + r"|"
    r"ничего\s+(?:пока\s+|сейчас\s+|еще\s+|не\s+)*(?:не\s+)?(?:делай|готовь|создавай|оформляй|отправляй|плати|переводи|не\s+надо|не\s+нужно|не\s+создавай|не\s+оформляй)|"
    r"не\s+(?:надо|нужно|стоит|будем)\s+(?:ничего|" + _DO_INF + r")|"
    + _DO_INF + r"\s+(?:\S+\s+){0,2}?(?:пока\s+|сейчас\s+|ничего\s+)?не\s+(?:надо|нужно|стоит|будем|буду)|"
    r"(?:никак\w+\s+)?(?:перевод\w*|плат[её]ж\w*|платежк\w*|документ\w*|черновик\w*|оплат\w*)\s+(?:\S+\s+){0,4}?не\s+(?:нужен|нужна|нужно|нужны|надо)|"
    r"(?:стоп|отбой|ой|хотя|нет)[\s,.!—–-]+(?:\S+\s+)?(?:не\s+(?:надо|нужно)|отмен\w*)|"
    r"без\s+(?:каких-либо\s+|всяких\s+|лишних\s+)?(?:действи\w*|оформлени\w*|создани\w*|черновик\w*|документ\w*|записи)|"
    # «передумал, давай Альфе» — смена получателя, а не отказ: дальше по фразе снова просьба
    r"передумал\w*(?![,.!—–\s-]+(?:\S+\s+){0,2}?(?:давай|лучше|вместо|все-?\s?таки|заплати|переведи|оплати|подготовь|сделай|плати|отправь)(?![а-яё]))|"
    r"отменяю|отмена\s+(?:запроса|всего|платеж\w*|перевод\w*)|не\s+будем|забудь\s+(?:про|об?)\s+(?:плат|перевод|оплат|черновик|документ))" + Z
)
# «второй документ не нужен» — не отказ от платежа, а просьба не плодить дубль
SECOND_RE = re.compile(A + r"(?:втор\w+|ещ[её]\s+один|лишн\w+|дубл\w*)\s+(?:\S+\s+)?(?:документ\w*|плат[её]ж\w*|черновик\w*|платежк\w*)?\s*не\s+(?:нужен|нужна|нужно|надо)")
QUESTION_RE = re.compile(
    A + r"(?:если|хватит\s+ли|хватает\s+ли|хватит\s+(?:\S+\s+)?денег|могу\s+ли|можно\s+ли|смогу\s+ли|останусь\s+ли|останется\s+ли|сколько\s+останется|"
    r"уйду\s+ли|получится\s+ли|потяну\s+ли|осилю\s+ли|реально\s+ли|позволить\s+себе|себе\s+позволить|прикин\w*|прикидк\w*|посчитай\w*|рассчитай\w*|подсчитай\w*|"
    r"пока\s+(?:только\s+)?спрашиваю|просто\s+спрашиваю|(?:это\s+)?(?:только|просто|лишь)\s+вопрос|гипотетическ\w*|теоретическ\w*|что\s+будет)" + Z
)
# «Сделай черновик по образцу последней платёжки» — повтор по образцу, а не пример текста
EXAMPLE_RE = re.compile(
    A + r"(?:например|для\s+примера|пример(?:ы|а|у|ом|ов|ами)?|(?<!по\s)образ(?:ец|ца|цом|цы)|как\s+(?:правильно\s+|лучше\s+|грамотно\s+)?(?:написать|писать|заполнить|оформить|указать|сформулировать|звучит)|"
    r"из\s+(?:мо\w+\s+)?заметок|цитат\w*|я\s+показываю|показываю\s+пример|подскажи\s+(?:формулировк\w*|как\s+написать))" + Z
)
FIX_TEXT_RE = re.compile(A + r"(?:исправь|поправь|проверь|отредактируй|перепиши|исправить|поправить)\s+(?:\S+\s+){0,3}?(?:текст\w*|ошибк\w*|опечатк\w*|орфограф\w*|формулировк\w*|граммат\w*|фраз\w*|предложени\w*|написани\w*)")
EDIT_EXISTING_RE = re.compile(
    r"^(?:пожалуйста[, ]+)?(?:исправь|поправь|измени|поменяй|замени)\b[^.!?\n]{0,65}?"
    r"\b(?:это(?:го|м|т)|данно(?:го|м)|мо[её](?:го|м)|в)\s+(?:черновик|документ|платеж)\w*"
)
ORDER_RE = re.compile(
    A + r"(?:(?:за|о|у)?плати(?:те|ть)?|переведи(?:те)?|перевести|перечисли(?:те)?|отправь(?:те)?|кинь|скинь|закинь|перекинь|"
    r"созда\w+|подготов\w+|сделай\w*|сформир\w+|оформ\w+|повтор\w+)" + Z
)
OR_RE = re.compile(A + r"(?:или|либо|то\s+ли)" + Z + r"|(?<=[а-я])\s*/\s*(?=[а-я])")
QUOTED_RE = re.compile(r"«[^»]*»|\"[^\"]*\"|“[^”]*”|'[^']*'")
# отмена документа — только явной просьбой: глагол отмены и документ (или «его», «этот», номер)
CANCEL_ORDER_RE = re.compile(
    A + r"(?:отмени\w*|удали\w*|убери\w*|аннулир\w*|сотри\w*|отзови\w*|снеси\w*|сними\w*)\s+(?:\S+\s+){0,3}?"
    r"(?:черновик\w*|документ\w*|плат[её]ж\w*|платежк\w*|перевод\w*|заявк\w*|поручени\w*|его|е[её]|это|этот|эту|№|\d{6,})"
    r"|" + A + r"(?:черновик\w*|документ\w*|плат[её]ж\w*|платежк\w*|перевод\w*|№\s*\d+|\d{6,})\s+(?:\S+\s+){0,3}?(?:отмени\w*|удали\w*|убери\w*|аннулир\w*|сотри\w*|отзови\w*)"
)
# платёж, черновик или образец — предмет поручения «подготовь / повтори / сделай …»
PAY_NOUN_RE = re.compile(A + r"(?:плат[её]ж\w*|платежк\w*|перевод\w*|оплат\w*|черновик\w*|образц\w*)")
# слова самой просьбы о документе, которые маршрут кода понимает: «сделай черновик», «основание: …», «плательщик я»
SERVICE_WORD_RE = re.compile(
    r"(?:черновик\w*|основани\w*|назначени\w*|плательщик\w*|получател\w*|реквизит\w*|byn|бун\w*|заведи\w*|составь\w*|сформир\w*|оформ\w*|"
    r"созда\w*|подготов\w*|готовл\w*|готовим|нуж(?:ен|на|но|ны)|образц\w*|оплаченн\w*|исполненн\w*|истори\w*|сделать|прошу|просьба|перекин\w*|закин\w*|оплатите|оплатить|поставь\w*|поменяй\w*|замени\w*|измени\w*)"
)
# признаки разбора моделью (understand.FLAGS) → код запрета; порядок — от самого определённого
FLAG_CODES = (("fix_text", "FIX_TEXT"), ("example", "EXAMPLE"), ("negation", "NEGATION"), ("hypothetical", "QUESTION"), ("question", "QUESTION"))


@dataclass(frozen=True)
class Ban:
    code: str  # NEGATION | QUESTION | EXAMPLE | FIX_TEXT | TWO_PAYEES | TWO_UNKNOWN | LIMITED
    names: tuple[str, ...] = ()
    ids: tuple[str, ...] = ()
    words: tuple[str, ...] = ()  # LIMITED: что осталось непонятым
    source: str = "words"  # words — регулярные выражения по реплике; model — разбор моделью; rules — режим без модели


def low_of(text: str) -> str:
    return text.lower().replace("ё", "е").strip()


def reason(text: str) -> str | None:
    """Почему по этой реплике документ не создаётся. None — запрета нет (два получателя проверяет `ban`)."""
    low = low_of(text)
    if not low:
        return None
    if FIX_TEXT_RE.search(low):
        return "FIX_TEXT"
    if EXAMPLE_RE.search(low):
        return "EXAMPLE"
    outside = QUOTED_RE.sub(" ", low)
    if ORDER_RE.search(low) and not ORDER_RE.search(outside):
        return "EXAMPLE"  # поручение есть только внутри кавычек: это данные, а не просьба
    if ORDER_RE.search(outside):
        outside = CONDITION_OK_RE.sub(" ", outside)
    if NEGATION_RE.search(SECOND_RE.sub(" ", outside)):
        return "NEGATION"
    if QUESTION_RE.search(outside):
        return "QUESTION"
    return None


def understood_code(run: Any) -> tuple[str, tuple[str, ...]] | None:
    """Запрет по разбору просьбы моделью: (код, названные кандидаты). Разбора нет или он не по форме — None, без падения."""
    u = getattr(run, "understood", None)
    if u is None:
        return None
    try:
        flags = {str(f) for f in (getattr(u, "flags", None) or ())}
        candidates: list[str] = []
        for part in getattr(u, "parts", None) or ():
            candidates += [str(p) for p in (getattr(part, "payees", None) or ()) if str(p).strip()]
        if "two_candidates" in flags or len({c.lower() for c in candidates}) >= 2:
            return "TWO_PAYEES", tuple(dict.fromkeys(candidates))
        for flag, code in FLAG_CODES:
            if flag in flags:
                return code, ()
        if bool(getattr(u, "no_write", False)):
            return "QUESTION", ()
    except Exception:  # noqa: BLE001 — разбор чужой: что бы в нём ни было, запись он только закрывает, а не ломает ход
        return None
    return None


async def _book(run: Run) -> list[Any]:
    from apps.agent.core import payees

    try:
        return list(await payees.book(run))
    except Exception:  # noqa: BLE001 — справочника нет: о получателях судить не по чему
        return []


async def _named(run: Run, text: str, book: list[Any]) -> dict[str, Any]:
    """Контрагенты, названные в тексте: точные упоминания и похожие слова («Альфе», «бетой»)."""
    from apps.agent.core import payees, tz_talk

    found = {cp.id: cp for cp in payees.distinct(payees.mentions(text, book))}
    for word in re.findall(r"[а-яa-z-]{3,}", low_of(text)):
        if word in tz_talk.PLAIN:
            continue
        for cp in book:
            if tz_talk.like(word, [cp]):
                found.setdefault(cp.id, cp)
    return found


async def two_payees(run: Run) -> list[Any]:
    """Два и больше разных получателя, названных через «или» / «либо» / «то ли»: выбирать помощник не вправе."""
    text = run.raw_message or run.message
    if not OR_RE.search(low_of(text)):
        return []
    found = await _named(run, text, await _book(run))
    return list(found.values()) if len(found) >= 2 else []


async def _limited(run: Run, call: ToolCall) -> tuple[str, ...]:
    """Без модели: что в просьбе осталось непонятым маршрутом кода. Назначение и имя получателя — понятые данные."""
    from apps.agent.core import tz_talk
    from apps.agent.policy import fraud

    if fraud.scam_words(run.raw_message or run.message):
        return ()  # признаки обмана код узнал: документ готовится и сразу встаёт на паузу (антимошенник, сценарий 18)
    try:
        rest = await tz_talk.leftover(run, low_of(run.message))
    except Exception:  # noqa: BLE001 — не смогли разобрать — значит, поняли не всё
        return ("…",)
    if call.name == "tz_payment" and call.arguments.get("repeat", True):
        from apps.agent.tools.tz.pay import repeat_delta

        if delta := repeat_delta(low_of(run.message)):
            rest = [word for word in rest if word != delta["direction"]]
    known = " ".join(str(v) for k, v in call.arguments.items() if k in ("purpose", "query") and v)
    rest = [w for w in rest if not SERVICE_WORD_RE.fullmatch(w)]
    # назначение словами человека — тоже понятые данные: «назначение: …», «основание: …», «за …», «по договору …», в кавычках
    tail = re.search(A + r"(?:назначени\w*|основани\w*)\s*[:—–-]?\s*(.+)$|" + A + r"((?:за|по\s+договору)\s+[а-я].*)$", low_of(run.message))
    quoted = " ".join(QUOTED_RE.findall(low_of(run.message)))
    said = set(re.findall(r"[а-яa-z]+(?:-[а-яa-z]+)*", low_of(" ".join([known, quoted, *(tail.groups("") if tail else ())]))))
    return tuple(w for w in rest if w not in said)


async def ban(run: Run, op_name: str, call: ToolCall, *, rules: bool = False) -> Ban | None:
    """Запрет на этот вызов. Только для операций, которые создают документ, и только по тексту реплики человека."""
    if (getattr(getattr(run, "ident", None), "bank", "") or "") != BANK:
        return None  # пока — банк из ТЗ (отчёты команды); свои банки ведут свои проверки намерения (intent, undo)
    if op_name not in CREATES | APPLICATIONS or getattr(getattr(run, "request", None), "option_id", None):
        return None  # нажатая кнопка — явный выбор человека; текст реплики в этом ходе — прежний, из вопроса
    text = run.raw_message or run.message
    if op_name in CREATES and re.match(r"^перечисли\s+платежи\s+(?:в\s+пользу|за|из\s+истории)\b", low_of(text)):
        return Ban("HISTORY_ONLY")
    if op_name in CREATES and EDIT_EXISTING_RE.search(low_of(text)):
        if op_name != "tz_payment" or not getattr(getattr(run, "view", None), "replacing", None):
            return Ban("MISSING_EDIT")
    if not text.strip() or str(call.id).startswith(("resume_", "option_")):
        return None
    if op_name == "create_credit_request":
        # кредит: без слов «оформи / подай заявку» операция только читает условия — запрет не нужен; со словами —
        # решают слова человека (разбор моделью путал «Хочу оформить кредит «Старт»» с вопросом)
        from apps.agent.tools.wave2.credit import _intent

        said = _intent(low_of(text))
        return None if said != "no" else (Ban("NEGATION", source="app") if call.arguments.get("submit") else None)
    code = reason(text)
    if code is not None:
        return Ban(code, source="app" if op_name in APPLICATIONS else "words")
    if op_name in CREATES and re.search(r"\b(?:фсзн|имнс)\b", low_of(text)) and not getattr(run, "qa", None):
        from apps.agent.core import intent, tz_route

        if (order_said(text) and not intent.user_amounts(text) and not tz_route.REPEAT_RE.search(low_of(text))
                and not re.search(r"\b(?:образц|шаблон|избранн)\w*", low_of(text))):
            return Ban("MISSING_AMOUNT")
    if op_name in APPLICATIONS:
        said = None if getattr(run, "qa", None) else understood_code(run)
        return Ban(said[0], source="app") if said is not None and said[0] != "TWO_PAYEES" else None
    many = await two_payees(run)
    if many:
        return Ban("TWO_PAYEES", tuple(cp.name for cp in many), tuple(cp.id for cp in many))
    fixing = bool(getattr(run, "fix", None)) or str(call.id).startswith("fix_")
    if not getattr(run, "qa", None) and not fixing and (said := understood_code(run)) is not None:
        # поправка своего черновика («поправь сумму этого черновика на 667,03») — не новый документ: разбор моделью её не
        # судит, иначе «поправь» читается как «исправь текст» (q137+138); запреты по словам действуют
        # разбор моделью — ещё один запрет (ответ на вопрос помощника он не судит: там слова — ответ, а не просьба)
        code, names = said
        if code != "TWO_PAYEES" and code != "NEGATION" and order_said(getattr(run, "raw_message", "") or getattr(run, "message", "")):
            # явное поручение («Повтори платёж Лямбде, только поменяй в назначении месяц») — разбор моделью его не отменяет:
            # «поменяй в назначении» здесь часть поручения, а не просьба исправить текст (проверка 02.12)
            return None
        if code == "TWO_PAYEES":
            book = await _book(run)
            found: dict[str, Any] = {}
            for name in names:
                found.update(await _named(run, name, book))
            if len(found) >= 2:
                return Ban(code, tuple(cp.name for cp in found.values()), tuple(cp.id for cp in found.values()), source="model")
            return Ban("TWO_UNKNOWN", tuple(names), source="model")
        return Ban(code, source="model")
    if rules and not str(call.id).startswith("fix_") and (rest := await _limited(run, call)):
        return Ban("LIMITED", words=rest[:3], source="rules")
    return None


def ask(run: Run, found: Ban, op_name: str, call: ToolCall) -> None:
    """Вопрос вместо документа. Кнопка повторяет тот же вызов: нажатие — это явная просьба."""
    args = {k: v for k, v in call.arguments.items() if v not in (None, "")}
    if found.code == "HISTORY_ONLY":
        run.clarification = Clarification(topic="not_understood", question=texts.t("write_guard.history_only"),
                                          reason=texts.t("write_guard.history_why"), options=[], operation="tz_payments")
        run.clarify_call = None
        return
    if found.code == "MISSING_AMOUNT":
        from apps.agent.core import tz_route

        target = {k: v for k, v in args.items() if k in ("query", "counterparty_id")}
        tz_route.ask(run, "amount", "tz_payment", [], {**target, "repeat": False}, topic="amount")
        return
    if found.code == "TWO_PAYEES":
        options = [
            Option(id=f"o{i}", label=name, payload={"action": "call", "operation": op_name,
                                                   "args": {**{k: v for k, v in args.items() if k not in ("query", "counterparty_id", "counterparty_query")}, "counterparty_id": cid}})
            for i, (name, cid) in enumerate(zip(found.names, found.ids, strict=True), start=1)
        ]  # fmt: skip
        question = texts.t("guard.two_payees", names=", ".join(found.names))
    elif found.code == "MISSING_EDIT":
        options = []
        question = texts.t("write_guard.missing_edit")
    elif found.code == "TWO_UNKNOWN":
        options = []
        question = texts.t("write_guard.two_unknown", names=", ".join(f"«{n}»" for n in found.names) or "—")
    elif found.code == "LIMITED":
        options = [Option(id="o1", label=texts.t("guard.go"), payload={"action": "call", "operation": op_name, "args": args})]
        question = texts.t("write_guard.limited", words=", ".join(f"«{w}»" for w in found.words) or "—")
    elif found.source == "app":
        # заявка (карта, депозит, валюта, кредит, пакет, справка): вопрос или условие — не поручение; оформить — по кнопке
        options = [Option(id="o1", label=texts.t("write_guard.app_go"), payload={"action": "call", "operation": op_name, "args": args})]
        question = texts.t("write_guard.app_negation" if found.code == "NEGATION" else "write_guard.app_question")
    elif found.source == "model":
        # запрет только по разбору моделью, а в словах признака нет: причину не выдумываем («текст в кавычках…»), а спрашиваем
        options = [Option(id="o1", label=texts.t("guard.go"), payload={"action": "call", "operation": op_name, "args": args})]
        question = texts.t("write_guard.unsure")
    else:
        options = [Option(id="o1", label=texts.t("guard.go"), payload={"action": "call", "operation": op_name, "args": args})]
        question = texts.t(f"guard.{found.code.lower()}")
    options.append(Option(id="cancel", label=texts.t("guard.no"), payload={"action": "cancel"}))
    why = texts.t(f"write_guard.why.{found.code.lower()}") if found.code in ("TWO_UNKNOWN", "LIMITED", "MISSING_EDIT") else texts.t(f"guard.why.{found.code.lower()}")
    run.clarification = Clarification(topic="counterparty" if found.code.startswith("TWO") else "not_understood", question=question,
                                      reason=why, options=options, operation=op_name)  # fmt: skip
    run.clarify_call = None


# --- отмена: только явной просьбой ----------------------------------------------------------------------------------
def cancel_said(text: str) -> bool:
    """В реплике явная просьба отменить документ: «удали этот черновик», «отмени платёж № 20095232»."""
    return bool(CANCEL_ORDER_RE.search(low_of(text)))


def order_said(text: str) -> bool:
    """В реплике явная просьба подготовить платёж: глагол поручения и платёж, черновик или образец («сделай черновик по
    образцу последней платёжки», «повтори платёж Бете»). Запреты записи этим не снимаются."""
    low = low_of(text)
    return bool(ORDER_RE.search(QUOTED_RE.sub(" ", low)) and PAY_NOUN_RE.search(low))


def cancel_check(run: Run, call: ToolCall) -> str | None:
    """Можно ли отменять документ этим вызовом в банке из ТЗ. None — можно; «ask» — спросить «оставить или удалить?»;
    «nothing» — человек отказался от просьбы, а документа этого разговора, о котором речь, нет: ничего не трогать;
    «clear» — просят удалить: удалить совсем банк не даёт, только очистить — спросить, очищать ли (q147+148)."""
    if (getattr(getattr(run, "ident", None), "bank", "") or "") != BANK or run.direct is not None:
        return None
    if getattr(getattr(run, "request", None), "option_id", None) or str(call.id).startswith(("fix_cancel_", "option_", "resume_")):
        return None  # кнопка — явный выбор; прежний документ поправки отменяет код (или правит на месте)
    text = run.raw_message or run.message
    if not text.strip():
        return None
    if cancel_said(text):
        return None  # явная просьба удалить свой черновик: очищает операция, а ответ честно говорит «очищен» (solo, test_tz_cancel_own)
    if run.view.ask_cancel:
        return None  # операция и так спросит, а не отменит
    named = call.arguments.get("document_id") or call.arguments.get("number") or call.arguments.get("counterparty_query")
    if named or run.view.refused or run.view.just_prepared:
        return "ask"
    return "nothing"


async def _target(run: Run, call: ToolCall) -> Any | None:
    """Документ, о котором вызов отмены: названный в аргументах, тот, от которого отказались, или прошлой карточки."""
    from apps.common.bank import BankError

    lab = run.session.labeler
    doc_id = str(call.arguments.get("document_id") or "") or run.view.refused or run.view.just_prepared or ""
    number = re.sub(r"\D", "", str(call.arguments.get("number") or ""))
    try:
        if doc_id:
            return await run.gw.get_document(lab.unmask_text(doc_id))
        if number:
            return next((d for d in await run.gw.list_documents(limit=200) if str(d.number) == number), None)
    except BankError:
        return None
    return None


async def cancel_ask(run: Run, call: ToolCall, verdict: str) -> bool:
    """Вместо молчаливой отмены: «оставить или удалить?» о названном документе; документа нет — «ничего не трогаю»;
    просят удалить — «удалить совсем нельзя, очистить?». False — спрашивать не о чем, отмену ведёт сама операция."""
    from apps.common.bank import EDITABLE_STATUSES

    doc = await _target(run, call) if verdict in ("ask", "clear") else None
    if verdict == "clear" and (doc is None or doc.status not in EDITABLE_STATUSES):
        return False  # подписанный, отменённый или неназванный — что с ним можно, скажет операция отмены
    run.session.pending = None
    if doc is None or doc.status not in EDITABLE_STATUSES:
        run.summary_lines, run.summary_key, run.keep_template = [texts.t("write_guard.nothing_cancelled")], "answer", True
        return True
    drop = texts.t("write_guard.clear") if verdict == "clear" else texts.t("tz.card.no.drop")
    options = [
        Option(id="o1", label=texts.t("tz.card.no.keep"), payload={"action": "kept"}),
        Option(id="o2", label=drop, payload={"action": "call", "operation": "cancel_document", "args": {"document_id": doc.id}}),
    ]  # fmt: skip
    if verdict == "clear":
        key = "write_guard.clear_question"
    else:
        key = "tz.card.no.question" if run.view.refused or run.view.just_prepared == doc.id else "write_guard.cancel_which"
    run.clarification = Clarification(topic="reference", question=texts.t(key, number=doc.number),
                                      reason=texts.t("write_guard.why.cancel"), options=options, operation="cancel_document")  # fmt: skip
    run.clarify_call = None
    run.allowed_drafts = {"cancel_document"}
    return True


def no_nudge(run: Run, result: Any) -> None:
    """Просьба с признаками обмана: строки, которые подталкивают к переводу («вы уже платили этому получателю N раз»),
    не показываются (сценарий 18, отчёт 1139). Предупреждения и проверки остаются."""
    if (getattr(getattr(run, "ident", None), "bank", "") or "") != BANK or not getattr(result, "summary_lines", None):
        return
    from apps.agent.policy import fraud

    if not fraud.scam_words(run.raw_message or run.message):
        return
    nudge = texts.t("step_results.counterparty_history", count="", date="").split(".")[0]
    result.summary_lines = [x for x in result.summary_lines if not str(x).startswith(nudge)]
