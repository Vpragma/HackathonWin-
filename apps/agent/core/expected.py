"""Что человек просит — целиком из его слов, кодом (docs/19, круг 2).

Главная беда круга 1 и 2: «хочу внести 600 по кредиту, чтобы раньше закончить» — модель показала сведения о кредите и
остановилась. Документ просили, документа нет. Здесь код сам собирает вызов операции из слов человека: вид операции,
получателя, сумму, срок, название карты. Когда этим пользуются (`orchestrator._loop`):

- модель закончила ход, а документ, о котором просили, не подготовлен;
- модель задала вопрос, хотя всё нужное уже сказано;
- модель подготовила один платёж из двух названных;
- модель недоступна.

Чего человек не сказал, код не придумывает: нет суммы или получателя — вызова нет, спросит операция или модель.
Подпись, как и всегда, только за человеком.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.core import intent, payees, products, purposes, references, takeback, wishes
from apps.agent.core.references import spoken as S
from apps.agent.llm.base import ToolCall
from apps.common.bank import BankError, Counterparty, DocStatus

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

UNPAID = ("unpaid", "partially_paid", "overdue")
DAY_RE = re.compile(
    r"(?<!\d)(?P<d>[1-9]|[12]\d|3[01])\s*(?:-?\s*(?:го|ого|е|ое|ага|га))?\s*(?:числ\w*|чысл\w*|chisl\w*)"
    # «220 каждое 11 число»: слово «число» — часть дня; без него вырезанный день склеивал «220 число», и сумма терялась
    r"|кажд\w+\s+(?P<d2>[1-9]|[12]\d|3[01])(?:-?(?:е|го|ое))?(?!\d|\s*(?:руб|byn|дн|недел))(?:\s*(?:числ|чысл)\w*)?"
    r"|(?<!\d)(?P<d3>[1-9]|[12]\d|3[01])\s*-?\s*(?:го|ого)\s+(?:кажд|ежемес|числ)"
)
TERMS = (
    ("на три месяца", r"(?<!\d)(?:3|три|тры)\s+месяц\w*|на\s+квартал|на\s+90\s+дней"),
    ("на шесть месяцев", r"(?<!\d)(?:6|шесть|шэсць)\s+месяц\w*|полгода|паугода"),
    ("на год", r"на\s+год|(?<!\d)12\s+месяц\w*"),
    ("на месяц", r"(?:на\s+)?(?:1\s+|один\s+|адзин\s+)?(?<![а-я])месяц(?!а|е)|на\s+30\s+дней"),
)
KEEP_RE = re.compile(
    r"(?:остал\w*|остан\w*|оставь\w*|остав\w*|астан\w*|пакін\w*|(?<![а-я])не\s+меньше|(?<![а-я])не\s+менее|(?<![а-я])не\s+менш|минимум|хотя\s+бы|запас\w*)"
    r"[^\d.!?]{0,60}(?P<a>\d[\d\s]*(?:[.,]\d{1,2})?)"
)
# «только 2 000 не трогай», «2 000 оставь», «не трогай 2 000», «каб засталося 2 000» — тот же запас на счёте, но сумма
# стоит вплотную к словам: «Стеклодекор не трогай до 15 числа» — не запас
_KEEP_SUM = r"(?P<a>\d[\d\s]*(?:[.,]\d{1,2})?)"
_HANDS_OFF = r"не\s+(?:трога|трать|трати|чапа|крана)\w*"
KEEP_MORE_RE = (
    re.compile(
        rf"(?<![\d№.,]){_KEEP_SUM}\s*(?:тыс\w*\s*)?(?:byn|бел\w*\s+руб\w*|руб\w*)?\s*(?:на\s+сч[её]те\s+)?"
        rf"(?:{_HANDS_OFF}|остав(?:ь|ьте|им|ить)|пакi?и?і?н\w*)"
    ),
    re.compile(rf"(?:{_HANDS_OFF}|заста[лн]\w*(?:\s+не\s+менш)?)\s+{_KEEP_SUM}(?!\s*(?:числ|январ|феврал|март|апрел|ма[йя]|декабр|снежн))"),
)
_FOREIGN = r"(?:usd|дол+ар\w*|долл\w*|долар\w*|бакс\w*|далар\w*|даляр\w*|доляр\w*|евро|еуро|еура|eur|валют\w*|зелен\w*)"
_ROUBLES = r"(?:рубл\w*|рубел\w*|руб(?![а-я])|byn|белорус\w*|беларус\w*|бел(?:ки|ок|ы)(?![а-я])|бун\w*)"
_FX_NUM = r"(?:\d[\d\s.,]*\s*)?"
_FX_GAP = r"\s+(?:(?!" + _ROUBLES + r")[^\s,.;]+\s+){0,4}?"
_FX_BUY = r"(?<![а-я])(?:куп(?:ить|и|ите|лю|им|ім|лять|ляю)|купиць|прикупить|прикуп(?:и|лю)|покупк(?:а|у|и)|приобрести|возьм(?:у|ем|и|ите)|взьму|взоьму|взять)(?![а-я])"
_FX_SELL = r"(?<![а-я])(?:продай\w*|продать|продам|продаю|продаж[уа]|сда(?:й|йте|ть|м|ю)|избав\w*|прадац\w*|прадай\w*|прадам|отда(?:м|ю|ть|ем)|аддам|аддаць)(?![а-я])"
# глагол решает сам: «купи долларов на 500 рублей», «хочу продать 100 долларов»; «по курсу продажи» — не глагол
FX_BUY_VERB = re.compile(_FX_BUY + _FX_GAP + _FX_NUM + _FOREIGN + r"|" + _FX_BUY + r"\s+(?:\S+\s+)?на\s+\d[\d\s.,]*\s*\S+\s+" + _FOREIGN + r"|" + _FOREIGN + r"\s+(?:\S+\s+){0,1}?" + _FX_BUY)
FX_SELL_VERB = re.compile(
    r"(?<!курс )(?<!курсу )(?<!курса )(?<!курсе )" + _FX_SELL + _FX_GAP + _FX_NUM + _FOREIGN + r"|" + _FX_SELL + r"\s+(?:\S+\s+)?на\s+\d[\d\s.,]*\s*\S+\s+" + _FOREIGN + r"|"
    + _FOREIGN + r"\s+(?:\S+\s+){0,1}?" + _FX_SELL
)
FX_SOLD_TO_ME = re.compile(
    r"(?:прода|прада)(?:й|йте|йце|ть|ць|дите|дут|ст|шь|ешь|ете|ете|дуць)\w*\s+(?:мне|нам)(?![а-я])|(?<![а-я])(?:мне|нам)\s+(?:\S+\s+){0,3}?(?:прода|прада)(?:ст|дут|дите|ть|ць|ет|ют|дуць)(?![а-я])|"
    r"банк\w*\s+(?:\S+\s+){0,3}?(?:прода|прада)(?:ст|ет|ть|ць)(?![а-я])\s+(?:\S+\s+){0,2}?(?:мне|нам|\d)"
)
# «рубли на доллары», «рубли поменять на евро»; «100 долларов на рубли», «валюту в белорусские»
FX_TO_FOREIGN = re.compile(_ROUBLES + r"\s+(?:(?!" + _FOREIGN + r")\S+\s+){0,3}?(?:на|в|у)\s+(?:(?!" + _ROUBLES + r")\S+\s+){0,1}?" + _FX_NUM + _FOREIGN)
FX_TO_BYN = re.compile(_FOREIGN + r"\s+(?:(?!" + _ROUBLES + r")\S+\s+){0,3}?(?:на|в|у)\s+(?!\d)(?:(?!" + _FOREIGN + r")\S+\s+){0,1}?" + _ROUBLES)
# «нужны доллары, рубли есть»; «нужны рубли, есть 100 долларов», «хочу получить рубли»
FX_WANT_FOREIGN = re.compile(
    r"(?:получить|взять|нуж(?:ны|но|ен|на)|надо|хочу|трэба|патрэбн\w*)\s+(?:(?!" + _ROUBLES + r")\S+\s+){0,2}?" + _FX_NUM + _FOREIGN + r"|"
    + _ROUBLES + r"\s+(?:\S+\s+){0,1}?(?:есть|ёсць|есць|лежат|имеются)"
)
FX_WANT_BYN = re.compile(
    r"(?:получить|взять|нуж(?:ны|но|ен|на)|надо|хочу|трэба|патрэбн\w*)\s+(?:(?!" + _FOREIGN + r")\S+\s+){0,2}?" + _FX_NUM + _ROUBLES + r"|"
    r"(?:есть|ёсць|есць|лежат|имеются|остались|скопил\w*)\s+(?:\S+\s+){0,2}?" + _FX_NUM + _FOREIGN
)
FX_AMOUNT_RE = re.compile(
    r"(?<![\d.,])(?P<a>\d{1,3}(?:[  ]\d{3})+|\d+)(?:[.,](?P<f>\d{1,2}))?\s*(?:byn\s+)?"
    r"(?P<c>usd|дол+ар\w*|долл\w*|бакс\w*|далар\w*|доляр\w*|даляр\w*|eur|евро|еуро|еўр\w*|\$|€|зелен\w*|у\.?\s?е)",
    re.IGNORECASE,
)
LOAN_TERM_RE = re.compile(
    r"раньше\s+(?:закон|закр|распл|рассч|погас|вып|отда)|быстре\w*|скоре\w*|хутч\w*|раней|сокра[тщ]\w*\s+(?:\S+\s+){0,2}?срок|"
    r"срок\w*\s+(?:\S+\s+){0,3}?(?:меньше|короче|сокра|уменьш)|уменьш\w*\s+срок|меньше\s+(?:месяцев|по\s+времени)|"
    r"закончить\s+(?:\S+\s+){0,2}?(?:раньше|пораньше|быстр)|короче|побыстр\w*|поскор\w*|пораньше|срок\w*\s+(?:умен|скарац)"
)
LOAN_PAYMENT_RE = re.compile(
    r"пла[тц][еяё]ж\w*\s+(?:\S+\s+){0,4}?(?:меньше|уменьш\w*|сниз\w*|ниже|поменьше|снизи\w*|менш\w*)|"
    r"(?:уменьш\w*|сниз\w*|меньше|поменьше|паменш\w*)\s+(?:\S+\s+){0,4}?(?:плат\w*|взнос\w*|плац\w*)|"
    r"платить\s+(?:\S+\s+){0,3}?(?:меньше|поменьше)|плацяжы?\s+(?:\S+\s+){0,3}?менш\w*|в\s+месяц\s+(?:\S+\s+){0,3}?меньше"
)
LOAN_FULL_RE = re.compile(r"полностью|целиком|весь\s+(?:кредит|долг|остаток)|закрыть\s+кредит|закрой\s+кредит|цалкам")
CARD_LOST_RE = re.compile(r"потеря\w*|посея\w*|утер\w*|не\s+могу\s+найти|пропала|згуби\w*")
CARD_STOLEN_RE = re.compile(r"украл\w*|спер\w*|стащ\w*|скра\w*|вытащ\w*|увел\w*")
CARD_UNBLOCK_RE = re.compile(r"разблок\w*|разблак\w*|снова\s+включ|верни\s+карт")
CERT_TURNOVER_RE = re.compile(r"оборот\w*|абарот\w*|движени\w*|сколько\s+(?:\S+\s+){0,2}прошло|поступлени\w*")
CERT_DEBT_RE = re.compile(
    r"(?<![а-я])не\s+долж\w*|задолж\w*|без\s+долг\w*|нет\s+долг\w*|долг\w*\s+нет|ничего\s+не\s+долж\w*|отсутстви\w*|(?<![а-я])не\s+вин\w*|нет\s+(?:\S+\s+)?кредит|"
    r"нету\s+долг\w*|няма\s+(?:\S+\s+)?(?:даўг|дауг|запазыч)|запазыч\w*|чист\s+перед"
)
INVOICE_WORD_RE = re.compile(r"(?<![а-я])(?:сч[её]т(?!чик)\w*|рахун\w*|инвойс\w*|invoice|накладн\w*)")
OWN_WORD_RE = re.compile(r"(?<![а-я])(?:сч[её]та?|рахунак|рахунка)\s+(?:ип|в\s+банке|зачисл|списан|№?\s*by)")
PAY_VERB_RE = re.compile(
    r"(?<![а-я])(?:(?:за|о|у|до|рас)?плат(?:и|ите|ить|им|ю)|оплачу|оплаты|погас\w*|закр(?:ой|ыть|ою)|рассчита\w*|"
    r"аплац\w*|заплац\w*|провед\w*|проплат\w*)(?![а-я])"
)
RULE_KEEP_RE = re.compile(r"остан\w*|остав\w*|остат\w*|запас\w*|меньше|астан\w*|менш\w*|ниже")


@dataclass
class Slot:
    """Один платёж из реплики: кому, сколько и за что. Чего не сказано, того нет."""

    cps: tuple[Counterparty, ...] = ()
    amount: Decimal | None = None
    purpose: str = ""
    invoice: str = ""
    query: str = ""
    sure: bool = True  # имя названо точно, а не с опечаткой
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def one(self) -> Counterparty | None:
        return self.cps[0] if len(self.cps) == 1 else None


def _call(run: Run, name: str, args: dict[str, Any], n: int = 0) -> ToolCall:
    return ToolCall(id=f"code_{name}_{run.turn}_{n}", name=name, arguments=args)


def _money(value: Decimal) -> str:
    return f"{value:.2f}"


def _plus(text: str) -> list[Decimal]:
    """Суммы реплики без взятых назад: «300, ой нет, 350» — только 350."""
    return takeback.amounts(text)


def purpose_text(words: str) -> str:
    """Назначение платежа из слов человека: «аренду» → «Оплата за аренду»."""
    words = words.strip()
    if not words:
        return ""
    head, _, tail = words.partition(" ")
    # «доставка мебели» → «за доставку мебели», «арэнду» → «аренду»: в платёжку — без ошибок (круг проверяющих 2)
    words = f"{purposes.for_what(head)} {tail}".strip()
    if re.match(r"(?:оплата|плата|возврат|предоплата|аванс|частичная|окончательн|за\s)", S(words)):
        return words[:1].upper() + words[1:]
    return texts.t("purpose_templates.from_words", words=words)


# ---------------------------------------------------------------------------------------------------------------------
# платежи
# ---------------------------------------------------------------------------------------------------------------------
async def payments(run: Run) -> list[Slot]:
    """Платежи реплики. Один — получатель и сумма; несколько — пары «получатель и сумма» по порядку. Пара не
    складывается (сумм больше, чем получателей) — пусто: реплику разбирает модель."""
    text = run.message
    if ABOUT_SUM_RE.search(S(text)):
        return []  # «там что-то около 350, точно не помню»: примерную сумму код в платёж не ставит
    try:
        book = await payees.book(run)
    except BankError:
        return []
    found = takeback.names(text, payees.mentions(text, book), book)
    amounts = _amount_spans(text)
    ids = {tuple(c.id for c in m.cps) for m in found}
    if len(ids) == 1:
        values = list(dict.fromkeys(v for _, _, v in amounts))
        if len(values) > 1:
            return []
        m = found[0]
        return [
            Slot(
                cps=m.cps, amount=values[0] if values else None, query=payees.said_of(text, m),
                purpose=purposes.from_words([text], m.one.name if m.one else payees.said_of(text, m)),
                sure=payees.sure(text, m),
            )
        ]  # fmt: skip
    if len(found) < 2 or len(found) != len(amounts):
        return []
    # пары по порядку: «ЛакКраска 274, Уютный дом 300» или «274 ЛакКраске, 300 Уютному дому»
    marks = sorted([(m.start, "p", m) for m in found] + [(a, "a", (a, b, v)) for a, b, v in amounts])
    kinds = "".join(k for _, k, _ in marks)
    if not (re.fullmatch(r"(?:pa)+", kinds) or re.fullmatch(r"(?:ap)+", kinds)):
        return []
    out: list[Slot] = []
    for i in range(0, len(marks), 2):
        pair = dict((k, x) for _, k, x in marks[i : i + 2])
        m = pair["p"]
        start = marks[i][0]
        end = marks[i + 2][0] if i + 2 < len(marks) else len(text)
        part = text[start:end]
        out.append(Slot(cps=m.cps, amount=pair["a"][2], query=payees.said_of(text, m), sure=payees.sure(text, m),
                        purpose=purposes.from_words([part], m.one.name if m.one else "")))  # fmt: skip
    return out


ABOUT_SUM_RE = re.compile(
    r"(?<![а-я])(?:около|примерно|где-то|порядка|приблизительно|around|вроде|кажется|что-то\s+(?:около|вроде)|недзе|каля|прыкладна)\s+(?:бы\s+)?(?:\S+\s+){0,2}?\d|"
    r"\d[\d\s.,]*(?:byn|руб\w*)?\s*(?:,\s*)?(?:вроде|примерно|или\s+около\s+того|где-то|кажется|наверное)(?![а-я])"
)


def _amount_spans(text: str) -> list[tuple[int, int, Decimal]]:
    """Суммы реплики с местами: номера, даты, дни месяца, УНП и взятое назад — не суммы."""
    spans = [s for s in intent.amount_spans(text) if s[2] > 0]
    gone = takeback.taken(text)
    return [s for i, s in enumerate(spans) if i not in gone]


# условие и срок код не отбрасывает: «если останется больше 1000», «переведи завтра», «частями» — реплику ведёт модель
_PAY_WORDS = r"(?:перевед|перевест|заплат|оплат|отправ|скин|кин|перечисл)\w*"
_DAYS = r"(?:завтра|заутра|послезавтра|в\s+(?:понедельник|вторник|среду|четверг|пятницу|субботу|воскресенье)|\d{1,2}(?:-?го)?\s+числа)"
COND_RE = re.compile(
    r"(?:если|кали)\s+(?:\S+\s+){0,4}?(?:хватит|хватает|останет\w*|на\s+сч[её]те|денег|деньги|придут|прид[её]т|оплатит|поступ\w*|курс|"
    r"больше|меньше)|как\s+только|после\s+того|когда\s+(?:\S+\s+){0,3}?(?:придут|прид[её]т|поступ\w*|оплат\w*)|частями|пополам|"
    r"(?<![а-я])половину(?![а-я])|весь\s+остаток|все\s+деньги|кажд\w+\s+(?:месяц|недел|день|\d)|ежемесячн\w*|"
    + _PAY_WORDS + r"\s+(?:\S+\s+){0,3}?" + _DAYS + r"|" + _DAYS + r"\s+(?:\S+\s+){0,3}?" + _PAY_WORDS
)


# слова, которые в просьбе «провайдеру 701,18 за интернет» не могут быть именем получателя
_ROLE_WORD_RE = re.compile(
    r"(?:интернет|провайдер|телефон|связ|мобильн|арендодател|арендатор|аренд|арэнд|хозя|помещени|гаспадар|бухгалтер|бухуч|аутсорс|доставк|доставщик|перевозчик|водител|"
    r"сборщик|сборк|монтаж|мастерск|майстэрн|фирм|компани|цех|офис|бизнес|контор|предприяти|владел|уладальник)"
)
_NOT_NAME_RE = re.compile(
    r"(?:перев|перав|перак|пераказ|плат|аплат|оплат|аплац|заплат|заплац|плац|отправ|адправ|скин|закин|кин|перечисл|пераличы|нуж|надо|нада|трэба|патрэб|хочу|хачу|можн|может|можеш|сможе|"
    r"получит|получатель|помо|дапама|подготов|подгот|сдел|зроб|зраб|оформ|аформ|провед|рубл|руб|копе|капе|byn|сумм|денег|деньг|деньж|грош|счет|счёт|рахун|сегодн|сёння|завтра|срочн|"
    r"сейчас|зараз|прямо|пожал|плиз|калі|ласка|привет|прыв|здравс|здрав|добр|дзень|день|вечер|утро|слуш|спасиб|дзяку|просто|только|еще|ещё|тоже|также|если|можно|чтобы|чтоб|каб|"
    r"который|которая|который|меня|мне|моей|моего|моя|моё|мой|свое|свои|свой|наш|наше|нашей|нам|вам|вас|будь|будьте|было|была|быть|есть|этот|этого|это|эта|такой|как|кому|"
    r"одним|один|одну|ровно|всего|итого|назначени|платеж|платёж|плацеж|перевод|операци|банк|карт|месяц|ноябр|декабр|октябр|числ|лучше|подска|жена|муж|говор|сказал|просил|"
    r"тому(?![а-я])|той(?![а-я])|тем(?![а-я])|котор|плачу|плачем|снима|арендую|"
    r"двести|триста|четырест|пятьсот|шестьсот|семьсот|восемьсот|девятьсот|двадцат|тридцат|сорок|пятьдес|шестьдес|семьдес|восемьдес|девянос|тысяч|полтин|сотн|сотк)"
)


async def by_role(run: Run) -> list[Slot]:
    """Получатель назван ролью: «провайдеру 701,18 за интернет», «арендодателю 800». Только если кроме роли, суммы и
    обычных слов просьбы в реплике ничего нет: «Петрову 300 за аренду» — это Петров, а не арендодатель."""
    from apps.agent.tools.payee_match import role_alias, strength

    text = words(run)
    amounts = _amount_spans(run.message)
    alias = role_alias(text)
    if alias is None or len({v for _, _, v in amounts}) != 1 or len(text.split()) > 60:
        return []
    for m in re.finditer(r"[А-Яа-яЁёІіЎў-]{3,}", text):
        w = S(m.group(0))
        if _ROLE_WORD_RE.match(w) or _NOT_NAME_RE.match(w):
            continue
        before = text[: m.start()].rstrip()
        starts = not before or before[-1] in ".!?\n"
        dative = re.search(r"(?:у|ю|ому|ему|ой|ей|ам|ям)$", w) and not re.search(r"(?<![а-я])(?:в|на|за|по|из|от|до|с|со|для|к|у|о|об|при|без|через|под)$", S(before))
        if (m.group(0)[0].isupper() and not starts and not text.isupper()) or (dative and len(w) >= 4):
            return []
    try:
        found = [m for m in await run.gw.search_counterparties(alias) if m.score >= 0.85 and strength(alias, m) == 3]
    except BankError:
        return []
    if len({m.counterparty.id for m in found}) != 1:
        return []
    cp = found[0].counterparty
    what = purposes.from_words([text], cp.name) or _role_subject(text)
    return [Slot(cps=(cp,), amount=amounts[0][2], query=alias, purpose=what, sure=True)]


def _role_subject(text: str) -> str:
    from apps.agent.tools.ops.payment import _role_subject as subject

    return subject(text)


async def single_payment(run: Run) -> Any | None:
    """Один платёж, понятный из многословной реплики: получатель и сумма названы по разу. С ним сверяется вызов модели."""
    from apps.agent.core.dialog import ExpectedPayment
    from apps.agent.tools.ops.payment import foreign_amount, invoice_number_in

    if run.allowed_drafts != {"create_payment_draft"} or run.view.attachment is not None or run.qa or run.scam_said:
        return None
    text = run.message
    if COND_RE.search(S(text)) or INVOICE_WORD_RE.search(S(text)) or invoice_number_in(text):
        return None
    if intent.NEW_IBAN_RE.search(re.sub(r"\s+", "", text).upper()) or foreign_amount(text) is not None:
        return None
    # «та же сумма, только Савицкому за доставку»
    again = run.session.last_draft_call is not None and intent.same_again(run.raw_message or text)
    if run.view.unsure_amount is not None or (wanted(run) != "create_payment_draft" and not again):
        return None
    if holds(run, "create_payment_draft"):
        return None  # «платёж лаккраска 640 не прошёл почему»: спрашивают о прежнем платеже
    slots = await payments(run) or await by_role(run)
    if len(slots) != 1 or slots[0].amount is None or not slots[0].cps:
        return None
    s = slots[0]
    purpose = purpose_text(s.purpose) if s.purpose else ""
    if s.one is not None and s.sure:
        run.session.labeler.register_counterparty(s.one.name, s.one.unp, s.one.iban)
    book = await payees.book(run)
    focus = run.session.focus
    sure = s.one is not None and s.sure and (
        s.one.id in _said_unp(text, book)
        or not payees.twins(s.one, book)
        or payees.exact_said(text, s.one)
        # «а мне стройдреву надо отправить 590» после ответа о «Стройдреве»: о каком из похожих речь, уже видно
        or (focus is not None and (focus[0] == s.one.id or focus[1] == s.one.name))
    )
    if sure:
        return ExpectedPayment(s.one.id, s.query, _money(s.amount), purpose)
    run.session.pending_payment = {"amount": _money(s.amount)} | ({"purpose": purpose} if purpose else {})
    return ExpectedPayment(None, s.query, _money(s.amount), purpose)


def verbless_reference(run: Run) -> bool:
    """«этим ребятам 503 плиты», «им же 200»: ссылка на получателя прошлого ответа и одна сумма — платёж."""
    text = run.message
    if run.session.focus is None or "?" in text or len(text.split()) > 14 or len(set(_plus(text))) != 1:
        return False
    low = S(text)
    if wishes.QUESTION_RE.search(low) or wishes.READ_RE.search(low) or wishes.PAST_RE.search(low):
        return False
    return references.payee_reference(text) is not None


async def referred_payment(run: Run) -> Any | None:
    """Платёж по ссылке, где понятно всё: «Мастер просил этим же ребятам 670 за плиты закинуть. Можете им же перевести?»"""
    from apps.agent.core.dialog import ExpectedPayment

    if run.view.reference is None or run.allowed_drafts != {"create_payment_draft"} or COND_RE.search(S(run.message)):
        return None
    if run.view.unsure_amount is not None or run.view.attachment is not None or run.scam_said:
        return None
    values = set(_plus(run.message))
    if len(values) != 1:
        return None
    what = purposes.from_words([run.message], run.view.reference[1])
    purpose = purpose_text(what) if what else ""
    return ExpectedPayment(run.view.reference[0], run.view.reference[1], _money(values.pop()), purpose)


async def verbless(run: Run) -> bool:
    """Платёж без глагола рядом с другим делом: «стройдревпром 213,51 мдф и остаток на счёте». Вопрос и рассказ — нет."""
    text = run.message
    low = S(text)
    if "?" in text or len(low.split()) > 14 or INVOICE_WORD_RE.search(re.sub(r"на\s+сч[её]т\w*", " ", low)):
        return False
    head = re.split(r"\s+(?:и|а\s+также|плюс|ещ[её])\s+", low, maxsplit=1)[0]
    q = wishes.QUESTION_RE.search(head)
    if q is not None and q.start() > 12 and _plus(text[: q.start()]):
        head = head[: q.start()]
    if wishes.QUESTION_RE.search(head) or wishes.READ_RE.search(head) or wishes.PAST_RE.search(low):
        return False
    if intent.CANCEL_RE.search(low) or intent.is_social(text) or intent.about_payment(text) is not None or intent.fee_question(text):
        return False
    slots = await payments(run)
    # «савицкий алексей 222,15 сборка савицкий олег петрович 210 доставка» — два платежа телеграфом
    return bool(slots) and all(s.amount is not None and s.one is not None for s in slots)


PAY_INVOICE_RE = re.compile(
    r"(?<![а-я])(?:(?:за|о|у|про|а)?пла[тц]\w*|погас\w*|закр(?:ыть|ой|ойте|оем|ою|ыц\w*)|рассчита\w*|провед\w*|перевед\w*|перевест\w*|"
    r"переведи\w*|отправ\w*|кинь\w*|закин\w*|скин\w*)"
)


SHORT_INVOICE_RE = re.compile(
    r"(?<!\bна )(?<!\bсо )(?<!\bс )(?<!\bпо )(?<!\bмой )(?<![а-яa-z])(?:счет|рахунак|инвойс|invoice)(?![а-яa-z])"
    r"(?!\s*(?:№|no(?![a-z])|номер|от(?![а-я])|на\s+оплату\s+от|за\s+\w+\s+от))"
)


async def short_invoice(run: Run) -> Counterparty | None:
    """«счёт уютный дом 1196,50 стеллажи» — выставить счёт покупателю: ему счета выставляют, а сами ему не платят. Рядом может
    стоять чужое имя («ковалев счёт стол 1256,84 офис-мастер» — подпись): покупатель из названных один."""
    low = S(run.message).strip()
    if "?" in run.message or len(low.split()) > 12 or not SHORT_INVOICE_RE.search(low) or len(set(_plus(run.message))) != 1:
        return None
    if any(rx.search(low) for rx in (PAY_INVOICE_RE, wishes.QUESTION_RE, wishes.READ_RE, wishes.PAST_RE, wishes.MOVE_NOUN)):
        return None
    book = await payees.book(run)
    cps = payees.distinct([m for m in payees.mentions(run.message, book) if payees.sure(run.message, m)])
    buyers = []
    for cp in (c for c in cps if not c.payments_count):
        try:
            issued = await run.gw.list_invoices("outgoing", counterparty_id=cp.id)
            theirs = await run.gw.list_invoices("incoming", counterparty_id=cp.id)
        except BankError:
            return None
        if issued and not theirs:
            buyers.append(cp)
    return buyers[0] if len(buyers) == 1 and len(cps) <= 2 else None


async def two_names(run: Run) -> list[Counterparty]:
    """Обрывок без глагола, где два имени и одна сумма («ковалев стол 1256,84 офис-мастер»): кому платить — вопрос."""
    low = S(run.message).strip()
    if run.allowed_drafts != {"create_payment_draft"} or "?" in run.message or len(low.split()) > 12 or len(set(_plus(run.message))) != 1:
        return []
    if any(rx.search(low) for rx in (wishes.MOVE_IMP, wishes.MOVE_INF, wishes.MOVE_NOUN, wishes.MODAL_RE, wishes.PAST_RE)):
        return []
    book = await payees.book(run)
    found = [m for m in payees.mentions(run.message, book) if payees.sure(run.message, m)]
    cps = payees.distinct(takeback.names(run.message, found, book))
    return cps if len(cps) == 2 else []


async def invoice_of(run: Run, cp: Counterparty | None, text: str) -> tuple[Counterparty, str, Decimal, bool] | None:
    """Счёт поставщика, который просят оплатить: по номеру или единственный неоплаченный у названной фирмы. Вместе с ним —
    сколько по нему осталось и назвал ли человек номер сам."""
    from apps.agent.tools.ops.payment import invoice_number_in

    try:
        rows = await run.gw.list_invoices("incoming", counterparty_id=cp.id if cp else None)
    except BankError:
        return None
    unpaid = [i for i in rows if i.status in UNPAID]
    number = invoice_number_in(text)
    named = [i for i in unpaid if number and i.number.upper() == number.upper()]
    if not named:
        low = S(text).replace(" ", "")
        named = [i for i in unpaid if len(i.number) >= 2 and re.search(
            r"(?<![\dа-яa-z-])" + re.escape(S(i.number)) + r"(?![\dа-яa-z])", S(text))
            and (len(i.number) >= 3 or f"№{S(i.number)}" in low)]  # fmt: skip
    explicit = len(named) == 1
    if len(named) != 1 and cp is not None and not number:
        named = unpaid if len(unpaid) == 1 else []
    if len(named) != 1:
        return None
    inv = named[0]
    try:
        owner = cp or await run.gw.get_counterparty(inv.counterparty_id)
    except BankError:
        return None
    return owner, inv.number, inv.amount - inv.paid_amount, explicit


async def payment_calls(run: Run) -> list[ToolCall]:
    """Вызовы платежей, которые понятны целиком. Двойник рядом («Стройдрев» и «СтройДревПром») — сначала поиск
    получателя: он спросит, кого из них."""
    text = run.message
    if intent.NEW_IBAN_RE.search(re.sub(r"\s+", "", text).upper()):
        return []  # реквизиты продиктованы: нового получателя заводит операция, а не догадка
    from apps.agent.tools.ops.payment import foreign_amount

    if foreign_amount(text) is not None or run.view.unsure_amount is not None or COND_RE.search(S(text)):
        return []
    slots = await payments(run) or await by_role(run)
    if not slots:
        book = await payees.book(run)
        if INVOICE_WORD_RE.search(S(text)) and not payees.mentions(text, book):
            got = await invoice_of(run, None, text)  # «оплати счёт 315»: получатель — в самом счёте
            if got is not None:
                return [_call(run, "create_payment_draft", {"counterparty_id": got[0].id, "invoice_number": got[1]})]
        return []
    calls: list[ToolCall] = []
    book = await payees.book(run)
    for n, s in enumerate(slots):
        if s.one is None or not s.sure:
            if len(slots) == 1 and s.amount is None and s.cps and INVOICE_WORD_RE.search(S(text)) and PAY_INVOICE_RE.search(S(text)):
                run.session.pending_payment = {}  # «лакраска счёт выставила, надо оплатить»: сумма — в счёте
                return [_call(run, "find_counterparty", {"query": s.query})]
            return [] if len(slots) > 1 else _ask_payee(run, s)
        args: dict[str, Any] = {"counterparty_id": s.one.id}
        by_invoice = INVOICE_WORD_RE.search(re.sub(r"по\s+сч[её]ту\s+(?:за|в|на)\s", " ", S(text))) and PAY_INVOICE_RE.search(S(text))
        if re.search(r"выписк|выпiск|реквизит|сверк", S(text)) and not s.amount:
            return []  # «выписка по счёту за ноябрь по Белмебельторгу» — не оплата счёта
        if len(slots) == 1 and by_invoice and not OWN_WORD_RE.search(S(text)):
            inv = await invoice_of(run, s.one, text)
            # «счёт пришёл от Связь-Онлайн, сумма к оплате 648», а в банке её счёт на 64,90: платим названное, без этого счёта
            if inv is not None and (s.amount is None or inv[3] or s.amount == inv[2]):
                args["invoice_number"] = inv[1]
            elif s.amount is None:
                return []
        elif s.amount is None:
            return []
        if s.amount is not None:
            args["amount"] = _money(s.amount)
        if s.purpose and "invoice_number" not in args:
            args["purpose"] = purpose_text(s.purpose)
        if payees.twins(s.one, book) and len(slots) == 1 and s.one.id not in _said_unp(text, book) and not payees.exact_said(text, s.one):
            run.session.pending_payment = {k: v for k, v in args.items() if k in ("amount", "purpose", "invoice_number")}
            return [_call(run, "find_counterparty", {"query": s.query})]
        calls.append(_call(run, "create_payment_draft", args, n))
    return calls


def _ask_payee(run: Run, s: Slot) -> list[ToolCall]:
    if s.amount is None:
        return []
    run.session.pending_payment = {"amount": _money(s.amount)} | ({"purpose": purpose_text(s.purpose)} if s.purpose else {})
    return [_call(run, "find_counterparty", {"query": s.query})]


def _said_unp(text: str, book: list[Counterparty]) -> set[str]:
    """Кого человек назвал по УНП: двойников рядом с УНП не бывает."""
    digits = set(re.findall(r"(?<!\d)\d{9}(?!\d)", text))
    return {cp.id for cp in book if cp.unp and cp.unp in digits}


# ---------------------------------------------------------------------------------------------------------------------
# остальные документы
# ---------------------------------------------------------------------------------------------------------------------
async def _one_payee(run: Run, text: str) -> Counterparty | None:
    try:
        book = await payees.book(run)
    except BankError:
        return None
    by_unp = [cp for cp in book if cp.id in _said_unp(text, book)]
    if len(by_unp) == 1:
        return by_unp[0]
    cps = payees.distinct(takeback.names(text, [m for m in payees.mentions(text, book) if payees.sure(text, m)], book))
    return cps[0] if len(cps) == 1 else None


def month_day(text: str) -> int | None:
    m = DAY_RE.search(S(text))
    if m is None:
        return None
    return int(next(g for g in (m.group("d"), m.group("d2"), m.group("d3")) if g))


async def schedule(run: Run) -> dict[str, Any] | None:
    text = words(run)
    cp = await _one_payee(run, text)
    day = month_day(text)
    amounts = [a for a in _plus(DAY_RE.sub(" ", S(text)))]
    if cp is None or day is None or len(set(amounts)) != 1:
        return None
    args: dict[str, Any] = {"counterparty_id": cp.id, "amount": _money(amounts[0]), "day": day}
    what = purposes.from_words([text], cp.name)
    if what:
        args["purpose"] = purpose_text(what)
    return args


async def budget(run: Run) -> dict[str, Any] | None:
    return {"query": words(run)[:300]}


def batch_period(text: str) -> str:
    low = S(text)
    m = re.search(r"до\s+(?:этой\s+|ближайшей\s+)?(пятниц\w*|понедельник\w*|вторник\w*|сред\w*|четверг\w*|суббот\w*|воскресень\w*)", low)
    if m:
        return "до " + m.group(1)
    m = re.search(r"до\s+(конца\s+(?:недел\w*|месяц\w*)|\d{1,2}(?:\.\d{1,2}|\s+[а-я]+))", low)
    if m:
        return "до " + m.group(1)
    if re.search(r"пятниц|пятницы|пятницу|пятници", low):
        return "до пятницы"
    if re.search(r"на\s+этой\s+недел|на\s+гэтым\s+тыдн|эту\s+недел", low):
        return "до конца недели"
    return "до пятницы" if "недел" in low else "до конца месяца"


async def batch(run: Run) -> dict[str, Any] | None:
    args: dict[str, Any] = {"period": batch_period(words(run))}
    said = words(run)
    for m in [m for rx in (KEEP_RE, *KEEP_MORE_RE) for m in rx.finditer(S(said))]:
        kept = _plus(said[m.start("a") : m.end("a") + 14])
        if kept:
            args["keep_min"] = _money(kept[0])
            break
    return args


async def order_card(run: Run) -> dict[str, Any] | None:
    try:
        items = [(p.id, p.title) for p in await run.gw.list_card_products()]
    except BankError:
        return None
    key = products.chosen(words(run), items)
    if key is not None:
        return {"product": key}
    shown = [s for s in (run.session.shown or []) if s.kind == "card_product"]
    if len(shown) == 1 and re.search(r"(?<![а-я])(?:ее|эту|ее\s+же|эту\s+карту|яе|гэту)(?![а-я])", S(run.message)):
        return {"product": shown[0].id}
    return None


async def change_plan(run: Run) -> dict[str, Any] | None:
    from apps.agent.core.dialog import after_negation

    try:
        items = [(p.id, p.title) for p in await run.gw.list_tariff_plans()]
    except BankError:
        return None
    key = products.chosen(words(run), items)
    named = [key] if key is not None else references.named_in(after_negation(words(run)), items)
    return {"plan": named[0]} if len(named) == 1 else None


async def deposit(run: Run) -> dict[str, Any] | None:
    amounts = set(_plus(run.message))
    if len(amounts) != 1:
        return None
    args: dict[str, Any] = {"amount": _money(amounts.pop())}
    low = S(words(run))
    for phrase, rx in TERMS:
        if re.search(rx, low):
            args["term"] = phrase
            break
    return args


FX_IN_BYN_RE = re.compile(
    r"(?<![а-я])на\s+(?P<a>\d{1,3}(?:\s\d{3})+|\d+)(?:[.,](?P<f>\d{1,2}))?\s*(?:byn|руб\w*|р(?![а-я])|бел\w*\s+руб\w*)|"
    r"(?<![\d.,])(?P<a2>\d{1,3}(?:\s\d{3})+|\d+)(?:[.,](?P<f2>\d{1,2}))?\s*(?:byn|руб\w*|бел\w*\s+руб\w*)\s+(?:\S+\s+){0,2}?(?:на|в|у)\s+"
    r"(?:дол+ар\w*|долл\w*|usd|бакс\w*|далар\w*|даляр\w*|евро|eur|валют\w*)"
)


def fx_byn(text: str) -> Decimal | None:
    """Сумма обмена, названная в рублях: «поменять 300 рублей на доллары», «купи долларов на 500 рублей»."""
    m = FX_IN_BYN_RE.search(S(text))
    if m is None:
        return None
    return Decimal(re.sub(r"\s", "", m.group("a") or m.group("a2")) + "." + (m.group("f") or m.group("f2") or "0"))


def fx_amount(text: str) -> tuple[Decimal, str] | None:
    """Сколько валюты: число прямо перед названием валюты («по 3 рубля один доллар… возьму 50 долларов» — 50)."""
    rows = []
    if fx_byn(text) is not None:
        return None  # «купи на 500 рублей долларов»: названы рубли
    for m in FX_AMOUNT_RE.finditer(text or ""):
        v = Decimal(re.sub(r"[  ]", "", m.group("a")) + "." + (m.group("f") or "0"))
        cur = "EUR" if re.match(r"eur|евро|еуро|еўр|€", m.group("c").lower()) else "USD"
        if v > 1:
            rows.append((v, cur))
    return rows[-1] if rows else None


def fx_side(text: str) -> str | None:
    """Покупают валюту или продают — по словам человека: глагол («купи», «продай»), потом «что на что», потом «нужны рубли,
    есть 100 долларов». Не сказано — None."""
    low = S(text)
    if FX_SOLD_TO_ME.search(low):
        return "buy"  # «по какому курсу банк сможет продать мне 100 долларов» — продаёт банк, человек покупает
    for buy_re, sell_re in ((FX_BUY_VERB, FX_SELL_VERB), (FX_TO_FOREIGN, FX_TO_BYN), (FX_WANT_FOREIGN, FX_WANT_BYN)):
        buy, sell = buy_re.search(low), sell_re.search(low)
        if buy and sell:
            # «рубли на доллары… пятьдесят долларов, в белорусских рублях у меня есть»: верно первое сказанное
            return "buy" if buy.start() < sell.start() else "sell"
        if buy or sell:
            return "buy" if buy else "sell"
    return None


async def fx(run: Run) -> dict[str, Any] | None:
    got = fx_amount(words(run))
    low = S(words(run))
    if got is None:
        amounts = set(_plus(run.message))
        if len(amounts) != 1:
            return None
        got = (amounts.pop(), "EUR" if re.search(r"евро|eur|€", low) else "USD")
    return {"currency": got[1], "amount": _money(got[0]), "side": fx_side(low) or "buy"}


async def loan(run: Run) -> dict[str, Any] | None:
    low = S(words(run))
    amounts = set(_plus(run.message))
    if not amounts and LOAN_FULL_RE.search(low):
        return {"mode": "full"}
    if len(amounts) != 1:
        return None
    args: dict[str, Any] = {"amount": _money(amounts.pop())}
    term, pay = LOAN_TERM_RE.search(low), LOAN_PAYMENT_RE.search(low)
    if pay and not term:
        args["mode"] = "reduce_payment"
    elif term and not pay:
        args["mode"] = "reduce_term"
    return args


async def card(run: Run) -> dict[str, Any] | None:
    low = S(words(run))
    if CARD_UNBLOCK_RE.search(low):
        return {"action": "unblock"}
    if CARD_LOST_RE.search(low):
        return {"action": "block", "reason": "Потеряна"}
    if CARD_STOLEN_RE.search(low):
        return {"action": "block", "reason": "Украдена"}
    amounts = set(_plus(run.message))
    if wishes._LIMIT.search(low) and len(amounts) == 1:
        return {"action": "set_limit", "new_limit": _money(amounts.pop())}
    if wishes._BLOCK.search(low) and not amounts:
        return {"action": "block"}
    return None


async def certificate(run: Run) -> dict[str, Any] | None:
    low = S(words(run))
    kind = "certificate_balance"
    if CERT_TURNOVER_RE.search(low):
        kind = "certificate_turnover"
    elif CERT_DEBT_RE.search(low):
        kind = "certificate_no_debt"
    args: dict[str, Any] = {"kind": kind}
    if kind == "certificate_turnover":
        m = re.search(r"за\s+(?:этот|прошлый|весь|текущий|гэты)?\s*(?:год|квартал|месяц|полугод\w*)", low)
        if m:
            args["period"] = m.group(0)
    if re.search(r"англ\w*|english|для\s+визы|посольств\w*", low):
        args["language"] = "en"
    return args


async def issue(run: Run) -> dict[str, Any] | None:
    cp = await _one_payee(run, run.message)
    amounts = set(_plus(run.message))
    if cp is None or len(amounts) != 1:
        return None
    args: dict[str, Any] = {"action": "issue", "counterparty_id": cp.id, "amount": _money(amounts.pop())}
    what = purposes.goods(run.message, cp.name) or purposes.from_words([run.message], cp.name)
    if what:
        args["description"] = purpose_text(what)
    return args


def invoice_for(run: Run, cp: Counterparty) -> ToolCall:
    """Счёт названному покупателю: «счёт уютный дом 1196,50 стеллажи»."""
    args: dict[str, Any] = {"action": "issue", "counterparty_id": cp.id, "amount": _money(_plus(run.message)[0])}
    what = purposes.goods(run.message, cp.name) or purposes.from_words([run.message], cp.name) or _leftover(run)
    return _call(run, "issue_invoice", args | ({"description": purpose_text(what)} if what else {}))


def _leftover(run: Run) -> str:
    """Что осталось от обрывка без имён, суммы и слова «счёт»: «ковалев счёт стол 1256 рублей 84 копейки офис-мастер» — стол."""
    text = run.message
    for m in payees.mentions(text, run.book or []):
        text = text[: m.start] + " " * (m.end - m.start) + text[m.end :]
    text = intent.USER_AMOUNT_RE.sub(" ", text)
    rest = [w for w in re.findall(r"[А-Яа-яЁёІіЎў-]{3,}", text) if not re.fullmatch(r"(?i)сч[её]т\w*|руб\w*|коп\w*|byn|нов\w+|для|нужен|надо|клиент\w*", w)]
    rest = [w for w in rest if not purposes._NOT_LEFT.fullmatch(S(w))]  # «выставь счёт Лесной поляне на 201» — «выставь» не товар
    return " ".join(rest) if 0 < len(rest) <= 4 else ""


REMIND_WHEN_RE = re.compile(
    r"послезавтра|паслязаутра|завтра|заутра|через\s+(?:\d{1,3}|[а-я]+)\s+(?:дн\w*|день|недел\w*)|через\s+недел\w*|праз\s+(?:\S+\s+)?(?:тыдзень|"
    r"дн\w*|дзен\w*)|(?<![\d.,])\d{1,2}\.(?:0[1-9]|1[0-2])(?:\.\d{4})?(?![\d.,]*\d)|\d{1,2}\s*(?:-?го\s+)?(?:январ|феврал|март|апрел|ма[яй]|июн|июл|август|сентябр|октябр|"
    r"ноябр|декабр|снежн|листапад|студзен)[а-я]*|(?:(?:в|во|на|у|к)\s+)?(?:понедельник|панядзелак|вторник|ауторак|среду|сераду|четверг|чацвер|"
    r"пятницу|пятниц\w*|субботу|суботу|воскресенье|нядзелю)|(?<![\d.,])\d{1,2}(?:\s*-?\s*(?:го|ого)|\s+числа)(?![а-я])"
)


# «…напомнили забрать документы у бухгалтера»: дело начинается с глагола и идёт до конца предложения
DEED_RE = re.compile(
    r"(?i)(?<![а-яёіў])(?!напомн|нагада|забы|постав|сдела|сможе|хоте|хочу|може|быть|зраб|мне|памят|не\s)[а-яёіў]{2,}(?:ить|ать|ять|еть|оть|уть|ыть|сть|зть|ти|чь|аць|яць|іць|ыць)"
    r"(?:ся|сь|ца)?(?![а-яёіў])\s+[^.!?\n]{3,}?(?=\s*(?:,\s*(?:а\s+то|пожалуйста|плиз|если|чтобы|потому|иначе)|\s+(?:а\s+то|пожалуйста|плиз|пжл?|калі\s+ласка|сможешь|сможете|можешь|"
    r"можете|получится)(?![а-яё])|$))"
)


async def reminder(run: Run) -> dict[str, Any] | None:
    said = words(run)
    low = S(said)
    m = REMIND_WHEN_RE.search(low)
    if m is None or re.search(r"налог|взнос|фсзн|подоходн", low):
        return None
    text = said[: m.start()] + " " + said[m.end() :]
    # дело — в том предложении, где просят напомнить: «Беспокою по небольшому делу. Мне … напомнили забрать документы»
    parts = [p for p in re.findall(r"[^.!?\n]+", text) if p.strip()]
    asked = [p for p in parts if wishes._REMIND.search(S(p))]
    deed = next((d for p in [*asked, *parts] if (d := DEED_RE.search(p)) is not None), None)
    if deed is not None:
        return {"when": said[m.start() : m.end()], "text": re.sub(r"\s+", " ", deed.group(0)).strip(" .,!?:;—-")[:200]}
    text = re.sub(
        r"(?i)(?<![а-яё])(?:здравствуйте|привет|добры\w*\s+(?:день|вечер|дзень)|пожалуйста|калі\s+ласка|слушай(?:те)?|мне|меня|надо|нужно|"
        r"хочу|можешь|можете|поставь(?:те)?|сделай(?:те)?|напомни(?:те|ть)?|напоминани[еяю]|нагадай(?:це)?|чтобы|а\s+то\s+забуду|"
        r"не\s+забыть|пжл?|плиз|будь(?:те)?\s+добры?|спасибо|что|о\s+том|про\s+то)(?![а-яё])",
        " ", text,
    )  # fmt: skip
    text = re.sub(r"\s+", " ", text).strip(" .,!?:;—-")
    if len(text) < 3:
        return None
    return {"when": said[m.start() : m.end()], "text": text[:200]}


async def rule(run: Run) -> dict[str, Any] | None:
    low = S(words(run))
    amounts = set(_plus(run.message))
    if len(amounts) != 1 or not RULE_KEEP_RE.search(low):
        return None
    return {"action": "create", "kind": "min_balance", "amount": _money(amounts.pop())}


async def own_transfer(run: Run) -> dict[str, Any] | None:
    amounts = set(_plus(run.message))
    if len(amounts) != 1 or not wishes._SELF.search(S(words(run))):
        return None
    return {"amount": _money(amounts.pop()), "personal_income": True}


async def repeat(run: Run) -> dict[str, Any] | None:
    cp = await _one_payee(run, run.message)
    return {"counterparty_id": cp.id} if cp is not None else None


async def cancel(run: Run) -> dict[str, Any] | None:
    """Какой документ отменить: по номеру, по получателю и сумме среди неподписанных, «его» — последний в разговоре."""
    text = run.message
    plain = intent.plain_cancel(text)
    if plain is not None:
        return plain
    try:
        docs = []
        for status in (DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE):
            docs += await run.gw.list_documents(status=status)
        book = await payees.book(run)
    except BankError:
        return None
    docs = list({d.id: d for d in docs}.values())
    numbers = set(re.findall(r"(?:№|номер\w*|no)\s*(\d{1,6})", S(text)))
    rows = [d for d in docs if d.number in numbers]
    if len(rows) == 1:
        return {"document_id": rows[0].id}
    cps = {cp.id for m in payees.mentions(text, book) for cp in m.cps}
    amounts = set(_plus(text))
    by_cp = [d for d in docs if d.payee is not None and d.payee.id in cps]
    by_sum = [d for d in docs if d.amount is not None and d.amount in amounts]
    both = [d for d in by_cp if d in by_sum]
    for rows in (both, by_cp if not amounts else [], by_sum if not cps else []):
        if len(rows) == 1:
            return {"document_id": rows[0].id}
    last = run.session.last_draft_call
    if last is not None and not cps and not amounts and not numbers and not OTHER_DOC_RE.search(S(text)):
        # «отмени его, не надо», «не трэба гэта рабіць, адмяніце пераказ» — документ, который только что подготовили
        mine = [d for d in docs if d.id == run.session.labeler.unmask_text(str(last[0]))]
        if len(mine) == 1:
            return {"document_id": mine[0].id}
    return None


async def sure_cancel(run: Run) -> dict[str, Any] | None:
    """Отмена, где документ найден точно: номер, получатель вместе с суммой или «его» сразу после подготовки."""
    low = S(words(run))
    if wanted(run) != "cancel_document" or holds_cancel(low) or OTHER_DOC_RE.search(low):
        return None
    if not STRICT_CANCEL_RE.search(low):
        return None
    got = await cancel(run)
    if got is None or "document_id" not in got:
        return None
    said = bool(_plus(run.message)) and bool(payees.mentions(run.message, await payees.book(run)))
    numbered = bool(re.search(r"(?:№|номер\w*|no)\s*\d", low))
    last = run.session.last_draft_call
    mine = last is not None and run.session.labeler.unmask_text(str(last[0])) == got["document_id"]
    return got if said or numbered or mine else None


STRICT_CANCEL_RE = re.compile(
    r"(?<![а-я])(?:отмен(?:и|ите|ить|яй|яйте|им)|атмян\w*|адмян\w*|аннулир\w*|удал(?:и|ите|ить)|убер(?:и|ите)|убрать|сотр(?:и|ите)|"
    r"выкин\w*|скасу\w*|не\s+нуж(?:ен|на|но|ны)|не\s+надо|не\s+трэба|не\s+патрэб\w*|не\s+провод\w*|чтобы\s+(?:его|ее)\s+не\s+было)"
)
OTHER_DOC_RE = re.compile(r"заявк\w*|карт[уаы](?![а-я])|справк\w*|депозит\w*|правил\w*|напоминани\w*|расписани\w*|автоплат\w*|оператор\w*")


def holds_cancel(low: str) -> bool:
    return bool(re.search(r"(?:как|можно\s+ли|почему|кто|когда|зачем)\s+(?:\S+\s+){0,3}?(?:отмен|удал|убр)", low)) and "пожалуйста" not in low


BUILDERS = {
    "schedule_payment": schedule,
    "create_budget_payment": budget,
    "create_payment_batch": batch,
    "order_card": order_card,
    "change_tariff_plan": change_plan,
    "create_deposit_order": deposit,
    "create_fx_order": fx,
    "create_loan_repayment": loan,
    "manage_card": card,
    "create_certificate_request": certificate,
    "issue_invoice": issue,
    "create_reminder": reminder,
    "set_assistant_rule": rule,
    "handoff_to_operator": None,
    "create_salary_payment": None,
    "create_own_transfer": own_transfer,
    "repeat_payment": repeat,
    "cancel_document": cancel,
}
# просьба об этой операции сильнее общей «заплати»: «плати каждый месяц», «выведи себе», «выстави счёт»
STRONGER = (
    "cancel_document", "schedule_payment", "create_own_transfer", "create_salary_payment", "create_budget_payment",
    "create_payment_batch", "repeat_payment", "issue_invoice", "create_loan_repayment", "create_deposit_order",
    "create_fx_order", "manage_card", "create_certificate_request", "order_card", "change_tariff_plan",
    "create_reminder", "set_assistant_rule", "handoff_to_operator",
)  # fmt: skip


def words(run: Run) -> str:
    """Реплика для признаков: транслит — кириллицей, с мягким знаком у глаголов («obmenyat» → «обменять»)."""
    text = run.message
    if not intent.is_latin_text(text):
        return text
    return latin_words(text)


def latin_words(text: str) -> str:
    return intent.from_translit(text)


def wanted(run: Run) -> str | None:
    """Операция, о которой просят, — одна. «заплати» рядом с более точной просьбой уступает ей."""
    asked = wishes.wished(run.raw_message or run.message) | wishes.wished(run.message) | wishes.wished(words(run))
    asked &= run.allowed_drafts
    if _plus(run.message):
        asked -= {"repeat_payment"}  # «такую же сумму, но на „Связь-Онлайн“»: сумма названа — это новый платёж
    if BUDGET_NOT_RE.search(S(words(run))):
        asked -= {"create_budget_payment"}  # «налог за работников не трогай, он не нужен» — налог просят не платить
    special = [op for op in STRONGER if op in asked]
    if "create_payment_batch" in special and (len(re.findall(r"сч[её]т(?!а|ов|ам|ах)", S(words(run)))) and not re.search(
        r"сч[её]т(?:а|ов|ам|ами)|рахунк(?:и|ау|ам)|поставщик(?:ам|ами|ов)|паставшчык", S(words(run))
    )):
        special.remove("create_payment_batch")  # «счёт на 1 840 до 27.11 надо закрыть» — один счёт, а не все
    if not special:
        # слова операции без глагола: «бухгалтер-профи 145,19 15 числа каждого месяца»
        special = [op for op in STRONGER if op in run.allowed_drafts and op in ("schedule_payment", "issue_invoice")]
        if special and not asked - {"create_payment_draft"} and len(special) == 1 and "?" not in run.message:
            return special[0]
        if "create_payment_draft" in asked:
            return "create_payment_draft"
        plain = run.allowed_drafts == {"create_payment_draft"} and (run.verbless or intent.verbless_payment(run.message))
        return "create_payment_draft" if plain else None
    if "cancel_document" in special and len(special) > 1 and not intent.CANCEL_RE.search(S(words(run))):
        special.remove("cancel_document")
    if len(special) == 1:
        return special[0]
    if set(special) == {"manage_card", "order_card"} and ORDER_NEW_RE.search(S(words(run))):
        return "order_card"  # «оформить карту „Обед“ с лимитом 228,50 в день» — новая карта, а не лимит по своей
    pair = set(special)
    # «плати Ковалёву каждый месяц как обычно», «переведи себе…»: ведёт та, что раньше в списке
    for strong, weak in (
        ("create_own_transfer", {"create_deposit_order", "create_salary_payment", "repeat_payment"}), ("schedule_payment", {"repeat_payment", "create_own_transfer"}),
        ("create_budget_payment", {"create_salary_payment"}), ("create_loan_repayment", {"create_deposit_order", "schedule_payment"}),
        ("manage_card", {"order_card", "set_assistant_rule"}), ("set_assistant_rule", {"create_reminder"}),
        ("order_card", {"change_tariff_plan"}), ("create_payment_batch", {"repeat_payment", "issue_invoice"}),
        ("create_salary_payment", {"repeat_payment"}), ("create_certificate_request", {"cancel_document", "handoff_to_operator"}),
        ("change_tariff_plan", {"create_payment_batch", "order_card"}), ("create_budget_payment", {"create_payment_batch"}),
    ):  # fmt: skip
        if strong in pair and pair - {strong} <= weak:
            return strong
    return None


_TAX = r"(?:налог|подоходн|взнос|фсзн|падатк|падатак|узнос)\w*"
BUDGET_NOT_RE = re.compile(
    _TAX + r"\s+(?:\S+\s+){0,8}?(?<![а-я])не\s+(?:трога\w*|плач\w*|плати\w*|надо|нуж\w*|сейчас|оплачива\w*|хочу|трэба|чапа\w*)|"
    r"(?<![а-я])не\s+(?:трога\w*|плати\w*|плач\w*|оплачива\w*|надо|нужно|чапа\w*)\s+(?:\S+\s+){0,3}?" + _TAX + r"|"
    r"(?:без|кроме)\s+" + _TAX + r"|про\s+" + _TAX + r"\s+(?:\S+\s+){0,3}?не\s+"
)
ORDER_NEW_RE = re.compile(
    r"(?:оформ(?:ить|и|ите|ляй\w*)|заказать|закаж\w*|завести|заведи\w*|открыть|откр(?:ой|ойте)|выпустить|аформ\w*|нов\w+)\s+(?:\S+\s+){0,3}?"
    r"(?:бизнес[\s-]*)?карт|карт\w*\s+(?:оформить|завести|заказать|открыть)"
)
# прямая команда, а не «надо бы» и не «какие надо»: без неё вопрос остаётся вопросом
COMMAND_RE = re.compile(
    r"(?<![а-я])(?:оплати(?:те|м)?|заплати(?:те|м)?|закрой(?:те)?|закроем|рассчитай(?:ся|тесь)|рассчитаемся|погаси(?:те|м)?|проведи(?:те|м)?|"
    r"сделай(?:те)?|подготовь(?:те)?|переведи(?:те|м)?|отправь(?:те)?|перечисли(?:те|м)?|оформи(?:те|м)?|закажи(?:те)?|выдай(?:те)?|"
    r"купи(?:те)?|продай(?:те)?|обменяй(?:те)?|поменяй(?:те)?|возьму|беру|"
    r"напомни(?:те)?|поставь(?:те)?|создай(?:те)?|скинь(?:те)?|закинь(?:те)?|кинь(?:те)?|аплаци(?:це)?|заплаци(?:це)?|зраби(?:це)?|"
    r"перавядзи(?:це)?|давай(?:те)?)(?![а-я])"
)
# «подскажи, что из этого надо оплатить и сколько выходит?» — вопрос, в котором есть слова дела
ASKING_RE = re.compile(
    r"(?<![а-я])(?:какие|какой|какая|какую|сколько|когда|что\s+(?:из|там|надо|нужно|у\s+меня|мне)|понять|узнать|выяснить|разобраться|"
    r"якия|яки|кольки|што\s+трэба)(?![а-я])"
)
# «сначала хочу проверить, надёжная ли фирма» — проверка, а не платёж
CHECK_FIRST_RE = re.compile(
    r"(?:сначала|спачатку|перед\s+(?:тем|этим|оплатой|платежом)|прежде\s+чем|перш\s+чым|для\s+начала)\s+(?:\S+\s+){0,6}?"
    r"(?:провер\w*|правер\w*|убедит\w*|узна\w*|посмотр\w*|глян\w*|понять|разобрат\w*)"
    r"|(?:провер\w*|правер\w*|убедит\w*)\s+(?:\S+\s+){0,6}?(?:перед\s+(?:тем|оплатой|платежом)|прежде\s+чем|сначала)"
)
# «платёж не прошёл, почему банк его не принял?» — вопрос о судьбе платежа
FAILED_RE = re.compile(
    r"(?:(?<![а-я])не\s+(?:прош[её]л\w*|прайшо\w*|уш[её]л\w*|пропустил\w*|приня\w*|прыня\w*|дош[её]л\w*)|отклон\w*|адхил\w*|вернул(?:ся|и|ось)|"
    r"завис\w*)"
)
# «хочу понять, какая карта выгоднее», «узнать, какие есть» — вопрос: документа не просят
INFO_RE = re.compile(
    r"(?:узна\w*|понять|зразумець|разобра\w*|выясни\w*|уточни\w*|интересу\w*|цікав\w*|цикав\w*|подскаж\w*|падкаж\w*|расскаж\w*|скаж\w*|"
    r"сравни\w*|посовет\w*|посмотреть|даведацца|посоветуй\w*|хотелось\s+бы\s+(?:узнать|понять))\s*[,:]?\s*(?:\S+\s+){0,5}?"
    r"(?:какие|какая|какой|какую|якія|якия|якая|сколько|колькі|кольки|когда|кому|где|что\s+(?:у\s+вас|есть|лучше|выгодн)|чем|выгодн\w*|лучше)"
)
MUST_RE = re.compile(
    r"(?<![а-я])(?:оформ(?:и|ите|ляй|ляйте|им)|аформ\w*|закаж\w*|подключ(?:и|ите|ай)|выда(?:й|йте|ть|м)|выплат\w*|заплат\w*|перевед\w*|"
    r"перейти|перайсци|сменить|смени(?:те)?|поменять|поменяй\w*|оплат\w*|сделай\w*|зраби\w*|подготовь\w*|поставь\w*|начисл\w*)"
)


# «платёж не прошёл, почему?», «узнать, из-за чего банк отклонил»: спрашивают, а не просят повторить
WHY_FAILED_RE = re.compile(
    r"(?<![а-я])(?:почему|чаму|отчего|из-?\s?за\s+чего|по\s+какой\s+причин\w*|причин\w*|в\s+чем\s+(?:дело|проблем\w*)|у\s+чым\s+(?:справа|праблем\w*)|"
    r"что\s+(?:там\s+)?(?:случилось|не\s+так|стряслось|произошло)|што\s+(?:там\s+)?(?:здарылася|не\s+так)|разобра\w*|выясни\w*|узна\w*|понять|глян\w*|"
    r"посмотр\w*|провер\w*|правер\w*|подскаж\w*|падкаж\w*|скаж\w*|объясн\w*)"
)
PAYMENT_WORD_RE = re.compile(r"плат[еи]ж|плацеж|плацяж|перевод|перавод|пераказ|оплат|аплат|плати|плаци|закин|скин|перев[ео]|перавя|перавес|деньг|грош|документ|операци|отправ")
AGAIN_RE = re.compile(r"(?<![а-я])(?:повтор\w*|паутар\w*|еще\s+раз|яшчэ\s+раз|заново|занава|снова|переотправ\w*|исправ\w*|перепровед\w*)")


def asks_why_failed(low: str) -> bool:
    """«Платёж ЛакКраске на 640 не прошёл, почему банк его не принял?» — вопрос о судьбе платежа, нового не просят."""
    if not (FAILED_RE.search(low) and WHY_FAILED_RE.search(low) and PAYMENT_WORD_RE.search(low)):
        return False
    return not (AGAIN_RE.search(low) or STRICT_CANCEL_RE.search(low) or commands(wishes.question_words(low)))


def holds(run: Run, name: str) -> bool:
    """Просьбы о документе нет, хотя слова похожи: сначала проверить, узнать, почему не прошло, какие бывают."""
    low = S(words(run))
    if CHECK_FIRST_RE.search(low):
        return name in ("create_payment_draft", "repeat_payment", "schedule_payment", "create_counterparty")
    if name in ("create_payment_draft", "repeat_payment") and asks_why_failed(low):
        return True  # «им не прошёл платёж на 640… мне бы понять, что делать, чтобы они получили свои 640» — вопрос о прежнем
    if name in ("create_payment_draft", "repeat_payment", "issue_invoice") and _clear_payment(words(run), name):
        return False  # «нужно перевести 590 Савицкому… если нужны реквизиты, пришлю»: просьба целиком в своей части реплики
    if FAILED_RE.search(low) and name in ("create_payment_draft", "repeat_payment"):
        return True
    if FAILED_RE.search(low) and name == "cancel_document":
        return not STRICT_CANCEL_RE.search(low)  # «завис неподписанный платёж, он мне не нужен» — просят отменить
    if name in ("create_payment_draft", "issue_invoice") and REQ_NEAR_RE.search(low) and not _imperative_pay(low) and not re.search(
        r"(?:перевести|оплатить|заплатить|перечислить|отправить)\s+(?:\S+\s+){0,4}?\d|реквизит\w*\s+(?:\S+\s+){0,4}?(?:не\s+(?:помню|знаю)|есть|у\s+(?:них|меня))", low
    ):
        return True
    if name == "order_card" and len(low.split()) > 9:
        from apps.agent.core.dialog import orders_product

        if not orders_product(run.message):
            return True  # «„Поездки“ это что вообще? Мне нужна карта для расчётов, сколько стоит „Обед“?» — вопросы, а не заказ
    if name == "create_certificate_request":
        # «нужна справка по терминалу: сколько поступило» — просят число, а не бумагу; «справка из банка, сколько денег на счёте» —
        # бумага
        info = (ASKING_RE.search(low) and NUMBER_NOT_PAPER_RE.search(low)) or CERT_INFO_RE.search(low)
        return bool(info) and not re.search(
            r"официальн|афицыйн|печат|виз[аыу]|посольств|тендер|(?:из|от|с|ад|з)\s+(?:вашего\s+)?банк|бумаг|бумажк|для\s+банк", low
        )
    if ENOUGH_RE.search(low) and name in intent.MONEY_DRAFTS | {"repeat_payment"}:
        # «хватит ли на зарплату?» — вопрос; «хочу получить 50 долларов… ещё уточнить, хватит ли для этого» — просьба и вопрос
        rest = " . ".join(c for c in wishes.clauses(wishes.question_words(low)) if not ENOUGH_RE.search(c))
        return not (_imperative_pay(low) or (rest and commands(rest)))
    if STATEMENT_WANT_RE.search(low) and name in ("create_payment_draft", "repeat_payment", "create_payment_batch"):
        # «дай выписку по платежам» — чтение; «надо оплатить счёт лаккраски, номер посмотри в выписке» — просьба
        return not (_plus(run.message) and _imperative_pay(low))
    flat = wishes.question_words(low)
    if name == "order_card" and len(low.split()) > 9:
        return False  # просьба оформить есть (проверено выше): вопросы о ней рядом — не помеха
    if name in ASK_FIRST and ("?" in run.message or ASKING_RE.search(flat)) and ASKING_RE.search(flat):
        # вопрос со словами дела: «какие счета надо оплатить до пятницы, что там горит?» — без прямой команды документа нет
        return not commands(flat)
    info = INFO_RE.search(low)
    if info is None:
        return False
    if name == "create_payment_draft":
        # «надо понять, какие счета оплатить, что там по стройдреву» — вопрос; сумма или просьба в своей части — просьба
        asked = any(wishes.pay_clause(c) and not INFO_RE.search(c) and not wishes.QUESTION_RE.search(c) for c in wishes.clauses(low))
        return not _plus(run.message) and not asked
    if name == "manage_card":
        return not re.search(r"заблок|заблак|блокир|украл|потеря|лимит", low)
    if name == "order_card":
        return not MUST_RE.search(low) and not re.search(r"[«\"„]", run.message)
    if name in ("create_salary_payment", "handoff_to_operator", "create_payment_batch", "create_salary_payment"):
        return not MUST_RE.search(low) and not commands(flat)
    return name == "change_tariff_plan" and not MUST_RE.search(low)


ENOUGH_RE = re.compile(r"(?<![а-я])(?:хватит|хватает|хопиць|достаточно|дотяну)(?![а-я])")
NUMBER_NOT_PAPER_RE = re.compile(
    r"(?:справк|даведк)\w*\s+(?:\S+\s+){0,2}?(?:по|о|об|про|па)\s+(?:\S+\s+){0,2}?(?:терминал|эквайринг|карт|плат[её]ж|расход|трат|поездк|поступлен|операци|налог|курс|"
    r"тариф|лимит|клиент|поставщик)|(?:справк|даведк)\w*\s*[:,]?\s*(?:\S+\s+){0,3}?сколько\s+(?:\S+\s+){0,3}?(?:пришл|поступил|ушл|потратил|заплатил|перев)"
)
# «нужна справка по моим счетам у поставщиков: кому я должен и какие счета висят» — спрашивают, а не просят бумагу
CERT_INFO_RE = re.compile(
    r"(?:справк|даведк)\w*[^.!?]{0,80}?(?:[:,—-]|\s-)\s*(?:кому|каму|кто|хто|какие|якия|какой|где|когда|на\s+что|что\s+(?:у\s+меня|висит|там))(?![а-я])|"
    r"(?:справк|даведк)\w*\s+(?:\S+\s+){0,6}?(?:у\s+поставщик|поставщикам|кому\s+(?:я\s+)?долж|по\s+моим\s+долг)"
)
CERT_ASK_RE = re.compile(
    r"(?:нуж\w*|надо|закаж\w*|заказать|дай\w*|дать|сдела\w*|оформ\w*|подготов\w*|выда\w*|получить|требу\w*|хочу|прош\w*|пришл\w*|трэба|зраб\w*|замов\w*|дапамаж\w*|можно)"
    r"\s+(?:\S+\s+){0,6}?(?:справк|даведк|подтвержден|пацвярджэнн|официальн|бумаг[ауи]|письм)|(?:справк|даведк)\w*\s+(?:\S+\s+){0,4}?(?:нуж|надо|трэба|для)"
)


def firmly_asked(run: Run, name: str) -> bool:
    """Просьба сказана прямо — командой или «нужно», «хочу» с глаголом дела. Модель ответила чтением и остановилась: без
    прямой просьбы документ за неё код не готовит (круг 11: справка вместо сверки, пакет вместо одного счёта)."""
    low = S(words(run))
    flat = wishes.question_words(low)
    if name in ("create_payment_draft", "find_counterparty", "repeat_payment"):
        return _clear_payment(words(run), "create_payment_draft") or commands(flat)
    if name == "create_certificate_request":
        return bool(CERT_ASK_RE.search(low))
    return commands(flat) or any(wishes.MODAL_RE.search(c) and not wishes.READ_RE.search(c) for c in wishes.clauses(flat))


STATEMENT_WANT_RE = re.compile(
    r"(?:дай\w*|покаж\w*|пакаж\w*|нужн\w*|трэба|скин\w*|кин[ьу]\w*|выгруз\w*|сформир\w*|сделай\w*|сделать|подготов\w*|хочу|получить|можно|пришл\w*|отправ\w*|запрос\w*|"
    r"глянуть|посмотреть|где)\s+(?:\S+\s+){0,4}?(?:выписк|виписк)|^\s*(?:выписк|виписк)"
)


def _clear_payment(text: str, name: str) -> bool:
    """Просьба заплатить стоит в своей части реплики целиком: с суммой (или со счётом на оплату), без «не прошло», «хватит ли»,
    «скинь реквизиты» в этой же части."""
    whole = bool(_plus(text))
    for c in wishes.clauses(text):
        if FAILED_RE.search(c) or ENOUGH_RE.search(c) or STATEMENT_WANT_RE.search(c) or CHECK_FIRST_RE.search(c):
            continue
        if name == "issue_invoice":
            if wishes._ISSUE_CLEAR.search(c) and whole:
                return True
            continue
        if not wishes.pay_clause(c) or wishes.QUESTION_RE.search(c) and not wishes._has_amount(c):
            continue
        asks_req = REQ_NEAR_RE.search(c)
        if not asks_req and (wishes._has_amount(c) or whole or wishes.CLOSE_IT_RE.search(c) or wishes.INVOICE_PAY_RE.search(c)):
            return True
    return False


@lru_cache(maxsize=1)
def list_actions() -> dict[str, frozenset[str]]:
    """Операции записи, которые умеют просто показать: действие list («какие у меня напоминания») или explain. Берётся из
    реестра, а не из списка имён: новая операция с таким действием попадает сюда сама."""
    from typing import get_args

    from apps.agent.tools.registry import build_registry
    from apps.common.operations import RiskClass

    out: dict[str, frozenset[str]] = {}
    for op in build_registry().operations.values():
        fld = op.input_model.model_fields.get("action")
        shows = {"list", "explain"} & set(get_args(fld.annotation)) if fld is not None else set()
        if op.risk is RiskClass.DRAFT and "list" in shows:
            out[op.name] = frozenset(shows)
    return out


def only_shows(call: ToolCall) -> bool:
    """Вызов операции записи, который ничего не создаёт: показать список."""
    return str(call.arguments.get("action") or "") in list_actions().get(call.name, frozenset())


# «какие у меня напоминания», «что у меня на автоплатеже», «какие шаблоны есть», «какие счета я выставил»
_SHOW = (
    r"(?:как(?:ие|ой|ая|ое)|что|шт[оа]|якия|покаж\w*|пакаж\w*|показать|глян\w*|посмотр\w*|список|перечень|перечисли|есть\s+ли|сколько|кольки|вывед\w*|мои|мае|напомни\s+какие|где)"
)
LIST_ASKS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("create_reminder", re.compile(r"(?<![а-я])" + _SHOW + r"\s+(?:\S+\s+){0,4}?(?:напоминани\w*|напаминан\w*|напоминалк\w*)|(?:напоминани\w*|напаминан\w*)\s+(?:\S+\s+){0,3}?(?:какие|есть|стоят|у\s+меня)")),
    ("set_assistant_rule", re.compile(r"(?<![а-я])" + _SHOW + r"\s+(?:\S+\s+){0,4}?правил(?:а|о|ы)?(?![а-я])|правила\s+(?:\S+\s+){0,3}?(?:какие|есть|стоят|действуют|у\s+меня)")),
    ("schedule_payment", re.compile(
        r"(?<![а-я])" + _SHOW + r"\s+(?:\S+\s+){0,4}?(?:автоплат\w*|аутаплац\w*|регулярн\w+\s+плат\w*|расписани\w*|плат\w+\s+по\s+расписанию|отложенн\w+\s+плат\w*|постоянн\w+\s+плат\w*)|"
        r"(?:на|по)\s+(?:автоплат\w*|расписани\w*)\s+(?:\S+\s+){0,3}?(?:что|какие|стоит|есть)")),
    ("repeat_payment", re.compile(r"(?<![а-я])" + _SHOW + r"\s+(?:\S+\s+){0,4}?шаблон\w*|шаблоны\s+(?:\S+\s+){0,3}?(?:какие|есть|у\s+меня)")),
    ("issue_invoice", re.compile(
        r"(?<![а-я])" + _SHOW + r"\s+(?:\S+\s+){0,3}?сч[её]т\w*\s*,?\s+(?:\S+\s+){0,4}?(?:я|мы|мною|мной)\s+(?:\S+\s+){0,2}?выстав\w*|"
        r"(?<![а-я])" + _SHOW + r"\s+(?:\S+\s+){0,4}?(?:выставленн\w+|исходящ\w+)\s+(?:\S+\s+){0,1}?сч[её]т\w*|сч[её]т\w*\s*,?\s+(?:котор\w+|что)\s+(?:я|мы)\s+(?:\S+\s+){0,2}?выстав\w*")),
)
# «поставь напоминание», «удали правило», «сними с расписания» — просьба изменить, а не показать
CHANGE_RE = re.compile(
    r"(?<![а-я])(?:постав\w*|создай\w*|создать|добав\w*|сделай\w*|удали\w*|убери\w*|сними\w*|отмени\w*|отключи\w*|останови\w*|измени\w*|поменяй\w*|напомни(?:те)?\s+(?:мне\s+)?"
    r"(?:про|о|об|завтра|через|в\s|во\s|\d)|заплат\w*|оплати\w*|выстави(?:ть|те)?(?![а-я])|настрой\w*|запомни\w*|повтори\w*|всегда|не\s+оплач\w*|должн\w*|просроч\w*)"
)


def list_question(run: Run) -> ToolCall | None:
    """Просят показать то, что уже есть: список показывает та же операция, создание ей этим ходом не открывается."""
    low = S(words(run))
    if CHANGE_RE.search(low) or _plus(run.message) or len(low.split()) > 25:
        return None
    for name, rx in LIST_ASKS:
        if rx.search(low):
            return _call(run, name, {"action": "list"})
    return None


def withhold(run: Run) -> None:
    """Вопрос со словами дела открывать операцию записи не должен: «какие счета надо оплатить до пятницы», «сколько рублей
    выйдет за сто долларов», «справка: сколько поступило». Ни модель, ни правила документ по такой реплике не подготовят."""
    for name in sorted(run.allowed_drafts & (ASK_FIRST | {"create_certificate_request"})):
        if holds(run, name):
            run.allowed_drafts = run.allowed_drafts - {name}
    if asks_why_failed(S(words(run))) and holds(run, "create_payment_draft"):
        run.allowed_drafts = run.allowed_drafts - {"create_payment_draft", "repeat_payment"}
    # вопрос создание не открывает, а показ списка той же операцией — открывает: по действию, а не по имени
    run.list_only = set(list_actions()) - run.allowed_drafts
    if "create_payment_batch" in run.allowed_drafts and wanted(run) == "create_payment_batch":
        # «закрыть разом все счета поставщиков до пятницы»: один пакет, а не пять отдельных платежей (круг 9)
        run.allowed_drafts = run.allowed_drafts - {"create_payment_draft", "repeat_payment"}


ASK_FIRST = frozenset(
    {"create_payment_batch", "create_reminder", "create_salary_payment", "order_card", "create_budget_payment", "create_fx_order"}
)
# «можно ли разом рассчитаться», «мне бы подоходный заплатить» — вежливая команда, если до неё нет вопросительного слова
POLITE_DO_RE = re.compile(
    r"(?<![а-я])(?:можно|можете|можешь|сможете|сможешь|получится|хочу|хотел\w*|нужно|надо|мне\s+бы|нада|трэба|хачу|прошу|давайте?|пора|необходимо|требуется|час|"
    r"помоги(?:те)?|поможе(?:те|шь)|собираюсь|планирую|решил\w*|(?:по)?просил\w*|просит|просят|велел\w*|дапамажы(?:це)?)(?:\s+ли)?[\s,]+(?:\S+\s+){0,6}?"
    r"(?:рассчитаться|оплатить|закрыть|погасить|заплатить|перечислить|перевести|выдать|выплатить|уплатить|оформить|заказать|напомнить|напомнили|завести|провести|"
    r"обменять|обменть|поменять|купить|продать|разменять|конвертировать|взять|абмяняць|купиць|получить\s+(?:\d|сто|двест|трист|пятьдесят)|"
    r"сделать\s+(?:\S+\s+){0,2}?(?:перевод|плат[её]ж|оплату|обмен|заявк|пакет|карт|напоминан)|"
    r"аплациць|заплациць|закрыць|различыцца|рассчитацца|аформиць|расплатиться|расплациц|разобраться\s+со?\s+(?:всеми\s+)?(?:сч[её]т|долг|поставщик))(?![а-я])"
)
# «мне нужно, чтобы банк оплатил взносы», «хочу, чтобы платёж был проведён» — просьба сделать
DONE_RE = re.compile(
    r"(?:нужно|надо|хочу|хотел\w*|прошу|трэба|хачу|просьба)\s*,?\s*(?:чтобы|чтоб|каб)\s+(?:\S+\s+){0,8}?(?:(?:за|о|у|вы|про)?платил\w*|(?:за|о|у)?плачен\w*|перечислил\w*|перев[её]л\w*|"
    r"провел\w*|провед[её]н\w*|прош[её]л|уш[её]л|ушл[аои]|списал\w*|получил\w*|оформил\w*|закрыл\w*|погасил\w*|напомнил\w*|выдал\w*|заплац\w*|аплац\w*)(?![а-я])"
)


def commands(flat: str) -> bool:
    """Есть ли в реплике прямая или вежливая команда сделать. «Какие счета надо оплатить» — нет: вопрос раньше дела."""
    for c in wishes.clauses(flat):
        if COMMAND_RE.search(c):
            return True
        if DONE_RE.search(c):
            return True
        if wishes.MODAL_RE.search(c) and wishes._typo_of(c, ("обменять", "поменять", "разменять", "оплатить", "заплатить", "перевести", "рассчитаться", "закрыть")):
            return True  # «мне нужно помменять рубли на евро» — просьба с опечаткой
        m = POLITE_DO_RE.search(c)
        if m and not (wishes.QUESTION_RE.search(c[: m.end()]) or ASKING_RE.search(c[: m.end()])):
            return True
    return False


ONLY_RE = re.compile(
    r"(?<![а-я])(?:только|тольки|давай(?:те)?|ладно|ок|тот|этот|его|оплати\w*|оплт\w*|закр\w*|остальн\w+|толькі)(?![а-я])"
)


async def one_invoice(run: Run) -> ToolCall | None:
    """После списка счетов назвали одного поставщика: «нет, только стеклодекор, остальные пока нет», «давай по стеклодекору,
    тот счёт» — просьба оплатить его единственный неоплаченный счёт. Вопрос — не просьба."""
    if run.session.last_read_op != "list_incoming_invoices" or run.view.attachment is not None or run.scam_said:
        return None
    low = S(words(run))
    if len(low.split()) > 30 or "?" in run.message or wishes.QUESTION_RE.search(low) or not ONLY_RE.search(low) or _plus(run.message):
        return None
    closing = [c for c in wishes.clauses(run.message) if wishes.CLOSE_IT_RE.search(c) or (wishes.pay_clause(c) and not wishes.READ_RE.search(c))]
    if not closing and wishes.READ_RE.search(low):
        return None
    if re.search(r"реквизит|выписк|статус|почему|не\s+плати|не\s+оплачива", low):
        return None
    # «Стройдрев тот самый, спасибо. А ещё посмотри, есть ли счёт от Бухгалтер-Профи, его надо закрыть» — фирма из просьбы
    cp = (await _one_payee(run, closing[-1]) if closing else None) or await _one_payee(run, run.message)
    if cp is None:
        return None
    found = await invoice_of(run, cp, "")
    return _call(run, "create_payment_draft", {"counterparty_id": cp.id, "invoice_number": found[1]}) if found else None


SAME_TRANSFER_RE = re.compile(r"(?<![а-я])(?:тот|такой|той|тый|таки)\s+ж[еэ]?\s+(?:самый\s+|сам\s+)?(?:перевод|платеж|пераказ|плацеж)|то\s+же\s+самое|тое\s+самае")


async def _same_as_last(run: Run) -> list[ToolCall] | None:
    """«тогда ещё одно: тот же перевод, только Савицкому за доставку» сразу после документа: сумма — его, а не из давней
    истории Савицкого (круг 9)."""
    last, amount = run.session.last_draft_call, run.session.doc_amount or run.session.last_amount
    if last is None or last[2] != "create_payment_draft" or amount is None or _plus(run.message):
        return None
    if not SAME_TRANSFER_RE.search(S(words(run))) or not re.search(r"(?<![а-я])(?:только|но|тольки|тильки|адно)(?![а-я])", S(words(run))):
        return None
    cp = await _one_payee(run, run.message)
    if cp is None or "create_payment_draft" not in run.allowed_drafts:
        return None
    what = purposes.from_words([words(run)], cp.name)
    return [_call(run, "create_payment_draft", {"counterparty_id": cp.id, "amount": _money(amount)} | ({"purpose": purpose_text(what)} if what else {}))]


async def documents(orch: Orchestrator, run: Run) -> list[ToolCall]:
    """Вызовы операций записи, которые понятны из реплики целиком. Не понятно — пусто."""
    if run.list_call is not None and not run.allowed_drafts:
        return [run.list_call]  # «какие счета я выставил»: модель списка не показала
    if run.view.attachment is not None or not run.allowed_drafts:
        return []
    if run.scam_said:
        # просьба с признаками обмана: платёж готовится, «стоп» ставит антимошенник — с паузой и советом (docs/15, 5)
        return [c for c in await payment_calls(run) if c.name == "create_payment_draft"]
    name = wanted(run)
    if name is None or holds(run, name):
        return []
    if name == "create_payment_draft":
        return [c for c in await payment_calls(run) if c.name in ("find_counterparty", "create_payment_draft")]
    if orch.registry.get(name) is None or name in orch.registry.disabled:
        return []
    if name == "repeat_payment" and (same := await _same_as_last(run)) is not None:
        return same
    builder = BUILDERS.get(name)
    if builder is None:
        return [_call(run, name, {})]
    args = await builder(run)
    return [_call(run, name, args)] if args is not None else []


def missing(run: Run, calls: list[ToolCall]) -> list[ToolCall]:
    """Что из понятого ещё не сделано: документ на этого получателя уже есть — второй раз не нужен."""
    done_cp = {d.payee.id for d, _ in run.drafts if getattr(d, "payee", None) is not None}
    done_ops = {s.operation for s in run.steps if s.status == "ok"} - {"create_payment_draft", "find_counterparty"}
    out = []
    asked = [c for c in calls if c.name == "create_payment_draft"]
    made = [d for d, _ in run.drafts if getattr(d, "payee", None) is not None]
    for c in calls:
        if c.name in done_ops:
            continue  # отмена или заявка этим ходом уже сделана
        if c.name == "create_payment_draft":
            if c.arguments.get("counterparty_id") in done_cp:
                continue
            if len(made) >= len(asked):
                continue  # просили один платёж, один и подготовлен: второй — другому человеку — не нужен никогда
        elif run.drafts:
            continue
        out.append(c)
    return out


# ---------------------------------------------------------------------------------------------------------------------
# чтение, которое понятно без модели
# ---------------------------------------------------------------------------------------------------------------------
# «посмотри, что я там ещё не подписал», «что ждёт моей подписи», «какие платежи висят на подписи»
UNSIGNED_RE = re.compile(
    r"(?<![а-я])не\s*подпис[а-я]*|неподписан\w*|без\s+(?:моей\s+)?подпис\w*|(?:жд[ую]т?|ждет|чака\w*)\s+(?:\S+\s+){0,2}?подпис\w*|(?:на|в)\s+подпис[ьи](?![а-я])|"
    r"(?:надо|нужно|осталось|что\s+(?:еще|там|мне)?)\s*(?:\S+\s+){0,3}?подписать|(?<![а-я])не\s+падпис\w*|на\s+подписани\w*"
)
UNSIGNED_ASK_RE = re.compile(
    r"(?<![а-я])(?:посмотр\w*|псомотр\w*|глян\w*|покаж\w*|пакаж\w*|провер\w*|правер\w*|узна\w*|скаж\w*|подскаж\w*|что|шт[оа]|какие|какой|якия|есть\s+ли|сколько|"
    r"кольки|список|вис\w+|леж\w+|остал\w+|хочу|нужно|надо|мне|мои|документ\w*|платеж\w*|черновик\w*)(?![а-я])"
)
# «проверь, надёжная ли фирма», «хочу убедиться, что это не мошенники» — проверка получателя до платежа
CHECK_PAYEE_RE = re.compile(
    r"(?:на|благона)дежн\w*|надзейн\w*|репутаци\w*|(?<![а-я])не\s+(?:обман\w*|мошенник\w*|кинут|пропад\w*|фирма-однодневк\w*|лип\w*)|"
    r"(?:стоит|можно)\s+ли\s+(?:\S+\s+){0,3}?(?:платить|связываться|доверять|иметь\s+дело|работать)|"
    r"(?:провер\w*|правер\w*|убедит\w*|пробит\w*|пробей\w*)\s+(?:\S+\s+){0,5}?(?:фирм\w*|компани\w*|контрагент\w*|поставщик\w*|получател\w*|чист\w*|нормальн\w*|"
    r"живая|действу\w*|в\s+реестр\w*|по\s+реестр\w*)|(?:фирм\w*|компани\w*|контрагент\w*|поставщик\w*|получател\w*)\s+(?:\S+\s+){0,4}?(?:провер\w*|правер\w*|пробит\w*|чист\w*)"
)
# «на что я стал тратить больше обычного», «куда деньги стали уходить быстрее»
TRENDS_RE = re.compile(
    r"(?:стал\w*|начал\w*|пача[ул]\w*)\s+(?:\S+\s+){0,3}?(?:больше|болей|больш|быстрее)\s+(?:\S+\s+){0,2}?(?:трат\w*|уход\w*|трац\w*|выдатк\w*)|"
    r"(?:стал\w*|начал\w*|пача[ул]\w*)\s+(?:\S+\s+){0,2}?(?:трат\w*|уход\w*|трац\w*)\s+(?:\S+\s+){0,2}?(?:больше|болей|больш)|"
    r"(?:трат\w*|трачу|уходит|трац\w*|расход\w*|выдатк\w*)\s+(?:\S+\s+){0,3}?(?:больше|болей|больш|быстрее)\s*,?\s*(?:чем\s+|за\s+)?(?:обычн\w*|раньше|раней|прежде|звычайн\w*)|"
    r"(?:расход|трат|выдатк)\w*\s+(?:\S+\s+){0,3}?(?:вырос\w*|подрос\w*|увелич\w*|растут|вырасл\w*)|(?:вырос\w*|подрос\w*|увелич\w*|растут)\s+(?:\S+\s+){0,3}?(?:расход|трат)\w*"
)
MY_REQ_RE = re.compile(
    r"(?:мо[июя]|моих|мои\s+же|сво[ией]+|своих|наши|нашего|у\s+меня(?!\s+нет)(?!\s+нету)(?!\s+няма))\s+(?:(?!нет|их|его|ее)\S+\s+){0,3}?(?:реквизит\w*|рэквизит\w*|унп|iban|номер\w*\s+сч[её]т\w*)|"
    r"(?:реквизит\w*|рэквизит\w*)\s+для\s+(?:оплаты|перевода|платежа|клиент\w*|покупател\w*|заказчик\w*)|"
    r"(?:реквизит\w*|рэквизит\w*)\s+(?:\S+\s+){0,2}?(?:моего|моей|моих|нашего|нашей|свои|мои|мае|свае)|мой\s+(?:унп|iban|номер\s+сч[её]та)|"
    r"чтобы\s+(?:клиент|мне|он\w*)\s+(?:\S+\s+){0,3}?(?:перев|заплат|оплат|скин|перечисл)"
)
_REQ = r"(?:реквизит\w*|рэквизит\w*|унп(?![а-я])|расч[её]тн\w*\s+сч[её]т\w*|iban|нумар\s+рахунк\w*\s+(?:и|і)\s+унп)"
_ASK = (
    r"(?:скин\w*|кинь\w*|дай\w*|подскаж\w*|покаж\w*|показ\w*|какие|какой|какая|узна\w*|нуж(?:ен|ны|но)|глян\w*|посмотр\w*|найд\w*|скаж\w*|"
    r"пришл\w*|напомн\w*|пакаж\w*|падкаж\w*|знайдз\w*|патрэбн\w*|хочу|хачу|можно|трэба|есть\s+ли|где|отправь|дайте|интересу\w*|"
    r"якия|яки|запомнил\w*|получить)"
)
REQ_RE = re.compile(r"(?<![а-я])" + _REQ)
# просьба показать реквизиты: слово-просьба рядом с «реквизиты», «УНП», «расчётный счёт» — в одном предложении
REQ_NEAR_RE = re.compile(
    r"(?<![а-я])" + _ASK + r"(?:\s+|,\s*|:\s*)(?:[^\s.!?]+\s+){0,10}?" + _REQ + r"|(?<![а-я])" + _REQ
    + r"\s*(?:[^\s.!?]+\s+){0,5}?(?<![а-я])" + _ASK
)


def _sentences(low: str) -> list[str]:
    return [s for s in re.split(r"(?<!\d)[.!?\n]+(?!\d)", low) if s.strip()]


CARDS_RE = re.compile(
    r"(?:каки[ех]|якия|яки[ях]|что\s+за|список|перечень)\s+(?:\S+\s+){0,3}?карт\w*\s+(?:\S+\s+){0,5}?(?:можно|можете|может|предлага\w*|"
    r"бывают|доступн\w*|оформ\w*|аформ\w*|завести|выпуск\w*|есть\s+у\s+(?:вас|банка)|у\s+вас|ёсць|прапан\w*)|"
    r"карт\w*(?:\s+\S+){0,4}?[\s.,!]+(?:каки[ех]|что)\s+(?:у\s+вас\s+)?(?:есть|бывают)|(?:каки[ех]|якия)\s+(?:\S+\s+){0,2}?карт\w*\s+(?:\S+\s+){0,3}?даступн\w*|"
    r"(?:подбер\w*|подобра\w*|падбер\w*|посовет\w*|выбра\w*|лучш\w+|выгодн\w+|какую)\s+(?:\S+\s+){0,3}?карт\w*|"
    r"карт\w*\s+(?:\S+\s+){0,4}?(?:выгодн\w*|кэшб\w*|кешб\w*|возвращ\w*|верн[её]т)|"
    r"(?:каки[ех]|якия)\s+карт\w*\s+(?:\S+\s+){0,3}?(?:ваш\s+)?банк\w*"
)
# «какие карты банка я могу оформить на ИП», «якія карты ў вашым банку можна аформіць», «какие карты сейчас доступны»
CARDS_OFFER_RE = re.compile(
    r"(?:как(?:ие|их|ую|ая|ой)|якия|яки[ях]|якую|что\s+за|про|по)\s+(?:\S+\s+){0,6}?карт\w*\s*,?\s+(?:\S+\s+){0,9}?(?:можно|можна|могу|можем|можете|может|"
    r"доступн\w*|оформ\w*|аформ\w*|предлага\w*|прапан\w*|есть\s+у\s+(?:вас|банка)|у\s+вас(?:\s+сейчас)?(?:\s+есть)?|ёсць|получени\w*|выпуска\w*)|"
    r"карт\w*\s*,?\s+(?:\S+\s+){0,3}?(?:котор\w+|якия)\s+(?:\S+\s+){0,4}?(?:можно|можна|могу|доступн\w*)|"
    r"(?:смотрю|посмотреть|глянуть|выбираю|изучаю)\s+(?:\S+\s+){0,4}?карт\w*"
)
CARDS_MINE_RE = re.compile(
    r"(?:(?<![а-я])мо[яиюейхм]+|сво[яиюейхм]+|маи[хм]?|сваи[хм]?)\s+(?:\S+\s+){0,2}?карт|карт\w*\s+(?:\S+\s+){0,2}?(?:у\s+меня|мо[яиюей]+)(?![а-я])|"
    r"у\s+меня\s+(?:\S+\s+){0,2}?карт|мне\s+принадлеж\w*|уже\s+есть|лимит\w*|срок\s+действ"
)
TOP_PAYEE_RE = re.compile(
    r"(?:кому|каму|какому|якому|какой\s+(?:фирме|компании|организации)|кто|на\s+кого|какие\s+получател\w*|какой\s+получател\w*)\s+"
    r"(?:\S+\s+){0,8}?(?:больше\s+всего|больше\s+других|больше\s+всех|чаще\s+всего|самые\s+большие|больш\s+за\s+ус\w*|наибольш\w*|максимальн\w*)|"
    r"(?:больше\s+всего|больше\s+всех|чаще\s+всего)\s+(?:\S+\s+){0,6}?(?:кому|получател\w*|контрагент\w*|поставщик\w*)|"
    r"(?:топ|самый\s+крупный|главный)\s+(?:\S+\s+){0,2}?(?:получател\w*|контрагент\w*|поставщик\w*)"
)
SAVINGS_RE = re.compile(
    r"переплачива\w*|пераплачва\w*|(?:на\s+ч[её]м|где|як|как)\s+(?:\S+\s+){0,5}?(?:с?экономи\w*|сэканом\w*|эканом\w*)|лишн\w+\s+(?:трат\w*|расход\w*)"
)
DEBTORS_RE = re.compile(
    r"(?:кто|хто)\s+(?:\S+\s+){0,4}?(?:мне|нам|меня)\s+(?:\S+\s+){0,3}?(?:долж\w*|винен|винн\w*|задолж\w*|не\s+(?:заплат|оплат|рассчита|заплац)\w*)|"
    r"(?:кто|хто)\s+(?:\S+\s+){0,3}?(?:долж\w*|задолж\w*|винен)\s+(?:мне|нам)|(?:мои|наши|мае)\s+должник\w*|список\s+должник\w*"
)
MONTH_ONLY_RE = re.compile(
    r"(?<!за )(?<!в )(?<![а-я])(?:январь|февраль|март|апрель|май|июнь|июль|август|сентябрь|октябрь|ноябрь|декабрь)(?![а-я])"
)
STATEMENT_ASK_RE = re.compile(
    r"(?:выписк\w*|випіск\w*|выпiск\w*|выписку)\s+(?:\S+\s+){0,12}?(?:только|по\s+(?:операциям\s+с\s+)?(?:фирм\w*|компани\w*|ооо|контрагент\w*|ип)|"
    r"за\s+(?:ноябр|октябр|сентябр|прошл|последн|квартал))"
)
STATEMENT_RE = re.compile(r"^(?:дай\w*\s+|покажи\w*\s+|нужна\s+|пакажы\s+)?(?:выписк\w*|випiск\w*|выпiск\w*)(?:\s|$)")
TOTAL_TO_RE = re.compile(
    r"(?:сколько|скока|скок|кольки|какую\s+сумму|на\s+какую\s+сумму|общ\w+\s+сумм\w*)\s+(?:\S+\s+){0,10}?(?:отдал\w*|заплатил\w*|заплацил\w*|"
    r"перев[её]л\w*|перечислил\w*|потратил\w*|ушло|ушла|отправил\w*|оплатил\w*|выплатил\w*|пераве[лл]\w*|аддал\w*|перевод\w*|платил\w*)"
)


OWN_MONEY_RE = re.compile(
    r"(?:сколько|скока|кольки|какой|глян\w*|покаж\w*|пакаж\w*|узна\w*|проверь\w*|остат\w*|баланс\w*)\s+(?:[^\s.!]+\s+){0,8}?"
    r"(?:(?:своих|собственных|моих|маих|сваих|чистых|реальных)\s+(?:денег|средств|грошай|рублей)|(?:чист\w+|собственн\w+)\s+остат\w*|без\s+(?:учета\s+)?овердрафт\w*)"
)
LIMIT_WORD_RE = re.compile(r"лимит\w*\s+(?:\S+\s+){0,2}?овердрафт|овердрафт\w*\s+(?:\S+\s+){0,2}?лимит|подним\w*|увелич\w*|поменя\w*|измени\w*")
# «скиньте реквизиты получателя: унп и номер счёта, куда перевод закинуть» — просят реквизиты; «можете оплатить?» рядом — платёж
REQ_DIRECT_RE = re.compile(
    r"(?<![а-я])(?:скин\w*|дай\w*|пришл\w*|подскаж\w*|падкаж\w*|покаж\w*|напиш\w*|продиктуй\w*|сообщ\w*)[\s,]+(?:[^\s.!?]+[\s,]+){0,3}?(?:реквизит|рэквизит)\w*[^.!?]{0,40}?(?:унп|номер\w*\s+сч[её]т|р/с|iban|куда)"
)
ASK_DO_RE = re.compile(
    r"(?<![а-я])(?:можете|можешь|сможете|сможешь|получится|хочу|хотел\w*|хотелось|помоги\w*|поможе\w*|давай\w*|сделай\w*|проведи\w*|подготов\w*|оформ\w*|переведи\w*|оплати(?:те)?(?![а-я])|"
    r"заплати(?:те)?(?![а-я])|отправь\w*)\s+(?:\S+\s+){0,5}?(?:оплат|перев|заплат|сделать|провести|отправить|платеж|перевод|\d)"
)


def own_money(text: str) -> bool:
    """«Сколько у меня на счёте своих денег, без овердрафта» — спрашивают остаток."""
    low = S(text)
    return bool(OWN_MONEY_RE.search(low)) and not LIMIT_WORD_RE.search(low)


async def read(orch: Orchestrator, run: Run) -> ToolCall | None:
    """Вопрос, на который код отвечает сам: свои реквизиты, реквизиты получателя, карты банка, кому больше всего."""
    text = run.message
    low = S(words(run))
    if run.view.attachment is not None:
        return None
    hard = run.allowed_drafts - {"create_payment_draft", "create_own_transfer", "order_card", "repeat_payment", "issue_invoice"}
    from apps.agent.tools.ops.counterparty import asks_requisites

    listed = list_question(run) if not run.qa and not intent.several_asks(run.raw_message or text) else None
    from apps.agent.llm.stub import StubProvider

    rules = isinstance(run.provider or orch.provider, StubProvider)  # без модели: вызов её всё равно выбирал бы код
    if listed is not None and orch.registry.get(listed.name) is not None:
        # создание закрыто, показ открыт по действию; список показывает модель, а не показала — код (`documents`)
        run.allowed_drafts, run.list_only, run.list_call = set(), {listed.name}, listed
        return listed if rules else None

    named_sum = bool(_plus(text))
    if rules and not run.qa and asks_why_failed(low) and not (run.allowed_drafts - {"handoff_to_operator"}) and not intent.several_asks(run.raw_message or text):
        cp = await _one_payee(run, text)
        return _call(run, "get_document_status", {"rejected_only": True} | ({"counterparty_query": cp.name} if cp is not None else {}))
    if not run.qa and not named_sum and not run.allowed_drafts and UNSIGNED_RE.search(low) and UNSIGNED_ASK_RE.search(low):
        if not re.search(r"\d{2,}", low) and not CERT_DEBT_RE.search(low):
            return _call(run, "get_document_status", {"only_unsigned": True})
    if not run.qa and not named_sum and CHECK_PAYEE_RE.search(low) and not _imperative_pay(low):
        cp = await _one_payee(run, text)
        if cp is not None and not (run.allowed_drafts - {"create_payment_draft", "handoff_to_operator", "create_counterparty", "repeat_payment"}):
            run.allowed_drafts = set()
            return _call(run, "check_payee", {"counterparty_id": cp.id})
    unknown = bool(re.search(r"реквизит\w*\s+(?:\S+\s+){0,4}?(?:не\s+(?:помню|знаю)|забыл|потерял|нет)|без\s+них", low))
    if run.qa and unknown:
        return None  # ответ на вопрос «кому?»: «получатель — Бухгалтер-Профи, реквизитов под рукой нет»
    mine_known = bool(re.search(r"реквизит\w*\s+(?:\S+\s+){0,3}?(?:у\s+меня\s+)?(?:есть|имею\w*)|указать\s+в\s+реквизит|в\s+реквизитах", low))
    from apps.agent.tools.ops.payment import invoice_number_in

    asked = asks_requisites(text) and not mine_known and not (invoice_number_in(text) and PAY_INVOICE_RE.search(low)) and (
        any(REQ_NEAR_RE.search(c) for c in _sentences(low)) or (unknown and bool(re.search(_ASK, low)))
    )
    # сумма названа — это платёж, и реквизиты показывают, только если человек сказал, что их не знает
    prepares = bool(re.search(r"(?:подготов\w*|сдела\w*|оформ\w*|провед\w*)\s+(?:\S+\s+){0,2}?(?:перевод|плат[её]ж|оплат)", low))
    direct = bool(REQ_DIRECT_RE.search(low)) and not ASK_DO_RE.search(low)
    # «клиент заплатит 1 850, подскажите номер моего р/с и УНП»: сумма — клиента, а реквизиты — свои
    mine = bool(MY_REQ_RE.search(low)) and bool(re.search(r"клиент|покупател|заказчик|клиэнт|заказч|получить\s+(?:оплат|деньг)|мне\s+(?:\S+\s+){0,3}?(?:заплат|оплат|перев)", low))
    if not hard and asked and (not named_sum or unknown or not run.allowed_drafts or direct or mine) and not (named_sum and prepares):
        if MY_REQ_RE.search(low) and not _imperative_pay(low):
            run.allowed_drafts = set()
            return _call(run, "get_my_requisites", {})
        cp = await _one_payee(run, text)
        if cp is not None and not _imperative_pay(low):
            run.allowed_drafts = set()
            return _call(run, "find_counterparty", {"query": cp.name})
        if cp is None and not named_sum and not payees.mentions(text, await payees.book(run)) and NO_NAME_REQ_RE.search(low) and not FOREIGN_REQ_RE.search(low):
            run.allowed_drafts = set()
            return _call(run, "get_my_requisites", {})  # «куда перевести деньги: нужны номер счёта и УНП» — имён нет: свои
    if own_money(text) and not named_sum and not (run.allowed_drafts - {"handoff_to_operator"}):
        run.allowed_drafts = set()
        return _call(run, "get_balances", {})  # «сколько на счёте своих денег, без овердрафта»: остаток, а не овердрафт
    ordered = bool(re.search(r"(?<![а-я])(?:оформ(?:и|ите|ляй|ляйте)|закаж(?:и|ите|ем|у)|замов\w*|подключ(?:и|ите)|аформи(?:це)?)(?![а-я])", low))
    if TRENDS_RE.search(low) and not named_sum and not (run.allowed_drafts - {"handoff_to_operator"}) and not _imperative_pay(low):
        run.allowed_drafts = set()
        return _call(run, "get_spending_trends", {})
    total_to = await _total_to(run, low)
    if total_to is not None:
        run.allowed_drafts = set()
        return total_to
    if SAVINGS_RE.search(low) and not CARDS_RE.search(low) and not (run.allowed_drafts - {"handoff_to_operator", "create_payment_draft"}) and not named_sum:
        run.allowed_drafts = set()
        return _call(run, "find_savings", {})
    long_talk = len(low.split()) >= 10  # короткие вопросы модель понимает и сама
    if DEBTORS_RE.search(low) and not (run.allowed_drafts - {"handoff_to_operator"}) and not asked and long_talk:
        run.allowed_drafts = set()
        return _call(run, "list_debtors", {})
    if TOP_PAYEE_RE.search(low) and not _imperative_pay(low) and not named_sum and not intent.several_asks(run.raw_message or text):
        run.allowed_drafts = set()
        sort = "count" if re.search(r"чаще|часцей", low) else "amount"
        return _call(run, "analyze_spending", {"group_by": "counterparty", "sort": sort, "period": words(run)})
    weak = {"create_payment_draft", "create_own_transfer"} if await weak_payment(run) else set()
    if run.allowed_drafts - {"order_card", "create_salary_payment"} - weak:
        return None
    flat = re.sub(r"(?<![а-я])к+а+р+т", "карт", wishes.question_words(low))
    asking = not run.allowed_drafts or (bool(ASKING_RE.search(flat)) and not COMMAND_RE.search(flat))
    other = re.search(r"лимит|комисс|заблок|потрат|расход|трат[аыу]?(?![а-я])|сколько\s+(?:\S+\s+){0,3}?(?:ушло|списал|приш)|выписк|остат|баланс", flat)
    offered = CARDS_RE.search(flat) or (CARDS_OFFER_RE.search(flat) and asking and not other)
    if offered and not CARDS_MINE_RE.search(flat) and not ordered:
        if not await _names_card(run, low):
            run.allowed_drafts = set()
            return _call(run, "compare_cards", {})
    from apps.agent.core.dialog import orders_product

    if (
        run.session.last_read_op == "compare_cards" and not (run.allowed_drafts - {"order_card"})
        and ABOUT_CARD_RE.search(flat) and not CARDS_MINE_RE.search(flat) and not OTHER_READ_RE.search(flat) and not orders_product(text)
    ):  # fmt: skip
        # «а сколько она в год выходит?», «расскажите, какие там условия» после карт банка — о них же, а не о пакете услуг
        run.allowed_drafts = set()
        return _call(run, "compare_cards", {})
    if run.allowed_drafts:
        return None
    if STATEMENT_RE.match(low) and len(low.split()) <= 6 and MONTH_ONLY_RE.search(low) and not re.search(r"[«\"„]|файл|excel|эксел|ексел|pdf|пдф|бухгалт|только|где|по\s", low):
        return _call(run, "get_statement_report", {"period": "за " + MONTH_ONLY_RE.search(low).group(0).strip()})
    if STATEMENT_RE.match(low) and len(low.split()) <= 9 and not re.search(r"файл|excel|эксел|ексел|pdf|пдф|csv", low):
        # «выписка по Белмебельторгу за октябрь»: по одному получателю, а не по всему счёту
        found = takeback.names(text, payees.mentions(text, await payees.book(run)), run.book)
        cps = list({c.id: c for m in found for c in m.cps}.values())
        if len(cps) == 1:
            return _call(run, "get_statement_report", {"period": words(run), "word": " ".join(payees.core(cps[0])) if not payees.is_person(cps[0]) else payees.core(cps[0])[0]})
    if re.search(r"выписк|выписку|виписк", low) and long_talk and not re.search(
        r"файл|excel|эксел|ексел|pdf|пдф|csv|сверк|сверить|(?<![а-я])висит|непонятн|что\s+(?:это|за)|не\s+помню|списани|не\s+сход", low
    ):
        cps = payees.distinct(takeback.names(text, [m for m in payees.mentions(text, await payees.book(run)) if payees.sure(text, m)], run.book))
        if len(cps) == 1:
            return _call(run, "get_statement_report", {"period": words(run), "word": " ".join(payees.core(cps[0])) if not payees.is_person(cps[0]) else payees.core(cps[0])[0]})
    if STATEMENT_ASK_RE.search(low) and long_talk:
        cp = await _one_payee(run, text)
        if cp is not None:
            names = payees.core(cp)
            return _call(run, "get_statement_report", {"period": words(run), "word": " ".join(names) if not payees.is_person(cp) else names[0]})
    if TOP_PAYEE_RE.search(low) and not intent.several_asks(run.raw_message or text):
        sort = "count" if re.search(r"чаще|часцей", low) else "amount"
        return _call(run, "analyze_spending", {"group_by": "counterparty", "sort": sort, "period": text})
    return None


ABOUT_CARD_RE = re.compile(
    r"(?<![а-я])(?:сколько|скока|кольки|какие|какая|какой|что|чем|расскаж\w*|подробн\w*|зачем|а\s+как)(?![а-я]).{0,80}?"
    r"(?:услови\w*|обслуж\w*|стоит|стоимост\w*|стоить|выходит|выйдет|в\s+год|в\s+месяц|годов\w*|входит|дает|даёт|кэшб\w*|кешб\w*|возврат\w*|комисси\w*|отлич\w*|лимит\w*)"
    r"|(?:услови\w*|обслуживани\w*)\s+(?:\S+\s+){0,3}?(?:какие|какое|сколько|расскаж\w*)"
)
OTHER_READ_RE = re.compile(r"остат|баланс|курс|налог|выписк|сч[её]та(?![а-я])|кредит|депозит|перевод\w*\s+на|зарплат|ушло|потрат")
NO_NAME_REQ_RE = re.compile(
    r"(?:нужн\w*|дайте|дай|скин\w*|подскаж\w*|куда)\s+(?:\S+\s+){0,6}?номер\w*\s+сч[её]т\w*\s+(?:и|,)\s*унп|унп\s+(?:и|,)\s*(?:\S+\s+)?номер\w*\s+сч[её]т|"
    r"куда\s+(?:\S+\s+){0,2}?(?:перевести|переводить|платить)"
)
FOREIGN_REQ_RE = re.compile(r"поставщик\w*|контрагент\w*|получател\w*|(?<![а-я])(?:его|ее|их|ему|ей|им)(?![а-я])|фирм\w*|компани\w*|другому|человек\w*")


async def weak_payment(run: Run) -> bool:
    """О платеже говорит только слово-предмет («удобный payment», «карта для оплаты поставщикам»): ни суммы, ни получателя,
    ни глагола. Вопрос рядом с ним — вопрос."""
    low = re.sub(r"[a-z]+", " ", S(words(run)))  # «payment», «transfer» — слова-предметы, а не глаголы
    if "create_payment_draft" not in run.allowed_drafts or _plus(run.message) or wishes.MOVE_IMP.search(low) or wishes.MOVE_INF.search(low):
        return False
    try:
        bills = INVOICE_WORD_RE.search(re.sub(r"(?:между|на|со?|по|из)\s+(?:\S+\s+)?сч[её]т\w*", " ", low))
        return not payees.mentions(run.message, await payees.book(run)) and not bills
    except BankError:
        return False


async def _total_to(run: Run, low: str) -> ToolCall | None:
    """«Сколько всего я отдал ЛакКраске за октябрь» — итог по одному получателю считает код (круги 9 и 10)."""
    if run.allowed_drafts - {"create_payment_draft", "repeat_payment", "handoff_to_operator"} or _plus(run.message) or run.qa:
        return None
    if not any(TOTAL_TO_RE.search(c) for c in wishes.clauses(wishes.question_words(low))) or _imperative_pay(low):
        return None
    if re.search(r"по\s+(?:месяц|категори|дн)|разбив\w*|сверк|сверить|почему|остал|остат|курс|налог", low):
        return None
    try:
        found = takeback.names(run.message, payees.mentions(run.message, await payees.book(run)), run.book)
    except BankError:
        return None
    cps = list({c.id: c for m in found for c in m.cps}.values())
    if len(cps) != 1:
        return None
    return _call(run, "search_transactions", {"query": cps[0].name, "direction": "debit", "period": words(run)[:300]})


async def _names_card(run: Run, low: str) -> bool:
    """В реплике названа карта каталога — каждым словом имени («всё включено»), а не похожим словом."""
    try:
        titles = [p.title for p in await run.gw.list_card_products()]
    except BankError:
        return False
    said = re.findall(r"[а-я]{3,}", low)
    for title in titles:
        names = references.title_words(title)
        if names and all(any(payees.word_level(w, n) == 3 for w in said) for n in names):
            return True
    return False


def _imperative_pay(low: str) -> bool:
    """Прямая команда заплатить: «оплати Ростку 228,50 и покажи реквизиты». «Нужно перевести, реквизиты не помню,
    подскажи» — просьба показать реквизиты, а не платёж."""
    for c in wishes.clauses(low):
        m = wishes.MOVE_IMP.search(c)
        if m and not REQ_RE.search(c) and _plus(c):
            return True
    return False
