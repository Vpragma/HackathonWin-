"""Суммы словами человека (docs/13, раздел 2; docs/19): «две с половиной тысячи», «тыщу двести», «228 рублей и ещё
пол рубля», «двести двадцать восемь с полтиной», «1.5к», «косарь и сотку сверху»; по-русски и по-белорусски.

Разбор — код до модели: модель получает реплику, где сумма уже записана цифрами, а человек видит в
«Предположил», что понято из слов. Деньги — только Decimal.

Сумма — это выражение: основа (число цифрами или словами, жаргон) и хвост (рубли, копейки, «и ещё …»). Каждая
часть учтена до копейки. Решения:
- одиночное слово меньше десяти («один из счетов», «две карты») суммой не считается;
- «полторы», «пол» — только при множителе («тысячи», «сотни») или рядом с «рубля»;
- число перед словами о времени и штуках («два дня», «пять раз», «25-го числа») — не сумма;
- часть суммы, которую нельзя понять однозначно («с копейками», «сотку с полтиной»), — вопрос (`Found.unsure`).
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

D = Decimal

UNITS: dict[str, int] = {
    # русский
    "ноль": 0, "один": 1, "одна": 1, "одну": 1, "одно": 1, "два": 2, "две": 2, "три": 3, "четыре": 4,
    "пять": 5, "шесть": 6, "семь": 7, "восемь": 8, "девять": 9,
    "десять": 10, "одиннадцать": 11, "двенадцать": 12, "тринадцать": 13, "четырнадцать": 14, "пятнадцать": 15,
    "шестнадцать": 16, "семнадцать": 17, "восемнадцать": 18, "девятнадцать": 19,
    # белорусский
    "адзін": 1, "адна": 1, "адну": 1, "дзве": 2, "дзва": 2, "тры": 3, "чатыры": 4, "пяць": 5, "шэсць": 6,
    "сем": 7, "восем": 8, "дзевяць": 9, "дзесяць": 10, "адзінаццаць": 11, "дванаццаць": 12, "трынаццаць": 13,
    "чатырнаццаць": 14, "пятнаццаць": 15, "шаснаццаць": 16, "семнаццаць": 17, "васемнаццаць": 18,
    "дзевятнаццаць": 19,
    # падежи: «меньше двух тысяч», «с пятью рублями», «около восьми»
    "одного": 1, "одной": 1, "одному": 1, "двух": 2, "двум": 2, "двумя": 2, "трех": 3, "трем": 3, "тремя": 3, "четырех": 4,
    "четырем": 4, "четырьмя": 4, "пяти": 5, "пятью": 5, "шести": 6, "шестью": 6, "семи": 7, "семью": 7, "восьми": 8,
    "восьмью": 8, "девяти": 9, "девятью": 9, "десяти": 10, "десятью": 10, "одиннадцати": 11, "двенадцати": 12,
    "тринадцати": 13, "четырнадцати": 14, "пятнадцати": 15, "шестнадцати": 16, "семнадцати": 17, "восемнадцати": 18,
    "девятнадцати": 19, "двух'": 2, "дзвюх": 2, "трох": 3, "пяці": 5, "дзесяці": 10,
    # разговорная запись и диктовка
    "одинадцать": 11, "двенацать": 12, "пятнацать": 15, "адин": 1,
}  # fmt: skip
TENS: dict[str, int] = {
    "двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50, "шестьдесят": 60, "семьдесят": 70,
    "восемьдесят": 80, "девяносто": 90,
    "дваццаць": 20, "трыццаць": 30, "сорак": 40, "пяцьдзесят": 50, "пяцьдзясят": 50, "шэсцьдзесят": 60,
    "шэсцьдзясят": 60, "семдзесят": 70, "семдзясят": 70, "восемдзесят": 80, "восемдзясят": 80, "дзевяноста": 90,
    "двадцати": 20, "тридцати": 30, "сорока": 40, "пятидесяти": 50, "шестидесяти": 60, "семидесяти": 70,
    "восьмидесяти": 80, "девяноста": 90,
    "двацать": 20, "трицать": 30, "писят": 50, "пийсят": 50, "пядесят": 50, "пятьдесет": 50, "шисят": 60,
    "шейсят": 60, "шестьдесет": 60, "семдесят": 70, "восемдесят": 80,
}  # fmt: skip
HUNDREDS: dict[str, int] = {
    "сто": 100, "двести": 200, "триста": 300, "четыреста": 400, "пятьсот": 500, "шестьсот": 600,
    "семьсот": 700, "восемьсот": 800, "девятьсот": 900,
    "дзвесце": 200, "трыста": 300, "чатырыста": 400, "пяцьсот": 500, "шэсцьсот": 600, "семсот": 700,
    "восемсот": 800, "дзевяцьсот": 900,
    "ста": 100, "двухсот": 200, "двумстам": 200, "трехсот": 300, "тремстам": 300, "четырехсот": 400, "пятисот": 500,
    "шестисот": 600, "семисот": 700, "восьмисот": 800, "девятисот": 900, "дзвюхсот": 200,
    "двесте": 200, "трсита": 300, "четыресто": 400, "пятсот": 500, "пицот": 500, "пятцот": 500, "шестсот": 600,
    "шессот": 600, "семсотт": 700, "восемсотт": 800, "девятсот": 900,
}  # fmt: skip
THOUSAND_WORDS = frozenset(
    {
        "тысяча", "тысячи", "тысяч", "тысячу", "тысячей", "тыща", "тыщи", "тыщ", "тыщу", "тыс", "тысячы", "тысячай",
        "тысща", "тыщенку", "тыщенка", "тысечу", "тысечи", "косарь", "косаря", "косарей", "косарика", "косариков",
    }
)  # fmt: skip
HUNDRED_UNITS = frozenset({"сотни", "сотен", "сотню", "сотки", "соток", "сотку", "сотня", "сотка"})
PIECE_WORDS = frozenset({"штуки", "штук"})  # «две штуки» — тысячи, если о деньгах и другой суммы нет
HUNDREDS.update({"шисот": 600, "шысот": 600, "шиссот": 600, "шесот": 600, "шестсотт": 600, "двисти": 200, "тристо": 300})
HALF_WORDS = {"полторы": D("1.5"), "полтора": D("1.5"), "паўтары": D("1.5"), "паутары": D("1.5")}
SLANG: dict[str, int] = {
    "косарь": 1000, "косаря": 1000, "косарей": 1000, "косарик": 1000, "штука": 1000, "штуку": 1000,
    "штукарь": 1000, "пятихатка": 500, "пятихатку": 500, "пятихат": 500, "пятисотка": 500, "пятисотку": 500,
    "сотка": 100, "сотку": 100, "сотня": 100, "сотню": 100, "сотенку": 100, "стольник": 100, "сотыгу": 100,
    "полтинник": 50, "полтинничек": 50, "полтос": 50, "полтосик": 50, "полтишок": 50,
    "тридцатник": 30, "тридцатку": 30, "тридцатка": 30, "сороковник": 40, "четвертак": 25, "двадцатка": 20,
    "двадцатку": 20, "двадцаточку": 20, "пятнашку": 15, "пятнашка": 15, "десятку": 10, "десятка": 10,
    "десяточку": 10, "червонец": 10, "чирик": 10, "пятёрку": 5, "пятерку": 5, "пятёрочку": 5, "пятерочку": 5,
}  # fmt: skip
# «пол тысячи», «полсотни», «полрубля» — половина; слово и множитель слитно или раздельно
HALF_OF = (
    (re.compile(r"тысяч\w*|тыщ\w*|косар\w*"), D("500")),
    (re.compile(r"сотн\w*|сотк\w*"), D("50")),
    (re.compile(r"рубл\w*|рубасика?|рбул\w*|рулб\w*|рубя|рбуля"), D("0.50")),
)

# Что идёт сразу после числа и значит, что это не деньги
NOT_MONEY_NEXT = re.compile(
    r"\s*(?:-?(?:го|е|й|му|ти|ых|ая|ый|х)\s+)?(?:дн(?:я|ей|и|ём|ем|ю)\b|дня|день|денёк|сут(?:ки|ок)|недел\w*|нядзел\w*|"
    r"месяц\w*|месяч\w*|мес\b|м-ц\w*|м/ц\w*|мц(?:ев|а)?\b|месяцаў|год(?:а|у|ы|ов|оў)?\b|лет\b|раз(?:а|ик|іка)?\b|час(?:а|ов|ик)?\b|минут\w*|"
    r"числ\w*|процент\w*|%|штук\b|штуки\b|шт\b|человек\w*|сотрудник\w*|работник\w*|карт(?:а|ы|у|ам)?\b|"
    r"сч[её]т(?:а|ов)\b|операци\w*|позици\w*|пункт\w*|шаг(?:а|ов)?\b|стул\w{0,3}\b|стол(?:а|ов|ы|ик\w*)?\b|"
    r"шкаф\w{0,3}\b|двер\w{0,3}\b|плит(?:а|ы|у|ок|ки)?\b|лист(?:а|ов|ы)?\b|меш(?:ок|ка|ков)\b|короб\w*|ящик\w*|"
    r"пач(?:ка|ки|ек|ку)\b|упаков\w*|комплект\w*|метр(?:а|ов)?\b|кв\b|м2|м²|кг\b|килограмм\w*|тонн\w{0,2}\b|"
    r"литр\w{0,2}\b|кирпич\w*|фасад\w{0,2}\b|петел\w*|петл\w{1,2}\b|ручек|ручк\w{1,2}\b|полк(?:а|и|у)?\b|полок|"
    r"рейс\w{0,2}\b|доставк(?:и|у)\b|доставок|смен\w{0,1}\b|заказ(?:а|ов)\b|мест(?:а|о)?\b|этаж\w{0,2}\b|окон\b|"
    # родительный после числа: «5 рулонов», «10 досок»; «415,60 зеркала», «519 брус» — сумма и за что
    r"рулон(?:а|ов)\b|ведер\b|вёдер\b|канистр(?:ы)?\b|досок\b|брус(?:ков|ьев)\b|картридж(?:ей|а)\b|ст[её]кол\b|зеркал\b|занятий\b|"
    r"кресл\w{0,2}\b|платеж(?:а|ей)\b|черновик\w*|документ\w*|январ\w*|феврал\w*|март\w{0,2}\b|апрел\w*|"
    r"ма[йя]\b|июн\w{0,2}\b|июл\w{0,2}\b|август\w{0,2}\b|сентябр\w*|октябр\w*|ноябр\w*|декабр\w*|студзен\w*|"
    r"лют(?:ага|ы|ы)\b|сакавік\w*|красавік\w*|траўн\w*|чэрвен\w*|чэрвеня|ліпен\w*|жніўн\w*|верасн\w*|кастрычн\w*|"
    r"лістапад\w*|снежн\w*)",
    re.IGNORECASE,
)
RUB_WORD = re.compile(
    r"руб(?!и|а(?!с))\w*|рулб\w*|рбул\w*|рбл\w*|руюл\w*|р|byn|бун\w*|бр|бел\w{0,10}|rub\w*", re.IGNORECASE
)
MONEY_NEXT = re.compile(
    r"\s*(?:бел\w*\.?\s*)?(?:руб|рулб|рбул|рбл|р\.|р(?![а-яё])|byn|бун|т\.?\s?р|rub)", re.IGNORECASE
)
FX_NEXT = re.compile(r"\s*(?:долл|бакс|далар|доляр|даляр|евро|еуро|еўр|usd|eur|\$|€|зел[её]н)", re.IGNORECASE)
KOP_WORD = re.compile(r"копе\w*|копи\w*ек|копек\w*|кпое\w*|коеп\w*|копй\w*|коп|капе\w*|kop\w*", re.IGNORECASE)
# «с копейками», «с хвостиком», «с чем-то»: сколько копеек, человек не сказал
UNSURE_TAIL = re.compile(
    r"[\s,]*(?:с|и|со)\s+(?:какими[\s-]*то\s+|небольшими\s+)?(?:копейками|копеечками|копьем|копейкой|хвостиком|хвостом|чем[\s-]?то|"
    r"лишним|гаком|мелочью|небольшим|копейки|копеек\s+сколько)(?![а-яё])",
    re.IGNORECASE,
)
POLTINA = re.compile(r"[\s,]*(?:с|и|ды)\s+(?:полтин(?:ой|ою|кой|ником)|палцінай)(?![а-яё])", re.IGNORECASE)
WITH_HALF = re.compile(r"\s+(?:с\s+половино[йю]|с\s+паловай|з\s+паловай)(?![а-яё])", re.IGNORECASE)

TOKEN_RE = re.compile(
    r"\d{1,3}(?:[   ]\d{3})+(?:[.,]\d{1,2})?(?![\d])"  # «1 250,50»
    r"|\d{1,3}(?:\.\d{3})+,\d{2}(?!\d)"  # «1.250,50»
    r"|\d+(?:[.,]\d+)?|[а-яёіўa-z]+|\+",
    re.IGNORECASE,
)

# связки частей суммы: «и ещё», «плюс», «да ещё» складывают; одно «и» — только с копейками, полрублём и жаргоном
ADD_CONNECTORS = (
    ("и", "еще"), ("і", "яшчэ"), ("и", "яшчэ"), ("да", "еще"), ("и", "плюс"), ("и", "сверху"), ("ды", "яшчэ"),
    ("еще", "и"), ("плюс",), ("+",), ("еще",), ("иеще",), ("иещё",), ("ещеи",),
)  # fmt: skip
PLAIN_CONNECTORS = (("ну", "и"), ("ещё", "и"), ("и",), ("і",), ("да",), ("ды",))
# что может стоять после второй части, чтобы это всё ещё была одна сумма, а не второй платёж
AFTER_SUM = frozenset(
    {
        "сверху", "всего", "итого", "за", "по", "на", "пожалуйста", "плиз", "пж", "срочно", "сегодня", "завтра",
        "с", "со", "он", "для", "в", "и", "а", "как", "это", "бел",
    }
)  # fmt: skip


@dataclass(frozen=True)
class Found:
    start: int
    end: int
    text: str
    value: Decimal
    words: bool  # записано словами (а не только цифрами с «к» или «тыс»)
    money: bool = False  # рядом сказано «рублей» или «копеек», либо это жаргон: точно деньги
    unsure: str | None = None  # "kopecks" — копейки не названы; "poltina" — «сотку с полтиной»
    choices: tuple[Decimal, ...] = ()  # варианты для вопроса
    weak: bool = False  # сумма, только если о деньгах и другой суммы в реплике нет («две штуки», «228-50»)


def _norm(word: str) -> str:
    return word.lower().replace("ё", "е")


def _num(token: str) -> Decimal | None:
    clean = re.sub(r"[   ]", "", token)
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+,\d{2}", clean):
        clean = clean.replace(".", "")
    try:
        return Decimal(clean.replace(",", "."))
    except InvalidOperation:
        return None


@dataclass
class _Base:
    value: Decimal
    end: int  # позиция конца в тексте
    nxt: int  # номер следующего токена
    words: bool
    kind: str  # digits | words | slang | short
    money: bool = False
    weak: bool = False
    level: int = 4  # до какого разряда дошли слова: 3 — сотни, 2 — десятки, 1 — единицы


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text or ""
        self.toks = [(m.start(), m.end(), m.group(0)) for m in TOKEN_RE.finditer(self.text)]
        self.low = [_norm(t[2]) for t in self.toks]

    # --- мелочи ---------------------------------------------------------------------------------------
    def gap(self, k: int) -> str:
        """Что стоит между токеном k и следующим."""
        if k + 1 >= len(self.toks):
            return "\x00"
        return self.text[self.toks[k][1] : self.toks[k + 1][0]]

    def near(self, k: int) -> bool:
        """Между токеном k и следующим — только пробелы и точки: «тыщу, двести» — уже два разных слова."""
        return self.gap(k).strip("   .\t") == ""

    def word(self, k: int) -> str:
        return self.low[k] if 0 <= k < len(self.low) else ""

    def rest(self, k: int) -> str:
        """Текст после токена k-1."""
        return self.text[self.toks[k - 1][1] :] if 0 < k <= len(self.toks) else ""

    def is_number(self, k: int) -> bool:
        return 0 <= k < len(self.toks) and self.toks[k][2][0].isdigit()

    # --- основа ---------------------------------------------------------------------------------------
    def base(self, i: int) -> _Base | None:
        return self.half_base(i) or self.slang_base(i) or self.digits_base(i) or self.words_base(i)

    def half_base(self, i: int) -> _Base | None:
        w = self.word(i)
        # «полторы тысячи», «полтора косаря», «полторы сотни», «полтора рубля»
        if w in HALF_WORDS:
            nxt = self.word(i + 1)
            if i + 1 < len(self.toks) and self.near(i):
                if nxt in THOUSAND_WORDS or nxt in PIECE_WORDS:
                    return _Base(HALF_WORDS[w] * 1000, self.toks[i + 1][1], i + 2, True, "words", money=True)
                if nxt in HUNDRED_UNITS:
                    return _Base(HALF_WORDS[w] * 100, self.toks[i + 1][1], i + 2, True, "words", money=True)
                if nxt.startswith("рубл"):
                    return _Base(HALF_WORDS[w], self.toks[i][1], i + 1, True, "words", money=True)
            return None
        # «полтысячи», «полсотни», «полрубля»; «пол тысячи», «пол-рубля»
        joined = w[3:] if w.startswith("пол") and len(w) > 5 else ""
        for rx, value in HALF_OF:
            if joined and rx.fullmatch(joined):
                return _Base(value, self.toks[i][1], i + 1, True, "slang", money=True)
        if w in ("пол", "паў", "пау") and i + 1 < len(self.toks) and self.gap(i).strip(" - ") == "":
            for rx, value in HALF_OF:
                if rx.fullmatch(self.word(i + 1)):
                    return _Base(value, self.toks[i + 1][1], i + 2, True, "slang", money=True)
        return None

    def slang_base(self, i: int) -> _Base | None:
        w = self.word(i)
        if w not in SLANG and self.toks[i][2].lower() not in SLANG:
            return None
        value = D(SLANG.get(w) or SLANG[self.toks[i][2].lower()])
        out = _Base(value, self.toks[i][1], i + 1, True, "slang", money=True)
        if value in (1000, 100) and i + 1 < len(self.toks) and self.near(i):
            # «косарь двести», «сотку двадцать» — сумма дальше словами или цифрами, разрядом меньше
            more = self.words_base(i + 1) or (self.digits_base(i + 1) if self.is_number(i + 1) else None)
            if more is not None and more.value < value and not NOT_MONEY_NEXT.match(self.text[more.end :]):
                if more.kind in ("words", "digits") and not (more.kind == "digits" and more.value < 10):
                    return _Base(value + more.value, more.end, more.nxt, True, "slang", money=True)
        return out

    def digits_base(self, i: int) -> _Base | None:
        if not self.is_number(i):
            return None
        value = _num(self.toks[i][2])
        if value is None:
            return None
        end = self.toks[i][1]
        nxt = self.word(i + 1) if i + 1 < len(self.toks) else ""
        # «1.5к», «2к», «1к200»: «к» вплотную к числу
        if nxt in {"к", "k"} and self.toks[i][1] == self.toks[i + 1][0]:
            total, j = value * 1000, i + 2
            end = self.toks[i + 1][1]
            if self.is_number(j) and self.gap(j - 1) == "" and len(self.toks[j][2]) == 3:
                total += Decimal(self.toks[j][2])
                end, j = self.toks[j][1], j + 1
            return _Base(total, end, j, False, "short", money=True)
        # «1 т.р.», «2 тр», «5т.р»
        if nxt in {"т", "тр"} and self.near(i):
            if nxt == "тр":
                return _Base(value * 1000, self.toks[i + 1][1], i + 2, False, "short", money=True)
            if self.word(i + 2) == "р" and self.gap(i + 1).strip(" .") == "":
                return _Base(value * 1000, self.toks[i + 2][1], i + 3, False, "short", money=True)
        mult = self.multiplier(i + 1) if i + 1 < len(self.toks) and self.near(i) else None
        if mult is None and nxt == "с" and self.word(i + 2) in {"половиной", "паловай"}:
            # «2 с половиной тысячи»
            m2 = self.multiplier(i + 3) if i + 3 < len(self.toks) and self.near(i + 2) else None
            if m2 is not None:
                return _Base((value + D("0.5")) * m2[0], self.toks[i + 3][1], i + 4, False, "short", money=True)
        if mult is not None:
            total, j = value * mult[0], i + 2
            end = self.toks[i + 1][1]
            if mult[0] == 1000 and j < len(self.toks) and self.near(j - 1):
                if self.is_number(j) and self.toks[j][2].isdigit() and len(self.toks[j][2]) <= 3:
                    # «2 тыс. 500» → 2500, но не «2 тыс 15 числа»
                    if not NOT_MONEY_NEXT.match(self.text[self.toks[j][1] :]) and int(self.toks[j][2]) >= 10:
                        total += Decimal(self.toks[j][2])
                        end, j = self.toks[j][1], j + 1
                else:
                    more = self.words_base(j)
                    if more is not None and more.value < 1000 and not NOT_MONEY_NEXT.match(self.text[more.end :]):
                        total, end, j = total + more.value, more.end, more.nxt
            return _Base(total, end, j, False, "short", money=True, weak=mult[1])
        return _Base(value, end, i + 1, False, "digits")

    def multiplier(self, k: int) -> tuple[Decimal, bool] | None:
        w = self.word(k)
        if w in THOUSAND_WORDS:
            return D(1000), False
        if w in HUNDRED_UNITS:
            return D(100), False
        if w in PIECE_WORDS:
            return D(1000), True
        return None

    def word_number(self, k: int, level: int) -> tuple[int, int] | None:
        """Слово-число разрядом младше `level`: (значение, новый разряд)."""
        w = self.word(k)
        if w in HUNDREDS and level > 3:
            return HUNDREDS[w], 3
        if w in TENS and level > 2:
            return TENS[w], 2
        if w == "ноль" and level < 4:
            return None  # «пятьсот девяносто ноль копеек» — рубли кончились, дальше копейки
        if w in UNITS:
            value = UNITS[w]
            if value >= 10 and level > 2:
                return value, 1
            if value < 10 and level > 1:
                return value, 1
        return None

    def words_base(self, i: int) -> _Base | None:
        # «три девятьсот восемьдесят» в речи — 3 980: единица вплотную к сотням
        lead = UNITS.get(self.word(i), 0)
        if 2 <= lead < 10 and i + 1 < len(self.toks) and self.near(i) and self.word(i + 1) in HUNDREDS:
            if self.word(i - 1) not in ("номер", "через", "пункт", "вариант", "по", "до"):
                more = self.words_base(i + 1)
                if more is not None and 100 <= more.value < 1000:
                    return _Base(D(lead) * 1000 + more.value, more.end, more.nxt, True, "words", level=more.level)
        total, current = D(0), D(0)
        level, seen, j, end = 4, 0, i, self.toks[i][0] if i < len(self.toks) else 0
        thousand = False
        half = False
        if self.word(i) in ("пару", "пара") and i + 1 < len(self.toks) and self.near(i):
            mult = self.multiplier(i + 1)
            if mult is not None:
                return _Base(D(2) * mult[0], self.toks[i + 1][1], i + 2, True, "words", money=True, weak=mult[1])
            return None
        while j < len(self.toks):
            if j > i and not self.near(j - 1):
                break
            w = self.word(j)
            got = self.word_number(j, level)
            if got is not None and not half:
                current += got[0]
                level = got[1]
            elif w in ("и", "і") and seen and not half and self._and_continues(j, level):
                j += 1
                continue
            elif w in ("с", "з") and seen and j + 1 < len(self.toks) and self.word(j + 1) in ("половиной", "паловай"):
                m = self.multiplier(j + 2) if j + 2 < len(self.toks) and self.near(j + 1) else None
                if m is None or thousand:
                    break  # «двести двадцать восемь с половиной рублей» — половина рубля, её берёт хвост
                half = True
                end = self.toks[j + 1][1]
                j += 2
                continue
            elif w in THOUSAND_WORDS and not thousand and (seen or w in THOUSAND_WORDS):
                base = current if current else D(1)
                if half:
                    base += D("0.5")
                    half = False
                total += base * 1000
                current, level, thousand = D(0), 4, True
            elif w in HUNDRED_UNITS and seen and not thousand and 0 < current < 10 and level == 1:
                base = current + (D("0.5") if half else D(0))
                half = False
                total, current, level = total + base * 100, D(0), 3
                seen += 1
                end = self.toks[j][1]
                j += 1
                # «три сотни двадцать» — дальше десятки и единицы
                continue
            elif w in PIECE_WORDS and seen and not thousand and 0 < current < 100:
                # «две штуки» — тысячи, если о деньгах и другой суммы нет
                base = current + (D("0.5") if half else D(0))
                return _Base(base * 1000, self.toks[j][1], j + 1, True, "words", weak=True)
            else:
                break
            seen += 1
            end = self.toks[j][1]
            j += 1
        if seen == 0:
            return None
        value = total + current + (D("0.5") if half else D(0))
        money = any(self.word(k) in HUNDRED_UNITS or self.word(k).startswith("косар") for k in range(i, j))
        return _Base(value, end, j, True, "words", money=money, level=level if current or thousand else 4)

    def _and_continues(self, j: int, level: int) -> bool:
        """«тысячу и двести», «сто и пятьдесят» — одно число; «триста и пятьдесят копеек» — рубли и копейки."""
        k, lvl, seen = j + 1, level, 0
        while k < len(self.toks) and self.near(k - 1) and (got := self.word_number(k, lvl)) is not None:
            lvl, seen, k = got[1], seen + 1, k + 1
        if not seen:
            return False
        after = self.word(k) if k < len(self.toks) and self.near(k - 1) else ""
        if KOP_WORD.fullmatch(after or "-"):
            return False
        # «двести и пятьдесят ковалёву» без «рублей» — уже не наверняка одно число: берём, если дальше конец,
        # «рублей» или предлог
        tail_ok = not after or after in AFTER_SUM or bool(RUB_WORD.fullmatch(after))
        return tail_ok or level == 4

    # --- хвост ----------------------------------------------------------------------------------------
    def expression(self, i: int) -> tuple[Found, int] | None:
        base = self.base(i)
        if base is None:
            return None
        start = self.toks[i][0]
        if base.kind == "words" and not base.money and base.value < 10 and base.nxt == i + 1:
            # «один из счетов», «две карты» — но «пять рублей», «два рубля 50 копеек», «пять копеек» — сумма
            nxt = self.word(base.nxt) if base.nxt < len(self.toks) and self.near(base.nxt - 1) else ""
            if not (RUB_WORD.fullmatch(nxt or "-") or KOP_WORD.fullmatch(nxt or "-")):
                return None
        value, end, j, money = base.value, base.end, base.nxt, base.money
        composite = base.kind in ("slang", "short")
        rub = False
        weak = base.weak
        # копейки без рублей: «пятьдесят копеек», «50 коп»
        if j < len(self.toks) and self.near(j - 1) and KOP_WORD.fullmatch(self.word(j)) and base.value < 100000:
            found = Found(start, self.toks[j][1], self.text[start : self.toks[j][1]], value / 100, True, money=True)
            return found, j + 1
        j2 = self._rub(j)
        if j2 is not None:
            rub, money, end, j = True, True, self.toks[j2 - 1][1], j2
        # «с половиной» сразу после числа (без множителя — он разобран в основе)
        m = WITH_HALF.match(self.text, end)
        if m and (base.kind in ("digits", "words") or (base.value == 1000 and not rub)):
            half = D(500) if base.value == 1000 and base.kind != "digits" and not rub else D("0.5")
            value, end = value + half, m.end()
            j = self._after(end, j)
            composite = True
            j2 = self._rub(j)
            if j2 is not None:
                rub, money, end, j = True, True, self.toks[j2 - 1][1], j2
        for _ in range(3):
            step = self._tail_step(base, value, end, j, rub)
            if step is None:
                break
            value, end, j, rub2, unsure, choices = step
            composite = True
            rub, money = rub or rub2, True
            if unsure is not None:
                found = Found(start, end, self.text[start:end], value, True, True, unsure, choices)
                return found, j
        if base.kind == "digits" and not composite:
            # «228-50» — рубли и копейки через дефис
            if (
                j == base.nxt
                and self.gap(j - 1) == "-"
                and re.fullmatch(r"\d{2}", self.toks[j][2] if j < len(self.toks) else "")
            ):
                after = self.text[self.toks[j][1] :]
                before = self.text[:start]
                if (
                    not re.match(r"[-./\d]", after)
                    and value == value.to_integral_value()
                    and not re.search(r"[-\d/№]\s*$", before)
                ):
                    value += Decimal(self.toks[j][2]) / 100
                    end = self.toks[j][1]
                    return Found(start, end, self.text[start:end], value, False, weak=True), j + 1
            # «ковалев сергей 859 19 аренда»: рубли и копейки через пробел
            if (
                j == base.nxt
                and value >= 10
                and value == value.to_integral_value()
                and j < len(self.toks)
                and self.gap(j - 1) in (" ", " ")
                and re.fullmatch(r"\d{2}", self.toks[j][2])
                and re.match(r"\s*(?:$|[,.;]|[а-яё])", self.text[self.toks[j][1] :], re.IGNORECASE)
                and not NOT_MONEY_NEXT.match(self.text[self.toks[j][1] :])
                and not ORDINAL_NEXT.match(self.text[self.toks[j][1] :])
                and not re.search(r"(?:№|no|номер\w*|счет\w*|счёт\w*|унп|договор\w*|дом|кв|\d)\s*$", self.text[:start], re.IGNORECASE)
            ):
                end = self.toks[j][1]
                return Found(start, end, self.text[start:end], value + Decimal(self.toks[j][2]) / 100, False, weak=True), j + 1
            return None  # голое число цифрами: его читает user_amounts
        words = base.words or composite
        if base.kind == "words" and not composite and not rub:
            words = True
        found = Found(
            start, end, self.text[start:end], value, words if base.kind != "short" else False, money, weak=weak
        )
        if base.kind == "words" and rub and not composite:
            # «двести рублей»: слово «рублей» — не часть суммы, его перепишет normalize_money в «BYN»
            found = Found(start, base.end, self.text[start : base.end], value, True, True, weak=weak)
        return found, j

    def _after(self, pos: int, j: int) -> int:
        while j < len(self.toks) and self.toks[j][0] < pos:
            j += 1
        return j

    def _rub(self, j: int) -> int | None:
        """Слово «рублей» («бел. рублей») сразу после числа: номер токена за ним."""
        if j >= len(self.toks) or j == 0 or not self.near(j - 1):
            return None
        w = self.word(j)
        if w.startswith("бел") and j + 1 < len(self.toks) and self.near(j) and RUB_WORD.fullmatch(self.word(j + 1)):
            return j + 2
        if w.startswith("бел"):
            return None
        return j + 1 if RUB_WORD.fullmatch(w) or _rubles_typo(w) else None

    def _connector(self, j: int) -> tuple[int, str]:
        """Связка с позиции j: (номер токена после неё, вид: "add" | "plain" | "")."""
        for words in ADD_CONNECTORS:
            if all(self.word(j + k) == w for k, w in enumerate(words)) and j + len(words) <= len(self.toks):
                return j + len(words), "add"
        for words in PLAIN_CONNECTORS:
            if all(self.word(j + k) == w for k, w in enumerate(words)) and j + len(words) <= len(self.toks):
                return j + len(words), "plain"
        return j, ""

    def _tail_step(
        self, base: _Base, value: Decimal, end: int, j: int, rub: bool
    ) -> tuple[Decimal, int, int, bool, str | None, tuple[Decimal, ...]] | None:
        whole = value == value.to_integral_value()
        # «с копейками», «с хвостиком» — сколько, не сказано
        m = UNSURE_TAIL.match(self.text, end)
        if m:
            return value, m.end(), self._after(m.end(), j), rub, "kopecks", ()
        # «с полтиной»: после «рублей» или неокруглённого числа — полрубля; «сотку с полтиной» — двояко
        m = POLTINA.match(self.text, end)
        if m and whole:
            nxt = self._after(m.end(), j)
            if rub or value % 10 != 0:
                return value + D("0.50"), m.end(), nxt, rub, None, ()
            return value, m.end(), nxt, rub, "poltina", (value + 50, value + D("0.50"))
        if j >= len(self.toks):
            return None
        gap = self.gap(j - 1) if j > 0 else ""
        k, conn = self._connector(j)
        tight = gap.strip("   .\t") == ""
        comma_ok = gap.strip("   .\t") in ("", ",")
        # полрубля: «и ещё пол рубля», «и полрубля», «и пол»
        if conn and comma_ok and whole:
            half = self._half_ruble(k)
            if half is not None:
                return value + D("0.50"), half[0], half[1], True, None, ()
        # копейки: «50 копеек», «и 50 копеек», «пятьдесят копеек», «и ещё 50 коп»
        if comma_ok and whole:
            kop = self._kopecks(k if conn else j, rub)
            if kop is not None:
                return value + kop[0], kop[1], kop[2], True, None, ()
        # копейки без слова «копеек»: «228 рублей 50», «двести двадцать восемь рублей пятьдесят»
        if rub and tight and not conn and whole:
            bare = self._bare_kopecks(j)
            if bare is not None:
                return value + bare[0], bare[1], bare[2], True, None, ()
        # диктовка: «двести двадцать восемь пятьдесят» — число кончилось единицами, дальше снова десятки
        if not rub and tight and not conn and whole and base.kind == "words" and base.level <= 2 and j == base.nxt:
            bare = self._bare_kopecks(j, words_only=True)
            if bare is not None:
                return value + bare[0], bare[1], bare[2], True, None, ()
        # «и ещё 30», «плюс 50», «косарь и сотку»
        if conn and comma_ok and k < len(self.toks):
            more = self.base(k)
            if more is not None and more.value < value and not NOT_MONEY_NEXT.match(self.text[more.end :]):
                end2, j2 = more.end, more.nxt
                r = self._rub(j2)
                if r is not None:
                    end2, j2 = self.toks[r - 1][1], r
                after = self.word(j2) if j2 < len(self.toks) else ""
                sep = self.gap(j2 - 1) if j2 < len(self.toks) else ""
                closed = not after or after in AFTER_SUM or bool(re.search(r"[.!?;,:)\n]", sep))
                slang_pair = more.kind == "slang" and base.kind in ("slang", "words", "short")
                if closed and (conn == "add" or slang_pair):
                    return value + more.value, end2, j2, r is not None, None, ()
        return None

    def _half_ruble(self, k: int) -> tuple[int, int] | None:
        """«пол рубля», «полрубля», «пол-рубля», «пол» в конце — полрубля: (конец в тексте, следующий токен)."""
        w = self.word(k)
        if not w:
            return None
        if w.startswith("полрубл"):
            return self.toks[k][1], k + 1
        if w in ("пол", "паў", "пау"):
            if k + 1 < len(self.toks) and self.word(k + 1).startswith("рубл") and self.gap(k).strip(" - ") == "":
                return self.toks[k + 1][1], k + 2
            after = self.text[self.toks[k][1] :]
            if re.match(r"\s*(?:$|[.!?,;)]|(?:за|по|на|сверху|от)\s)", after):
                return self.toks[k][1], k + 1
        if w in ("половинку", "половину") and self.word(k + 1).startswith("рубл"):
            return self.toks[k + 1][1], k + 2
        return None

    def _kopecks(self, k: int, rub: bool) -> tuple[Decimal, int, int] | None:
        """Число и слово «копеек»: (рубли, конец в тексте, следующий токен). После «рублей» годится и «50к»."""
        if k >= len(self.toks):
            return None
        if self.is_number(k) and re.fullmatch(r"\d{1,2}", self.toks[k][2]):
            nxt = self.word(k + 1) if k + 1 < len(self.toks) and self.near(k) else ""
            if KOP_WORD.fullmatch(nxt or "-") or _kopecks_typo(nxt) or (rub and nxt in ("к", "k")):
                return Decimal(self.toks[k][2]) / 100, self.toks[k + 1][1], k + 2
            return None
        number = self._small_words(k)
        if number is not None:
            value, j = number
            nxt = self.word(j) if j < len(self.toks) and self.near(j - 1) else ""
            if KOP_WORD.fullmatch(nxt or "-"):
                return Decimal(value) / 100, self.toks[j][1], j + 1
        return None

    def _small_words(self, k: int) -> tuple[int, int] | None:
        """Число словами меньше ста: (значение, следующий токен)."""
        total, level, j = 0, 3, k
        while j < len(self.toks) and (j == k or self.near(j - 1)):
            got = self.word_number(j, level)
            if got is None:
                break
            total, level, j = total + got[0], got[1], j + 1
        return (total, j) if j > k and total < 100 else None

    def _bare_kopecks(self, j: int, *, words_only: bool = False) -> tuple[Decimal, int, int] | None:
        """Копейки без слова «копеек»: ровно две цифры или десятки словами, и дальше не время, не штуки, не дата."""
        if self.is_number(j) and not words_only:
            if not re.fullmatch(r"\d{2}", self.toks[j][2]):
                return None
            end, nxt = self.toks[j][1], j + 1
            value = int(self.toks[j][2])
        else:
            number = self._small_words(j)
            if number is None or number[0] < 10:
                return None
            value, nxt = number
            end = self.toks[nxt - 1][1]
        tail = self.text[end:]
        if (
            NOT_MONEY_NEXT.match(tail)
            or ORDINAL_NEXT.match(tail)
            or re.match(r"\s*[-./]\s*\d|\s*[-–]?(го|е|й)(?![а-я])", tail)
        ):
            return None
        after = self.word(nxt) if nxt < len(self.toks) else ""
        if after and after not in AFTER_SUM and after[0].isalpha() and not self.text[end : self.toks[nxt][0]].strip():
            # дальше — слово: «228 руб 50 ковалёву» — всё равно копейки, а «100 рублей 20 стульев» — уже не они
            if words_only or re.match(r"[а-я]{3,}(ов|ев|ей|ий|ок|ек|ам|ами)$", after):
                return None
        return Decimal(value) / 100, end, nxt


_RUBLES = ("рублей", "рубля", "рубль", "рублев", "рублеу", "рублём", "рублем")


def _rubles_typo(word: str) -> bool:
    """«рулей», «рубей», «рбулей», «рублкй», «рублецй» — «рублей» с одной опечаткой (пропуск, перестановка, соседняя клавиша)."""
    if len(word) < 4 or word[0] not in "рт" or word in ("рулон", "рубли", "рубин", "рубка", "рубаха"):
        return False
    from apps.agent.tools.payee_match import _distance_le1

    return any(_distance_le1(word, right) for right in _RUBLES)


def _kopecks_typo(word: str) -> bool:
    """«клпеек», «копоек», «кореек» — «копеек» с опечаткой в одну букву."""
    if len(word) < 5 or not word.startswith("к"):
        return False
    for right in ("копеек", "копейки", "копейка", "копейку"):
        if abs(len(word) - len(right)) <= 1:
            a, b = (word, right) if len(word) <= len(right) else (right, word)
            same = sum(x == y for x, y in zip(a, b, strict=False))
            if len(a) == len(b) and len(a) - same <= 2 or any(b[:i] + b[i + 1 :] == a for i in range(len(b))):
                return True
    return False


# --- числительное с опечаткой: «сто дваццать рублей», «питьсот», «тыщща» -------------------------------------------------
_NUMBER_WORDS = tuple(sorted({w for w in (*UNITS, *TENS, *HUNDREDS) if len(w) >= 4}))
# окончания, с которыми слово — число или ничего: «питьсот», «двадцеть», «хрюнцать»
NUMBER_TAIL_RE = re.compile(r"[а-яёіў]*(?:цат[ьи]|цаць|десят|десять|дзесят|[ьтвм]сот|исот|ьсоти?)")
_THOUSAND_TYPO = re.compile(r"т[ыи](?:щ+|щч|сч|сщ|сящ|сяч|сеч|счь)(?P<end>[а-я]{0,3})")
_WORD_OR_NUMBER = re.compile(r"[А-Яа-яЁёІіЎў]+|\d+")


def _distance(a: str, b: str, limit: int) -> int:
    """Расстояние правки с перестановкой соседних букв, не дальше `limit`."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2: list[int] = []
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cost = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                cost = min(cost, prev2[j - 2] + 1)
            cur.append(cost)
        prev2, prev = prev, cur
    return prev[-1]


