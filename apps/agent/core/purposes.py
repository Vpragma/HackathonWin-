"""За что платёж — словами человека (docs/19, круг 1: вопрос «Что написать в назначении?», когда уже сказано, за что).

«это за кромку для мебели», «оплатить интернет фирме Связь-Онлайн», «за рейс в Гродно», «назначение: аренда» — берётся
из реплики кодом. Чего человек не говорил, назначением не становится: модель его не придумывает (Р-09).
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from typing import Any

from apps.agent.core import money_words
from apps.agent.core.references import spoken
from apps.agent.tools.payee_match import normalize, stem_forms, to_cyrillic

# где назначение кончается
CUT_RE = re.compile(
    r"\s*(?:[.!?;:\n]|,\s|(?<!\d),|\s(?=(?:можешь|можете|сможешь|сделаешь|сделай|получится|плиз|пожалуйста|пж|спасибо|и\s+ещ[её]|а\s+также|"
    r"сумм\w+|получател\w+|на\s+сумму|в\s+размере|ровно|всего|итого|с\s+основн\w+|со\s+сч[её]т\w+|подготов\w*|помоги\w*|поможе\w*|"
    r"давай\w*|хочу|нужно|надо|нада|трэба|скинуть|закинуть|кинуть|перевести|отправить|перекинуть|заплатить|перечислить|мне|как\s|что\s|если\s|потому|чтобы|котор\w+\s|я\s|он[аи]?\s|мы\s|они\s|сегодня|завтра|срочно|сейчас|"
    r"\d+(?:[.,]\d+)?\s*(?:byn|руб|р\b|коп)))|$)"
)
NOT_PURPOSE_RE = re.compile(
    r"^(?:(?:все|всю|весь|мои|свои|наши|усе|мае)?\s*(?:мои\s+|свои\s+)?(?:деньг\w*|деньжат\w*|средств\w*|бабк\w*|бабло|грош\w*|остат\w*|баланс\w*|сбережени\w*)$|"
    r"то\s+же|тоже|это|него|нее|них|раз|один\s+раз|все|всё|\d|январ\w*$|феврал\w*$|март\w*$|апрел\w*$|ма[йя]$|июн\w*$|июл\w*$|"
    r"август\w*$|сентябр\w*$|октябр\w*$|ноябр\w*$|декабр\w*$|месяц$|недел\w+$|год$|квартал$|прошл\w+$|что$|сч[её]т\w*|меня|нас|тебя|ним|ней|"
    r"трансфер\w*$|транзфер\w*$|перевод\w*$|перавод\w*$|пей\w{0,4}$|пэй\w{0,4}$|сенд\w*$|мани$|"
    r"(?:прошл|последн|предыдущ|эт|текущ|весь|целый|минул|апошн)\w*\s+(?:\S+\s+)?(?:недел|месяц|квартал|год|полгод|полугод|дн|раз|тыдз)\w*)"
)
COMMAND_RE = re.compile(
    r"^(?:(?:пожалуйста|плиз|ну|давай|срочно|быстро)[\s,]+)*(?:за|о|у|про)?(?:плати(?:те|ть)?|платить|плачу)(?![а-яё])\s*|^(?:(?:пожалуйста|ну|давай|срочно)[\s,]+)*"
    r"(?:переведи(?:те)?|перевести|отправь(?:те)?|отправить|скинь(?:те)?|кинь(?:те)?|закинь|перечисли(?:те)?|верни(?:те)?|аплаци|заплаци|перавядзи|вярни(?:це)?|pay|send|transfer)(?![а-яёa-z])\s*",
    re.IGNORECASE,
)


# слова просьбы и валюты — не назначение: «Оплата за солярку кинь», «белорусских», «за интернет 18 BYN»
_ORDER_WORD = (
    r"(?:(?:с|за|пере|под)?кин(?:ь|ьте|уть|у|ем)|(?:за|о|про)?плат(?:и|ите|ить|им)|заплачу|оплачу|перевед(?:и|ите|у|ем)|перевести|отправ(?:ь|ьте|ить|лю|им)|перечисл(?:и|ите|ить)|"
    r"давай(?:те)?|сдела(?:й|йте|ть)|подготов(?:ь|ьте|ить)|оформ(?:и|ите|ить)|провед(?:и|ите)|пожалуйста|плиз|пж|пжлст|срочно|быстро|спасибо|верни(?:те)?|вярни(?:це)?|перавядзи|заплаци|аплаци|кали\s+ласка)"
)
_MONEY_WORD = r"(?:белорусск\w*|беларуск\w*|бел\.?|рубл\w*|руб\.?|byn|бел\.?\s*руб\w*|копе\w*|коп\.?)"
_SUM_IN = re.compile(r"(?<![\w№/.,-])\d[\d  ]*(?:[.,]\d{1,2})?\s*(?:byn|бел\w*\s+руб\w*|руб\w*|р\.|коп\w*)(?![а-яёa-z])\.?", re.IGNORECASE)
_EDGE = re.compile(rf"^(?:\s|[,;:—–-])*(?:{_ORDER_WORD}|{_MONEY_WORD})(?![а-яёa-z])[\s,;:—–-]*|[\s,;:—–-]+(?:{_ORDER_WORD}|и|а|но|да)[\s.,!]*$|(?<!\d)[\s,;:—–-]+{_MONEY_WORD}[\s.,!]*$", re.IGNORECASE)
_BAN_TAIL = re.compile(r"[\s,;—–-]+(?:и|а|но|да)?\s*(?:больше\s+)?не\s+(?:плати|платить|заплати|переводи|переведи|отправляй|отправь|надо|нужно|трогай|кидай|плаци)\w*(?![а-яё]).*$", re.IGNORECASE | re.DOTALL)
_NOT_X_BUT_Y = re.compile(r"^(?P<head>(?:оплата|платеж|платёж)\s+)?(?:за\s+)?не\s+(?:за\s+)?[^,.;]{2,60}?[\s,]+а\s+(?P<y>[^.;]{2,})$", re.IGNORECASE)
_Y_NOT_X = re.compile(r"^(?P<y>[^.;]{2,}?)[\s,]+а\s+не\s+(?:за\s+)?[^.;]{2,60}$", re.IGNORECASE)


def guard(purpose: str, *, sums: bool = True) -> str:
    """Сторож назначения перед документом: без слов-команд, без «не X, а Y» (остаётся Y), без сумм и слов валюты, без хвоста
    «и не плати …». Ничего не осталось — пусто: «за что» спросит операция."""
    out = re.sub(r"\s+", " ", purpose or "").strip()
    if not out:
        return ""
    out = _BAN_TAIL.sub("", out)
    if (tail := COMMAND_TAIL_RE.search(spoken(out))) is not None and tail.start() > 0:
        out = out[: tail.start()]  # «за аренду кинь давай быстрее»
    if (m := _NOT_X_BUT_Y.match(out)) is not None:
        out = m.group("y").strip()
        if m.group("head") and not out.lower().startswith(("за ", "оплата")):
            out = f"за {out}"
        out = ("Оплата " + out) if out.lower().startswith("за ") else out
    elif (m := _Y_NOT_X.match(out)) is not None:
        out = m.group("y").strip()
    before = out if sums else ""
    # сумма налога («в т. ч. НДС 20 % 25,00 BYN») — часть назначения, сумма платежа — нет
    if sums:  # в описании счёта покупателю («столы 2 шт. по 100 руб.») цены остаются
        out = _SUM_IN.sub(lambda m: m.group(0) if re.search(r"НДС[^.;]{0,16}$", before[: m.start()], re.IGNORECASE) else " ", out)
    while (cut := _EDGE.sub("", out)) != out:
        out = cut
    out = re.sub(r"\s+", " ", out).strip(" ,;:—–-")
    letters = re.sub(r"^(?:оплата|платеж|платёж)?\s*(?:за|на|по)?\s*", "", out, flags=re.IGNORECASE)
    cut_off = out != re.sub(r"\s+", " ", purpose or "").strip(" ,;:—–-")  # вырезано что-то — или слова как были («Оплата»)
    if (cut_off and len(re.findall(r"[а-яёa-z]", letters, re.IGNORECASE)) < 2) or re.fullmatch(rf"(?i)(?:{_MONEY_WORD}|\s)+", out):
        return ""
    return grammar(out)[:210]


def grammar(purpose: str) -> str:
    """«Оплата за доставка мебели» — «Оплата за доставку мебели»."""
    m = re.match(r"((?:оплата\s+)?за\s+)([а-яё]+)", purpose or "", re.IGNORECASE)
    return purpose if m is None else m.group(1) + for_what(m.group(2)) + purpose[m.end() :]


def without_command(purpose: str, payee: str, names: list[Any] | None = None) -> str:
    """«заплати ковалёву за аренду» в назначении: глагол и получатель — никогда. Остаётся «Оплата за аренду» или пусто."""
    low = spoken(purpose)
    m = COMMAND_RE.match(purpose) or COMMAND_RE.match(low)
    if m is None:
        return purpose
    rest = purpose[m.end() :]
    for a, b in names or []:
        if a >= m.end():
            rest = rest[: a - m.end()] + " " * (b - a) + rest[b - m.end() :]
    said = from_words([rest], payee)
    return f"Оплата {said}" if said and said.lower().startswith(("за ", "на ", "по ")) else (f"Оплата за {said}" if said else "")


# каждое «за …» — отдельно: «та же сумма, что за дрель, только Савицкому за доставку» — верно последнее
FOR_RE = re.compile(r"(?<![а-яё])за\s+(?=(?P<what>[а-яёіў«\"a-z][^\n]{1,160}))", re.IGNORECASE)
NAMED_RE = re.compile(
    r"назначени\w*(?:\s+платежа)?\s*(?:[:\-—]|будет|напиши\w*|укажи\w*|пусть\s+будет|такое|—)\s*[«\"]?(?P<what>[^«»\"\n.!?]{3,140})",
    re.IGNORECASE,
)
PAY_WHAT_RE = re.compile(
    r"(?<![а-яё])(?:оплатить|оплаттиь|оплатиь|оплтаить|оплаить|оплати(?:те)?|оплачу|оплату|оплата|проплатить|аплаціць|аплаци|аплаціце|payment\s+за|оплатим)\s+(?:за\s+)?"
    r"(?P<what>[а-яёіў][^\n]{2,120})",
    re.IGNORECASE,
)
PAY_WHAT_BAD = re.compile(
    r"^(?:сч[её]т\w*|деньг\w*|сумм\w*|плат[её]ж\w*|налог\w*|взнос\w*|фсзн|имнс|по\s|на\s|в\s|с\s|фирм\w*|ип\s|ооо\s|поставщик\w*|этим|этому|ему|им\b|"
    r"ей\b|вс[её]\s|все\s|его\b|её\b|ее\b|их\b|карт\w*|кредит\w*|сам\w*|сразу|сегодня|завтра|кому|что|сколько|от\s|без\s|туда|это\b|эту\b|этот\b)"
)
DATIVE_PAYEE_RE = re.compile(
    r"\s+(?:фирме|компании|ип|ооо|чуп|магазину|поставщику|получателю|центру|для|у|в|на|от)\s+[«\"]?[А-ЯЁA-Zа-яёa-z]"
)


COMMAND_TAIL_RE = re.compile(
    r"(?:[\s,.;]+(?:и\s+|ну\s+|а\s+)?(?:с?кинь(?:те)?|закинь(?:те)?|перекинь|переведи(?:те)?|отправь(?:те)?|заплати(?:те)?|оплати(?:те)?|плати(?:те)?|давай(?:те)?|быстрее|побыстрее|быстро|скорее|срочно|пожалуйста|плиз|"
    r"аплаци|заплаци|дашли|хутчэй|хутчей|кали\s+ласка))+[\s.!]*$|[\s,.;]+(?:и|а|но)\s+(?:больше\s+)?не\s+(?:плати|плаци|оплачивай|переводи|отправляй|перечисляй)(?![а-я]).*$"
)


def _cut(what: str, payee: str) -> str:
    m = CUT_RE.search(what)
    if m and m.start() > 0:
        what = what[: m.start()]
    tail = COMMAND_TAIL_RE.search(spoken(what))
    if tail and tail.start() > 0:
        what = what[: tail.start()]  # «за аренду кинь давай быстрее»: приказ в назначение не идёт
    # имя получателя в хвосте — не назначение: «за телефон в связь-онлайн», «интернет фирме Связь-Онлайн»
    names = {f for t in normalize(payee).split() if len(t) >= 4 for f in stem_forms(t)}
    words = what.split()
    for i, w in enumerate(words):
        low = normalize(w)
        hit = any(f in names for f in stem_forms(low)) if len(low) >= 4 else False
        joined = normalize(" ".join(words[i : i + 2])).replace(" ", "")
        hit = hit or (
            len(joined) >= 6
            and any(n.replace(" ", "").startswith(joined[:6]) for n in (normalize(payee).replace(" ", ""),))
        )
        if hit and any(low.startswith(n) and re.fullmatch(r"и[юяйи]|ск[а-я]+", low[len(n) :]) for n in normalize(payee).split() if len(n) >= 5):
            hit = False  # «за бухгалтерию» фирме «Бухгалтер-Профи» — за что, а не кому
        if hit and i > 0:
            words = words[:i]
            while words and spoken(words[-1]) in (
                "фирме",
                "компании",
                "ип",
                "ооо",
                "чуп",
                "в",
                "на",
                "для",
                "у",
                "от",
                "магазину",
                "центру",
                "к",
            ):
                words.pop()
            break
        if hit and i == 0:
            return ""
    return " ".join(words).strip(' «»"„“,.:;—-')


# «80 рублей на плиты», «300 на материалы»: после суммы «на» — за что
ON_RE = re.compile(
    r"\d(?:[.,]\d{1,2})?\s*(?:byn|руб\w*|р\.?)?\s+на\s+(?P<what>(?!сч[её]т|карт|сумм|завтра|сегодн|послезавтра|понедел|вторн|сред|четв|"
    r"пятн|субб|воскр|недел|месяц|год|имя|адрес|мо[июяй]|сво|личн|лини|р/с|почт|этот|эту|того|тот|него|неё|нее|них|меня|нас|все|всё|"
    r"сайт|номер|руках|руки|день|врем|основ|расч|\d)[а-яёіў][^\n]{2,80})",
    re.IGNORECASE,
)


# «они картриджи мне привезли», «мне направляющие привезли», «закупали материалы у магазина» — за что, сказано между делом
_NOUN = r"[а-яё-]{4,}(?:\s+(?!мне|нам|вчера|сегодня|на|у|в)[а-яё-]{4,})?"
BROUGHT_RE = re.compile(
    r"(?:они|он|она|мне|нам)\s+(?:мне\s+|нам\s+|уже\s+|вчера\s+)*(?P<what>" + _NOUN + r")\s+(?:мне\s+|нам\s+|уже\s+)*"
    r"(?:привез\w*|привоз\w*|доставил\w*|поставил\w*|поставлял\w*|отгрузил\w*|починил\w*|собрал\w*|прывез\w*)",
    re.IGNORECASE,
)
# «они мне привезли брус для мастерской» — то же, сказанное глаголом вперёд
BROUGHT_AFTER_RE = re.compile(
    r"(?:они|он|она|котор\w+)\s+(?:мне\s+|нам\s+|уже\s+|вчера\s+|недавно\s+)*(?:привез\w*|привоз\w*|доставил\w*|поставил\w*|поставлял\w*|прислал\w*|"
    r"отгрузил\w*|починил\w*|отремонтировал\w*|прывез\w*)\s+(?:мне\s+|нам\s+|нашу?\s+|новы[ей]\s+)*(?P<what>[а-яё-]{4,})",
    re.IGNORECASE,
)
BOUGHT_RE = re.compile(
    r"(?<![а-яё])(?:закупал\w*|закупил\w*|купил\w*|покупал\w*|брал\w*|взял\w*|забирал\w*|забрал\w*|заказывал\w*|заказал\w*)\s+"
    r"(?:у\s+\S+\s+|там\s+|мы\s+)?(?P<what>" + _NOUN + r")",
    re.IGNORECASE,
)


# «выставить счёт „Лесной поляне“ на стол — 1480», «счёт клиенту: кухня»: за что счёт покупателю
GOODS_RE = re.compile(
    r"(?:сч[её]т|рахунак|инвойс|invoice)\w*\s+(?:[^\s.!?]+\s+){0,6}?(?:на|за|для\s+оплаты)\s+(?P<what>(?!сумм|имя|адрес|почт|завтра|сегодн|"
    r"оплат|нег|неё|них|\d)[а-яёіў][^\n.!?]{2,80})",
    re.IGNORECASE,
)


def goods(text: str, payee: str = "") -> str:
    """За что счёт покупателю — словами человека: «на стол», «за кухню»."""
    said = _readable(text)
    for m in GOODS_RE.finditer(said):
        what = re.split(r"\s+[—–-]\s+|\s+(?=\d)|,\s", _cut(m.group("what"), payee))[0].strip(' «»"—–-')
        what = re.sub(r"\s+(?:тысяч\w*|сто|двести|триста|четыреста|пятьсот|шестьсот|семьсот|восемьсот|девятьсот|одна|две|три)(?![а-яё]).*$", "", what)
        low = spoken(what)
        if len(low) >= 3 and not NOT_PURPOSE_RE.match(low) and not _same_name(low, payee) and len(low.split()) <= 5:
            return what[:120]
    return ""


# «автоплатёж на интернет», «платёж на аренду» — за что, сказано через «на»
PAY_ON_RE = re.compile(
    r"(?:автоплат[её]ж\w*|плат[её]ж\w*|перевод\w*|оплат\w+)\s+(?:на|по)\s+(?P<what>(?!сч[её]т|сумм|карт|им[яе]|ип\s|ооо|завтра|сегодн|фирм|компани|\d)"
    r"[а-яёіў][^\n]{2,60})",
    re.IGNORECASE,
)
_PLAIN_WORD = re.compile(r"[а-яёіў-]{4,}", re.IGNORECASE)
_NOT_LEFT = re.compile(
    r"(?:перев\w*|перав\w*|плат\w*|оплат\w*|заплат\w*|отправ\w*|скин\w*|закин\w*|кин\w*|выста[вўу]\w*|рахун\w*|выпиш\w*|выпис\w*|созда\w*|оформ\w*|сформир\w*|нуж\w*|надо|трэба|хочу|можно|можешь|пожалуйста|плиз|срочно|"
    r"сегодня|завтра|сейчас|рубл\w*|рублей|копе\w*|byn|тысяч\w*|сумм\w*|сч[её]т\w*|фирм\w*|компани\w*|получател\w*|привет|здравствуй\w*|добр\w*|"
    r"день|вечер|утро|подготов\w*|сделай\w*|сделать|давай\w*|мне|меня|этим|этому|тому|туда|ребятам|ещ[её]|потом|просто|один|одна|номер\w*|"
    r"всего|итого|ровно|половин\w*|сотн\w*|сотк\w*|двест\w*|трист\w*|четырест\w*|пятьсот|шестьсот|семьсот|восемьсот|девятьсот|двадцат\w*|тридцат\w*|"
    r"лучше|точнее|вернее|тогда|хорошо|ладно|вместо|опять|снова|больше|меньше|правильно|понял\w*|понят\w*|знаеш\w*|знает\w*|говор\w*|сказал\w*|"
    r"хотел\w*|помниш\w*|думаю|думай|наверн\w*|блин|короче|типа|нибудь|что-нибудь|неважно|пофиг|любой|любую|любое|решай|решил\w*|"
    r"сорок|пятьдесят|шестьдесят|семьдесят|восемьдесят|девяносто|банк\w*|реквизит\w*|сразу|быстр\w*|только|самый|самому|обычно|слушай\w*|"
    r"карт\w*|кажд\w*|месяц\w*|числ\w*|январ\w*|феврал\w*|март\w*|апрел\w*|июн\w*|июл\w*|август\w*|сентябр\w*|октябр\w*|ноябр\w*|декабр\w*)",
    re.IGNORECASE,
)


def leftover(text: str, payee: str) -> str:
    """Короткая реплика без глаголов и предлогов: «830 белмебельторг петли ручки» — что осталось после получателя и суммы,
    то и оплачивается. Только в коротких репликах, только если осталось одно-три слова и стоят они подряд."""
    if "\n" in text.strip():  # реплика и ответы на вопросы о ней: что платим — в той строке, где назван получатель
        return next((what for line in reversed(text.split("\n")) if line.strip() and (what := leftover(line, payee))), "")
    said = _readable(text)
    if "?" in said or len(said.split()) > 11 or re.search(r"\bза\b|назначени", said, re.IGNORECASE):
        return ""
    out: list[str] = []
    ended = named = False
    for m in re.finditer(r"[A-Za-zА-Яа-яЁёІіЎў-]+|\d[\d\s.,]*", said):
        word = m.group(0)
        plain = _PLAIN_WORD.fullmatch(word)
        mine = bool(plain) and (_same_name(word, payee) or _near_name(word, payee))
        named = named or mine
        bad = not plain or _NOT_LEFT.fullmatch(spoken(word)) or mine or money_words.number_like(word) or NOT_PURPOSE_RE.match(spoken(word))
        if bad:
            ended = bool(out)
            continue
        if ended:
            return ""
        out.append(word)
    # имя получателя должно быть в этой же реплике: «нет, лучше 350» — поправка суммы, а не назначение «лучше»
    return " ".join([for_what(out[0]), *out[1:]]) if named and 1 <= len(out) <= 3 else ""


_FEMININE = re.compile(
    r"((?:аренд|доставк|сборк|уборк|фурнитур|консультаци|бухгалтери|краск|грунтовк|кромк|предоплат|отгрузк|покраск|упаковк|реклам|подписк|охран|страховк|"
    r"перевозк|поставк|установк|настройк|продукци|услуг|работ|плитк|древесин|фанер|оплат|уборк|чистк|мойк|стрижк|заправк|печат|полиграфи|страховк|покупк|консультаци))([ая])", re.IGNORECASE
)  # fmt: skip


def for_what(word: str) -> str:
    """«ковалёв 800 аренда» — «за аренду»."""
    word = re.sub(r"^(арэнд)", lambda m: "Аренд" if m.group(1)[0].isupper() else "аренд", word, flags=re.IGNORECASE)
    word = re.sub(r"^(дастаўк|дастаук)", "доставк", word, flags=re.IGNORECASE)
    m = _FEMININE.fullmatch(word)
    return m.group(1) + ("у" if m.group(2) == "а" else "ю") if m else word


def _near_name(word: str, payee: str) -> bool:
    joined = normalize(payee).replace(" ", "")
    low = normalize(word).replace(" ", "")
    # «Уютному дому»: короткое слово имени в падеже — тоже имя, а не то, за что счёт
    short = any(len(t) == 3 and low.startswith(t) and len(low) <= len(t) + 2 for t in normalize(payee).split())
    return short or (len(low) >= 4 and low[:4] in joined)


def _readable(text: str) -> str:
    """Транслит — кириллицей: «za plity» → «за плиты»."""
    from apps.agent.core.intent import is_latin_text

    if not is_latin_text(text):
        return text
    return re.sub(r"[A-Za-z]+", lambda m: to_cyrillic(m.group(0)), text)


NOT_THING_RE = re.compile(
    r"(?:деньг\w*|платеж\w*|перевод\w*|счет\w*|кредит\w*|карт[аыуе]\w*|справк\w*|письм\w*|которые|которую|который|вчера|сегодня|раньше|"
    r"много|этого|недавно|очень|тоже|всегда|никогда|что-то|ничего|время)"
)


def _same_name(words: str, payee: str) -> bool:
    names = {f for t in normalize(payee).split() if len(t) >= 4 for f in stem_forms(t)}
    return any(f in names for w in words.split() for f in stem_forms(normalize(w)))


def from_words(messages: list[str], payee: str = "") -> str:
    """За что платёж, если человек это сказал: последнее сказанное главнее. Не сказал — пусто."""
    for text in reversed([_readable(m) for m in messages if m and m.strip()]):
        for rx in (NAMED_RE, FOR_RE, PAY_WHAT_RE, ON_RE, PAY_ON_RE, BROUGHT_RE, BROUGHT_AFTER_RE, BOUGHT_RE):
            found = ""
            for m in rx.finditer(text):
                what = _cut(m.group("what"), payee)
                low = spoken(what)
                if len(low) < 3 or NOT_PURPOSE_RE.match(low):
                    continue
                if rx is PAY_WHAT_RE and (PAY_WHAT_BAD.match(low) or len(low.split()) > 4):
                    continue
                if rx in (PAY_ON_RE, BROUGHT_RE, BROUGHT_AFTER_RE, BOUGHT_RE) and (NOT_THING_RE.search(low) or _same_name(low, payee)):
                    continue
                if re.fullmatch(r"[\d\s.,]+(?:byn|руб\w*)?", low):
                    continue
                found = what
            if found:
                return found[:120]
        if payee and (left := leftover(text, payee)):
            return left
    return ""
