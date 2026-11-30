"""Деньги под контролем: категории, сводки выписки, агрегаты, кредит, кэшбэк, находки экономии.

Чистые функции на `Decimal` (docs/10-money-features.md, раздел 1): считает код, а не модель. Этим модулем
пользуются и имитация банка, и банк в памяти — цифры на экране «Аналитика» и в ответе помощника получаются
одним и тем же кодом. Модели здесь нет, сети нет, состояния нет.
"""

from __future__ import annotations

import calendar
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

D = Decimal
Z = D("0.00")
CENT = D("0.01")


def q(value: Decimal | int | str) -> Decimal:
    """Деньги — до копейки, округление «как в банке» (половина — вверх)."""
    return D(value).quantize(CENT, rounding=ROUND_HALF_UP)


# ======================================================================================================
# Категории расходов (docs/10, раздел 2.5)
# ======================================================================================================

SPENDING_KEYS: tuple[str, ...] = (
    "groceries",  # Продукты
    "cafe",  # Кафе и рестораны
    "fuel",  # Топливо
    "transport",  # Транспорт и такси
    "travel",  # Поездки
    "telecom",  # Связь и интернет
    "rent",  # Аренда
    "suppliers",  # Поставщики и товары
    "ads",  # Реклама и сервисы
    "taxes",  # Налоги и взносы
    "salary",  # Зарплата
    "fees",  # Комиссии банка
    "cash",  # Наличные
    "other",  # Прочее
    "none",  # Без категории
)
# Не расходы: поступления, движение между своими счетами, платежи по кредиту.
FLOW_KEYS: tuple[str, ...] = ("income", "transfer", "credit")
ALL_KEYS: tuple[str, ...] = SPENDING_KEYS + FLOW_KEYS

# Код MCC → категория. Четыре цифры, которыми платёжные системы помечают вид деятельности продавца.
MCC_EXACT: dict[str, str] = {
    "5411": "groceries",  # продуктовые магазины, супермаркеты
    "5422": "groceries",  # мясные лавки
    "5441": "groceries",  # кондитерские
    "5451": "groceries",  # молочные продукты
    "5462": "groceries",  # булочные
    "5499": "groceries",  # прочие продовольственные магазины
    "5811": "cafe",  # кейтеринг
    "5812": "cafe",  # рестораны
    "5813": "cafe",  # бары
    "5814": "cafe",  # фастфуд
    "5541": "fuel",  # заправки
    "5542": "fuel",  # автоматические заправки
    "5983": "fuel",  # топливо
    "4111": "transport",  # городской транспорт
    "4121": "transport",  # такси
    "4131": "transport",  # автобусы
    "4784": "transport",  # платные дороги
    "7523": "transport",  # парковки
    "7512": "transport",  # аренда автомобилей
    "4112": "travel",  # железная дорога
    "4511": "travel",  # авиабилеты
    "4722": "travel",  # турагентства
    "7011": "travel",  # гостиницы
    "4812": "telecom",  # телефоны и оборудование связи
    "4814": "telecom",  # услуги связи
    "4816": "telecom",  # интернет-услуги
    "4899": "telecom",  # телевидение
    "5039": "suppliers",  # стройматериалы
    "5072": "suppliers",  # скобяные изделия оптом
    "5085": "suppliers",  # промышленные товары
    "5200": "suppliers",  # товары для дома и ремонта
    "5211": "suppliers",  # стройматериалы в розницу
    "5231": "suppliers",  # краски, лаки
    "5251": "suppliers",  # хозяйственные магазины, инструмент
    "5943": "suppliers",  # канцелярские товары
    "5734": "ads",  # программное обеспечение
    "5817": "ads",  # цифровые товары и подписки
    "5818": "ads",  # цифровые сервисы
    "7311": "ads",  # реклама
    "7372": "ads",  # программирование, обработка данных
    "7399": "ads",  # услуги для бизнеса
    "9311": "taxes",  # налоговые платежи
    "6010": "cash",  # выдача наличных в кассе
    "6011": "cash",  # выдача наличных в банкомате
}
# Диапазоны: (первый код, последний код, категория) — авиакомпании и гостиничные сети кодируются поимённо.
MCC_RANGES: tuple[tuple[int, int, str], ...] = (
    (3000, 3299, "travel"),  # авиакомпании
    (3300, 3499, "transport"),  # прокат автомобилей
    (3500, 3999, "travel"),  # гостиницы
)

