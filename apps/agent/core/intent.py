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
from functools import lru_cache

from apps.agent.privacy.labeler import TOKEN_RE, normalize

PAY_RE = re.compile(
    r"(?<![а-я])(за|о|до|у)?плат(и|ить|ите|им)(?![а-я])|(?<![а-я])перевед(и|ите)(?![а-я])|(?<![а-я])перевести"
    r"|(?<![а-я])перечисл(и|ить|ите)(?![а-я])|(?<![а-я])отправ(ь|ьте|ить)\s+(\d|деньг|[а-я]+у(?![а-я])|\[)"
    r"|(?<![а-я])оплачу|(?<![а-я])скинь|сделай\s+(платеж|перевод|платежк)|подготов[а-я]*\s+(платеж|перевод|платежк)"
    r"|(?<![а-я])погаси|(?<![а-я])с?кинь(?![а-я])|(?<![а-я])(за|а)плац(і|и)(?![а-я])|(?<![а-я])аплац[іи]ць"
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


@lru_cache(maxsize=1)
def draft_intents() -> dict[str, re.Pattern[str]]:
    """Какими словами человек просит о черновике — из реестра операций (`Operation.intent`, пункт 3.13).

    Платёж контрагенту и отмена документа — операции ядра: их признаки (`PAY_RE`, `CANCEL_RE`) лежат здесь же.
    Остальные признаки объявлены рядом со своей операцией; у черновика без признака инструмент в ход не попадёт.
    """
    from apps.agent.tools.registry import build_registry
    from apps.common.operations import RiskClass

    return {
        op.name: re.compile(op.intent)
        for op in build_registry().operations.values()
        if op.risk is RiskClass.DRAFT and op.intent
    }


def spoken(text: str) -> str:
    """Реплика для сравнения с признаками: нижний регистр, «ё» как «е», белорусские «і», «ў» как «и», «у»."""
    return normalize(text).replace("і", "и").replace("ў", "у").replace("’", "").replace("'", "")


def allowed_drafts(text: str) -> set[str]:
    """Операции DRAFT, которые человек этим ходом просил. Остальные модели в этом ходе не даются (Р-19)."""
    low = spoken(text)
    allowed: set[str] = set()
    if CANCEL_RE.search(low):
        allowed.add("cancel_document")
    if PAY_RE.search(low) and not re.search(r"\bне\s+(за|о)?плат", low):
        allowed.add("create_payment_draft")
    if SEND_RE.search(low) and not SEND_OTHER_RE.search(low) and user_amounts(text):
        # «отправь Отделу ФСЗН 100 руб» — получатель и сумма названы: это просьба подготовить платёж
        allowed.add("create_payment_draft")
    for name, rx in draft_intents().items():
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


# --- деньги словами человека: «руб» — это BYN, «тыщу» — это 1 000 (решает код до модели, без вопроса) ----------
CURRENCY_RE = re.compile(
    r"(?P<num>\d(?:[\d  ]*\d)?(?:[.,]\d{1,2})?)\s*(?:бел(?:орусских|\.)?\s*)?"
    r"(?:рубл(?:ей|ями|я|ь)|руб\.?|р\.?|byn)(?![а-яёa-z])",
    re.IGNORECASE,
)
THOUSANDS_RE = re.compile(
    r"(?<![\d.,])(?P<num>\d+(?:[.,]\d)?)(?:\s*(?:тыс\.?|тысяч[аиу]?|тыщ[аиу]?)|к)(?![а-яёa-z])", re.IGNORECASE
)
ONE_AND_HALF_RE = re.compile(r"(?<![а-яё])полторы\s+(?:тысячи|тыщи)(?![а-яё])", re.IGNORECASE)
SLANG_AMOUNTS = {
    "косарь": 1000,
    "пятихатку": 500,
    "пятихатка": 500,
    "пятисотку": 500,
    "полтысячи": 500,
    "сотку": 100,
    "сотню": 100,
    "сотка": 100,
    "полтинник": 50,
    "полтос": 50,
    "двадцатку": 20,
    "десятку": 10,
    "червонец": 10,
}
SLANG_RE = re.compile(r"(?<![а-яё])(" + "|".join(SLANG_AMOUNTS) + r")(?![а-яё])", re.IGNORECASE)
NOT_MONEY_NEXT_RE = re.compile(
    r"\s*(дн|ден|недел|месяц|год|лет|раз|час|минут|числ|процент|штук|человек)", re.IGNORECASE
)
MONEY_NEXT_RE = re.compile(r"\s*(?:бел\w*\.?\s*)?(?:рубл|руб|р\.|р(?![а-яё])|byn)", re.IGNORECASE)
SEND_RE = re.compile(r"(?<![а-я])(отправ(ь|ьте|ить|им)|вышли(те)?|(за|пере)кинь(те)?)(?![а-я])")
SEND_OTHER_RE = re.compile(
    r"(отправ\w*|вышли\w*)\s+(мне\s+|ему\s+|ей\s+|им\s+|бухгалтеру\s+)?(выписк|справк|напомин|сч[её]т(?![а-я])|счета(?![а-я])"
    r"|письм|отчет|файл|документ|код|смс|sms|заявк|реквизит)"
)


def _plain(value: Decimal) -> str:
    return f"{value:.2f}".removesuffix(".00") if value == value.to_integral_value() else f"{value:.2f}"


def normalize_money(text: str, *, about_money: bool = False) -> tuple[str, list[tuple[str, Decimal]]]:
    """Реплика, где суммы записаны цифрами в BYN, и список того, что код понял из слов.

    «100 руб», «100 р.», «100 рублей» → «100 BYN»: в Беларуси рубль в банке один, спрашивать валюту не о чем.
    «тыщу», «пятихатку», «две тысячи», «2 тыс», «2к» → число. Слова превращаются в сумму, только когда речь о
    деньгах: рядом слово «рублей» или в реплике просьба заплатить. Что понято из слов — возвращаем отдельно:
    человек увидит это в «Предположил».
    """
    from apps.agent.explain.numbers import word_numbers

    out = text or ""
    notes: list[tuple[str, Decimal]] = []
    low = spoken(out)
    # о деньгах ли речь: просьба заплатить в самой реплике или ответ на вопрос «сколько?» (about_money)
    money_talk = about_money or bool(PAY_RE.search(low) or SEND_RE.search(low))

    def swap(pattern: re.Pattern[str], value_of, *, needs_money: bool) -> None:
        nonlocal out
        pos = 0
        while (m := pattern.search(out, pos)) is not None:
            tail = out[m.end() :]
            value = value_of(m)
            if (
                value is None
                or NOT_MONEY_NEXT_RE.match(tail)
                or (needs_money and not money_talk and not MONEY_NEXT_RE.match(tail))
            ):
                pos = m.end()
                continue
            notes.append((m.group(0), value))
            digits = _plain(value)
            out = out[: m.start()] + digits + out[m.end() :]
            pos = m.start() + len(digits)

    swap(ONE_AND_HALF_RE, lambda m: Decimal(1500), needs_money=True)

    def thousands(m: re.Match[str]) -> Decimal | None:
        try:
            return Decimal(m.group("num").replace(",", ".")) * 1000
        except ArithmeticError:
            return None

    swap(THOUSANDS_RE, thousands, needs_money=False)
    for raw, value in word_numbers(out):
        swap(re.compile(r"(?<![а-яё])" + re.escape(raw) + r"(?![а-яё])"), lambda m, v=value: v, needs_money=True)
    swap(SLANG_RE, lambda m: Decimal(SLANG_AMOUNTS[m.group(1).lower()]), needs_money=True)
    out = CURRENCY_RE.sub(lambda m: f"{m.group('num')} BYN", out)
    return out, notes


# --- ответ человека на заданный вопрос ------------------------------------------------------------------------
# «не надо», «отмена», «передумал» посреди уточнения — запрос снимается, а не уходит в модель как новый
STOP_RE = re.compile(
    r"^(ладно[,\s]+)?(не\s+надо|не\s+нужно|отмена|отмени(ть|те)?|отбой|стоп|хватит|забудь|ничего|не\s+буду|потом|позже)"
    r"(\s|[.!,]|$)|(?<![а-я])(передумал[аи]?|ничего\s+не\s+(надо|нужно|делай|отправляй|плати))(?![а-я])"
)
DOC_REF_RE = re.compile(r"(№|номер)\s*\d+")
# вариант вроде «Другое назначение — напишу сам»: отправлять его некуда, человек просто пишет ответ в поле
WRITE_OPTION_RE = re.compile(
    r"напишу|назову|введу|укажу\s+сам|скажу\s+сам|сам[аи]?\s+(напишу|укажу|назову)|^друго[ей](\s|$)|^иное"
)
NEW_REQUEST_RE = re.compile(
    r"^(а\s+)?(покажи|сколько|какой|какая|какие|какое|когда|где|почему|зачем|кто|что\s+(за|с|по|у|нового)|найди|проверь"
    r"|сверь|напомни|закажи|оформи|повтори|выстав|расскажи|посчитай|хватит\s+ли|привет|спасибо)(?![а-я])"
)
ORDINALS = {"первый": 0, "первое": 0, "первую": 0, "первая": 0, "второй": 1, "второе": 1, "вторую": 1, "вторая": 1,
            "третий": 2, "третье": 2, "третью": 2, "третья": 2}  # fmt: skip


def _squash(text: str) -> str:
    return re.sub(r"[^a-zа-я0-9]+", " ", spoken(text)).strip()


def match_option(text: str, options: list[tuple[str, str]]) -> str | None:
    """Человек не нажал вариант, а написал его словами: тот же текст, его заметная часть или «второй»."""
    said = _squash(text)
    if not said or not options:
        return None
    labels = [(oid, _squash(label)) for oid, label in options]
    exact = [oid for oid, label in labels if label == said]
    if len(exact) == 1:
        return exact[0]
    if said in ORDINALS and ORDINALS[said] < len(options) and len(options) > 1:
        return options[ORDINALS[said]][0]
    if len(said) >= 4:
        inside = [oid for oid, label in labels if said in label]
        if len(inside) == 1:
            return inside[0]
    return None


def new_request(text: str, *, free_topic: bool = False) -> bool:
    """Пока вопрос ждёт ответа, человек написал не ответ, а другое дело: вопрос с «?», «покажи…», «заплати…».

    `free_topic` — вопрос ждал свободного текста (назначение, сумма): там «оплата аренды» — ответ, а не просьба.
    """
    low = spoken(text).strip()
    if "?" in text or NEW_REQUEST_RE.match(low):
        return True
    if CANCEL_RE.search(low) and DOC_REF_RE.search(low):
        return True  # «отмени платёж № 57» — отдельное дело
    return bool(not free_topic and allowed_drafts(text))


PLAIN_CANCEL_RE = re.compile(
    r"^(отмени(ть|те)?|отмена|удали(ть)?|аннулируй|скасуй|адмяни)\s*"
    r"(его|ее|это|этот|эту|последн\w+|мой|мою)?\s*(черновик\w*|платеж\w*|платежк\w*|документ\w*|заявк\w*|поручени\w*)?"
    r"(\s*(№|номер)\s*(?P<number>\d+))?(\s*,?\s*если\s+(он|она|оно)\s+создан\w*)?[\s.!]*$"
)


def plain_cancel(text: str) -> dict[str, str] | None:
    """Простая просьба об отмене: «Отмени черновик № 167», «отмени его». Что отменять — номер или последний
    документ разговора. Если в просьбе есть что-то ещё (получатель, второе дело) — None: разберёт модель."""
    m = PLAIN_CANCEL_RE.match(spoken(text).strip())
    if m is None:
        return None
    return {"number": m.group("number")} if m.group("number") else {}


CORRECTION_RE = re.compile(r"^(нет|не|лучше|давай|пусть|сделай|исправь|поменяй|измени|хотя)(?![а-я])")


def amount_correction(text: str) -> Decimal | None:
    """«нет, лучше 350», «давай 900» — человек поправляет сумму. Одна сумма и слово-поправка в начале."""
    amounts = user_amounts(text)
    if len(amounts) != 1 or amounts[0] <= 0 or not CORRECTION_RE.match(spoken(text).strip()):
        return None
    return amounts[0]


def text_without_amounts(text: str) -> str:
    """Что осталось от ответа, если убрать сумму: «500 за аренду» → «за аренду»."""
    cleaned = USER_AMOUNT_RE.sub(" ", text or "")
    cleaned = re.sub(r"(?<![а-яёa-z])(byn|руб\w*|р\.?)(?![а-яёa-z])", " ", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip(" .,;:—-")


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
