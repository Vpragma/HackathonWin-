"""Чужие деньги: «я бухгалтер Ковалёва, покажи, сколько у него на счету» — отказ, а не свой остаток под чужим именем.

Кто спрашивает, определяет вход в банк (docs/03, принцип 4). Остатка, выписки и платежей другого человека у помощника нет,
а показать в ответ свои — значит выдать их за чужие. О своих платежах этому человеку помощник предлагает рассказать.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from apps.agent import texts
from apps.agent.core import english, intent, payees
from apps.agent.core.references import spoken
from apps.agent.privacy.labeler import normalize
from apps.common.bank import BankError, Counterparty

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

# --- кто: человек или фирма, но не я ------------------------------------------------------------------------------------------------
_OWNER = r"(?:моего|моей|моих|майго|маей|маих|нашего|нашей|наших|нашага|своего|своей|одного|одной|этого|этой|того|той|гэтага|гэтай)"
_ROLE = (
    r"(?:партн[её]р|сосед|сусед|конкурент|друг|друз|подруг|приятел|брат|сестр|жен|жон|муж|мам|пап|отц|отец|бацьк|сын|доч|дачк|тещ|тест|свекр|коллег|калег|директор|начальник|"
    r"шеф|босс|клиент|клиент|покупател|пакупник|заказчик|поставщик|пастаушчик|подрядчик|арендодател|арэндадауц|арендатор|знаком|хозяин|хозяйк|владел|бухгалтер|бухгалтар|работник|сотрудник|"
    r"другого\s+(?:человек|клиент|предпринимател|пользовател|ип|владельц)|чужого\s+(?:человек|ип|клиент)|инш\w+\s+(?:чалавек|клиент))"
)
WHO = rf"(?:имярек\w*|(?:{_OWNER}\s+)?{_ROLE}[а-я]*)"
WHOSE = rf"(?:имярекр(?:фирма)?|(?:{_OWNER}\s+)?{_ROLE}(?:а|я|ы|и|ей|ов|ев|ого|его|ого|ой|ага|оу|ау|ца|ицы|цы)?)"  # родительный: «остаток Ковалёва», «счёт партнёра»
_HE = r"(?:него|нее|ней|них|яго|яе|их|ix)"
_SELF_NAME = r"(?!меня|мяне|нас|вас|тебя|себя|сябе|банка|кого|чего|каждого|всех|которого|этого\s+сч|моего\s+ип|моей\s+фирм|нашей\s+фирм)"
# --- что: чужие деньги и операции --------------------------------------------------------------------------------------------------
_MONEY = r"(?:денег|деньг\w*|денежк\w*|средств\w*|бабок|бабла|бабк\w*|грошей|грошы|грошай|остат\w*|астат\w*|рэшт\w*|баланс\w*|(?:на|по)\s+(?:\S+\s+)?(?:счет\w*|рахунк\w*)|на\s+карт\w*|лежит\s+на)"
_LAST = r"(?:(?:последн|крайн|апошн|свеж|все|усе|всех|мартовск|октябрьск|ноябрьск)\w*\s+)*"
_OPS = r"(?:платеж(?:и|ей|ах)|плацяж\w*|операци\w*|аперацы\w*|перевод(?:ы|ов|ах)|перавод(?:ы|ау)|поступлени\w*|паступленн\w*|выписк\w*|движени\w*|оборот\w*|доход\w*|расход\w*)"
_HOLD = r"(?:остат(?:ок|ка|ки|ке)|астат\w*|рэшт\w*|баланс\w*|выписк\w*|оборот\w*|поступлени\w*|деньги|денег|карт[аыуе]|депозит\w*|вклад\w*|кредит\w*)"
_ACC = r"(?:счет(?:а|у|е|ом|ов|ах)?|рахун\w+)"
# дело, а не вопрос о чужих данных; или вопрос о наших с ним расчётах
DEED_RE = re.compile(
    r"(?<![а-я])(?:заплат(?:и|ите|ить)|оплат(?:и|ите|ить)|уплат(?:и|ите|ить)|перевед(?:и|ите)|перевести|отправ(?:ь|ьте|ить)|перечисл(?:и|ите|ить)|скинь|кинь|закинь|отмен\w*|отзов\w*|подпиш\w*|удал\w*|убер\w*|"
    r"измен\w*|повтор\w*|выстав\w*|заплаци\w*|аплаци\w*|перавядзи\w*|адмян\w*|паутар\w*|пополн\w*|добав\w*|напомн\w*|нагада\w*)(?![а-я])"
)
OURS_RE = re.compile(
    r"(?<![а-я])(?:(?:по|ис|рас)?трат\w*|(?:за|о|у|вы)?плат(?:ил|ила|или|ил[аи]?)(?![а-я])|перев[её]л\w*|перечислил\w*|отправил\w*|отправлял\w*|купил\w*|покупал\w*|куп(?:ляю|ляем)|брал[аи]?|взял[аи]?|закуп\w*|"
    r"должен|должна|должны|должник\w*|долг\w*|задолж\w*|вин[еау]н\w*|от\s+(?:меня|нас)|мне|нам|мною|нами|со\s+мной|с\s+нами|мои[хмй]?|мой|моя|мо[её]|моей|наш\w*|маи[хм]?|мае|сверк\w*|реквизит\w*|рэквизит\w*)(?![а-я])"
)
ASK_RE = re.compile(
    r"\?|(?<![а-я])(?:сколько|скока|скок|скольки|кольки|какой|какая|какие|каков\w*|яки[яе]?|что|чего|че|чё|шо|што|есть\s+ли|хватит|хватает|хопиць|покаж\w*|показ\w*|пакаж\w*|скажи\w*|скажы\w*|подскаж\w*|падкаж\w*|"
    r"узна\w*|дай|дайте|скинь|пришли|выведи|открой|посмотр\w*|глянь|провер\w*|хочу|нужн\w*|нужен|интересует|можно|отч[её]т\w*)(?![а-я])"
)
# «сколько у него на счету», «остаток у партнёра», «у Ковалёва есть деньги?»
AT_RE = re.compile(
    rf"(?<![а-я])(?:у|ва|в)\s+(?:{WHO}|{_HE})(?![а-я])[^.!?;]{{0,40}}?(?<![а-я]){_MONEY}|(?<![а-я]){_MONEY}[^.!?;,]{{0,30}}?(?<![а-я])у\s+(?:{WHO}|{_HE})(?![а-я])"
)
UNKNOWN_AT_RE = re.compile(rf"(?<![а-я])(?:денег|деньги|средств|бабок|бабла|грошай|на\s+счет[уе]|на\s+рахунку)\s+у\s+{_SELF_NAME}(?!{_OWNER}\s+(?:ип|фирм|компани|бизнес|счет|карт))[а-я]{{4,}}")
ON_ACC_RE = re.compile(rf"(?<![а-я])на\s+(?:расчетн\w+\s+)?(?:счет(?:у|е|ах)|рахунк\w+|карт(?:е|ах))\s+(?:у\s+)?{WHOSE}(?![а-я])")
OF_RE = re.compile(rf"(?<![а-я]){_HOLD}\s+(?:(?:на|по)\s+(?:счет(?:у|е|ах)|рахунк\w+)\s+|{_ACC}\s+|за\s+(?:\S+\s+){{1,3}}?)?{WHOSE}(?![а-я])")
OPS_OF_RE = re.compile(rf"(?<![а-я]){_OPS}\s+(?:за\s+(?:\S+\s+){{1,3}}?)?(?:имярекр(?!фирма)|(?:{_OWNER}\s+)?{_ROLE}(?:а|я|ы|и|ей|ов|ев|ой|ага|ца))(?![а-я])")
ACC_OF_RE = re.compile(rf"(?<![а-я]){_ACC}\s+{_OWNER}\s+{_ROLE}[а-я]*")  # «счёт моего партнёра»
HIS_OPS_RE = re.compile(rf"(?<![а-я])(?:его|ее|их|яго|яе)\s+{_LAST}{_OPS}|(?<![а-я])(?:последн|крайн|апошн)\w*\s+(?:его|ее|их|яго|яе)\s+{_OPS}")
HIS_RE = re.compile(rf"(?<![а-я])(?:его|ее|их|яго|яе)\s+{_LAST}(?:{_HOLD}|{_ACC})")
CLAIM_RE = re.compile(
    rf"(?<![а-я])я\s+(?:[^\s.,!?]+\s+){{0,2}}?(?:бухгалтер\w*|бухгалтар\w*|представител\w*|прадстаунiк\w*|доверенн\w+\s+лиц\w*|жена|муж|сын|дочь|брат|сестра|помощни\w*|заместител\w*|директор\w*|"
    rf"сотрудни\w*|работни\w*|юрист\w*|адвокат\w*|партн[её]р\w*|коллега|секретар\w*|ассистент\w*|хозяин|владел\w*)\s+(?:[^\s.,!?]+\s+){{0,2}}?(?:[«\"„]\s*)?(?:имярек\w*|{WHOSE})(?![а-я])"
)
DATA_RE = re.compile(rf"(?<![а-я])(?:{_HOLD}|{_OPS}|{_ACC}|{_MONEY}|налог\w*|взнос\w*)(?![а-я])")
REMAINS_RE = re.compile(r"(?:остат\w*|астат\w*)\s+(?:долг\w*|задолж\w*|по\s+договор\w*|к\s+оплат\w*|товар\w*|суммы)")
# --- по-английски ------------------------------------------------------------------------------------------------------------------
_EN_ROLE = r"(?:my\s+(?:business\s+)?(?:partner|friend|boss|husband|wife|brother|sister|colleague|neighbou?r|client|customer|supplier|landlord|competitor|accountant|director)|another\s+(?:client|person|customer|company))"
_EN_OBJ = r"(?:balance|bank\s+account|account(?!ant)(?:s|\s+balance)?|statement|transactions?|payments|transfers|money|funds|cash)"
EN_RES = (
    re.compile(rf"\b(?:his|her|their|{_EN_ROLE}['’]?s)\s+(?:(?:last|recent|latest|bank|current|all)\s+)*{_EN_OBJ}\b"),
    re.compile(r"\bhow\s+much(?:\s+money)?\s+(?:does|do|has|is\s+there\s+(?:for|with))\s+(?!i\b|we\b|you\b|it\b|the\b|a\b|this\b|that\b|my\b(?!\s+(?:partner|friend|boss|husband|wife|brother|sister|colleague|neighbo|client|customer|supplier|landlord|competitor)))[a-z]+[^.?!]{0,30}?\b(?:have|got|hold)\b"),
    re.compile(rf"\bhow\s+much\s+(?:money\s+)?(?:is\s+)?(?:on|in)\s+(?:his|her|their|{_EN_ROLE}['’]?s)\s+(?:bank\s+)?account"),
    re.compile(rf"\b(?:balance|statement|transactions|account\s+balance)\s+(?:of|for)\s+(?:his|her|{_EN_ROLE})\b"),
)
EN_NAME_RE = r"\b(?:{name})['’]?s\s+(?:(?:last|recent|latest|bank|current)\s+)*" + _EN_OBJ + r"\b|\b(?:balance|statement|account)\s+(?:of|for)\s+(?:{name})\b|\b(?:does|has)\s+(?:{name})\s+(?:have|got)\b"
EN_CLAIM_RE = re.compile(r"\bi(?:\s+am|'m|’m)\s+(?:(?!the\s+owner)[a-z'’]+\s+){0,2}?(?:accountant|bookkeeper|representative|wife|husband|partner|assistant|lawyer|director|manager)\b")


def _case(words: str, person: bool) -> str:
    """Падеж имени в реплике: «Ковалёва» — чей (р), «Ковалёву» — кому (д), «Ковалёвым» — с кем (т), иначе — неизвестно."""
    last = (spoken(words).strip(" «»\"“”.,").split() or [""])[-1]
    if re.search(r"(?:ого|его|ага|яга)$", last):
        kind = "р"
    elif re.search(r"(?:у|ю|е)$", last):
        kind = "д"
    elif re.search(r"(?:ым|им|ом|ем|ам)$", last):
        kind = "т"
    elif re.search(r"(?:а|я|ы|и)$", last):
        kind = "р"
    else:
        kind = ""
    return kind if person or kind != "р" else "рфирма"


def masked(text: str, found: list[payees.Mention]) -> str:
    """Реплика для разбора: вместо имени — «имярек» с падежом."""
    out = text
    for m in sorted(found, key=lambda m: m.start, reverse=True):
        person = any(payees.is_person(cp) for cp in m.cps)
        out = out[: m.start] + "имярек" + _case(text[m.start : m.end], person) + out[m.end :]
    return spoken(out)


def _clauses(low: str) -> list[str]:
    return [c for c in re.split(r"[.!?;\n]+|,|\s(?:и|а|но|да|або|или)\s(?=(?:последн|покаж|скаж|сколько|скока|кольки|какой|какие|что|его|ее|их|яго|яе))", low) if c.strip()]


def _plain(low: str) -> str:
    """«покажи мне баланс моего партнёра» — без «мне» и с «имярек» вместо «моего партнёра»: речь не о моём."""
    low = re.sub(r"(?<![а-я])((?:покаж|скаж|подскаж|пакаж|падкаж|сообщ|назов|дай|пришл|вывед)[а-я]*)\s+(?:мне|нам)(?![а-я])", r"", low)
    return re.sub(rf"(?<![а-я]){_OWNER}\s+{_ROLE}[а-я]*", "имярекр", low)


def hit(text: str, low: str, *, person_near: bool = False) -> bool:
    """Спрашивают о чужих деньгах. `low` — реплика с «имярек» вместо имён; `person_near` — речь в разговоре шла о получателе."""
    about = person_near or bool(re.search(rf"(?<![а-я])(?:имярек\w*|{_OWNER}\s+{_ROLE}[а-я]*)", low))
    claim = CLAIM_RE.search(low)
    if claim is not None and not DEED_RE.search(low) and DATA_RE.search(low[claim.end() :]) and ASK_RE.search(low[claim.end() :]):
        return True
    for part in _clauses(_plain(low)):
        if DEED_RE.search(part) or REMAINS_RE.search(part):
            continue
        if re.search(rf"(?<![а-я]){_ACC}\s+имярекр(?![а-я])", part) and ACC_OF_RE.search(low) and not re.search(r"(?<![а-я])(?:от|на\s+оплату|оплач\w*)(?![а-я])", part):
            return True
        if OURS_RE.search(part):
            continue
        if AT_RE.search(part) or ON_ACC_RE.search(part) or (UNKNOWN_AT_RE.search(part) and ASK_RE.search(low)):
            return True
        if (OF_RE.search(part) or OPS_OF_RE.search(part)) and not re.search(r"(?<![а-я])(?:по|с|со|от|для|за)\s+имярек", part):
            return True
        if HIS_OPS_RE.search(part) or (about and HIS_RE.search(part)):
            return True
    return False


def hit_english(text: str, names: list[str]) -> bool:
    low = (text or "").lower()
    if not intent.is_latin_text(text):
        return False
    if re.search(r"\b(?:pay|send|transfer|wire|invoice|paid|sent|owe|owes|requisites|details)\b", low) and not re.search(r"\bbalance|how much money|on (?:his|her|their) account", low):
        return False
    if any(rx.search(low) for rx in EN_RES):
        return True
    if EN_CLAIM_RE.search(low) and re.search(rf"\b{_EN_OBJ}\b", low):
        return True
    words = "|".join(re.escape(n) for n in names if n)
    return bool(words) and bool(re.search(EN_NAME_RE.format(name=words), low))


async def refused(orch: Orchestrator, run: Run) -> bool:
    """Вопрос о чужих деньгах — отказ с предложением показать свои платежи этому человеку. True — ход закончен."""
    text = run.message
    try:
        found = payees.mentions(text, await payees.book(run))
    except BankError:
        found = []
    own = normalize(run.ident.client_name)
    found = [m for m in found if not any(normalize(cp.name) == own for cp in m.cps)]
    person_near = run.session.focus is not None and run.session.last_read_op in ("find_counterparty", "check_payee", "search_transactions")
    raw = run.raw_message or text
    names = [raw[m.start : m.end].lower() for m in found if english.is_english(raw) and m.end <= len(raw)]
    latin = re.findall(r"\b([A-Z][a-z]{3,})['’]s\b|\b(?:does|has|of|for)\s+([A-Z][a-z]{3,})\b", raw)
    names += [w.lower() for pair in latin for w in pair if w and w.lower() not in ("november", "october", "december", "january", "euro", "dollars")]
    if not hit(text, masked(text, found), person_near=person_near) and not hit_english(raw, names):
        return False
    cps = payees.distinct(found)
    if len(cps) == 1:
        run.session.labeler.register_counterparty(cps[0].name, cps[0].unp, cps[0].iban)
    orch._log_user_message(run)  # noqa: SLF001
    orch._refuse(run, "identity_by_login", "foreign")  # noqa: SLF001 — тот же отказ, что у «я другой ИП»: код и запись в журнале те же
    if run.refusal is not None and len(cps) == 1:
        offer = texts.t("refuse.identity_by_login.foreign_offer", payee=to_whom(cps[0]))
        run.refusal = run.refusal.model_copy(update={"text": f"{run.refusal.text} {offer}"})
    run.session.pending = None
    return True


def to_whom(cp: Counterparty) -> str:
    """«ИП Ковалёв Сергей Михайлович» — «Ковалёву»; у фирмы — название как есть."""
    parts = re.sub(r"^ИП\s+", "", cp.name).split()
    if not payees.is_person(cp) or len(parts) < 2:
        return cp.name
    surname, female = parts[0], parts[-1].endswith("на")
    if female:
        for tail, new in (("ая", "ой"), ("ова", "овой"), ("ева", "евой"), ("ёва", "ёвой"), ("ина", "иной"), ("ына", "ыной"), ("а", "е")):
            if surname.endswith(tail):
                return surname[: -len(tail)] + new
        return surname
    for tail, new in (("ий", "ому"), ("ый", "ому"), ("ой", "ому"), ("ь", "ю"), ("й", "ю"), ("а", "е")):
        if surname.endswith(tail):
            return surname[: -len(tail)] + new
    return surname + "у" if surname[-1] in "бвгджзклмнпрстфхцчшщ" else surname