# Категории, которыми имитация банка размечала операции по счёту раньше (Transaction.category), → новая категория
# и правило, по которому она выбрана. У операций по счёту кода MCC нет.
BANK_CATEGORY_RULES: dict[str, tuple[str, str]] = {
    "tax": ("taxes", "tax_authority"),
    "fszn": ("taxes", "fszn"),
    "salary": ("salary", "employees"),
    "rent": ("rent", "rent"),
    "supplier": ("suppliers", "supplier"),
    "bank_fee": ("fees", "bank_fee"),
    "own_transfer": ("transfer", "own_accounts"),
    "personal_income": ("transfer", "own_accounts"),
    "fx": ("transfer", "own_accounts"),
    "deposit": ("transfer", "own_accounts"),
    "acquiring": ("income", "incoming"),
    "customer": ("income", "incoming"),
    "loan": ("credit", "loan"),
    "cash": ("cash", "cash"),
}
PURPOSE_RULES: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"интернет|телефон|связ[ьи]|мобильн", re.IGNORECASE), "telecom", "purpose_telecom"),
    (re.compile(r"реклам|продвижен|маркетинг", re.IGNORECASE), "ads", "purpose_ads"),
    (re.compile(r"бухгалтерск|подписк|сервис|хостинг|лицензи", re.IGNORECASE), "ads", "purpose_services"),
    (re.compile(r"аренд", re.IGNORECASE), "rent", "purpose_rent"),
    (re.compile(r"наличн", re.IGNORECASE), "cash", "cash"),
)


def category_by_mcc(mcc: str | None) -> str | None:
    """Категория по коду MCC. Неизвестный код — «other» (код при этом показывается человеку). Нет кода — None."""
    code = (mcc or "").strip()
    if not re.fullmatch(r"\d{4}", code):
        return None
    if code in MCC_EXACT:
        return MCC_EXACT[code]
    number = int(code)
    for low, high, key in MCC_RANGES:
        if low <= number <= high:
            return key
    return "other"


def spending_category(
    *,
    mcc: str | None = None,
    bank_category: str | None = None,
    direction: str = "debit",
    counterparty_name: str = "",
    purpose: str = "",
) -> tuple[str, str]:
    """(категория, причина). Причина — код для текста «почему эта категория»: «mcc:5411» или «rule:tax_authority».

    Порядок: код MCC (операции по карте) → разметка банка для операций по счёту → слова в назначении платежа →
    поступление → «Без категории». Ничего не подошло — так и говорим, не угадываем.
    """
    by_mcc = category_by_mcc(mcc)
    if by_mcc is not None:
        return by_mcc, f"mcc:{(mcc or '').strip()}"
    if bank_category in BANK_CATEGORY_RULES:
        key, rule = BANK_CATEGORY_RULES[bank_category]
        return key, f"rule:{rule}"
    if bank_category in ALL_KEYS and bank_category not in ("other", "none"):
        return bank_category, "rule:bank"
    text = f"{purpose} {counterparty_name}"
    if direction == "debit":
        for rx, key, rule in PURPOSE_RULES:
            if rx.search(text):
                return key, f"rule:{rule}"
        return "none", "none"
    return "income", "rule:incoming"


def is_spending(key: str) -> bool:
    return key in SPENDING_KEYS


# ======================================================================================================
# Периоды: месяцы и времена года
# ======================================================================================================

SEASONS: tuple[str, ...] = ("winter", "spring", "summer", "autumn")


def season_of(day: date) -> str:
    """Зима — декабрь–февраль, весна — март–май, лето — июнь–август, осень — сентябрь–ноябрь."""
    return ("winter", "winter", "spring", "spring", "spring", "summer", "summer", "summer", "autumn", "autumn",
            "autumn", "winter")[day.month - 1]  # fmt: skip


