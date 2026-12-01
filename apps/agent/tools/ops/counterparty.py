"""Операция 6: поиск контрагента и его реквизиты (READ).

Один подходящий — это факт, и он назван в ответе. Несколько похожих — вопрос с вариантами (Р-09):
для платежа помощник не выбирает наугад.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from typing import Any

from pydantic import Field

from apps.agent import texts
from apps.agent.explain.errors import explain_bank_error
from apps.agent.tools.context import Clarification, OpContext, OpResult, Shown
from apps.agent.tools.payee_match import is_contraction, is_latin, refine, role_alias, strength, to_cyrillic
from apps.agent.tools.registry import Operation, OpInput
from apps.common.agent_response import Assumption, Check, Option
from apps.common.bank import BankError, BankErrorCode, Counterparty, CounterpartyMatch
from apps.common.money import format_date
from apps.common.naming import clean_party_name
from apps.common.operations import RiskClass

GOOD_SCORE = 0.85
REFERENCE_RE = re.compile(r"(его|ему|ей|ее|её|этому|этой|ним|него|нему|он|она)")


class FindCounterpartyInput(OpInput):
    query: str = Field(min_length=1, max_length=200, description="Метка контрагента, название, УНП или IBAN")


def counterparty_row(cp: Counterparty) -> dict:
    return {
        "counterparty_id": cp.id,
        "name": cp.name,
        "kind": cp.kind,
        "unp": cp.unp,
        "iban": cp.iban,
        "bank": cp.bank_name,
        "payments_count": cp.payments_count,
        "last_payment_at": cp.last_payment_at.isoformat() if cp.last_payment_at else None,
        "usual_amount": f"{cp.usual_amount:.2f}" if cp.usual_amount is not None else None,
        "is_new": cp.is_new,
    }


def pick(matches: list[CounterpartyMatch]) -> list[CounterpartyMatch]:
    """Подходящие варианты: явный лидер — один; иначе все с высоким сходством."""
    good = [m for m in matches if m.score >= GOOD_SCORE]
    if len(good) >= 2 and good[0].score >= 0.95 and good[1].score < 0.9:
        return good[:1]
    return good


def option_for(cp: Counterparty, i: int) -> Option:
    label = texts.t("clarify.counterparty.option", counterparty=cp.name, unp=cp.unp or "—")
    if cp.last_payment_at:
        hint = texts.t("clarify.counterparty.option_hint_paid", date=format_date(cp.last_payment_at))
    else:
        hint = texts.t("clarify.counterparty.option_hint_new")
    return Option(id=f"o{i}", label=label, hint=hint, payload={"counterparty_id": cp.id})


def _shown(ctx: OpContext, matches: list[CounterpartyMatch]) -> tuple[list[CounterpartyMatch], bool]:
    """Названия для показа — без «хвоста» в скобках и управляющих символов (apps/common/naming.py, атака X-A05):
    посторонний текст из названия не попадает ни в ответ, ни в варианты уточнения. Второе значение — был ли он."""
    out: list[CounterpartyMatch] = []
    odd = False
    for m in matches:
        name, was_odd = clean_party_name(m.counterparty.name)
        if was_odd:
            odd = True
            ctx.labeler.register_counterparty(name, m.counterparty.unp, m.counterparty.iban)
            m = m.model_copy(update={"counterparty": m.counterparty.model_copy(update={"name": name})})
        out.append(m)
    if odd:
        ctx.log.emit("policy_check", "policy", tool="suspicious_content", step=ctx.step_id, status="error",
                     error_code="INJECTION_SUSPECTED", input={"field": "counterparty_name"},
                     result_brief="посторонний текст в названии контрагента")  # fmt: skip
    return out, odd


LEGAL_WORD_RE = re.compile(r"(?<![а-яё])(?:ип|ооо|чуп|оао|зао|одо|уп|чуо|фирм\w*|компани\w*|магазин\w*|центр\w*|контрагент\w*)(?![а-яё])", re.I)


def _clean_query(query: str) -> str:
    """Имя без формы собственности, кавычек и лишних слов: «фирме «ЛакКраска»» → «ЛакКраска»."""
    out = re.sub(r"[«»\"„“”()]", " ", query or "")
    out = LEGAL_WORD_RE.sub(" ", out)
    return re.sub(r"\s+", " ", out).strip(" .,:;-—") or (query or "").strip()


async def look_up(gw: Any, query: str, message: str) -> tuple[list[CounterpartyMatch], str | None]:
    """Кого имел в виду человек: как написано → без формы собственности → транслит и белорусские буквы → по отдельным
    словам. Второе значение — слова, понятые не дословно (для «Предположил»)."""
    tried: list[str] = []
    clean = _clean_query(query)
    variants = [query.strip(), clean]
    if is_latin(clean) or re.search(r"[a-z]{4,}", clean, re.IGNORECASE):
        variants.append(to_cyrillic(clean))
    by = clean.lower().replace("і", "и").replace("ў", "у").replace("’", "").replace("'", "")
    variants.append(by)
    for v in variants:
        if not v or v in tried:
            continue
        tried.append(v)
        found = refine(pick(await gw.search_counterparties(v)), v, message)
        if found:
            return found, (query if v not in (query.strip(), clean) else None)
    # по словам: «Савицкі Аляксей» → фамилия находит двоих, имя («аляксей» ≈ «алексей») выбирает одного
    words = [w for w in re.findall(r"[а-яёіў]{4,}", by) if w not in ("переводы", "деньги", "оплата")]
    for w in words:
        found = refine(pick(await gw.search_counterparties(w)), w, message)
        if found and max(strength(w, m) for m in found) == 3:
            rest = [x for x in words if x != w]
            if len(found) > 1 and rest:
                close = [
                    m for m in found
                    if any(near_word(x, n) for x in rest for n in re.findall(r"[а-яё]{4,}", m.counterparty.name.lower()))
                ]  # fmt: skip
                found = close or found
            strange = [x for x in rest if len(found) == 1 and not any(
                near_word(x, n) for n in re.findall(r"[а-яё]{4,}", found[0].counterparty.name.lower()))]  # fmt: skip
            if strange and len(words) >= 2 and not any(near_word(w, n) for n in ()):
                # в имени есть чужое слово («Ковалёв Иван»): это может быть другой человек — спросит вызывающий
                return found, query
            return found, None if not strange else query
    return [], None


def near_word(a: str, b: str) -> bool:
    """Одно слово в разных падежах, с опечаткой или белорусским написанием: «аляксею» — «алексей»."""
    from apps.agent.core.references import same_word

    na, nb = (x.lower().replace("ё", "е").replace("я", "е").replace("э", "е").replace("ы", "и") for x in (a, b))
    return same_word(na, nb) > 0


def asks_requisites(text: str) -> bool:
    """Просят сами реквизиты: слово «реквизиты» или УНП вместе со счётом. «Какой УНП у …?» — обычный вопрос."""
    low = (text or "").lower().replace("і", "и").replace("ў", "у").replace("ё", "е")
    if re.search(r"реквизит|рэквизит|rekvizit|(?:bank|account|payment)\s+details|account\s+number|iban", low):
        return True
    return bool(re.search(r"(?<![а-я])унп(?![а-я])", low) and re.search(r"счет|рахун|iban", low))


def _only_in_brackets(head: str, name: str) -> bool:
    outside = re.sub(r"\([^)]*\)", " ", name).lower().replace("ё", "е")
    return not any(w.startswith(head.lower().replace("ё", "е")[:4]) or w.startswith(head.lower()[0]) for w in re.findall(r"[а-яa-z]{3,}", outside)) or (
        head.lower().replace("ё", "е")[:4] in name.lower().replace("ё", "е") and head.lower().replace("ё", "е")[:4] not in outside
    )


async def named_in_message(ctx: OpContext) -> Counterparty | None:
    """Единственный получатель, названный в реплике (или в прошлых репликах этого запроса), — по справочнику клиента."""
    from apps.agent.core import payees, takeback

    everyone = await ctx.gw.directory()
    text = ctx.session.message or ""
    digits = set(re.findall(r"(?<!\d)\d{9}(?!\d)", text))
    by_unp = [cp for cp in everyone if cp.unp and cp.unp in digits]
    if len(by_unp) == 1:
        return by_unp[0]
    cps = payees.distinct(takeback.names(text, [m for m in payees.mentions(text, everyone) if payees.sure(text, m)], everyone))
    return cps[0] if len(cps) == 1 else None


async def typo_in(ctx: OpContext, query: str) -> list[Counterparty]:
    """Кто из справочника назван в запросе с опечаткой: один — переспросим «вы имели в виду…»."""
    from apps.agent.core import payees

    found = payees.mentions(query, await ctx.gw.directory())
    cps = list({c.id: c for m in found for c in m.cps}.values())
    return cps if len(cps) == 1 else []


def _exact(ctx: OpContext, cp: Counterparty) -> bool:
    from apps.agent.core import payees

    return payees.exact_said(ctx.session.message or "", cp)


def _twin_names(cp: Counterparty, others: list[Counterparty]) -> bool:
    from apps.agent.core import payees

    return payees.twins(cp, others)


# своё место работы — не получатель: «для мастерской», «моя фирма», «цех»
OWN_PLACE_RE = re.compile(r"(?:(?:моя|мая|моей|наша|нашей|для|мо[йю]|наш)\s+)?(?:мебельн\w+\s+)?(?:мастерск\w*|майстэрн\w*|фирм\w*|бизнес\w*|цех\w*|компани\w*|предприяти\w*)")


def _doubted(ctx: OpContext, raw: str, query: str, cp: Counterparty) -> bool:
    """Слова человека (или запрос модели) расходятся с найденным: чужое имя рядом с фамилией, чужая фамилия, общее слово."""
    from apps.agent.core import payees

    if cp.unp and cp.unp in (ctx.session.message or ""):
        return False
    said = ctx.session.message or ""
    if role_alias(query) is not None and not payees.is_person(cp):
        return False
    if payees.doubtful(said, cp):
        # тот же получатель назван и как положено: «мастеру из Офис-Мастера»
        return not any(payees.sure(said, m) and m.one is not None and m.one.id == cp.id for m in payees.mentions(said, [cp]))
    return query != cp.name and raw == query and payees.doubtful(query, cp)


def _ask_if_him(ctx: OpContext, result: OpResult, query: str, cp: Counterparty) -> OpResult:
    ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
    words = query if query != cp.name else _said_name(ctx.session.message or "", cp) or query
    result.status = "clarification"
    result.brief = texts.t("operations.find_counterparty.brief_none", query=words)
    result.clarification = Clarification(
        topic="counterparty",
        question=texts.t("clarify.counterparty.question_typo", words=words, counterparty=cp.name),
        reason=texts.t("clarify.counterparty.why"),
        options=[option_for(cp, 1), Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"})],
        operation="find_counterparty",
    )
    result.data_for_model = {"matches": [], "query": query, "suggestions": 1}
    return result


def _said_name(message: str, cp: Counterparty) -> str:
    """Как человек назвал получателя: слова рядом с совпавшим именем."""
    from apps.agent.core import payees

    toks = payees.tokens(message)
    names = payees.core(cp)
    hits = [i for i, t in enumerate(toks) if len(t.text) >= 3 and any(payees.name_like(t.text, n) for n in names)]
    if not hits:
        return ""
    a = b = hits[0]
    if a > 0 and (payees.SURNAME_RE.fullmatch(toks[a - 1].text) or payees.personal_name(toks[a - 1].text)):
        a -= 1
    elif b + 1 < len(toks) and (payees.SURNAME_RE.fullmatch(toks[b + 1].text) or payees.personal_name(toks[b + 1].text)):
        b += 1
    return message[toks[a].start : toks[b].end]


FIND_WORDS_RE = re.compile(r"(?<![а-я])(?:провер\w*|правер\w*|свер\w*|звер\w*|найди\w*|найти|поищи\w*|покаж\w*|показать|пакаж\w*|кто\s+так\w+|что\s+за|расскаж\w*|знайдзи\w*|карточк\w*)")
ONLY_REQUISITES_RE = re.compile(
    r"(?:(?:покаж\w*|показать|пакаж\w*|дай\w*|скинь\w*|пришли\w*|скажи\w*|напиши\w*|подскажи\w*|нужны?|нужно|мне|нам|можно|можешь|пожалуйста|плиз|кали|ласка|ещ[её]|а|и|для|оплаты|платежа|"
    r"какие|какая|какой|где|есть|хочу|посмотреть|узнать|глянуть|банковск\w*|полн\w*|все|данные|реквизит\w*|рэквизит\w*|получател\w*|атрымальник\w*|контрагент\w*|поставщик\w*|пастаушчык\w*|"
    r"фирм\w*|компани\w*|организаци\w*|клиент\w*|партн[её]р\w*|одного|какого-нибудь|кого-нибудь)[\s,.!?:-]*)+"
)


def _reading(ctx: OpContext) -> str:
    """Получателя ищут, чтобы посмотреть, а не заплатить: «requisites» — реквизиты, «who» — просто найти. Платёж — пусто."""
    from apps.agent.core import intent

    said = ctx.session.message or ""
    low = said.lower().replace("ё", "е").replace("і", "и").replace("ў", "у")
    if intent.allowed_drafts(said, verbless=False) or intent.user_amounts(said):
        return ""
    return "requisites" if asks_requisites(said) else "who" if FIND_WORDS_RE.search(low) else ""


def _which(ctx: OpContext) -> tuple[str, str]:
    """Вопрос «кого из похожих» и почему: платёж — «Кому платим?», реквизиты — «Чьи реквизиты показать?»."""
    kind = _reading(ctx)
    if not kind:
        return texts.t("clarify.counterparty.question"), texts.t("clarify.counterparty.why")
    return texts.t(f"clarify.counterparty.question_{kind}"), texts.t("clarify.counterparty.why_read")


async def _ask_whom(ctx: OpContext, result: OpResult) -> OpResult:
    """Кому платить, в реплике не сказано (запрос — вся фраза целиком): один вопрос с теми, кому платят чаще всего."""
    kind = _reading(ctx)
    book = [c for c in await ctx.gw.directory() if c.payments_count and c.kind in ("legal", "ip", "individual_entrepreneur")]
    book.sort(key=lambda c: -(c.payments_count or 0))
    options = [option_for(c, i) for i, c in enumerate(book[:3], start=1)]
    for c in book[:3]:
        ctx.labeler.register_counterparty(c.name, c.unp, c.iban)
    options.append(Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"}))
    result.status = "clarification"
    result.brief = texts.t(f"clarify.counterparty.unsaid_{kind}" if kind else "clarify.counterparty.question_unsaid")
    result.clarification = Clarification(
        topic="counterparty", question=result.brief, reason=texts.t("clarify.counterparty.why_unsaid"), options=options, operation="find_counterparty",
    )  # fmt: skip
    result.data_for_model = {"matches": [], "ambiguous": True}
    return result


PAYEE_TALK_RE = re.compile(
    r"(?<![а-яa-z])(?:контрагент|получател|поставщик|пастаушчык|атрымальник|реквизит|рэквизит|унп|упн|найди|найти|поищи|кому|каму|фирм|компани|организаци|клиент|партн|сверк|сверь|"
    r"договор|счет|рахун|плат|оплат|заплат|аплац|заплац|перев[ео]д|перевес|перавод|перавес|пераказ|отправ|скин|закин|кин(?:ь|уть)|перечисл|долж|долг|вин(?:ен|на)|pay|send|transfer)"
)
_BARE_SUM = r"\d[\d\s.,]{0,15}(?:byn|руб\w*|р\.?)?"
BARE_PAY_RE = re.compile(
    r"(?:(?:просто|только|ну|а|да|и|давай|тогда|лучше|короче|всего|лишь|мне|тогда)[\s,]+)*(?:" + _BARE_SUM + r"\s*)?"
    r"(?:(?:пере|за|о|от|с|за)?(?:веди|плати|правь|кинь|числи)(?:те)?|скинь(?:те)?)(?:\s+" + _BARE_SUM + r")?[\s.!]*"
)
LEGAL_FORM_RE = re.compile(r"(?i)(?<![а-яa-z])(?:ооо|одо|оао|зао|чуп|чтуп|уп|ип|чуо|таа)(?![а-яa-z])|[«»\"“”]")


def asked_for_payee(message: str | None, query: str) -> bool:
    """Человек искал получателя или назвал его: есть слово дела («найди», «заплати», «реквизиты»), форма собственности,
    кавычки, УНП целиком или имя с заглавной. Иначе «не нашёл контрагента» ему ни о чём не говорит."""
    said = message or ""
    low = said.lower().replace("ё", "е").replace("і", "и").replace("ў", "у")
    if re.search(r"(?<![а-я])перев[ео]\w*\s+(?:\S+\s+){0,2}?(?:текст|фраз|слов[оа]|предложени|письм|стих|на\s+[а-я]+ский)", low):
        return False  # «переведи текст на английский» — не перевод денег
    if not said.strip() or PAYEE_TALK_RE.search(low) or LEGAL_FORM_RE.search(said) or re.search(r"(?<!\d)\d{9}(?!\d)", said):
        return True
    words = re.findall(r"[А-ЯЁA-Z][а-яёa-z]{3,}", said)
    return any(not said.lstrip().startswith(w) for w in words) or (len(said.split()) <= 2 and bool(words) and not query.islower())


# слова дела, просьбы и приветствия: ни одно из них не имя. Падежи — без «-ов» и «-ев»: «Рублёв», «Банков» — фамилии
_NOUN_END = r"(?:[аяуюыиеоьй]|ом|ем|ой|ей|ам|ям|ами|ями|ах|ях)?"
NOBODY_RE = re.compile(
    r"(?:получател|контрагент|поставщик|пастаушчык|атрымальник|клиент|кліент|покупател|продавец|продавц|партнер|подрядчик|исполнител|заказчик|арендодател|фирм|компани|организаци|"
    r"магазин|кредит|счет|перевод|платеж|плацеж|деньг|денег|сумм|зарплат|налог|депозит|вклад|овердрафт|справк|выписк|документ|черновик|карт|рубл|бабк|банк|бот|помощник)" + _NOUN_END
    + r"|(?:здравствуй|слушай|смотри|скажи|подскажи|расскажи|покажи|помоги|заплати|оплати|переведи|отправь|повтори|оформи|выстави|выставь|отмени|закажи|подготовь|создай|добавь|найди|"
    r"проверь|пришли|скинь|кинь|дай|давай|напомни|поставь|настрой|сверь|выгрузи|сделай)(?:те)?"
    r"|(?:сделать|настроить|сверить|выгрузить|оформить|повторить|перевести|заплатить|оплатить|отправить|выставить|добавить|подготовить|узнать|отменить|заказать)"
    r"|хочу|хотел(?:а|и|ось)?|хотим|хачу|нужно|нужна|нужны|нужен|надо|трэба|треба|патрэбна|привет|приветствую|пожалуйста|голубчик|можете|можешь|сможете|можно|спасибо|"
    r"добр(?:ый|ая|ое|ого|ай)|дзень|день|дня|утро|раницы|вечер|я|мы|вы|он|она|они|мне|нам|вам|вас|нас|меня|ему|ей|им|это|этот|этому|тут|там|за|по|на|в|с|к|и|а|как|еще|также|потом|"
    r"теперь|сегодня|завтра|мой|моя|мои|мое|моему|моей|свой|своему|один|одному|другому|каждый|каждого|месяц|раз|что|кому|кто|какой|какая|какие|когда|сколько|да|нет|ну"
)
ROLE_OF_RE = re.compile(r"(?:поставщик|пастаушчык|продавц|продавец|исполнител|подрядчик|партн[её]р|клиент|покупател|фирм|компани|магазин)\w*\s+(?P<what>[а-яё]{4,}(?:\s+[а-яё]{4,})?)")


def nobody_named(message: str, query: str) -> bool:
    """Запрос — слово дела («Получатель», «Кредит») или товар после него («поставщику фурнитуры»), а не имя."""
    low = query.lower().replace("ё", "е").replace("і", "и").replace("ў", "у").strip(" .,!?«»\"")
    if not low or re.search(r"\d{9}", query):
        return False
    words = re.findall(r"[а-яa-z0-9]+", low)
    if words and all(NOBODY_RE.fullmatch(w) for w in words):
        return True
    said = message.lower().replace("ё", "е").replace("і", "и").replace("ў", "у")
    return any(low[:5] == m.group("what")[:5] and query.lower() not in re.findall(r"[«\"]([^»\"]+)", said) for m in ROLE_OF_RE.finditer(said))


async def find_counterparty(ctx: OpContext, args: FindCounterpartyInput) -> OpResult:
    result = OpResult(summary_key="answer")
    query = ctx.labeler.unmask_text(args.query).strip()
    guessed: str | None = None  # слово человека, понятое по похожему написанию, транслиту или роли
    role_word: str | None = None  # метка получателя, найденного по роли («аренда»)
    chosen = ctx.session.resolved.get("counterparty_id")
    if not chosen and REFERENCE_RE.fullmatch(query.lower()) and ctx.session.last_counterparty_id:
        # «оплати его», «а этому?» — код называет, что именно понял (docs/03, раздел 7)
        chosen = ctx.session.last_counterparty_id
        reference_phrase = query
    else:
        reference_phrase = None
    known = ctx.session.known.get(args.query.strip())
    if known is None:
        # метка уже раскрыта в название: точное совпадение с найденным кодом — это он, а не «похожие»
        known = next(((cp, ev) for cp, ev in ctx.session.known.values() if cp.name == query), None)
    if not chosen and ctx.session.reference is not None and query in (
        ctx.session.reference[1],
        ctx.session.reference[2],
    ):
        chosen = ctx.session.reference[0]  # «скинь этим ребятам»: получателя из прошлого ответа уже нашёл код
    if chosen:
        cp, ev = await ctx.gw.tracked("get_counterparty", chosen)
        matches = [CounterpartyMatch(counterparty=cp, score=1.0, matched_by="name")]
    elif known is not None:
        # уже найден кодом при обезличивании реплики — искать заново нечего; если нашли ходом раньше, платежи с тех пор могли
        # пройти, и «Платежей: 15» разошлось бы с «Операциями»: карточку читаем заново (круг проверяющих 3, С16)
        cp, ev = known
        if ev is None or all(e.event_id != ev for e in ctx.log.events()):
            cp, ev = await ctx.gw.tracked("get_counterparty", cp.id)
        matches = [CounterpartyMatch(counterparty=cp, score=1.0, matched_by="name")]
    else:
        matches, ev = await ctx.gw.tracked("search_counterparties", query)
        if not matches and is_latin(query):
            # транслит: «kovalevu» — это «ковалеву» (docs/13, раздел 2)
            matches, ev = await ctx.gw.tracked("search_counterparties", to_cyrillic(query))
            if matches:
                guessed = query
                query = to_cyrillic(query)
        matches = refine(pick(matches), query, ctx.session.message)
        if not matches:
            matches, odd_words = await look_up(ctx.gw, query, ctx.session.message)
            ev = ctx.gw.last_event_id
            if matches and odd_words is not None and guessed is None:
                guessed = odd_words
        alias = role_alias(query)
        if alias is not None and not any(strength(query, m) == 3 for m in matches):
            # «арендодателю», «за интернет»: роль — это метка, которую клиент дал получателю в банке, или слово
            # его названия («Связь-Онлайн»). Похожее начало слова («интернет» — «Интерьер») роль не перебивает.
            by_role, ev_role = await ctx.gw.tracked("search_counterparties", alias)
            by_role = [m for m in pick(by_role) if strength(alias, m) == 3]
            if by_role:
                guessed, role_word, matches, ev = query, alias, by_role, ev_role
        if not matches and not is_latin(query):
            # сокращение названия: «бухпрофи» — ООО «Бухгалтер-Профи» (класс К9 разбора корпуса 29.11)
            everyone, ev_all = await ctx.gw.tracked("search_counterparties", "", limit=100)
            short = [m for m in everyone if is_contraction(query, m.counterparty.name)]
            if short:
                guessed, ev = query, ev_all
                matches = [m.model_copy(update={"score": 0.9}) for m in short]
        if not matches and OWN_PLACE_RE.fullmatch(query.lower().strip()) and (own_role := role_alias(ctx.session.message or "")):
            # «интернет для мастерской, провайдеру 701»: модель искала «мастерскую», а получатель назван по роли
            by_role, ev_role = await ctx.gw.tracked("search_counterparties", own_role)
            by_role = [m for m in pick(by_role) if strength(own_role, m) == 3]
            if len(by_role) == 1:
                guessed, role_word, matches, ev = own_role, own_role, by_role, ev_role
        if len(matches) == 1 and " " in query.strip():
            # «строй древ» из распознавания речи: поиск банка находит одного, а рядом двойник — показываем и его
            from apps.agent.core import payees

            one, said = matches[0].counterparty, payees.spoken(query).replace(" ", "")
            if said == "".join(payees.core(one)):
                near = [c for c in await ctx.gw.directory() if c.id != one.id and "".join(payees.core(c)).startswith(said)]
                matches = matches + [CounterpartyMatch(counterparty=c, score=0.9, matched_by="name") for c in near]
        if len(matches) != 1:
            # модель передала не то слово («садик» вместо «Росток») или из похожих не выбрать: имя — в реплике
            named = await named_in_message(ctx)
            if named is not None and (not matches or any(m.counterparty.id == named.id for m in matches)):
                if not (len(matches) > 1 and _twin_names(named, [m.counterparty for m in matches])) or _exact(ctx, named):
                    matches = [CounterpartyMatch(counterparty=named, score=0.95, matched_by="name")]
                    ev = ctx.gw.last_event_id
    for m in matches:
        ctx.labeler.register_counterparty(m.counterparty.name, m.counterparty.unp, m.counterparty.iban)
    matches, odd_name = _shown(ctx, matches)

    if len(matches) == 1 and not chosen and _doubted(ctx, args.query, query, matches[0].counterparty):
        # «Кузнецову Алексею» при Савицком Алексее, «мастеру» при «Офис-Мастере»: получателя по одному общему слову код не
        # выбирает — спрашивает, его ли имели в виду (Р-09)
        return _ask_if_him(ctx, result, query, matches[0].counterparty)
    low = (ctx.session.message or "").lower().replace("ё", "е").replace("і", "и").replace("ў", "у").strip()
    if not matches and not chosen and known is None and asks_requisites(low) and ONLY_REQUISITES_RE.fullmatch(low):
        return await _ask_whom(ctx, result)  # «покажи реквизиты получателя»: чьи — не сказано
    verbal = re.match(r"(?:за|о|у|про)?(?:плат|отправ|скин|кин|аплат|заплац)\w*\s", query.lower()) or (
        # «переведи 100»: сумма есть — это платёж, спросить, кому; «переведи текст на английский» — нет
        re.match(r"(?:перев[ео]д|перевес|перавод|перавя|перавед|перавес)\w*\s", query.lower()) and re.search(r"\d", query)
    )
    verbal = verbal or BARE_PAY_RE.fullmatch(query.lower())  # «просто 100 переведи»: имени в этих словах нет
    if not matches and not chosen and known is None and len(query) >= 6 and (len(query.split()) > 4 or verbal):
        return await _ask_whom(ctx, result)  # «заплати за свет»: имени нет — спросить, кому
    if not matches and not chosen and known is None and nobody_named(ctx.session.message or "", query):
        return await _ask_whom(ctx, result)  # «поставщику фурнитуры», «получатель знакомый»: слово дела, а не имя
    if not matches and not chosen and known is None and 3 <= len(query) <= 5 and query.isalpha() and query.islower():
        return await _ask_whom(ctx, result)  # «такую же сумму за лак»: «лак» — предмет, а не имя
    if not matches and not chosen and known is None and len(query) >= 6:
        # опечатка или белорусское написание («Кавалёву»): ищем по началу слова — как написано и с «о» на месте
        # безударной «а» — и спрашиваем, а не выбираем сами
        head = query[:4]
        prefixes = [head, *(head[:i] + "о" + head[i + 1 :] for i, ch in enumerate(head) if ch in "аА" and i > 0)]
        found: dict[str, CounterpartyMatch] = {}
        for prefix in dict.fromkeys(prefixes):
            for m in pick(await ctx.gw.search_counterparties(prefix)):
                found.setdefault(m.counterparty.id, m)
        # слово в скобках — пояснение банка, а не имя: «картриджи» — не «Кравченко О. Н. (личная карта)»
        guesses = [m for m in found.values() if not _only_in_brackets(head, m.counterparty.name)]
        if not guesses:
            # «тсхноинструмент»: опечатка в самом начале — имя узнаётся по всему справочнику клиента
            guesses = [CounterpartyMatch(counterparty=cp, score=0.8, matched_by="name") for cp in await typo_in(ctx, query)]
        close = [m for m in guesses if strength(query, m) >= 2]
        if close:
            # опечатка («кавалеву» — Ковалёв): сначала близкие по написанию; платёж сам не готовится — вопрос
            # «вы имели в виду…» (docs/13, раздел 6: защиты не ослабляются ради удобства)
            guesses = close
        if guesses:
            for m in guesses:
                ctx.labeler.register_counterparty(m.counterparty.name, m.counterparty.unp, m.counterparty.iban)
            guesses, _ = _shown(ctx, guesses)
            options = [option_for(m.counterparty, i + 1) for i, m in enumerate(guesses)]
            options.append(Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"}))
            result.status = "clarification"
            result.brief = texts.t("operations.find_counterparty.brief_none", query=query)
            question = (
                texts.t("clarify.counterparty.question_typo", words=query, counterparty=guesses[0].counterparty.name)
                if len(guesses) == 1
                else _which(ctx)[0]
            )
            result.clarification = Clarification(
                topic="counterparty",
                question=question,
                reason=_which(ctx)[1],
                options=options,
                operation="find_counterparty",
            )
            result.data_for_model = {"matches": [], "query": query, "suggestions": len(guesses)}
            return result
    if not matches and not asked_for_payee(ctx.session.message, args.query):
        # «кот», «прочее это что»: человек получателя не искал и не называл — не «не нашёл контрагента», а вопрос
        said = re.sub(r"\s+", " ", ctx.session.message or "").strip()
        question = texts.t("plain.not_payee", words=said if len(said) <= 60 else said[:57] + "…")
        for number in re.findall(r"\d[\d\s.,]*\d|\d", said[:60]):
            ctx.facts.text(texts.t("plain.number_label"), number, step=ctx.step_id, event=None, source="user")
        result.status = "clarification"
        result.brief = question
        result.clarification = Clarification(topic="other", question=question, reason=texts.t("plain.not_payee_why"),
                                             options=[], operation="")  # fmt: skip
        result.data_for_model = {"matches": [], "asked": False}
        return result
    if not matches:
        info = explain_bank_error(
            BankError(BankErrorCode.NOT_FOUND, details={"entity": "counterparty"}),
            values={"query": query, "place": texts.t("search_places.counterparties")},
        )
        return OpResult(
            status="error", error=info, brief=texts.t("operations.find_counterparty.brief_none", query=query)
        )

    if len(matches) > 1:
        options = [option_for(m.counterparty, i + 1) for i, m in enumerate(matches)]
        options.append(Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"}))
        result.status = "clarification"
        result.brief = texts.t("operations.find_counterparty.brief_many", count=len(matches))
        ctx.facts.count(texts.label("similar_counterparties"), len(matches), step=ctx.step_id, event=ev)
        result.clarification = Clarification(
            topic="counterparty",
            question=_which(ctx)[0],
            reason=_which(ctx)[1],
            options=options,
            operation="find_counterparty",
        )
        result.data_for_model = {"matches": [counterparty_row(m.counterparty) for m in matches], "ambiguous": True}
        return result

    cp = matches[0].counterparty
    if guessed is not None:
        ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
        # метка клиента («аренда») объясняет выбор; роль, найденная по названию («Связь-Онлайн»), — просто догадка
        key = "assumptions.payee_role" if role_word and matches[0].matched_by == "alias" else "assumptions.payee_guess"
        result.assumptions.append(
            Assumption(kind="other", text=texts.t(key, words=guessed, counterparty=cp.name, alias=role_word or ""))
        )
    if odd_name:
        result.checks.append(
            Check(code="suspicious_content", result="warning", source="policy",
                  text=texts.t("checks.suspicious_content.warning"))
        )  # fmt: skip
    if reference_phrase:
        result.assumptions.append(
            Assumption(kind="reference", text=texts.t("assumptions.reference", phrase=reference_phrase, object=cp.name))
        )
    ctx.session.last_counterparty_id = cp.id
    result.shown = [Shown("counterparty", id=cp.id, title=cp.name, counterparty_id=cp.id, counterparty_name=cp.name,
                          main=True)]  # fmt: skip
    name_fact = ctx.facts.text(texts.label("counterparty"), cp.name, step=ctx.step_id, event=ev)
    result.fact_ids.append(name_fact.id)
    if cp.unp:
        result.fact_ids.append(ctx.facts.text(texts.label("unp"), cp.unp, step=ctx.step_id, event=ev).id)
    result.fact_ids.append(ctx.facts.text(texts.label("payee_iban"), cp.iban, step=ctx.step_id, event=ev).id)
    result.brief = texts.t("operations.find_counterparty.brief", counterparty=cp.name)
    result.summary_lines = [result.brief]
    if asks_requisites(ctx.session.message or ""):
        # «скинь реквизиты ЛакКраски»: ответ — сами реквизиты, строкой, которую можно скопировать
        result.summary_lines = [
            texts.t("step_results.counterparty_requisites", counterparty=cp.name, unp=cp.unp or "—", iban=cp.iban or "—"),
            *([texts.t("step_results.counterparty_bank", bank=cp.bank_name)] if cp.bank_name else []),
        ]
        result.keep_template = True
    if cp.payments_count and cp.last_payment_at:
        ctx.facts.count(texts.label("payments_count"), cp.payments_count, step=ctx.step_id, event=ev)
        ctx.facts.date(texts.label("last_payment"), cp.last_payment_at, step=ctx.step_id, event=ev)
        result.summary_lines.append(
            texts.t("step_results.counterparty_history", count=cp.payments_count, date=format_date(cp.last_payment_at))
        )
    else:
        result.summary_lines.append(texts.t("step_results.counterparty_new"))
    result.data_for_model = {"matches": [counterparty_row(cp)]}
    return result


OPERATION = Operation(
    name="find_counterparty",
    catalog_no=6,
    risk=RiskClass.READ,
    input_model=FindCounterpartyInput,
    handler=find_counterparty,
    description_for_model=(
        "Найти контрагента в справочнике банка по названию, метке, УНП или счёту и показать реквизиты. "
        "Перед платежом всегда сначала найди получателя этой операцией."
    ),
    section="counterparties",
    example="Покажи реквизиты Белмебельторга",
)