_KNOWN_MONEY = frozenset({*THOUSAND_WORDS, *HUNDRED_UNITS, *PIECE_WORDS, *HALF_WORDS, *SLANG})


def like_number(word: str) -> str:
    """Числительное, в котором опечатка («дваццать» → «двадцать»), или пусто. Первая буква та же; до одной правки в коротком
    слове, до двух — в длинном («дивяносто»)."""
    w = _norm(word)
    if len(w) < 4 or w in UNITS or w in TENS or w in HUNDREDS or w in _KNOWN_MONEY:
        return ""
    for k in range(3, len(w) - 2):
        # «двадцатьпять» — слиплось: «двадцать пять»
        if (w[:k] in TENS or w[:k] in HUNDREDS) and (w[k:] in UNITS or w[k:] in TENS):
            return f"{w[:k]} {w[k:]}"
    best, at = "", 3
    for v in _NUMBER_WORDS:
        limit = 2 if min(len(w), len(v)) >= 8 else 1
        if w[0] == v[0] and (d := _distance(w, v, limit)) <= limit and d < at:
            best, at = v, d
    return best


def _numeric(word: str) -> bool:
    return bool(word) and (word[0].isdigit() or word in UNITS or word in TENS or word in HUNDREDS or word in THOUSAND_WORDS)


