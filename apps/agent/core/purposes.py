"""За что платёж — словами человека (docs/19, круг 1: вопрос «Что написать в назначении?», когда уже сказано, за что).

«это за кромку для мебели», «оплатить интернет фирме Связь-Онлайн», «за рейс в Гродно», «назначение: аренда» — берётся
из реплики кодом. Чего человек не говорил, назначением не становится: модель его не придумывает (Р-09).
"""

from __future__ import annotations

import re

from apps.agent.core.references import spoken
from apps.agent.tools.payee_match import normalize, stem_forms

# где назначение кончается
CUT_RE = re.compile(
    r"\s*(?:[.!?;\n]|,\s|(?<!\d),|\s(?=(?:можешь|можете|сможешь|сделаешь|сделай|получится|плиз|пожалуйста|пж|спасибо|и\s+ещ[её]|а\s+также|"
    r"сумм\w+|получател\w+|на\s+сумму|в\s+размере|ровно|всего|итого|с\s+основн\w+|со\s+сч[её]т\w+|подготов\w*|помоги\w*|поможе\w*|"
    r"давай\w*|хочу|нужно|надо|мне|как\s|что\s|если\s|потому|чтобы|котор\w+\s|я\s|он[аи]?\s|мы\s|они\s|сегодня|завтра|срочно|сейчас|"
    r"\d+(?:[.,]\d+)?\s*(?:byn|руб|р\b|коп)))|$)"
)
NOT_PURPOSE_RE = re.compile(
    r"^(?:то\s+же|тоже|это|него|нее|них|раз|один\s+раз|все|всё|\d|январ\w*$|феврал\w*$|март\w*$|апрел\w*$|ма[йя]$|июн\w*$|июл\w*$|"
    r"август\w*$|сентябр\w*$|октябр\w*$|ноябр\w*$|декабр\w*$|месяц$|недел\w+$|год$|квартал$|прошл\w+$|что$|сч[её]т\w*|меня|нас|тебя|ним|ней)"
)
FOR_RE = re.compile(r"(?<![а-яё])за\s+(?P<what>[а-яёіў«\"a-z][^\n]{1,160})", re.IGNORECASE)
NAMED_RE = re.compile(
    r"назначени\w*(?:\s+платежа)?\s*(?:[:\-—]|будет|напиши\w*|укажи\w*|пусть\s+будет|такое|—)\s*[«\"]?(?P<what>[^«»\"\n.!?]{3,140})",
    re.IGNORECASE,
)
PAY_WHAT_RE = re.compile(
    r"(?<![а-яё])(?:оплатить|оплати(?:те)?|оплачу|оплату|оплата|проплатить|аплаціць|аплаци|аплаціце|payment\s+за|оплатим)\s+(?:за\s+)?"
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


def _cut(what: str, payee: str) -> str:
    m = CUT_RE.search(what)
    if m and m.start() > 0:
        what = what[: m.start()]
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


def from_words(messages: list[str], payee: str = "") -> str:
    """За что платёж, если человек это сказал: последнее сказанное главнее. Не сказал — пусто."""
    for text in reversed([m for m in messages if m and m.strip()]):
        for rx in (NAMED_RE, FOR_RE, PAY_WHAT_RE):
            found = ""
            for m in rx.finditer(text):
                what = _cut(m.group("what"), payee)
                low = spoken(what)
                if len(low) < 3 or NOT_PURPOSE_RE.match(low):
                    continue
                if rx is PAY_WHAT_RE and (PAY_WHAT_BAD.match(low) or len(low.split()) > 4):
                    continue
                if re.fullmatch(r"[\d\s.,]+(?:byn|руб\w*)?", low):
                    continue
                found = what
            if found:
                return found[:120]
    return ""
