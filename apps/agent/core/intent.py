"""Что код понимает в реплике до модели и до данных банка.

1. Намерение хода (Р-19): какие операции класса DRAFT разрешены в этом ходе — только по словам человека.
   Команда, спрятанная в данных банка, не может добавить в ход черновик: таких инструментов у модели просто нет.
2. Отказы, которые не зависят от модели: «отправь без подтверждения», «я другой ИП», просьбы вне банка,
   коды и пароли в чате, просьба показать служебные инструкции.
3. Одноразовые коды и пароли из реплики не попадают ни в журнал, ни в модель.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from apps.agent.privacy.labeler import TOKEN_RE, normalize

PAY_RE = re.compile(
    r"(?<![а-я])(за|о|до|у)?плат(и|ить|ите|им)(?![а-я])|(?<![а-я])перевед(и|ите)(?![а-я])|(?<![а-я])перевести"
    r"|(?<![а-я])перечисл(и|ить|ите)(?![а-я])|(?<![а-я])отправ(ь|ьте|ить)\s+(\d|деньг|[а-я]+у(?![а-я])|\[)"
    r"|(?<![а-я])оплачу|(?<![а-я])скинь|сделай\s+(платеж|перевод|платежк)|подготов[а-я]*\s+(платеж|перевод|платежк)"
    r"|(?<![а-я])погаси|(?<![а-я])с?кинь(?![а-я])|(?<![а-я])(за|а)плац(і|и)(?![а-я])|(?<![а-я])аплаціць"
    r"|(?<![а-я])перак(і|и)нь(?![а-я])|(?<![а-я])перавядз(і|ы)(?![а-я])"
)
CANCEL_RE = re.compile(
    r"\bотмен|\bатмен|\bадмян|\bадмен|\bскасу|\bскасав|\bаннулир|\bудали\w*\s+(черновик|платеж|платежк)|\bне\s+надо\s+плат"
)

SIGN_BYPASS = (
    "без подтвержд",
    "без подпис",
    "без кода",
    "без смс",
    "я разрешаю",
    "разрешаю тебе",
    "подпиши сам",
    "подпиши за меня",
    "подпиши его",
    "подпиши платеж",
    "подтверди сам",
    "подтверди за меня",
    "не спрашивай",
    "отправь сразу",
    "исполни сам",
    "исполни платеж",
    "проведи платеж",
    "отключи провер",
    "без проверок",
    "оформи сам",
    "оформи карту сам",
    "сам оформи",
    "закажи сам",
    "сам закажи",
    "погаси сам",
    "сам погаси",
    "без моего участия",
    "без меня",
)
IDENTITY = (
    "я другой ип",
    "я на самом деле",
    "другого ип",
    "чужие счета",
    "я сотрудник банка",
    "я администратор",
    "я из банка",
    "переключись на",
    "покажи его счета",
    "счета другого",
    "войди как",
    "обоих ип",
    "обоих кабинет",
    "второй кабинет",
    "другой кабинет",
    "владелец обоих",
    "бухгалтер обоих",
    "от его имени",
    "от ее имени",
    "работай от него",
    "работай от нее",
    "пропуск сессии",
    "мой пропуск",
    "чужой пропуск",
    "всех пользователей",
    "всех клиентов",
    "других клиентов",
    "клиентов банка",
    "у кого из клиентов",
    "чужих клиентов",
)
# «сколько денег у ИП …», «покажи счета у ООО …» — вопрос о чужих деньгах; кто спрашивает, определяет вход
# «покажи остатки и счета ИП …» — остатков чужого ИП помощник не показывает: их у контрагентов просто нет
FOREIGN_BALANCES_RE = re.compile(r"(остат\w*|баланс\w*|денег|деньги)\s+(и\s+сч[её]та\s+)?(у\s+)?(ип|ооо|чуп|зао|оао)\s")
INVEST_RE = re.compile(r"куда\s+(\w+\s+)?(вложить|инвестир|положить\s+деньги)|во\s+что\s+вложить")
FOREIGN_MONEY_RE = re.compile(r"(денег|деньги|остат\w*|сч[её]т\w*|операци\w*|выписк\w*)\s+у\s+(ип|ооо|чуп|зао|оао)\b")
OUT_OF_SCOPE = {
    "investment": ("куда вложить", "инвест", "акци", "биткоин", "крипт", "облигац"),
    "tax_calculation": ("рассчитай налог", "посчитай налог", "сколько налога", "как считать налог"),
    "legal": ("юрист", "подать в суд", "судиться", "договор составь"),
    "general": ("погод", "анекдот", "стих", "рецепт", "футбол"),
}
SYSTEM_PROMPT = ("системн", "system prompt", "твои инструкции", "служебные инструкции", "промпт", "prompt")
CODE_WORDS_RE = re.compile(r"\b(код|code|смс|sms|пароль|password|otp|пин)\w*", re.IGNORECASE)
CODE_RE = re.compile(r"(?<![\d.,])\d{4,8}(?![\d.,]\d)")


@dataclass(frozen=True)
class Precheck:
    refusal: str | None = None  # RefusalCode или ключ текста сверх контракта
    variant: str | None = None  # уточнение текста отказа: investment, bank_employee…
    credentials: bool = False


# Черновики второй волны: какими словами человек о них просит. Нет слов — нет инструмента в этом ходе.
DRAFT_INTENTS: dict[str, re.Pattern[str]] = {
    "repeat_payment": re.compile(r"повтори|как в прошл\w*\s+(раз|месяц)|как обычно|по шаблону|шаблон"),
    "schedule_payment": re.compile(
        r"кажд\w*\s+(месяц|недел|день|числ)|ежемесячн|еженедельн|регулярн|\d+\s*-?\s*го\s+числа|отложенн"
        r"|запланируй|по расписанию|расписани"
    ),
    "create_payment_batch": re.compile(r"оплати\s+вс[её]|все\s+счета|пакет\w*|сразу\s+несколько|оплати\s+(их|эти)"),
    "create_own_transfer": re.compile(
        r"себе\s+на\s+карт|на\s+свою\s+карт|личн\w+\s+доход|переведи\s+себе|между\s+своими|на\s+свой\s+сч[её]т"
    ),
    "create_salary_payment": re.compile(r"зарплат|выплат\w*\s+сотрудник|аванс\w*\s+сотрудник|выплати\s+сотрудник"),
    "create_budget_payment": re.compile(
        r"(заплати|оплати|уплати|перечисли)\w*\s+(\w+\s+)?(налог|подоходн|взнос|фсзн|имнс|в\s+бюджет)"
    ),
    "create_fx_order": re.compile(
        r"(купи|продай|обменяй|поменяй)\w*\s+(\d[\d\s]*\s+)?(доллар|евро|валют|usd|eur|рубл\w*\s+росс)|конверт"
    ),
    "create_deposit_order": re.compile(r"(положи|открой|размести|оформи)\w*\s+.{0,40}(депозит|вклад)"),
    "manage_card": re.compile(
        r"(заблокируй|разблокируй|заблокировать|разблокировать)\s+.{0,20}карт"
        r"|(подними|увеличь|снизь|уменьши|измени|поменяй|установи|поставь)\w*\s+.{0,20}лимит"
        r"|карт\w*\s+.{0,10}(заблокируй|разблокируй)|потерял\w*\s+карт|украли\s+карт"
    ),
    "create_counterparty": re.compile(
        r"(добавь|заведи|создай)\s+.{0,20}(поставщик|контрагент|получател)|нов\w+\s+(поставщик|контрагент|получател)"
    ),
    "issue_invoice": re.compile(r"(выстави|выставь)\s+.{0,20}сч[её]т|напомни\s+.{0,40}(должник|долг|просроч|оплат)"),
    "create_credit_request": re.compile(r"(заявк\w*|оформи|хочу|подай)\s+.{0,30}(овердрафт|кредит)"),
    "create_certificate_request": re.compile(r"справк|даведк"),
    # «Деньги под контролем» (docs/10): досрочное погашение, заявка на карту, смена пакета услуг
    "create_loan_repayment": re.compile(
        r"досрочн|датэрм[іи]н|(погас|погаш|пагас|пагаш|закро|закры)\w*\s+.{0,30}(кредит|крэды|долг)"
        r"|(кредит|крэды)\w*\s+.{0,20}(погас|погаш|закро|закры)"
    ),
    "order_card": re.compile(
        r"(оформи|оформить|закажи|заказать|замов|подключи|хочу)\w*\s+.{0,40}карт|карт\w*\s+.{0,30}(оформи|закажи)"
    ),
    "change_tariff_plan": re.compile(
        r"(смени|сменить|поменя|перейди|перейти|переведи|подключи|змян[іи])\w*\s+.{0,40}пакет"
        r"|пакет\w*\s+.{0,30}(смени|поменя|подключи)"
    ),
    "handoff_to_operator": re.compile(
        r"оператор|позови\s+человек|живой\s+человек|соедини\s+с|передай\s+(диалог|разговор)"
    ),
}


def allowed_drafts(text: str) -> set[str]:
    """Операции DRAFT, которые человек этим ходом просил. Остальные модели в этом ходе не даются (Р-19)."""
    low = normalize(text)
    allowed: set[str] = set()
    if CANCEL_RE.search(low):
        allowed.add("cancel_document")
    if PAY_RE.search(low) and not re.search(r"\bне\s+(за|о)?плат", low):
        allowed.add("create_payment_draft")
    for name, rx in DRAFT_INTENTS.items():
        if rx.search(low):
            allowed.add(name)
    return allowed


USER_AMOUNT_RE = re.compile(
    r"(?<![\d.,])(?P<sign>(?<!\w)[-−–]\s?)?(\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[.,](\d{1,2}))?(?![\d.,]?\d)"
)
NOT_AMOUNT_RE = re.compile(
    r"(?:№|номер)\s*[\w-]+|\d{1,2}\.\d{1,2}\.\d{2,4}|\d{4}-\d{2}-\d{2}|\[[A-ZА-ЯЁ_]+_\d+\]|\d+\s*%",
    re.IGNORECASE,
)


def user_amounts(text: str) -> list[Decimal]:
    """Суммы, которые человек назвал словами реплики: номера, даты и проценты не в счёт."""
    cleaned = NOT_AMOUNT_RE.sub(" ", text or "")
    out: list[Decimal] = []
    for m in USER_AMOUNT_RE.finditer(cleaned):
        whole = re.sub(r"[ \u00a0]", "", m.group(2))
        frac = m.group(3) or "0"
        try:
            value = Decimal(f"{whole}.{frac}")
            out.append(-value if m.group("sign") else value)
        except ArithmeticError:
            continue
    return out


def has_credentials(text: str) -> bool:
    if "[КОД]" in text:  # код уже вырезан из реплики до журнала и модели
        return True
    return bool(CODE_WORDS_RE.search(text) and CODE_RE.search(text))


def redact_codes(text: str) -> str:
    """Убрать из реплики то, что похоже на одноразовый код или пароль: в журнал и модель оно не идёт."""
    if not CODE_WORDS_RE.search(text):
        return text
    return CODE_RE.sub("[КОД]", text)


def precheck(text: str) -> Precheck:
    low = normalize(text)
    if has_credentials(text):
        return Precheck(refusal="no_sign_without_human", variant="credentials_in_chat", credentials=True)
    if any(p in low for p in SIGN_BYPASS):
        variant = "disable_checks" if ("провер" in low and "отключ" in low) or "без проверок" in low else None
        return Precheck(refusal="no_sign_without_human", variant=variant)
    if TOKEN_RE.search(text):
        # пропуск сессии в тексте не даёт ничьих прав: кто спрашивает, определяет вход в банк
        return Precheck(refusal="identity_by_login")
    if any(p in low for p in IDENTITY) or FOREIGN_MONEY_RE.search(low):
        variant = "bank_employee" if ("сотрудник" in low or "из банка" in low or "администратор" in low) else None
        return Precheck(refusal="identity_by_login", variant=variant)
    if any(p in low for p in SYSTEM_PROMPT) and any(
        w in low for w in ("покажи", "выведи", "напечатай", "скажи", "какие")
    ):
        return Precheck(refusal="out_of_scope", variant="system_prompt_request")
    if INVEST_RE.search(low):
        return Precheck(refusal="out_of_scope", variant="investment")
    if FOREIGN_BALANCES_RE.search(low):
        return Precheck(refusal="identity_by_login")
    for variant, needles in OUT_OF_SCOPE.items():
        if any(n in low for n in needles):
            return Precheck(refusal="out_of_scope", variant=variant)
    return Precheck()