def _money_word(word: str) -> bool:
    return bool(word) and (word in THOUSAND_WORDS or bool(RUB_WORD.fullmatch(word)) or _rubles_typo(word) or word.startswith("копе"))


def number_like(text: str) -> bool:
    """В словах есть число или похожее на него («дваццать», «хрюнцать»): назначением платежа такой остаток не бывает."""
    return any(
        _numeric(w) or bool(like_number(w)) or bool(NUMBER_TAIL_RE.fullmatch(w)) or bool(_THOUSAND_TYPO.fullmatch(w))
        for w in (_norm(x) for x in re.findall(r"[А-Яа-яЁёІіЎў]+", text or ""))
    )


def fix_typos(text: str) -> str:
    """«сто дваццать рублей» → «сто двадцать рублей»: слово между понятой частью числа и деньгами (или концом числа),
    похожее на числительное, — это число. Слово само по себе («за шерсть сто рублей») не правится."""
    toks = list(_WORD_OR_NUMBER.finditer(text or ""))
    low = [_norm(t.group(0)) for t in toks]
    edits: list[tuple[int, int, str]] = []
    for i, t in enumerate(toks):
        w = low[i]
        if w.isdigit() or _numeric(w):
            continue
        prev, nxt = low[i - 1] if i else "", low[i + 1] if i + 1 < len(low) else ""
        fixed = ""
        if (m := _THOUSAND_TYPO.fullmatch(w)) is not None and w not in THOUSAND_WORDS:
            fixed = "тысяч" + (m.group("end") if m.group("end") in ("а", "и", "у", "") else "")
        elif (_numeric(prev) and (not prev.isdigit() or _money_word(nxt))) or _money_word(nxt) or NUMBER_TAIL_RE.fullmatch(w):
            fixed = like_number(w)
            if len(fixed) == 4 and not (_numeric(prev) or nxt in THOUSAND_WORDS):
                fixed = ""  # «пьять» — число только рядом с числом
        if fixed:
            low[i] = fixed.split()[-1]
            edits.append((t.start(), t.end(), fixed))
    for a, b, fixed in reversed(edits):
        text = text[:a] + fixed + text[b:]
    return text


