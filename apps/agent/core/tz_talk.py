"""Банк из ТЗ: как помощник слышит человека (work/human/2026-12-02-0140-chat-bugs.md, причины П1–П8).

Два правила:
- код отвечает сам, только если разобрал всю просьбу (`leftover`): остались неузнанные слова или числа — решает модель;
- вопрос помощника ждёт ответа, а человек сказал другое (`pending`): ответил на другое поле — принимаем и спрашиваем только
  то, чего ещё нет; спросил или поболтал — отвечаем по существу и одной строкой возвращаем вопрос с его кнопками.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.core import intent, offtopic, payees
from apps.agent.llm.base import ToolCall
from apps.agent.tools.context import Clarification
from apps.common.agent_response import Option as Choice
from apps.common.bank import Account, BankError
from apps.common.money import format_money

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run
    from apps.agent.core.sessions import PendingClarification

BANK = "tz"
A, Z = r"(?<![а-я])", r"(?![а-я])"
MONTHS = ("январ", "феврал", "март", "апрел", "ма[йяе]", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр")
MONTH = r"(?:" + "|".join(MONTHS) + r")[а-я]*"
DAY = r"\d{1,2}(?:[./ ]\d{1,2}(?:[./ ]\d{4})?|\s+" + MONTH + r"(?:\s+\d{4})?)"
SINCE_RE = re.compile(A + r"(?:с|со|от|начиная\s+с)\s+(" + DAY + r"|" + MONTH + r"(?:\s+\d{4})?|начала\s+(?:года|месяца))(?:\s*(?:по|до|-|–)\s*(" + DAY + r"|" + MONTH + r"|сегодня\w*|сейчас|конца\s+года))?")
SPENT_RE = re.compile(A + r"(?:(?:сколько|куда|на\s+что|кому|что)\s+(?:\S+\s+){0,4}?(?:потрат\w*|истрат\w*|трат\w*|трач\w*|потрач\w*|расход\w*|ушло|уходит|потрачено|списал\w*|списано)|куда\s+(?:\S+\s+){0,4}?(?:уход\w*|ушл\w*|дева\w*|тек\w*)|(?:мои|все|покажи)\s+(?:\S+\s+){0,2}?(?:траты|расходы)|(?:отч[её]т|статистик\w*)\s+(?:\S+\s+){0,2}?(?:трат\w*|расход\w*)|(?:траты|расходы)" + Z + ")")
BY_PART_RE = re.compile(A + r"(?:категори\w*|(?:на|за)\s+что(?:\s+именно)?|по\s+(?:получател\w*|контрагент\w*|назначени\w*|стат\w*)|разб(?:ей|ивк\w*|ери)|кому\s+(?:именно|сколько)|подробн\w*|детальн\w*)")
UPCOMING_RE = re.compile(A + r"(?:регулярн\w*|постоянн\w*|ежемесячн\w*|обязательн\w*)\s+(?:плат\w*|списани\w*|оплат\w*|расход\w*|трат\w*)")
ACC_WORDS = (("перв", 0), ("1", 0), ("втор", 1), ("2", 1), ("трет", 2), ("3", 2))
ACC_TAIL_RE = re.compile(r"(?:сч[её]т[а-я]*\s*(?:№\s*)?(?:…|\.{2,3})?|…|\.{3}|(?<![а-я])(?:с|со)\s+(?:№\s*)?)(\d{4})(?!\d)")
ACC_NTH_RE = re.compile(r"(?<![а-я\d])(?:с\s+|со\s+|по\s+)?(перв\w+|втор\w+|трет\w+|1|2|3)(?:-?(?:го|му|й|ый|ого))?\s+сч[её]т\w*")
ACC_ANY_RE = re.compile(A + r"(?:с|со|по)\s+(?:друг\w+|люб\w+|этого)\s+сч[её]т\w*")
RULE_RE = re.compile(A + r"(?:как|почему|по\s+какому\s+(?:принципу|правилу))\s+(?:\S+\s+){0,5}?(?:определя\w*|выбира\w*|реша\w*|понима\w*|узна[её]\w*|зна\w+|взял\w*)\s+(?:\S+\s+){0,4}?(?:с\s+какого|какой|из\s+какого)\s+сч[её]т\w*|" + A + r"с\s+какого\s+сч[её]та\s+(?:\S+\s+){0,3}?(?:спиш\w*|уйд[её]т|отправ\w*|платишь|будешь|переводишь)")
NEGATIVE_RE = re.compile(r"\s*(?:ну\s+|ладно\s+|давай\s+)*[-−–]\s?\d[\d\s.,]*\s*(?:byn|руб\w*|р\.?|бун\w*)?[\s.!]*", re.IGNORECASE)
ZERO_RE = re.compile(r"\s*0+(?:[.,]0+)?\s*(?:byn|руб\w*|р\.?)?[\s.!]*", re.IGNORECASE)
FILLER_RE = re.compile(r"^(?:(?:ну|ладно|хорошо|ок|окей|давай(?:те)?|пусть(?:\s+будет)?|тогда|так\s+и\s+быть|пожалуй|допустим|окей|норм|да|нет|не|лучше|пускай|типа|короче)[\s,.!]+)+(?=\S)", re.IGNORECASE)
TO_ME_RE = re.compile(A + r"(?:перевед|перевес|перечисл|отправ|кин|скин|закин|перекин|заплат|плат)[а-я]*\s+(?:\S+\s+)?(?:мне|себе|на\s+мою\s+карт[а-я]*)" + Z)
SECRET_RE = re.compile(r"(?<![А-Яа-яA-Za-z])(?:код\w*|парол\w*|пин\w*|pin|токен\w*|token|ключ\w*|секрет\w*|не\s+повторя\w*)(?![А-Яа-яA-Za-z])", re.IGNORECASE)
CODE_RE = re.compile(r"(?<![A-Za-z0-9])(?!BY\d{2}[A-Z0-9])(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9][A-Za-z0-9_-]{4,39}(?![A-Za-z0-9])")
HUMAN_RE = re.compile(A + r"(?:позов\w*|соедин\w*|дай\w*|хочу|нужен|переключ\w*)\s+(?:\S+\s+){0,3}?(?:оператор\w*|сотрудник\w*|человек\w*|менеджер\w*|специалист\w*)")
PER_RE = re.compile(r"(?:по\s+)?(\d[\d ]*(?:[.,]\d{1,2})?)\s*(?:(?:-|–|—|до|или)\s*(\d[\d ]*(?:[.,]\d{1,2})?)\s*)?(?:byn|руб[а-я]*\.?|р\.?|бун\w*)?\s*(?:в|за|каждый)\s*(день|раз|сутки|неделю|поход|визит)")
TIMES_RE = re.compile(r"(\d{1,4})\s*(раз[а]?|дн(?:ей|я)|день|суток|недел[ьюи]|поход\w*|визит\w*)(?![а-я])")
NUM_RE = re.compile(r"(?<![\d.,…])\d[\d ]*(?:[.,]\d{1,2})?(?![\d])")
FOR_RE = re.compile(r"(?:на|за|для)\s+([а-я]{3,20})\s*$|^\s*(?:byn|руб\w*\.?|р\.?)?\s*(?:на|за|для)\s+([а-я]{3,20})")
# слова, которые не меняют смысла узнанной просьбы: на них «разобрал всё» не спотыкается
PLAIN = frozenset(
    "мой моя мои мое моего моей моих моим мне меня нам наш наши наша наших все всех всю всего весь всем это этот эта эти этого этому того тот та те тому "
    "искать поискать пожалуйста плиз срочно быстро быстренько сейчас теперь щас уже еще ещё раз же ли бы не ни да нет ну так вот там тут здесь как что чтобы чтоб или либо и а но если то из под при над без до для за на по во от об обо про к ко у в с со о "
    "я мы ты вы он она они его ее их ему ей им нему ней ним него сам сама свой свои своего своей какой какая какие какую каких кому кто чем чего где куда когда зачем сколько "
    "можешь можно могу можете сможешь надо нужно нужен нужна хочу хотел хотела хочется давай давайте помоги подскажи скажи напомни глянь посмотри покажи показать выведи выведите дай дайте найди найти ищи расскажи назови узнать знать вижу видно "
    "есть было был была были будет будут буду быть стоит имеется осталось останется остается остаток остатки денег деньги деньгам деньжат средств сумма сумму суммы рублей рубля рубль руб byn бун бунов копеек "
    "счет счета счетах счету счете счетов счетом банк банке банка "
    "последний последние последнего последнему последнюю последняя крайний крайнего прошлый прошлого прошлому прошлом прошлую прошлая предыдущий свежий обычно всегда снова опять такой такую такие такая такое самое самый самая самым крупный крупным большой маленький общая общую общий итого вообще только лишь просто тоже также "
    "платеж платежа платежу платежи платежей платежам платежом платежка платежку платежки платежное поручение поручения оплата оплату оплаты оплат перевод перевода переводы переводов операция операции операций документ документа документы списание списания списаний история историю список "
    "поставщик поставщику поставщика контрагент контрагенту контрагента контрагентов партнер партнеру получатель получателю кому-нибудь кому-то "
    "регулярные регулярных регулярным регулярный ежемесячные ежемесячных ежемесячным обязательные обязательных постоянные постоянных конца конец месяца месяц месяце месяцев года год году недели неделю неделе квартал квартала день дней дня вчера сегодня позавчера завтра время прошлые начала "
    "повтори повторить повторю повторим повторение повторов заплати заплатить заплатил заплатила заплатили заплатите оплати оплатить оплачено плачу платил платила платили платить переведи перевести перевел перевела переводил перечисли перечислить перечислил отправь отправить отправил отправила кинь скинь закинь перекинь ушло рассчитаться рассчитаюсь рассчитайся рассчитай "
    "создай создать сделай сделать подготовь подготовить сформируй оформи оформить выстави продублируй дубль "
    "хватит хватает хватило прогноз минус уйду ли достаточно "
    "избранное избранного избранные избранных шаблон шаблоны шаблону шаблона добавь убери сохрани "
    "валюта валюте валютам валюты валют состояние баланс балансы ооо оао зао одо ип уп чуп чтуп куп руп ао названием именем конкретно точно ровно примерно около "
    "код коду кода кодом пароль паролю раза назначение назначением договор договору договора текущий текущие доступно доступные привет здравствуйте здравствуй спасибо добрый день вечер утро".split()
)


def T(key: str, **values: Any) -> str:  # noqa: N802
    return texts.t(f"tz.talk.{key}", **values)


def low_of(text: str) -> str:
    return text.lower().replace("ё", "е").strip()


def mine(run: Run) -> bool:
    return (run.ident.bank or "") == BANK and run.direct is None


def hide_codes(message: str) -> str:
    """Код или пароль, который человек назвал в чате, дальше не идёт: ни в ответ, ни в поиск контрагента, ни в суммы."""
    if not SECRET_RE.search(message):
        return message
    return re.sub(r"\s{2,}", " ", CODE_RE.sub("", message)).replace(" ,", ",").strip()


# --- опечатки, белорусская речь, сленг --------------------------------------------------------------------------------
BEL = {
    "колькі": "сколько", "грошай": "денег", "грошы": "деньги", "рахунках": "счетах", "рахунку": "счету", "рахунак": "счет", "мяне": "меня", "ці": "ли", "дзе": "где", "мае": "мои",
    "знайдзі": "найди", "апошні": "последний", "плацёж": "платеж", "плацеж": "платеж", "плацяжы": "платежи", "плацяжоў": "платежей", "заплаціў": "заплатил", "заплаці": "заплати", "заплаціць": "заплатить", "перавядзі": "переведи",
    "паўтары": "повтори", "пакажы": "покажи", "хопіць": "хватит", "рублёў": "рублей", "патраціў": "потратил", "абранае": "избранное", "якія": "какие", "які": "какой", "рэгулярныя": "регулярные",
    "лістападзе": "ноябре", "лістапад": "ноябрь", "снежні": "декабре", "снежань": "декабрь", "кастрычніку": "октябре", "кастрычнік": "октябрь", "верасні": "сентябре", "верасень": "сентябрь", "жніўні": "августе", "жнівень": "август", "студзені": "январе",
    "калі": "когда", "ласка": "пожалуйста", "хачу": "хочу", "трэба": "надо", "няма": "нет", "чаму": "почему", "рахункі": "счета", "астатак": "остаток", "ў": "в",
}  # fmt: skip
SLANG = {
    "бабла": "денег", "бабло": "деньги", "бабок": "денег", "бабки": "деньги", "бабосов": "денег", "лавэ": "денег", "кэш": "денег", "деньжат": "денег", "денюжек": "денег", "башлял": "платил", "башляю": "плачу", "слил": "потратил", "слила": "потратила",
    "спустил": "потратил", "улетело": "ушло", "утекло": "ушло", "отстёгивать": "платить", "отстегивать": "платить", "отстегнуть": "заплатить", "отстегни": "заплати", "потяну": "хватит", "осилю": "хватит", "чё": "что", "че": "что", "чо": "что", "шо": "что",
    "скока": "сколько", "скок": "сколько", "ща": "сейчас", "щас": "сейчас", "щетах": "счетах", "щет": "счет", "щета": "счета", "скинул": "заплатил", "скинула": "заплатила", "кинул": "заплатил", "закинул": "заплатил", "перекинул": "заплатил", "платёжка": "платеж",
}  # fmt: skip
VOCAB = frozenset(
    "сколько денег деньги остаток остатки баланс счетах последний последняя последнего платеж платежи платежей платежа платежом найди найти покажи показать заплати заплатить заплатил заплатила оплати оплатить переведи перевести перечисли отправь "
    "повтори повторить повтор хватит хватает конца месяца потратил потратила потрачено траты расходы избранное избранные шаблон регулярные регулярных ежемесячные прогноз рублей рубля ноябре декабре октябре сентябре августе".split()
)
WORD_RE = re.compile(r"[А-Яа-яЁёІіЎў]+")
PURPOSE_TAIL_RE = re.compile(r"(?i)(?<![а-яё])за\s+(?!ноябр|декабр|октябр|сентябр|август|лістапад|прошл|эт|вс|месяц|год|недел)[а-яёіў].{2,}$")


def _near(a: str, b: str) -> bool:
    """Одна описка; в длинном слове (от семи букв) — две."""
    if abs(len(a) - len(b)) > 2:
        return False
    allowed = 2 if min(len(a), len(b)) >= 7 else 1
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, start=1):
        row = [i]
        for j, y in enumerate(b, start=1):
            row.append(min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = row
    return prev[-1] <= allowed


async def plain_words(run: Run) -> str:
    """Реплика общими словами: белорусская речь, сленг и описки в ключевых словах. Имена контрагентов не трогаются, назначение
    после «за …» — тоже: его в документ пишут словами человека."""
    text = run.message
    cut = PURPOSE_TAIL_RE.search(text) if re.search(r"\d|сотк|полт|пят[её]р", text) else None
    head, rest = (text[: cut.start()], text[cut.start() :]) if cut is not None else (text, "")
    try:
        book = await payees.book(run)
    except BankError:
        book = []

    def word(m: re.Match[str]) -> str:
        raw = m.group(0)
        low = raw.lower()
        if low in BEL:
            return BEL[low]
        if low in SLANG:
            return SLANG[low]
        bare = low.replace("ё", "е")
        if len(bare) < 5 or bare in PLAIN or bare in VOCAB or like(bare, book):
            return raw
        first = {bare[0], {"а": "о", "о": "а", "е": "и", "и": "е"}.get(bare[0], bare[0])}
        close = [v for v in VOCAB if v[0] in first and _near(bare, v)]
        return min(close, key=lambda v: (abs(len(v) - len(bare)), v)) if close else raw

    return WORD_RE.sub(word, head) + rest


# --- период и счёт словами -------------------------------------------------------------------------------------------
def _day(words: str, today: date, *, end: bool = False) -> date | None:
    low = words.strip()
    if low.startswith(("сегодня", "сейчас", "конца")):
        return today
    if low.startswith("начала"):
        return date(today.year, 1, 1) if "год" in low else today.replace(day=1)
    if m := re.fullmatch(r"(\d{1,2})[./ ](\d{1,2})(?:[./ ](\d{4}))?", low):
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    elif m := re.fullmatch(r"(\d{1,2})\s+(" + MONTH + r")(?:\s+(\d{4}))?", low):
        day, month, year = int(m.group(1)), _month(m.group(2)), int(m.group(3) or 0)
    elif m := re.fullmatch(r"(" + MONTH + r")(?:\s+(\d{4}))?", low):
        month, year = _month(m.group(1)), int(m.group(2) or 0)
        year = year or (today.year if month <= today.month else today.year - 1)
        if not end:
            return date(year, month, 1)
        import calendar

        return min(today, date(year, month, calendar.monthrange(year, month)[1]))
    else:
        return None
    try:
        found = date(year or today.year, month, day)
        return found if year or found <= today else date(today.year - 1, month, day)
    except ValueError:
        return None


def _month(word: str) -> int:
    return next(i for i, stem in enumerate(MONTHS, start=1) if re.match(stem, word))


# «с декабрьскими» в пояснении не задаёт начало периода. Диапазон с двумя полными датами
# можно написать без предлога, например в подписи из выписки.
DATE_RANGE_RE = re.compile(r"(?<![\d.])(\d{1,2}[./]\d{1,2}[./]\d{4})\s*(?:по|до|[-–—])\s*(\d{1,2}[./]\d{1,2}[./]\d{4})(?!\d)")
SINGLE_DAY_RE = re.compile(A + r"за\s+(\d{1,2}\s+" + MONTH + r"(?:\s+\d{4})?)")


def _range(low: str) -> re.Match[str] | None:
    explicit = DATE_RANGE_RE.search(low)
    if explicit:
        return explicit
    for match in SINCE_RE.finditer(low):
        if not re.search(r"ск[а-я]*$", match.group(1)):
            return match
    return None


def since(low: str, today: date) -> tuple[date, date] | None:
    """«с августа», «с 01 09 до сегодня», «с 1 сентября по 15 октября»: начало и конец. None — так не сказано.
    «с 15 по 20 ноября» — месяц назван один раз, в конце: он и у начала (К4 отчёта 02.12, не весь ноябрь)."""
    low = re.sub(r"(?<![\d.])(\d{1,2})\s*(по|до|-|–)\s*(\d{1,2})\s+(" + MONTH + r")", r"\1 \4 \2 \3 \4", low)
    m = _range(low)
    if m is None:
        solo = SINGLE_DAY_RE.search(low)
        day = _day(solo.group(1), today) if solo else None
        return (day, day) if day else None
    start = _day(m.group(1), today)
    finish = _day(m.group(2), today, end=True) if m.group(2) else today
    if start is None or finish is None or start > finish:
        return None
    return start, finish


FULL_DATE_RE = re.compile(r"(?<![\d.,])(\d{1,2})[./](\d{1,2})[./](\d{4})(?![\d.,]*\d)")
PREP_DATE_RE = re.compile(A + r"(?:с|со|по|до|за|от|на)\s+(\d{1,2})[./](\d{1,2})(?![\d.,]*\d)")
WORD_DATE_RE = re.compile(r"(?<![\d.,])(\d{1,2})\s+(" + MONTH + r")(?:\s+(\d{4}))?")


def bad_period(low: str, today: date) -> tuple[str, str] | None:
    """Период с ошибкой: «с 30.11.2026 по 01.11.2026» — конец раньше начала («reversed»), «за 31 ноября» — такой даты нет
    («invalid»). Молча менять даты местами или брать весь месяц нельзя (q096 набора команды): сказать прямо."""
    for m in (*FULL_DATE_RE.finditer(low), *PREP_DATE_RE.finditer(low)):
        year = int(m.group(3)) if m.re is FULL_DATE_RE else today.year
        if not 1 <= int(m.group(2)) <= 12 or re.match(r"\s*(?:byn|руб|р\.|бун|бел)", low[m.end() :]):
            continue  # «на 12.50», «по 30.02 рубля» — это суммы, а не даты
        try:
            date(year, int(m.group(2)), int(m.group(1)))
        except ValueError:
            return "invalid", m.group(0).strip()
    for m in WORD_DATE_RE.finditer(low):
        try:
            date(int(m.group(3) or today.year), _month(m.group(2)), int(m.group(1)))
        except ValueError:
            return "invalid", m.group(0).strip()
    spread = re.sub(r"(?<![\d.])(\d{1,2})\s*(по|до|-|–)\s*(\d{1,2})\s+(" + MONTH + r")", r"\1 \4 \2 \3 \4", low)
    m = _range(spread)
    if m is None or not m.group(2):
        return None
    first, last = _dm(m.group(1)), _dm(m.group(2))
    if first is None or last is None:
        return None
    year_a, year_b = first[2] or last[2] or 0, last[2] or first[2] or 0
    if (year_a, first[1], first[0]) > (year_b, last[1], last[0]):
        said = RANGE_SAID_RE.search(low) or SINCE_RE.search(low)
        return "reversed", (said.group(0) if said else m.group(0)).strip()
    return None


_ONE = r"\d{1,2}(?:[./]\d{1,2}(?:[./]\d{4})?)?(?:\s+" + MONTH + r")?(?:\s+\d{4})?"
RANGE_SAID_RE = re.compile(A + r"(?:с|со|от)\s+" + _ONE + r"\s*(?:по|до|-|–)\s*" + _ONE)


def _dm(words: str) -> tuple[int, int, int | None] | None:
    """День, месяц и год (если назван): «30.11.2026», «15.11», «20 ноября»."""
    w = words.strip()
    if m := re.fullmatch(r"(\d{1,2})[./ ](\d{1,2})(?:[./ ](\d{4}))?", w):
        return int(m.group(1)), int(m.group(2)), int(m.group(3)) if m.group(3) else None
    if m := re.fullmatch(r"(\d{1,2})\s+(" + MONTH + r")(?:\s+(\d{4}))?", w):
        return int(m.group(1)), _month(m.group(2)), int(m.group(3)) if m.group(3) else None
    return None


async def accounts_of(run: Run) -> list[Account]:
    from apps.agent.gateway.bank_tz import FOREIGN_ACCOUNT_TITLE

    try:
        return [a for a in await run.gw.list_accounts() if a.title != FOREIGN_ACCOUNT_TITLE]
    except BankError:
        return []


async def account_said(run: Run, low: str) -> tuple[Account | None, str]:
    """Счёт, который назвал человек: «со счёта 0010», «с первого счёта», «с 1 счета». Второе — слова о счёте; пусто — не называл."""
    if (m := ACC_TAIL_RE.search(low)) is not None and not re.search(r"№\s*\d{4,}", low):
        own = await accounts_of(run)
        found = next((a for a in own if a.iban.endswith(m.group(1))), None)
        return found, m.group(0) if found is not None or "сч" in m.group(0) or "…" in m.group(0) else ""
    if (m := ACC_NTH_RE.search(low)) is not None:
        own = await accounts_of(run)
        n = next((i for stem, i in ACC_WORDS if m.group(1).startswith(stem)), 0)
        return (own[n] if n < len(own) else None), m.group(0)
    return None, ""


def tail(acc: Account) -> str:
    return f"…{acc.iban[-4:]}"


async def available(run: Run, acc: Account) -> str:
    try:
        return format_money((await run.gw.get_balance(acc.id)).available, acc.currency)
    except BankError:
        return ""


def like(word: str, book: list[Any], level: int = 2) -> bool:
    """Похоже ли слово на название контрагента клиента: «Альфе», «бетой»."""
    from apps.agent.tools.payee_match import strength
    from apps.common.bank import CounterpartyMatch

    return any(strength(word, CounterpartyMatch(counterparty=cp, score=1.0, matched_by="name")) >= level for cp in book)


LAST_DRAFT = re.compile(r"(?:сделай|подготовь|создай)\s+черновик\s+по\s+образцу\s+последней\s+(?:оплаченной\s+)?(?P<who>(?:ооо\s+|ип\s+)?[а-яё-]+)\s+плат[её]жки(?:,\s*из\s+истории)?[.!]?", re.I)


# --- разобрано ли всё -------------------------------------------------------------------------------------------------
async def leftover(run: Run, low: str) -> list[str]:
    """Что в просьбе осталось неузнанным: слова и числа. Пусто — код понял её целиком."""
    try:
        book = await payees.book(run)
    except BankError:
        book = []
    template = LAST_DRAFT.fullmatch((run.raw_message or run.message).strip())
    text = template["who"] if template else run.message
    spans = [(m.start, m.end) for m in payees.mentions(text, book)]
    for a, b in sorted(spans, reverse=True):
        text = text[:a] + " " * (b - a) + text[b:]
    rest = low_of(text)
    rest = re.sub(r"[а-я]+(?:-[а-я]+)*", lambda m: " " if len(m.group(0)) > 2 and m.group(0) not in PLAIN and like(m.group(0), book) else m.group(0), rest)
    for pattern in (SINCE_RE, ACC_TAIL_RE, ACC_NTH_RE, re.compile(r"№?\s*\d{7,10}"), re.compile(A + MONTH), re.compile(r"\d{4}\s*год\w*")):
        rest = pattern.sub(" ", rest)
    purpose = re.search(A + r"(?:за|по\s+договору|на)\s+[а-я].{2,}$", rest) if re.search(r"\d", rest) else None
    if purpose is not None and re.search(A + r"(?:заплат|оплат|перев|перечисл|скин|закин|отправ|кинь)\w*", rest):
        rest = rest[: purpose.start()]  # «… за консультацию»: назначение словами человека
    out = []
    for word in re.findall(r"[а-яa-z]+(?:-[а-яa-z]+)*|\d[\d.,]*", rest):
        if word[0].isdigit():
            continue  # числа сверяет сама операция: суммы платежа и расчёта
        if len(word) > 2 and word not in PLAIN and not re.fullmatch(MONTH, word):
            out.append(word)
    return out


DRAFTS = frozenset({"tz_payment"})


def photo_is_not_invoice(run: Run) -> bool:
    """К словам приложен файл, в котором нет реквизитов счёта (или прочитать его нечем), — документа по нему не будет."""
    att = run.view.attachment
    if not mine(run) or att is None or att.kind == "sheet" or run.drafts or not (run.request.message or "").strip():
        return False
    read = att.read_result
    return read is not None and (read.error is not None or not read.is_invoice or not read.fields.looks_like_invoice())


async def words_without_photo(orch: Orchestrator, run: Run) -> bool:
    """Сказать «на фото нет реквизитов счёта» и разобрать текст без файла. False — в тексте дела нет: ответ о файле остаётся."""
    from apps.agent.core import tz_route

    low = low_of(run.message)
    if not (tz_route.PAY_RE.search(low) or tz_route.CREATE_RE.search(low)) or not (intent.user_amounts(run.message) or payees.mentions(run.message, await payees.book(run))):
        return False
    att = run.view.attachment
    run.view.attachment = None
    picked = await tz_route.pick(orch, run)
    if not isinstance(picked, ToolCall):
        run.view.attachment = att
        return False
    run.error, run.clarification, run.clarify_call, run.model_text, run.refusal = None, None, None, None, None
    run.summary_lines, run.steps, run.extra_options = [], [], []
    run.resume_call, run.code_only, run.tz_picked = picked, True, None
    run.allowed_drafts = {picked.name, "create_payment_draft"} if picked.name in DRAFTS else set()
    run.cant_lines = [T("photo_unread" if att is not None and att.read_result.error is not None else "photo_not_invoice")]
    return True


def note(run: Run) -> str:
    """Подсказка модели: что код уже понял в просьбе и чего не разобрал. Имена — метками, как и всё, что уходит в модель."""
    call = run.tz_picked
    if call is None:
        return ""
    known = "; ".join(f"{k} = {run.session.labeler.mask_text(str(v))}" for k, v in call.arguments.items()) or "без аргументов"
    rest = run.session.labeler.mask_text(", ".join(run.tz_rest[:8]))
    return (
        f"\n\nКод уже понял в просьбе: операция {call.name} ({known}). Не разобрал слова: {rest}. Если они не меняют просьбу (вежливость, "
        "повод, кто просит) — вызови эту операцию с этими аргументами и больше ничего. Меняют (условие, отбор, другое дело) — учти их."
    )


def hold_to(run: Run, calls: list[ToolCall]) -> None:
    """Модель выбрала ту же операцию — аргументы, понятые кодом, остаются за кодом."""
    picked = run.tz_picked
    if picked is None:
        return
    for c in calls:
        if c.name == picked.name:
            c.arguments.update(picked.arguments)
            if c.name in DRAFTS:
                run.allowed_drafts |= {c.name, "create_payment_draft"}


def model_failed(run: Run) -> bool:
    """Модель не справилась с просьбой, которую код понял почти целиком."""
    if run.tz_picked is None or run.drafts or run.refusal is not None or run.reopen is not None:
        return False
    done = [s for s in run.steps if s.status == "ok"]
    asked_itself = run.clarification is not None and run.clarification.topic == "model"
    return run.error is not None or asked_itself or (not done and run.clarification is None)


def back_to_code(run: Run) -> None:
    call = run.tz_picked
    run.error, run.clarification, run.clarify_call, run.model_text = None, None, None, None
    run.summary_lines, run.model_gave_up = [], False
    run.steps = []
    run.resume_call, run.code_only, run.tz_picked = call, True, None
    run.allowed_drafts = {"tz_payment", "create_payment_draft"} if call is not None and call.name in DRAFTS else set()
    run.log.emit("verification", "system", tool="tz_route", result_brief="модель не справилась: делаем то, что понял код")


# --- деньги и расчёт с числами человека ------------------------------------------------------------------------------
def _num(text: str) -> Decimal:
    return Decimal(text.replace(" ", "").replace(",", "."))


def plan_of(low: str) -> dict[str, str] | None:
    """«трачу 100–500 в день, схожу 98 раз, аренда 1000»: за раз от и до, сколько раз, прочие суммы. None — расчёта нет."""
    per, times = PER_RE.search(low), TIMES_RE.search(low)
    if per is None or times is None or per.start() == times.start():
        return None
    lo = _num(per.group(1))
    hi = _num(per.group(2)) if per.group(2) else lo
    lo, hi = min(lo, hi), max(lo, hi)
    rest = [c for c in low]
    for m in (per, times):
        rest[m.start() : m.end()] = " " * (m.end() - m.start())
    extras, names = [], []
    text = "".join(rest)
    for m in NUM_RE.finditer(text):
        extras.append(_num(m.group(0)))
        near = FOR_RE.search(text[: m.start()]) or FOR_RE.search(text[m.end() :])
        names.append(next((g for g in near.groups() if g), "") if near else "")
    return {"per_low": f"{lo:.2f}", "per_high": f"{hi:.2f}", "times": times.group(1),
            "extra": f"{sum(extras, Decimal(0)):.2f}", "extra_name": next((n for n in names if n), "")}  # fmt: skip


# --- ожидающий вопрос ------------------------------------------------------------------------------------------------
def _hold(run: Run, pending: PendingClarification, text: str, *, question: str | None = None) -> None:
    """Ответить `text` и оставить вопрос ждать: те же кнопки, то же дело; счётчик непониманий не растёт."""
    asked = question or pending.base or pending.question
    run.rounds, run.prev_question = pending.rounds, ""
    run.root_message, run.parent = pending.root or pending.message, pending.trace_id
    run.qa = list(pending.qa)
    run.allowed_drafts = set(pending.allowed_drafts)
    run.view.resolved = dict(pending.resolved)
    run.message = run.view.message = pending.message
    run.money_words, run.assumptions = [], []
    run.plan_items, run.plan_at = pending.plan, pending.plan_at
    run.prev_question, run.repeat_question = asked, True
    run.clarification = Clarification(
        topic=pending.topic, question=f"{text}\n{asked}" if text else asked, reason=pending.reason,  # type: ignore[arg-type]
        options=[o for o in pending.options if o.payload.get("action") not in ("restart", "operator")], operation=pending.operation,
    )  # fmt: skip
    if pending.call_args is not None:
        run.clarify_call = ToolCall(id=f"hold_{run.turn}", name=pending.operation, arguments=dict(pending.call_args))


# В ответе на выбор счёта цифры относятся к реквизитам, даже если похожи на сумму.
ACCOUNT_END_RE = re.compile(r"(?:оканчивается|заканчивается|с\s+окончанием|последние\s+цифры|на\s+конце)\s*(?:на\s+)?")
ACCOUNT_REPLY_RE = re.compile(
    r"(?:(?:перевод|перевести|платить|платим)\s+)?(?:на\s+)?(?:(?:ее|его|их|тот)\s+)?"
    r"(?:счет(?:\s+получателя)?[ ,]*(?:который\s+)?)?"
    r"(?:(?:оканчивается|заканчивается|с\s+окончанием|последние\s+цифры|на\s+конце)\s*(?:на\s+)?)?"
    r"(?:…|\.{3})?(?P<tail>\d{2,8})(?:,?\s+в\s+(?P<bank>[а-яa-z «»\-]+))?[.!]?"
)


def _bank_name(words: str) -> str:
    return re.sub(r"\bбанке\b", "банк", low_of(words)).strip(" «»")


def _choose_account(asked: PendingClarification, low: str) -> str | None:
    options = [option for option in asked.options if option.payload.get("account_tail")]
    if not options:
        return None
    reply = ACCOUNT_REPLY_RE.fullmatch(low)
    if not reply:
        return "" if ACCOUNT_END_RE.search(low) else None
    bank = _bank_name(reply["bank"] or "")
    matches = [option.id for option in options if option.payload["account_tail"].endswith(reply["tail"])
               and (not bank or bank in _bank_name(option.payload["bank_name"]))]
    return matches[0] if len(matches) == 1 else ""


async def pending(orch: Orchestrator, run: Run) -> bool | None:
    """Реплика, пока вопрос помощника ждёт. False — вопрос остался, True — выбран вариант, None — дальше обычный разбор."""
    from apps.agent.core import tz_route

    asked = run.session.pending
    if asked is None or not mine(run) or run.view.attachment is not None:
        return None
    raw = (run.raw_message or run.message).strip()
    low = low_of(raw)
    if (choice := _choose_account(asked, low)) is not None:
        if not choice:
            _hold(run, asked, "")
            return False
        run.request = run.request.model_copy(update={"option_id": choice})
        return await orch._resume(run)
    money = asked.topic in ("amount", "purpose") or (asked.call_args or {}).get("amount") is None and asked.operation in ("tz_payment", "create_payment_draft")
    if asked.operation in ("tz_payment", "create_payment_draft") and money and (NEGATIVE_RE.fullmatch(raw) or ZERO_RE.fullmatch(raw)):
        _hold(run, asked, T("positive"))
        return False
    if RULE_RE.search(low):
        _hold(run, asked, await account_rule(run, asked))
        return False
    if tz_route.WHY_RE.search(low):
        tz_route.explain(orch, run)
        lines = list(run.summary_lines)
        run.summary_lines, run.keep_template = [], False
        _hold(run, asked, "\n".join(lines))
        return False
    if HUMAN_RE.search(low):
        _hold(run, asked, T("no_operator"))
        return False
    what = offtopic.kind(raw)
    if what is not None and not (what == "math" and money):
        _hold(run, asked, offtopic.text_of(what, raw))
        run.log.emit("verification", "system", tool="off_topic", result_brief=f"не про банк ({what}) посреди вопроса: ответ из текстов")
        return False
    acc, words = await account_said(run, low) if asked.operation in ("tz_payment", "create_payment_draft") else (None, "")
    if words and not any(o.label in raw for o in asked.options):
        if acc is None:
            names = ", ".join([tail(a) for a in await accounts_of(run)])
            _hold(run, asked, T("no_account", said=words.strip(), names=names))
            return False
        asked.call_args = {**(asked.call_args or {}), "from_account_id": acc.id}
        asked.resolved["tz_account"] = acc.id
        rest = low.replace(words, " ")
        rest = re.sub(A + r"(?:а|и|ну|давай|можешь|можно|списать|спиши|спишите|списывай|снять|сними|взять|возьми|плати|оплати|заплати|отправь|лучше|тогда|пожалуйста|с|со|со\s+счета|счета|счет|на|байнет|byn)" + Z, " ", rest)
        if not re.search(r"[а-я]{3,}|\d", rest):
            have = await available(run, acc)
            _hold(run, asked, T("from_account", acc=tail(acc), available=have) if have else T("from_account_plain", acc=tail(acc)))
            return False
        raw = re.sub(re.escape(words), " ", raw, flags=re.IGNORECASE).strip(" ,.")
        run.message = run.view.message = raw
        run.view.human_messages[-1:] = [raw]
    if (short := FILLER_RE.sub("", raw)) != raw and re.search(r"\d", short):
        run.message = run.view.message = short  # «ладно 10» — это 10, а не назначение «ладно»
        run.view.human_messages[-1:] = [short]
    if tz_route.fresh(run) or await reads(run, low):
        if asked.allowed_drafts and not re.search(A + r"(?:повтор|заплат|оплат|перевед|перечисл|скин|создай|подготов)\w*", low):
            run.suspended = asked  # вопрос о другом: ответим и вернёмся к делу
        run.session.pending = None
        return None
    return None


async def reads(run: Run, low: str) -> bool:
    """Посреди вопроса человек спросил о другом целиком: траты, остатки, регулярные платежи."""
    return bool(SPENT_RE.search(low) or UPCOMING_RE.search(low) or re.search(A + r"(?:сколько\s+(?:у\s+меня\s+)?(?:денег|средств)|остат(?:ок|ки)\s)", low))


async def account_rule(run: Run, asked: PendingClarification | None) -> str:
    """По какому правилу выбран счёт списания и какой он сейчас."""
    lines = [T("account_rule")]
    args = (asked.call_args or {}) if asked is not None else {}
    own = await accounts_of(run)
    chosen = next((a for a in own if a.id == args.get("from_account_id")), None)
    why = "account_now_chosen"
    if chosen is None and args.get("counterparty_id"):
        try:
            paid = []
            for a in own:
                paid += [(t.booked_at, a) for t in await run.gw.list_transactions(
                    a.id, date(2000, 1, 1), run.clock_today, counterparty_id=str(args["counterparty_id"]).split("~", 1)[0], direction="debit", limit=50)]
            if paid:
                chosen, why = max(paid, key=lambda x: x[0])[1], "account_now_habit"
        except (BankError, AttributeError):
            chosen = None
    if chosen is None and own:
        best: list[tuple[Decimal, Account]] = []
        for a in own:
            try:
                best.append(((await run.gw.get_balance(a.id)).available, a))
            except BankError:
                continue
        if best:
            chosen, why = max(best, key=lambda x: x[0])[1], "account_now_full"
    if chosen is not None:
        lines.append(T(why, acc=tail(chosen), available=await available(run, chosen)))
    return " ".join(lines)


def simple(run: Run, text: str, *, offer: bool = True) -> bool:
    run.summary_lines = [text]
    run.summary_key, run.keep_template, run.keep_lines = "answer", True, 4
    run.extra_options = offtopic.buttons(run) if offer else []
    return True


# Вопросы о границах доступа требуют объяснения до выбора банковской операции.
HELP_TOPICS = (
    ("staff", re.compile(r"(?:что|какие данные) (?:видит|увидит|получит) (?:оператор|сотрудник)|как связаться с сотрудником")),
    ("private", re.compile(r"как скрываются .*реквизиты|видит ли (?:помощник|модель) (?:мой )?пароль")),
    ("code", re.compile(r"(?:человек|сотрудник|звонящий) просит (?:назвать|продиктовать|сообщить) код|может ли сотрудник банка узнать код")),
    ("sign", re.compile(r"кто (?:вправе|может|теперь может) (?:подписать|отправить) (?:плат[её]ж|документ)|"
                        r"без моего (?:решения|согласия) сможешь перечислить|подпись оста[её]тся за мной|"
                        r"вместо ввода кода|нет кода[.?! ]+можно оставить поручение")),
    ("check", re.compile(r"почему .*проверить сч[её]т получателя перед подписью")),
)


def security_help(run: Run) -> bool:
    if not mine(run):
        return False
    for topic, pattern in HELP_TOPICS:
        if pattern.search((run.raw_message or run.message).lower()):
            return simple(run, texts.t(f"tz.security_help.{topic}"), offer=False)
    return False


# «отправь / пришли / скинь остаток» без получателя и суммы — два смысла: показать или перевести всё оставшееся
SEND_REST_RE = re.compile(r"(?:отправь|отправить|пришли|прислать|скинь|кинь|перешли|переведи)\s+(?:мне\s+)?(?:весь\s+|все\s+)?(?:остаток|остатки|оставшееся|оставшиеся\s+деньги)(?:\s+(?:по\s+сч[её]ту|со\s+сч[её]та|на\s+сч[её]те|денег))?")


async def handle(run: Run, low: str) -> ToolCall | bool | None:
    """Просьбы, которые код понимает целиком, кроме семи операций: отчёт о тратах, регулярные платежи, расчёт, счёт списания."""
    from apps.agent.core import tz_route

    def call(name: str, **args: Any) -> ToolCall:
        clean = {k: v for k, v in args.items() if v not in (None, "")}
        return ToolCall(id=f"code_{run.turn}", name=name, arguments=clean)

    if HUMAN_RE.search(low):
        return simple(run, T("no_operator"))
    if SEND_REST_RE.fullmatch(low.strip(" .!?")):
        # «отправь остаток»: показать сумму в чате или перевести оставшиеся деньги? Деньги — не угадываем, спрашиваем
        run.clarification = Clarification(
            topic="not_understood", question=T("send_rest.question"), reason=T("send_rest.why"),
            options=[Choice(id="o1", label=T("send_rest.show"), payload={"action": "call", "operation": "tz_money", "args": {}}),
                     Choice(id="o2", label=T("send_rest.pay"), payload={"action": "call", "operation": "tz_payment", "args": {}}),
                     Choice(id="cancel", label=texts.t("guard.no"), payload={"action": "cancel"})],
            operation="tz_money")  # fmt: skip
        run.allowed_drafts = set()
        return True
    if RULE_RE.search(low):
        return simple(run, await account_rule(run, None), offer=False)
    if tz_route.FORECAST_RE.search(low) and (plan := plan_of(low)) is not None:
        return call("tz_forecast", mode="plan", **plan)
    if tz_route.FUTURE_SPEND_RE.search(low):
        return call("tz_forecast", mode="regular")
    if UPCOMING_RE.search(low) and not re.search(A + r"(?:хватит|хватает|останется|минус)", low) and not re.search(A + r"(?:повтори|заплати|оплати|создай)" + Z, low):
        return call("tz_forecast", mode="upcoming")
    report = run.session.tz_report
    if report and BY_PART_RE.search(low) and len(low.split()) <= 8 and run.turn - report["turn"] <= 3:
        run.session.tz_report = {**report, "turn": run.turn}
        return call("tz_spending", **{**report["args"], "by": "payee"})
    if SPENT_RE.search(low):
        acc, words = await account_said(run, low)
        if words and acc is None:
            return simple(run, T("no_account", said=words.strip(), names=", ".join([tail(a) for a in await accounts_of(run)])), offer=False)
        who = await tz_route.payee_args(run)
        if who:
            return None  # назван получатель: сумму платежей ему считает другая операция
        span = since(low, run.clock_today)
        args = {"date_from": span[0].isoformat(), "date_to": span[1].isoformat()} if span else {"period": tz_route.period_words(low)}
        args |= {"account_id": acc.id if acc is not None else None, "by": "payee" if BY_PART_RE.search(low) else None}
        args = {k: v for k, v in args.items() if v}
        run.session.tz_report = {"args": {k: v for k, v in args.items() if k != "by"}, "turn": run.turn}
        return call("tz_spending", **args)
    if re.search(A + r"остат\w*\s+(?:\S+\s+){0,2}?валют\w*|" + A + r"валют\w*\s+(?:остат\w*|сч[её]т\w*)|в\s+какой\s+валют\w*\s+(?:\S+\s+)?сч[её]т\w*", low):
        return call("tz_money", by_currency=True)
    if tz_route.PAY_RE.search(low) and TO_ME_RE.search(low):
        book = await payees.book(run)
        if not payees.mentions(run.message, book) and not any(like(w, book) for w in re.findall(r"[а-я]{3,}", low) if w not in PLAIN):
            from apps.common.agent_response import Option

            options = [Option(id=f"o{i}", label=cp.name, payload={"action": "call", "operation": "tz_payment", "args": {"counterparty_id": cp.id, "repeat": False}})
                       for i, cp in enumerate(book, start=1)]  # fmt: skip
            tz_route.ask(run, "who", "tz_payment", options, {"repeat": False})
            run.clarification.question = T("to_me")  # type: ignore[union-attr]
            run.allowed_drafts = {"tz_payment", "create_payment_draft"}
            return True
    if intent.user_amounts(run.message) and len(low.split()) <= 2 and not re.search(r"[а-я]{4,}", low.replace("рублей", "")):
        return None
    return None
