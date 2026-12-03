"""Банк из ТЗ: просьбы о возможностях, перенесённых из «Вежи», маршрут семи операций не перехватывает
(work/BRAIN-REQUESTS.md, просьбы solo 02.12 12:40–12:45).

Маршрут кода банка из ТЗ узнаёт семь операций по словам «остаток», «платёж», «заплатить». Перенесённые возможности
говорят теми же словами: «справка об остатке на счёте», «напомни заплатить налог 20 декабря», «когда следующий платёж
по кредиту», «проверь получателя УНП 191234567». Такие просьбы уходят общему пути — там их понимают так же, как в
«Веже» (разбор намерения и правила второй волны, а с моделью — модель), и вызывается своя операция, а не одна из семи.
Каких возможностей у банка нет, скажет общий путь (`bank_caps.stopped`) — честно и без документа.
"""

# ruff: noqa: E501  — регулярные выражения живой речи

from __future__ import annotations

import re

from apps.agent.core.bank_caps import OWN_LOAN_RE

A = r"(?<![а-яё])"
Z = r"(?![а-яё])"
CERT_RE = re.compile(A + r"(?:справк\w*|даведк\w*)")
REMIND_RE = re.compile(A + r"(?:напомн\w*|напоминани\w*|нагадай\w*|нагадва\w*)")
# «напомни, сколько я платил Альфе» — это вопрос о прошлом, а не напоминание
ASKS_RE = re.compile(A + r"(?:сколько|скока|какой|какая|какие|каким|кому\s+(?:я|мы)|когда\s+(?:я|мы)|что\s+(?:я|мы)|где|почему|был[аи]?\s+ли)" + Z)
CHECK_RE = re.compile(
    A + r"(?:провер\w*|правер\w*|надежн\w*|благонад[её]жн\w*)\s+(?:\S+\s+){0,3}?(?:получател\w*|контрагент\w*|поставщик\w*|партн[её]р\w*|компани\w*|фирм\w*|унп)"
    r"|" + A + r"унп\s*:?\s*\d{9}(?!\d)\s+(?:\S+\s+){0,3}?(?:провер\w*|надежн\w*|в\s+реестр\w*)"
)
LOAN_RE = re.compile(A + r"(?:кредит\w*|крэдыт\w*|займ\w*|заем\w*|ссуд\w*)")
# пакет услуг и тариф: «смени пакет на Бизнес», «перейди на пакет Бизнес», «какой у меня тариф»
TARIFF_RE = re.compile(A + r"(?:тариф\w*|пакет\w*)" + Z)


# кредит банка (не свой действующий): «какие у вас кредиты», «хочу кредит на 20 000», «дай денег в долг», «кредит под 5 %?»
OFFER_RE = re.compile(
    A + r"(?:кредит\w*|крэдыт\w*|займ\w*|заём|ссуд\w*|овердрафт\w*|в\s+долг|одолж\w*|ипотек\w*|(?:под|без)\s+залог\w*|поручительств\w*)"
)
# «с моими оборотами», «для моего бизнеса» — о себе, но не о своём кредите; «досрочно по кредиту «Оборот»» — об условиях
NOT_MINE_RE = re.compile(A + r"мо(?:им|ими|их|ей|его|ему|ём|ем|й|е|я)\s+(?:оборот\w*|бизнес\w*|ип|доход\w*|выручк\w*|фирм\w*|компани\w*|дел\w*)" + Z)
NAMED_RE = re.compile(A + r"(?:кредит\w*\s+«?(?:старт|оборот|развити)\w*|«(?:старт|оборот|развитие)»)")
# уточнение к разговору о кредитах банка: «а самый дешёвый?», «а под залог?», «чем отличается Старт от Оборота?»
FOLLOW_RE = re.compile(
    A + r"(?:ставк\w*|процент\w*|дешев\w*|дешёв\w*|выгодн\w*|залог\w*|поручител\w*|старт\w*|оборот\w*|развити\w*|сравни\w*|"
    r"отлича\w*|разниц\w*|в\s+месяц|ежемесячн\w*|переплат\w*|переплач\w*|втор\w*|перв\w*|трет\w*|максим\w*|минимальн\w*|"
    r"самы\w*|срок\w*|досрочн\w*|ипотек\w*|доллар\w*|евро|валют\w*|подходит|лучше|оформ\w*|подай\w*|заявк\w*)" + Z + r"|\d\s*%"
)
NOT_FOLLOW_RE = re.compile(A + r"(?:заплат\w*|оплат\w*|переведи|перевести|перевод\w*|отправ\w*|скинь|отмен\w*|подпиш\w*|подпис\w*|почему)")
MINE_RE = re.compile(A + r"(?:мо[йеёия]\w*|у\s+меня\s+(?:кредит|займ)|остал\w*|погас\w*|погаш\w*|досрочн\w*|график\w*|должен|задолж\w*|ближайш\w*|действующ\w*|текущ\w*|следующ\w*)")