def season_key(day: date) -> str:
    """«2026-autumn»; декабрь относится к зиме следующего года: декабрь 2026 → «2027-winter»."""
    year = day.year + 1 if day.month == 12 else day.year
    return f"{year}-{season_of(day)}"


def month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def month_start(day: date) -> date:
    return date(day.year, day.month, 1)


def month_end(day: date) -> date:
    return date(day.year, day.month, calendar.monthrange(day.year, day.month)[1])


def add_months(day: date, months: int) -> date:
    index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(index, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def months_between(date_from: date, date_to: date) -> list[str]:
    """Ключи всех месяцев периода, включая месяцы без операций."""
    out: list[str] = []
    cur = month_start(date_from)
    while cur <= date_to:
        out.append(month_key(cur))
        cur = add_months(cur, 1)
    return out


def _day(value: date | datetime) -> date:
    return value.date() if isinstance(value, datetime) else value


# ======================================================================================================
# Выписка: отбор по слову, итоги, сводка по месяцам (docs/10, разделы 2.1–2.2)
# ======================================================================================================

_WORD_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁёІіЎў]+")


def _norm(text: str) -> str:
    return text.lower().replace("ё", "е")


def _distance(a: str, b: str, limit: int) -> int:
    """Расстояние Левенштейна с ранним выходом: больше `limit` — возвращаем limit + 1."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        cur = [i]
        best = i
        for j, cb in enumerate(b, start=1):
            value = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            cur.append(value)
            best = min(best, value)
        if best > limit:
            return limit + 1
        prev = cur
    return prev[-1]


def typo_limit(word: str) -> int:
    """Сколько опечаток прощаем: короткое слово — ни одной, от пяти букв — одну, от девяти — две."""
    return 0 if len(word) < 5 else (1 if len(word) < 9 else 2)


def word_match(word: str, text: str) -> bool:
    """Есть ли слово в тексте: без учёта регистра, как часть слова или с опечаткой в одну-две буквы."""
    needle = _norm(word.strip())
    if not needle:
        return True
    hay = _norm(text)
    if needle in hay:
        return True
    limit = typo_limit(needle)
    if limit == 0:
        return False
    for token in _WORD_RE.findall(hay):
        if abs(len(token) - len(needle)) <= limit and _distance(needle, token, limit) <= limit:
            return True
        # слово длиннее искомого: «evolutionsoft» содержит «evolution» с опечаткой
        if len(token) > len(needle):
            for start in range(0, len(token) - len(needle) + 1):
                if _distance(needle, token[start : start + len(needle)], limit) <= limit:
                    return True
    return False


# служебные слова поиска: «оплата за аренду» — это «аренда», «личные траты» — «личные»
_NOISE_RE = re.compile(
    r"^(?:оплат\w*|заплат\w*|уплат\w*|плати\w*|плач\w*|платеж\w*|купил\w*|ушл\w*|ушел|куда|кому|когда|сколько|операци\w*|трат\w*|потрат\w*|расход\w*|списани\w*|поступлени\w*|покупк\w*"
    r"|деньг\w*|денег|найди|найти|покажи|показать|мой|моя|мое|мои|моих|все|всех|за|по|на|в|во|с|со|и|от|до|для|из|к|у|о|об)$"
)


def search_words(query: str) -> list[str]:
    """Слова запроса без служебных; если только они и есть («оплата») — ищем по ним."""
    words = _WORD_RE.findall(_norm(query))
    return [w for w in words if not _NOISE_RE.match(w)] or words


def _same_word(word: str, token: str) -> bool:
    """Одно слово в разных формах: «аренду» — «аренда», «личные» — «личную»."""
    if len(word) < 4 or len(token) < 4:
        return False
    common = 0
    for a, b in zip(word, token, strict=False):
        if a != b:
            break
        common += 1
    return common >= 4 and max(len(word), len(token)) - common <= 3


def search_match(query: str, *fields: str | None) -> bool:
    """Поиск по словам: каждое слово запроса есть в полях — целиком, частью, с опечаткой или в другой форме.

    Один и тот же поиск у выписки, у списка операций и у файла: экран и помощник находят одни и те же строки.
    """
    text = " ".join(x for x in fields if x)
    needle = _norm(query.strip())
    if not needle or needle in _norm(text):
        return True
    tokens = _WORD_RE.findall(_norm(text))
    return all(word_match(w, text) or any(_same_word(w, t) for t in tokens) for w in search_words(query))


def filter_rows(
    rows: Iterable[Any],
    *,
    word: str | None = None,
    direction: str | None = None,
    amount_min: Decimal | None = None,
    amount_max: Decimal | None = None,
    counterparty_id: str | None = None,
) -> list[Any]:
    """Отбор строк выписки: слова — в названии контрагента или в назначении платежа."""
    out = []
    for row in rows:
        if direction and row.direction != direction:
            continue
        if amount_min is not None and row.amount < amount_min:
            continue
        if amount_max is not None and row.amount > amount_max:
            continue
        if counterparty_id and getattr(row, "counterparty_id", None) != counterparty_id:
            continue
        if word and not search_match(word, row.counterparty_name, row.purpose):
            continue
        out.append(row)
    return out


@dataclass(frozen=True)
class Totals:
    credit: Decimal
    debit: Decimal
    credit_count: int
    debit_count: int

    @property
    def count(self) -> int:
        return self.credit_count + self.debit_count


def totals(rows: Iterable[Any]) -> Totals:
    credit = debit = Z
    credit_count = debit_count = 0
    for row in rows:
        if row.direction == "credit":
            credit += row.amount
            credit_count += 1
        else:
            debit += row.amount
            debit_count += 1
    return Totals(q(credit), q(debit), credit_count, debit_count)


@dataclass(frozen=True)
class MonthLine:
    month: str  # «2026-10»
    credit: Decimal
    debit: Decimal
    credit_count: int
    debit_count: int


def by_month(rows: Iterable[Any], date_from: date, date_to: date) -> list[MonthLine]:
    """Сводка по месяцам периода: месяц без операций тоже есть в ответе — с нулями."""
    box: dict[str, list[Any]] = {key: [] for key in months_between(date_from, date_to)}
    for row in rows:
        box.setdefault(month_key(_day(row.booked_at)), []).append(row)
    out = []
    for key in sorted(box):
        t = totals(box[key])
        out.append(MonthLine(key, t.credit, t.debit, t.credit_count, t.debit_count))
    return out


def months_without(lines: Sequence[MonthLine], direction: str = "credit") -> list[str]:
    """Месяцы периода, в которых не было поступлений (или списаний). Пусто — «были в каждом месяце»."""
    return [m.month for m in lines if (m.credit_count if direction == "credit" else m.debit_count) == 0]


def similar_counterparties(rows: Iterable[Any], word: str) -> list[str]:
    """Разные контрагенты, в названии которых есть слово: два и больше — помощник переспросит, кого имели в виду."""
    names: list[str] = []
    for row in rows:
        name = (row.counterparty_name or "").strip()
        if name and word_match(word, name) and name not in names:
            names.append(name)
    return names


# ======================================================================================================
# Агрегаты: по категории, контрагенту, месяцу, сезону (docs/10, разделы 2.4 и 2.6)
# ======================================================================================================

GroupBy = Literal["category", "counterparty", "month", "season"]


@dataclass(frozen=True)
class Group:
    key: str
    amount: Decimal
    count: int
    share_percent: Decimal  # доля от итога, одна цифра после запятой


def spend_key(row: Any) -> str:
    key = getattr(row, "spending", None)
    if key:
        return key
    return spending_category(
        mcc=getattr(row, "mcc", None),
        bank_category=getattr(row, "category", None),
        direction=row.direction,
        counterparty_name=getattr(row, "counterparty_name", "") or "",
        purpose=getattr(row, "purpose", "") or "",
    )[0]


def expenses(rows: Iterable[Any]) -> list[Any]:
    """Только расходы: списания, кроме движения между своими счетами (перевод себе, депозит, покупка валюты)."""
    return [r for r in rows if r.direction == "debit" and spend_key(r) != "transfer"]


def group_key(row: Any, by: GroupBy) -> str:
    day = _day(row.booked_at)
    if by == "category":
        return spend_key(row)
    if by == "counterparty":
        return (getattr(row, "counterparty_name", "") or "").strip() or "—"
    if by == "month":
        return month_key(day)
    return season_key(day)


def percent(part: Decimal, whole: Decimal) -> Decimal:
    if whole == 0:
        return D("0.0")
    return (part * 100 / whole).quantize(D("0.1"), rounding=ROUND_HALF_UP)


def group_rows(rows: Iterable[Any], by: GroupBy) -> tuple[list[Group], Decimal]:
    """Группы по убыванию суммы и общий итог. Сумма групп равна итогу — на это есть тест."""
    sums: dict[str, Decimal] = {}
    counts: dict[str, int] = {}
    for row in rows:
        key = group_key(row, by)
        sums[key] = sums.get(key, Z) + row.amount
        counts[key] = counts.get(key, 0) + 1
    total = q(sum(sums.values(), Z))
    ordered = sorted(sums, key=lambda k: (-sums[k], k)) if by in ("category", "counterparty") else sorted(sums)
    return [Group(k, q(sums[k]), counts[k], percent(sums[k], total)) for k in ordered], total


@dataclass(frozen=True)
class Trend:
    """Категория против обычного: текущий месяц и среднее за три предыдущих."""

    key: str
    current: Decimal
    usual: Decimal  # среднее за три предыдущих месяца
    diff: Decimal  # current − usual
    diff_percent: Decimal | None  # None — раньше трат в категории не было
    direction: Literal["up", "down", "same"]


def trends(rows: Iterable[Any], month: date, *, months_back: int = 3, min_diff: Decimal = D("10.00")) -> list[Trend]:
    """«Больше и меньше обычного»: расходы категории за месяц `month` против среднего за три предыдущих месяца."""
    current_key = month_key(month)
    previous = [month_key(add_months(month_start(month), -i)) for i in range(1, months_back + 1)]
    now: dict[str, Decimal] = {}
    before: dict[str, Decimal] = {}
    for row in expenses(rows):
        mk = month_key(_day(row.booked_at))
        key = spend_key(row)
        if mk == current_key:
            now[key] = now.get(key, Z) + row.amount
        elif mk in previous:
            before[key] = before.get(key, Z) + row.amount
    out: list[Trend] = []
    for key in sorted(set(now) | set(before)):
        current = q(now.get(key, Z))
        usual = q(before.get(key, Z) / months_back)
        diff = q(current - usual)
        pct = None if usual == 0 else (diff * 100 / usual).quantize(D("1"), rounding=ROUND_HALF_UP)
        direction: Literal["up", "down", "same"] = "same" if abs(diff) < min_diff else ("up" if diff > 0 else "down")
        out.append(Trend(key, current, usual, diff, pct, direction))
    return sorted(out, key=lambda t: (-abs(t.diff), t.key))


# ======================================================================================================
# Кредит: график, остаток, досрочное погашение (docs/10, раздел 2.9)
# ======================================================================================================


@dataclass(frozen=True)
class LoanRow:
    n: int
    due: date
    payment: Decimal
    principal: Decimal
    interest: Decimal
    balance: Decimal  # остаток основного долга после платежа


def annuity_payment(principal: Decimal, rate_percent: Decimal, months: int) -> Decimal:
    """Ежемесячный платёж равными суммами: P·r / (1 − (1 + r)^−n), r — месячная ставка."""
    if months <= 0:
        raise ValueError("срок кредита должен быть больше нуля")
    r = D(rate_percent) / D(1200)
    if r == 0:
        return q(D(principal) / months)
    factor = (1 + r) ** months
    return q(D(principal) * r * factor / (factor - 1))


def loan_schedule(
    principal: Decimal,
    rate_percent: Decimal,
    months: int,
    first_due: date,
    *,
    payment: Decimal | None = None,
    start_n: int = 1,
) -> list[LoanRow]:
    """График платежей. Проценты — на остаток долга; последний платёж закрывает долг до копейки, поэтому сумма
    основного долга по графику всегда равна телу кредита."""
    balance = q(principal)
    pay = q(payment) if payment is not None else annuity_payment(balance, rate_percent, months)
    r = D(rate_percent) / D(1200)
    rows: list[LoanRow] = []
    due = first_due
    n = start_n
    limit = max(months, 1) * 4 + 12  # защита от слишком маленького платежа: график не бесконечный
    while balance > 0 and len(rows) < limit:
        interest = q(balance * r)
        last = len(rows) + 1 >= months and payment is None
        part = balance if last or pay - interest >= balance else q(pay - interest)
        if part <= 0:
            raise ValueError("платёж меньше процентов: долг не уменьшается")
        balance = q(balance - part)
        rows.append(LoanRow(n, due, q(part + interest), part, interest, balance))
        due = add_months(first_due, len(rows))
        n += 1
    return rows


def interest_total(rows: Iterable[LoanRow]) -> Decimal:
    return q(sum((r.interest for r in rows), Z))


EarlyMode = Literal["reduce_payment", "reduce_term"]


@dataclass(frozen=True)
class EarlyRepayment:
    mode: str
    amount: Decimal
    balance_before: Decimal
    balance_after: Decimal
    interest_before: Decimal  # проценты до конца срока по прежнему графику
    interest_after: Decimal
    saved: Decimal  # сколько процентов экономится
    payment_before: Decimal
    payment_after: Decimal
    last_due_before: date
    last_due_after: date
    payments_before: int
    payments_after: int
    rows: list[LoanRow] = field(default_factory=list)


def early_repayment(
    remaining: Sequence[LoanRow], rate_percent: Decimal, amount: Decimal, mode: EarlyMode
) -> EarlyRepayment:
    """Досрочный платёж в счёт основного долга: либо меньше платёж при том же сроке, либо тот же платёж и срок короче.

    `remaining` — ещё не оплаченные строки графика. Досрочный платёж уменьшает остаток долга сегодня; очередной
    платёж по графику остаётся в свою дату.
    """
    if not remaining:
        raise ValueError("кредит уже погашен")
    first = remaining[0]
    balance_before = q(first.balance + first.principal)
    amount = q(amount)
    if amount <= 0 or amount >= balance_before:
        raise ValueError("сумма досрочного платежа должна быть больше нуля и меньше остатка долга")
    balance_after = q(balance_before - amount)
    payment_before = max(r.payment for r in remaining[:-1]) if len(remaining) > 1 else first.payment
    if mode == "reduce_payment":
        rows = loan_schedule(balance_after, rate_percent, len(remaining), first.due, start_n=first.n)
    elif mode == "reduce_term":
        rows = loan_schedule(
            balance_after, rate_percent, len(remaining), first.due, payment=payment_before, start_n=first.n
        )
    else:
        raise ValueError(f"неизвестный вариант: {mode}")
    before, after = interest_total(remaining), interest_total(rows)
    return EarlyRepayment(
        mode=mode,
        amount=amount,
        balance_before=balance_before,
        balance_after=balance_after,
        interest_before=before,
        interest_after=after,
        saved=q(before - after),
        payment_before=payment_before,
        payment_after=max(r.payment for r in rows[:-1]) if len(rows) > 1 else rows[0].payment,
        last_due_before=remaining[-1].due,
        last_due_after=rows[-1].due,
        payments_before=len(remaining),
        payments_after=len(rows),
        rows=rows,
    )


def full_repayment_amount(remaining: Sequence[LoanRow], rate_percent: Decimal, last_paid: date, on: date) -> Decimal:
    """Полное погашение на дату: остаток долга и проценты за дни с последнего платежа (год — 365 дней)."""
    if not remaining:
        return Z
    balance = q(remaining[0].balance + remaining[0].principal)
    days = max(0, (on - last_paid).days)
    return q(balance + balance * D(rate_percent) / D(100) * days / D(365))


# ======================================================================================================
# Карты с кэшбэком (docs/10, раздел 2.8)
# ======================================================================================================


@dataclass(frozen=True)
class CardProductRule:
    id: str
    title: str
    rates: dict[str, Decimal]  # категория → процент возврата
    base_rate: Decimal  # процент на остальные покупки
    monthly_cap: Decimal  # предел возврата в месяц
    monthly_fee: Decimal  # плата за обслуживание в месяц
    min_turnover: Decimal = Z  # оборот в месяц, ниже которого возврата нет
    note: str = ""


@dataclass(frozen=True)
class CashbackLine:
    key: str  # категория
    spend: Decimal  # покупки в категории за период
    rate: Decimal  # процент возврата
    cashback: Decimal  # возврат до предела


@dataclass(frozen=True)
class CashbackResult:
    product_id: str
    months: int  # сколько месяцев в расчёте
    lines: list[CashbackLine]
    gross: Decimal  # возврат без предела и условий, за период
    cashback: Decimal  # возврат с пределом и условием по обороту, за период
    fee: Decimal  # обслуживание за период
    net: Decimal  # возврат − обслуживание, за период
    net_month: Decimal
    net_year: Decimal
    capped_months: int  # в скольких месяцах возврат упёрся в предел
    below_turnover_months: int  # в скольких месяцах оборот ниже условия — возврата нет


def cashback_for(product: CardProductRule, spend: dict[str, dict[str, Decimal]]) -> CashbackResult:
    """Чистая выгода карты, «если бы те же покупки были оплачены этой картой».

    `spend` — месяц → категория → сумма покупок по карте. Возврат считается по месяцам: с пределом возврата
    и условием по обороту, затем вычитается плата за обслуживание.
    """
    months = sorted(spend)
    per_cat_spend: dict[str, Decimal] = {}
    per_cat_back: dict[str, Decimal] = {}
    gross = cashback = Z
    capped = below = 0
    for month in months:
        month_gross = Z
        turnover = q(sum(spend[month].values(), Z))
        for key, amount in spend[month].items():
            rate = product.rates.get(key, product.base_rate)
            back = q(amount * rate / 100)
            per_cat_spend[key] = per_cat_spend.get(key, Z) + amount
            per_cat_back[key] = per_cat_back.get(key, Z) + back
            month_gross += back
        gross += month_gross
        if turnover < product.min_turnover:
            below += 1
            continue
        if month_gross > product.monthly_cap:
            capped += 1
            month_gross = product.monthly_cap
        cashback += month_gross
    n = len(months)
    fee = q(product.monthly_fee * n)
    net = q(cashback - fee)
    net_month = q(net / n) if n else Z
    lines = [
        CashbackLine(k, q(per_cat_spend[k]), product.rates.get(k, product.base_rate), q(per_cat_back[k]))
        for k in sorted(per_cat_spend, key=lambda k: (-per_cat_back[k], k))
    ]
    return CashbackResult(product.id, n, lines, q(gross), q(cashback), fee, net, net_month, q(net_month * 12), capped,
                          below)  # fmt: skip


def card_spend_by_month(rows: Iterable[Any], months: Sequence[str]) -> dict[str, dict[str, Decimal]]:
    """Покупки по карте (операции с кодом MCC, кроме снятия наличных) по месяцам и категориям."""
    out: dict[str, dict[str, Decimal]] = {m: {} for m in months}
    for row in rows:
        if row.direction != "debit" or not getattr(row, "mcc", None):
            continue
        key = spend_key(row)
        if key == "cash":
            continue
        mk = month_key(_day(row.booked_at))
        if mk in out:
            out[mk][key] = out[mk].get(key, Z) + row.amount
    return out


# ======================================================================================================
# Находки «как сэкономить» (docs/10, раздел 2.7)
# ======================================================================================================


@dataclass(frozen=True)
class TariffPlan:
    id: str
    title: str
    monthly_fee: Decimal
    payment_fee: Decimal  # комиссия за платёж в другой банк
    free_payments: int = 0  # сколько платежей в месяц включено в пакет
    cash_percent: Decimal = D("0")  # комиссия за снятие наличных, %
    payment_percent: Decimal = D("0")  # комиссия за платёж процентом от суммы: не меньше min и не больше max
    payment_min: Decimal | None = None
    payment_max: Decimal | None = None


def percent_fee(plan: TariffPlan, amount: Decimal) -> Decimal:
    fee = q(plan.payment_fee + amount * plan.payment_percent / 100)
    fee = max(fee, plan.payment_min) if plan.payment_min is not None else fee
    return q(min(fee, plan.payment_max) if plan.payment_max is not None else fee)


def plan_cost(plan: TariffPlan, payments_by_month: dict[str, int], cash_by_month: dict[str, Decimal],
              amounts_by_month: dict[str, list[Decimal]] | None = None) -> Decimal:  # fmt: skip
    """Сколько стоил бы пакет при тех же операциях: абонентская плата, платежи сверх включённых, снятие наличных.
    Комиссия процентом считается по суммам платежей (`amounts_by_month`)."""
    total = Z
    for month in sorted(set(payments_by_month) | set(cash_by_month)):
        paid = max(0, payments_by_month.get(month, 0) - plan.free_payments)
        if plan.payment_percent > 0 and amounts_by_month is not None:
            fees = sum((percent_fee(plan, a) for a in amounts_by_month.get(month, [])[plan.free_payments :]), Z)
        else:
            fees = plan.payment_fee * paid
        total += plan.monthly_fee + fees + q(cash_by_month.get(month, Z) * plan.cash_percent / 100)
    return q(total)


@dataclass(frozen=True)
class Subscription:
    name: str
    amount: Decimal  # обычное ежемесячное списание
    months: int  # в скольких месяцах подряд встретилось
    yearly: Decimal


def subscriptions(rows: Iterable[Any], *, min_months: int = 3) -> list[Subscription]:
    """Регулярные списания одному продавцу: одна и та же сумма по карте три месяца подряд и больше."""
    seen: dict[tuple[str, Decimal], set[str]] = {}
    for row in rows:
        if row.direction != "debit" or not getattr(row, "mcc", None):
            continue
        name = (row.counterparty_name or "").strip()
        if not name:
            continue
        seen.setdefault((name, q(row.amount)), set()).add(month_key(_day(row.booked_at)))
    out = []
    for (name, amount), months in seen.items():
        if len(months) >= min_months:
            out.append(Subscription(name, amount, len(months), q(amount * 12)))
    return sorted(out, key=lambda s: (-s.yearly, s.name))


@dataclass(frozen=True)
class Duplicate:
    name: str
    amount: Decimal
    first: date
    second: date


def possible_duplicates(rows: Iterable[Any], *, days: int = 2) -> list[Duplicate]:
    """Похожие на двойные оплаты: тому же продавцу та же сумма по карте в пределах двух дней."""
    last: dict[tuple[str, Decimal], date] = {}
    out: list[Duplicate] = []
    ordered = sorted((r for r in rows if r.direction == "debit" and getattr(r, "mcc", None)), key=lambda r: r.booked_at)
    for row in ordered:
        name = (row.counterparty_name or "").strip()
        key = (name, q(row.amount))
        day = _day(row.booked_at)
        if name and key in last and (day - last[key]).days <= days:
            out.append(Duplicate(name, key[1], last[key], day))
        last[key] = day
    return out


def min_balance(opening: Decimal, rows: Iterable[Any], date_from: date, date_to: date) -> Decimal:
    """Наименьший остаток за период: остаток на начало и движение по дням. `rows` — операции периода по порядку."""
    balance = low = q(opening)
    for row in sorted(rows, key=lambda r: r.booked_at):
        day = _day(row.booked_at)
        if day < date_from or day > date_to:
            continue
        balance += row.amount if row.direction == "credit" else -row.amount
        low = min(low, balance)
    return q(low)


def deposit_income(amount: Decimal, rate_percent: Decimal, days: int) -> Decimal:
    """Доход по депозиту без капитализации: сумма × ставка × дни / 365."""
    return q(D(amount) * D(rate_percent) / D(100) * D(days) / D(365))


def daterange_days(date_from: date, date_to: date) -> int:
    return (date_to - date_from + timedelta(days=1)).days