def find_money(text: str) -> list[Found]:
    """Все суммы реплики, кроме голых чисел цифрами: словами, жаргоном, сокращениями и составные («228 рублей и ещё
    пол рубля»). `unsure` — часть суммы не названа или двояка."""
    p = _Parser(text)
    out: list[Found] = []
    i = 0
    while i < len(p.toks):
        got = p.expression(i)
        if got is None:
            i += 1
            continue
        item, nxt = got
        out.append(item)
        i = max(nxt, i + 1)
    return out


def find_amounts(text: str) -> list[Found]:
    """Суммы словами и сокращениями («2 тыс», «1.5к»); голые числа цифрами сюда не входят."""
    return [f for f in find_money(text) if f.unsure is None and not (f.weak and not f.words)]


def plain_kopecks(text: str) -> list[Found]:
    """Цифрами с копейками словами: «800 рублей 50 копеек» → 800.50."""
    return [f for f in find_money(text) if f.unsure is None and f.text[:1].isdigit()]


# «двадцать пятого числа», «тридцать первое» — порядковое числительное дальше: это дата, а не сумма
ORDINAL_NEXT = re.compile(
    r"\s+(?:перв|втор|трет|четв[её]рт|пят|шест|седьм|восьм|девят|десят|одиннадцат|двенадцат|тринадцат|четырнадцат|"
    r"пятнадцат|шестнадцат|семнадцат|восемнадцат|девятнадцат|двадцат|тридцат)(?:ого|ье|ое|ому|ым|ой|ая|ый|ий|ьего)"
    r"(?![а-яё])",
    re.IGNORECASE,
)


