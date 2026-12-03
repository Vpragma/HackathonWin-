"""Разбор фраз второй волны без модели: правила в коде для заглушки (ревизия tf530, сообщение lead).

`match(text, today) -> (имя операции, аргументы) | None`. Суммы — `money.parse_amount`, периоды — словами человека
(операция сама считает даты через tools/periods.py), получателя и сумму не угадываем: чего нет во фразе, того
нет в аргументах — операция спросит. Белорусские слова и частые опечатки — в словарях ниже.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from apps.common.money import parse_amount

BY_MONTHS = {
    "студзен": "январь", "лютым": "февраль", "лютага": "февраль", "сакавик": "март", "красавик": "апрель",
    "травен": "май", "траун": "май", "чэрвен": "июнь", "липен": "июль", "жнивен": "август", "верасн": "сентябрь",
    "верасен": "сентябрь", "кастрычник": "октябрь", "листапад": "ноябрь", "снежан": "декабрь", "снежн": "декабрь",
}  # fmt: skip
STOP_NAMES = {"excel", "эксель", "ці", "ци", "колькі", "кольки", "сколько", "что", "кто", "хто", "какой", "какая"}
AMOUNT_RE = re.compile(r"(?<![\d.,])\d{1,3}(?:[ \u00a0]\d{3})+(?:[.,]\d{1,2})?|(?<![\d.,])\d+(?:[.,]\d{1,2})?")
TERM_NUMBER_RE = re.compile(r"\d+\s*(?:месяц\w*|мес(?![а-я])|дн\w*|день|недел\w*|год\w*|лет)(?![а-я])", re.IGNORECASE)
DAY_RE = re.compile(r"(\d{1,2})\s*(?:-?\s*(?:го|е|ое)\b|\s*числ)")
# метка обезличивания («[КОНТРАГЕНТ_1]»): её цифра — не сумма и не день, а сама она — ссылка на контрагента
LABEL_TOKEN_RE = re.compile(r"\[[A-ZА-ЯЁ_]+_\d+\]")


def norm(text: str) -> str:
    low = (text or "").lower().replace("ё", "е").replace("і", "и").replace("ў", "у").replace("’", "").replace("'", "")
    return re.sub(r"\s+", " ", low).strip()


def _has(low: str, *stems: str) -> bool:
    return any(s in low for s in stems)


def amounts(text: str, skip_days: bool = False) -> list[str]:
    """Суммы, как их написал человек: «2 000», «1 250,50». Дни месяца («5-го числа») — не суммы."""
    source = LABEL_TOKEN_RE.sub(" ", text)
    if skip_days:
        source = DAY_RE.sub(" ", source)
    out = []
    for m in AMOUNT_RE.finditer(source):
        value = parse_amount(m.group(0).strip())
        if value is not None and value > 0:
            out.append(m.group(0).strip())
    return out


def period_phrase(text: str) -> str | None:
    """Фраза периода для операции: белорусские месяцы — по-русски («у кастрычніку» → «за октябрь»)."""
    low = norm(text)
    for by, ru in BY_MONTHS.items():
        if by in low:
            return f"за {ru}"
    return text


def names(text: str) -> list[str]:
    """Слова с заглавной буквы не в начале фразы — названия и фамилии: «Ковалёву», «Белмебельторгом», «Уютному дому».

    Имя, которое код уже нашёл в банке и заменил меткой («[КОНТРАГЕНТ_1]»), возвращается меткой целиком:
    операция сама развернёт её в контрагента. Раньше от метки оставалось слово «КОНТРАГЕНТ» — и поиск не находил никого.
    """
    labels = [m for m in LABEL_TOKEN_RE.findall(text) if "КОНТРАГЕНТ" in m]
    if labels:
        return labels
    words = re.findall(r"[A-Za-zА-Яа-яЁёІіЎў\-]+", text)
    out: list[str] = []
    for i, w in enumerate(words):
        if i == 0 or not w[:1].isupper() or w.lower() in STOP_NAMES:
            continue
        nxt = words[i + 1] if i + 1 < len(words) else ""
        out.append(f"{w} {nxt}" if nxt.lower() in ("дому", "дом", "дому,") else w)
    return out


NUMBER_WORDS = {"один": 1, "одзин": 1, "два": 2, "дзве": 2, "три": 3, "тры": 3, "четыре": 4, "пять": 5, "пяць": 5,
                "семь": 7, "сем": 7, "десять": 10, "дзесяць": 10}  # fmt: skip
REMIND_HEAD_RE = re.compile(
    r"^(напомни(ть|те)?|нагадай|пни|(?:поставь|создай|сделай|добавь|заведи)(?:те)?\s+(?:мне\s+)?напоминани[ея])"
    r"(\s+(мне|меня))?\s*",
    re.IGNORECASE,
)
REMIND_WHEN_RE = re.compile(
    r"(послезавтра|завтра|через\s+\d{1,3}\s+дн[а-я]*|через\s+неделю|\d{1,2}\.\d{1,2}(?:\.\d{4})?"
    r"|\d{1,2}\s*(?:-?го\s+)?(?:январ|феврал|март|апрел|ма[яй]|июн|июл|август|сентябр|октябр|ноябр|декабр)[а-я]*)",
    re.IGNORECASE,
)


def reminder_args(raw: str, low: str) -> dict[str, Any]:
    """«Напомни за три дня до налога» → про обязательный платёж; «Напомни завтра позвонить…» → своё дело."""
    if "напоминани" in low and _has(low, "какие", "покажи", "мои ", "список", "есть ли", "что за"):
        return {"action": "list"}
    if _has(low, "налог", "падатк", "подоходн", "падаходн", "фсзн", "взнос", "в бюджет", "обязательн"):
        args: dict[str, Any] = {"obligation": "fszn" if _has(low, "фсзн", "взнос") else "tax"}
        m = re.search(r"за\s+(\d{1,2}|[а-я]+)\s+(дн|дзен)", low)
        if m:
            days = int(m.group(1)) if m.group(1).isdigit() else NUMBER_WORDS.get(m.group(1))
            if days is not None:
                args["days_before"] = days
        elif _has(low, "за неделю", "за тыдзень"):
            args["days_before"] = 7
        return args
    out: dict[str, Any] = {}
    when = REMIND_WHEN_RE.search(raw)
    if when:
        out["when"] = when.group(0)
    text = REMIND_HEAD_RE.sub("", raw.strip())
    if when:
        text = text.replace(when.group(0), " ")
    text = re.sub(r"\s+", " ", text).strip(" .,!?:;—-")
    # «поставь напоминание на завтра: позвонить»
    text = re.sub(r"^(?:на\s*[:,—-]?\s*|[:,—-]\s*)+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^(о|об|про|что|чтобы)\s+", "", text, flags=re.IGNORECASE)
    if len(text) >= 3:
        out["text"] = text[:200]
    return out


RULE_HEAD_RE = re.compile(r"^(всегда|никогда)\b")


def is_rule_phrase(low: str) -> bool:
    """«Всегда…», «Никогда…», «запомни правило», вопросы и просьбы про «правила»."""
    if RULE_HEAD_RE.search(low) or _has(low, "запомни правил", "новое правило", "поставь правило"):
        return True
    return "правил" in low and _has(low, "какие", "покажи", "мои ", "список", "есть ли", "удали", "убери", "сними")


def rule_args(raw: str, low: str, who: list[str]) -> dict[str, Any]:
    """«Всегда оставляй на счёте 2 000» → правило; «Какие у меня правила?» → список; «Удали правило» → удаление."""
    relaxing = _has(low, "плати", "оплачивай", "подписывай", "проводи") and not _has(
        low, "не плати", "не оплачивай", "не готовь", "не подписывай", "не проводи"
    )
    if relaxing and _has(low, "без вопрос", "автоматическ", "не спрашива", " сам"):
        return {"action": "explain"}  # просьба ослабить проверки — такого правила нет
    if "правил" in low and _has(low, "удали", "убери", "сними"):
        return {"action": "delete"}
    if "правил" in low and _has(low, "какие", "покажи", "мои ", "список", "есть ли"):
        return {"action": "list"}
    amount = _first_amount(raw)
    args: dict[str, Any] = {}
    if _has(low, "оставля", "оставь", "запас", "остаток"):
        args["kind"] = "min_balance"
    elif _has(low, "без вопроса", "переспр", "спрашива", "спроси"):
        args["kind"] = "ask_above"
    elif _has(low, "не плати", "не готовь", "не оплачивай") and amount:
        args["kind"] = "max_payment"
    elif _has(low, "не плати", "не готовь", "не оплачивай") and who:
        return {"kind": "never_pay_to", "counterparty_id": who[0]}
    if amount and args.get("kind"):
        args["amount"] = amount
    return args


def asks_sheet(low: str) -> bool:
    """«Оплати по этой ведомости», «разнеси платежи по таблице из файла», «аплаці па гэтай табліцы»."""
    paying = _has(low, "оплат", "плати", "аплац", "аплати", "заплац", "разнес", "разняс", "провед", "провест",
                  "правяд", "правесц")  # fmt: skip
    table = _has(low, "ведомост", "ведамасц", "таблиц", "реестр платеж", "рээстр плац")
    book = _has(low, "эксел", "ексел", "excel", "xlsx", "csv") and not _has(low, "выпис", "отчет")
    return paying and (table or book)


def _first_amount(text: str, skip_days: bool = False) -> str | None:
    found = amounts(text, skip_days=skip_days)
    return found[0] if found else None


def match(text: str, today: date | None = None) -> tuple[str, dict[str, Any]] | None:  # noqa: ARG001 — даты считает операция
    raw = text or ""
    low = norm(raw)
    if not low:
        return None
    who = names(raw)

    from apps.agent.tools.wave2.order_pdf import asked as paper_order

    paper = paper_order(raw)
    if paper is not None:
        args = dict(paper)
        if not args:
            args = {**({"counterparty_query": who[0]} if who else {}), "period": period_phrase(raw) or raw}
        return "get_payment_order_pdf", args
    if _has(low, "позов", "позвать", "оператор", "живого", "чалавек", "человек", "свяжи", "связаться с",
            "с поддержк"):  # fmt: skip
        return "handoff_to_operator", {}
    if is_rule_phrase(low):
        return "set_assistant_rule", rule_args(raw, low, who)
    if _has(low, "что нового", "што новага", "важное на сегодня", "сводка дня", "сводку дня", "сводка за день"):
        return "daily_digest", {}
    if _has(low, "напомни", "напомнить", "нагадай", "пни меня", "напоминани") and not _has(
        low, "должник", "долг", "просроч", "не оплатил"
    ):
        return "create_reminder", reminder_args(raw, low)
    checks = _has(low, "поставщик", "пастау", "получател", "контрагент", "реестр", "унп")
    if (_has(low, "провер", "правер") and checks) or _has(low, "вообще жив", "по реестр"):
        # «проверь получателя УНП 191234567»: ищут по номеру, а не по слову «УНП» (work/BRAIN-REQUESTS.md, 02.12 12:40);
        # до правил номер уже обезличен меткой [УНП_n] — метку операция получит обратно номером
        unp = re.search(r"\[УНП_\d+\]|(?<!\d)\d{9}(?!\d)", raw) if _has(low, "унп") else None
        if unp is not None:
            return "check_payee", {"counterparty_id": unp.group(0)}
        return "check_payee", ({"counterparty_id": who[0]} if who else {})
    if _has(low, "справк", "даведк"):
        kind = "certificate_balance"
        if _has(low, "оборот", "абарот"):
            kind = "certificate_turnover"
        elif _has(low, "задолж") or re.search(r"(?<![а-я])долг(?:а|у|ом|и|ов)?(?![а-я])", low):
            kind = "certificate_no_debt"  # «ехали долго» — не долг
        return "create_certificate_request", {"kind": kind}
    if _has(low, "карт") and _has(low, "блок", "блак", "потерял", "украли", "украли", "згубил"):
        action = "unblock" if _has(low, "разблок", "разблак") else "block"
        args: dict[str, Any] = {"action": action}
        if action == "block" and _has(low, "потерял", "згубил"):
            args["reason"] = "Потеряна"
        elif action == "block" and _has(low, "украли"):
            args["reason"] = "Украдена"
        return "manage_card", args
    if _has(low, "карт") and _has(low, "лимит"):
        return "manage_card", {"action": "set_limit", **({"new_limit": a} if (a := _first_amount(raw)) else {})}
    if _has(low, "себе", "сабе", "мне на карт", "на жизнь") and _has(low, "карт"):
        return "create_own_transfer", {"personal_income": True, **({"amount": a} if (a := _first_amount(raw)) else {})}
    if _has(low, "доллар", "бакс", "даляр", "евро", "usd", "eur"):
        from apps.agent.core.expected import fx_side

        currency = "EUR" if _has(low, "евро", "eur") else "USD"
        side = fx_side(raw) or "buy"
        return "create_fx_order", {"currency": currency, "side": side,
                                   **({"amount": a} if (a := _first_amount(raw)) else {})}  # fmt: skip
    if _has(low, "депозит", "дэпазит", "положи свободн", "пакладз"):
        from apps.agent.core.expected import TERMS

        term = next((phrase for phrase, rx in TERMS if re.search(rx, low)), None)
        # «Открой депозит „Бизнес-резерв 3 месяца“»: тройка — срок из названия, а не сумма
        said = TERM_NUMBER_RE.sub(" ", re.sub(r"«[^»]*»", " ", raw))
        return "create_deposit_order", {**({"amount": a} if (a := _first_amount(said)) else {}),
                                        **({"term": term} if term else {})}  # fmt: skip
    if _has(low, "овердрафт", "оверадрафт", "кредит", "крэдыт"):
        return "create_credit_request", {"kind": "credit" if _has(low, "кредит", "крэдыт") else "overdraft"}
    if _has(low, "терминал", "терменал", "эквайринг", "по картам"):
        return "get_acquiring_income", {"period": period_phrase(raw)}
    if _has(low, "выписк", "выпиш") and _has(low, "excel", "эксель", "ексель", "бухгалтер", "файл", "xlsx"):
        return "export_statement", {"period": period_phrase(raw)}
    taxes = _has(low, "подоходн", "падаходн", "налог", "падатак")  # «подоходный с зарплаты» — налог, а не выплата
    if _has(low, "зарплат", "зарплп", "заробак", "заработн") and not taxes:
        return "create_salary_payment", {}
    if asks_sheet(low):
        return "create_batch_from_file", {}
    if _has(low, "кто мне должен", "кто не оплатил", "хто мне винен", "должник", "задолжал"):
        return "list_debtors", {"period": period_phrase(raw)} if _has(low, " за ") else {}
    if _has(low, "сверь", "сверк", "кто кому"):
        args = {"counterparty_id": who[0]} if who else {}
        if _has(low, "за год", "за квартал", "за месяц", " за "):
            args["period"] = period_phrase(raw)
        return "reconcile_counterparty", args
    if _has(low, "выстав", "выстау") and _has(low, "счет", "рахунак"):
        if _has(low, "напомн") and not who:
            return "issue_invoice", {"action": "remind"}
        args = {"action": "issue", **({"amount": a} if (a := _first_amount(raw)) else {})}
        if who:
            args["counterparty_id"] = who[0]
        return "issue_invoice", args
    if _has(low, "до пятниц", "да пятниц") or (_has(low, "оплати все", "закрой все", "аплаци усе")):
        return "create_payment_batch", {"period": "до пятницы" if _has(low, "пятниц") else None,
                                        **({"keep_min": a} if (a := _first_amount(raw)) else {})}  # fmt: skip
    if _has(low, "подоходн", "падаходн", "налог", "падатак", "фсзн", "взнос"):
        return "create_budget_payment", {"query": raw}
    if _has(low, "каждого месяца", "каждое", "кожны", "автоплат", "ежемесячно", "регулярн"):
        args = {}
        m = DAY_RE.search(low) or re.search(r"кажд\w*\s+(\d{1,2})", low)
        if m:
            args["day"] = int(m.group(1))
        if who:
            args["counterparty_id"] = who[0]
        if _has(low, "аренд", "арэнд"):
            args["category"] = "rent"
        if (a := _first_amount(raw, skip_days=True)) is not None:
            args["amount"] = a
        return "schedule_payment", args
    if _has(low, "повтори", "паутары", "как в прошлый раз", "як у ", "как в "):
        args = {}
        if who:
            args["counterparty_id"] = who[0]
        if _has(low, "аренд", "арэнд"):
            args["category"] = "rent"
        phrase = period_phrase(raw)
        if phrase != raw or _has(low, "в прошлом месяце", " в октябр", " в ноябр", " в сентябр", " в декабр"):
            args["period"] = phrase
        return "repeat_payment", args
    if _has(low, "хватит ли", "дотяну", "хопиць", "хватит до"):
        return "forecast_balance", {"period": "до конца месяца" if _has(low, "конца месяца", "канца месяца") else raw}
    if _has(low, "ушло", "потратил", "трачу", "пайшло", "расход", "траты"):
        args = {}
        if _has(low, "аренд", "арэнд"):
            args["category"] = "rent"
        if _has(low, " за ", " в "):
            args["period"] = period_phrase(raw)
        return "analyze_cashflow", args
    if _has(low, "сколько стоит", "комисси", "каштуе", "тариф", "лимит"):
        return "get_tariffs_and_limits", {"topic": raw}
    if _has(low, "добавь поставщика", "заведи нового", "дадай новага", "новый контрагент", "нового поставщика",
            "новага паставщыка", "пастаушчык", "добавь контрагента"):  # fmt: skip
        return "create_counterparty", _new_payee_details(raw)
    return None


# H-293 (03.12): «дадай новага пастаўшчыка ТАА Гамма-Плюс УНП 291112223 рахунак BY98…» — реквизиты в самой реплике;
# без них карточка спрашивала «Пришлите реквизиты нового контрагента». Берём только то, что человек написал сам.
# до модели (и до правил) имена, УНП и счета заменены метками: «[УНП_1]», «[СЧЁТ_1]» — операция вернёт их сама
_CP_IBAN_RE = re.compile(r"(?<![A-Za-z0-9])BY\s?\d{2}(?:\s?[A-Za-z0-9]){24}(?![A-Za-z0-9])|\[СЧЁТ_\d+\]", re.IGNORECASE)
_CP_UNP_RE = re.compile(r"(?<!\d)\d{9}(?!\d)|\[УНП_\d+\]")
_CP_NAME_RE = re.compile(
    r"(\[(?:КОНТРАГЕНТ|ЛИЦО)_\d+\]"
    r"|(?<![А-Яа-яЁё])(?:ООО|ОАО|ЗАО|ОДО|ЧУП|ЧТУП|УП|РУП|КУП|ИП|ТАА|ААТ|ЗАТ|ПУП)\s+(?:«[^»\n]{2,80}»|[^,;\n\[]{2,60}?))"
    r"(?=\s*(?:[,;.\n]|(?:унп|упн|сч[её]т|р/с|рахун\w*|iban)(?![а-яё])|BY\s?\d{2}|\[|$))",
    re.IGNORECASE,
)


def _new_payee_details(raw: str) -> dict[str, str]:
    details: dict[str, str] = {}
    if m := _CP_NAME_RE.search(raw):
        details["name"] = m.group(1).strip()
    if m := _CP_UNP_RE.search(raw):
        details["unp"] = m.group(0)
    if m := _CP_IBAN_RE.search(raw):
        details["iban"] = m.group(0) if m.group(0).startswith("[") else m.group(0).replace(" ", "").upper()
    return details