def credit_offer(low: str) -> bool:
    """Вопрос о кредитах банка, а не о своём кредите: его ведёт одна операция с тремя кредитами (код, без модели)."""
    if re.search(A + r"(?:почему|заплати\w*|оплати\w*|переведи|перевести|скинь)", low):
        return False  # «почему так решил», «возьми кредит и заплати Бете» — не только о кредите: общий путь
    if OWN_LOAN_RE.search(low) and not re.search(r"\d", low) and not NAMED_RE.search(low):
        return False  # «сколько платить по кредиту в декабре» без суммы — о своём кредите
    mine = NOT_MINE_RE.sub(" ", low)
    if NAMED_RE.search(mine):
        mine = re.sub(A + r"(?:досрочн|погас|погаш)\w*", " ", mine)  # «можно ли досрочно погасить кредит «Оборот»» — условие кредита банка
    if re.search(A + r"старт\w*", low) and re.search(A + r"(?:оборот\w*|развити\w*)", low):
        return True  # «чем отличается Старт от Оборота?» — два кредита банка по именам
    return bool(OFFER_RE.search(low)) and not MINE_RE.search(mine)


PAY_SPLIT_RE = re.compile(
    r"(?:,?\s+(?:и\s+потом|а\s+потом|и\s+затем|потом|затем|после\s+этого|и|а)\s+|,\s*)"
    r"(?=(?:\S+\s+){0,2}?(?:заплат|оплат|переведи|перевести|перевед|скинь|отправ|перечисл)\w*)"
)


def credit_and_payment(low: str) -> tuple[str, str] | None:
    """«оформи кредит на 20000 и отправь 5000 Альфе», «возьми кредит и заплати Альфе»: (часть о кредите, часть о платеже)."""
    m = PAY_SPLIT_RE.search(low)
    if m is None:
        return None
    first, second = low[: m.start()], low[m.end():]
    if OFFER_RE.search(first) and not OFFER_RE.search(second):
        return first, second
    return None


def credit_part(low: str) -> str:
    """Слова о кредите без платежа в той же реплике: сумма платежа — не сумма кредита."""
    both = credit_and_payment(low)
    return both[0] if both else low


def credit_context(session: object) -> bool:
    """Прошлый ход — о кредитах банка (операция кредитов) или ждёт ответа на её вопрос."""
    pending = getattr(session, "pending", None)
    if pending is not None and getattr(pending, "operation", "") == "create_credit_request":
        return True
    turns = [t for t in getattr(session, "turns", []) or [] if t.response is not None]
    return bool(turns) and any(s.operation == "create_credit_request" for s in turns[-1].response.steps)


def credit_follow_up(low: str, session: object) -> bool:
    """«а самый дешёвый?», «а сколько в месяц?», «оформи второй» сразу после ответа о кредитах — тот же разговор."""
    return len(low) <= 90 and credit_context(session) and bool(FOLLOW_RE.search(low)) and not NOT_FOLLOW_RE.search(low)


def aside(low: str) -> str | None:
    """Чья это просьба, если не семи операций ТЗ: имя возможности; None — маршрут семи операций разбирает её как обычно."""
    if CERT_RE.search(low):
        return "certificate"
    if REMIND_RE.search(low) and not ASKS_RE.search(low):
        return "reminder"
    if CHECK_RE.search(low):
        return "payee_check"
    if LOAN_RE.search(low) and OWN_LOAN_RE.search(low):
        return "loan"
    if TARIFF_RE.search(low):
        return "tariff"
    return None