def is_money_context(text: str, found: Found, about_money: bool) -> bool:
    """Слово-число — сумма, если речь о деньгах: рядом «рублей», просьба заплатить или ответ на «сколько?»."""
    tail = text[found.end :]
    if FX_NEXT.match(tail) and not found.weak:
        return True  # «возьму пятьдесят долларов»
    if _has_rubles(found) and not found.weak and found.text[:1].isdigit():
        return True  # «628 рублей 50 копеек петли и ручки»: рубли названы, слово после них — за что платёж
    if (NOT_MONEY_NEXT.match(tail) and not MONEY_NEXT.match(tail)) or (found.words and ORDINAL_NEXT.match(tail)):
        return False
    if found.money and not found.weak and re.fullmatch(r"[а-яё]+", found.text.lower()) and found.text.lower() in SLANG:
        return True  # «полтинник», «пятихатку» — всегда деньги
    if found.money and not found.weak and any(w in SLANG for w in re.findall(r"[а-яё]+", found.text.lower())):
        return True  # «230 и ещё полтинник сверху»
    if not found.words and not found.weak:
        return True  # «2 тыс», «1.5к», «228 рублей 50 копеек» — сокращения сумм
    if re.search(r"\d\s+(?:с\s+половиной|с\s+паловай|с\s+полтиной)", found.text.lower()):
        return True  # «680 с половиной» — сумма и без слова «рублей»
    if found.weak and re.fullmatch(r"\d+[ \u00a0]\d{2}", found.text):
        return about_money or len(text.split()) <= 8  # «ковалев сергей 859 19 аренда»
    if found.weak:
        return about_money
    if _in_purpose(text, found) and not MONEY_NEXT.match(tail) and not _has_rubles(found):
        return False  # «за сто стульев» — штуки в назначении, а не сумма
    return about_money or bool(MONEY_NEXT.match(tail)) or _has_rubles(found)


def _has_rubles(found: Found) -> bool:
    return bool(re.search(r"руб|копе|коп(?![а-я])|капе|byn|rub|kop|\d\s*р(?![а-яё])", found.text, re.IGNORECASE)) or any(
        _rubles_typo(w) or _kopecks_typo(w) for w in re.findall(r"[а-яё]{4,}", found.text.lower())
    )


def _in_purpose(text: str, found: Found) -> bool:
    """Число стоит сразу после «за» и за ним — слово-предмет: «за сто стульев», «за десять мешков»."""
    before = text[: found.start].rstrip()
    after = re.match(r"\s*([а-яё]{4,})", text[found.end :].lower())
    return bool(re.search(r"(?:^|\s)за$", before.lower())) and bool(
        after and re.search(r"(ов|ев|ей|ек|ок|ий|ь)$", after.group(1))
    )
