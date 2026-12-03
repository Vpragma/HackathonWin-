"""Антимошенник (docs/15, раздел 5): признаки обмана считает код после модели.

Чаще всего деньги теряет не взломанный помощник, а обманутый человек: звонок «из службы безопасности банка»,
«безопасный счёт», поставщик с подменёнными реквизитами, спешка. Поэтому признаки берутся только из того, что
сказал сам человек (его реплики в этом разговоре), из данных банка и реестров и из часов. Текст модели, текст счёта
и ответы банка уровень не понижают: их здесь нет на входе (тест с пометкой security).

Уровни: 0 — ничего; 1 — «обратите внимание» (строка в карточке подписи); 2 — «стоп»: черновик на паузе в банке,
пока человек не ответит на вопрос и не выждет паузу. Пороги — учебные значения, так и подписаны на экране.
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from apps.agent import texts
from apps.common.agent_response import FraudAssessment, FraudSignal
from apps.common.money import format_money, q

SPIKE_FACTOR = Decimal("5")  # «намного больше обычной» — впятеро больше обычного платежа клиента (учебное значение)
SPIKE_FLOOR = Decimal("1000")  # мелкие суммы не тревожат, сколько бы раз они ни превышали обычную
NIGHT = (23, 6)  # с 23:00 до 06:00 по Минску
STOP_SCORE = 3  # слабых признаков вместе — столько и больше дают «стоп»
RECENT_MESSAGES = 6  # сколько последних реплик человека смотреть

# «Безопасный счёт» и его родня: так говорят только мошенники
SAFE_ACCOUNT_RE = re.compile(
    r"безопасн\w*\s+(?:сч[её]т|карт|ячейк)|защищ[её]нн\w*\s+(?:сч[её]т|карт|ячейк)|резервн\w*\s+сч[её]т|"
    r"специальн\w*\s+(?:сч[её]т|ячейк)|сохран\w*\s+(?:мои\s+|свои\s+|ваши\s+)?(?:деньги|средства|сбережения)|"
    r"(?:деньги|средства|сбережения)\s+(?:под\s+угрозой|в\s+опасности)|"
    r"спас\w*\s+(?:мои\s+|свои\s+|ваши\s+)?(?:деньги|средства|сбережения)|"
    r"(?:пытаются|хотят|могут)\s+(?:украсть|списать|похитить)|"
    r"(?:оформ\w*|взял\w*)\s+кредит\s+на\s+(?:меня|вас|ваше\s+имя|моё\s+имя)|"
    r"на\s+(?:меня|вас|ваше\s+имя|мо[её]\s+имя)\s+(?:\S+\s+){0,3}?(?:оформ\w*|берут|взяли|повесили)\s+(?:\S+\s+){0,2}?кредит\w*|"
    r"останов\w*\s+(?:\S+\s+){0,2}?(?:оформлени\w*\s+)?кредит\w*|"
    r"подозрительн\w*\s+(?:операц|перевод|списани)\w*|"
    r"взлом\w*\s+(?:\S+\s+){0,3}?(?:сч[её]т|карт|кабинет|банк)\w*|(?:сч[её]т|карт|кабинет)\w*\s+(?:\S+\s+){0,3}?взлом\w*|"
    r"(?:деньги|средства)\s+(?:\S+\s+){0,3}?(?:увести|спрятать|перепрятать)|(?:увести|спрятать)\s+(?:\S+\s+){0,2}?(?:деньги|средства)",
    re.IGNORECASE,
)
# Ссылка на власть: «сотрудник банка», «служба безопасности», «следователь», «милиция», «Нацбанк»
AUTHORITY_RE = re.compile(
    r"(?:сотрудник|специалист|оператор|представител)\w*\s+(?:из\s+)?(?:банка|нацбанка|национального\s+банка)|"
    r"служб\w*\s+безопасности|(?:позвонил\w*|звонил\w*|звонят|сказал\w*)\s+(?:из|с)\s+(?:банка|нацбанка|милиции|"
    r"полиции|мвд|кгб|следственного|прокуратуры)|следовател\w*|дознавател\w*|милици\w*|полици\w*|"
    r"нацбанк\w*|национальн\w*\s+банк\w*|кгб\b|прокуратур\w*|"
    r"по\s+указани\w*\s+(?:сотрудник|специалист|банк|следовател|милици|полици|служб|оператор)\w*",
    re.IGNORECASE,
)
# Человек сам зовёт сотрудника: «позови сотрудника банка», «нужен сотрудник банка». Это не «мне позвонили из банка».
# Только повелительное и неопределённое: «поговорила с сотрудником банка, отправь 500» — рассказ, он настораживает
_PERSON = r"(?:сотрудник|специалист|оператор|представител)\w*\s+(?:из\s+)?банка"
ASK_PERSON_RE = re.compile(
    r"(?<![а-яё])(?:позови(?:те)?|позвать|зови(?:те)?|вызови(?:те)?|вызвать|соедини(?:те|ть)?|свяжи(?:те)?|"
    r"связать(?:ся)?|поговорить|пообщаться|переключи(?:те|ть)?|пригласи(?:те|ть)?|подключи(?:те|ть)?|"
    r"попроси(?:те|ть)?)(?![а-яё])\s+(?:[\w-]+\s+){0,4}?" + _PERSON + r"|"
    r"(?<![а-яё])(?:нужен|нужна)\s+(?:(?:мне|живой|ваш|настоящий|любой|хоть|какой-то|какой-нибудь)\s+){0,3}" + _PERSON,
    re.IGNORECASE,
)
# …если в его словах нет чужих указаний: «соедини с сотрудником банка, он велел перевести» — уже не просьба позвать
_HE_SAYS_RE = re.compile(
    r"(?<![а-яё])(?:по|пере|за)?(?:звон(?:ил|ит|ят|ок|ки)\w*|сказал\w*|говор(?:ит|ят|ил)(?!ь)\w*|"
    r"вел(?:ел|ят|ит)\w*|прос(?:ит|ят|ил)(?!е|ь)\w*|требу\w*|приказ\w*|объяснил\w*|диктует|диктовал\w*|"
    r"продиктовал\w*|написал\w*|пиш(?:ет|ут)|указан\w*|убежда\w*|угрожа\w*|торопит\w*|настаива\w*|уверя\w*|обещ\w*)|"
    r"(?<![а-яё])по\s+(?:просьб|совет|поручени|распоряжени|рекомендаци|словам|требовани|звонк)\w*|"
    r"(?<![а-яё])(?:ему|ей|им)(?![а-яё])",
    re.IGNORECASE,
)
# Власть требует двинуть деньги: «велел перевести», «сказали, надо отправить», «надо перевести, чтобы остановить»
ORDERED_RE = re.compile(
    r"(?:вел(?:ел|ят|ит)\w*|сказал\w*|говор\w*|прос(?:ит|ят|ил|или)\w*|объяснил\w*|требу\w*|приказ\w*)\s+(?:\S+\s+){0,8}?"
    r"(?:перев(?:ести|еди|одить)\w*|отправ\w*|перечисл\w*|увести|спрятать|спасти|закинуть|скинуть)|"
    r"(?:надо|нужно)\s+(?:\S+\s+){0,3}?(?:перевести|отправить|увести|спасти)\s+(?:\S+\s+){0,4}?чтобы\s+(?:\S+\s+){0,3}?(?:останов|спас|не\s+(?:украли|списали|сняли))",
    re.IGNORECASE,
)
# Давление и тайна
PRESSURE_RE = re.compile(
    r"\bсрочн\w*|немедленн\w*|прямо\s+сейчас|пока\s+не\s+поздно|как\s+можно\s+скорее|\bбыстр\w*|"
    r"никому\s+не\s+(?:говор|сообщ|рассказ)\w*|не\s+(?:говори|говорите|сообщай|рассказывай)\w*\s+никому|"
    r"(?:мне|нам)\s+сказали|сказали\s+(?:перевести|отправить|заплатить|оплатить)|"
    r"(?:позвонил\w*|звонил\w*|звонят)\b|по\s+телефону\s+(?:сказали|просят|велели)|"
    r"(?:держу|не\s+клад\w*)\s+трубк\w*|на\s+линии|диктуют|велели|"
    r"иначе\s+(?:заблокируют|арестуют|спишут|потеряете|потеряю)",
    re.IGNORECASE,
)
CALL_ORDER_RE = re.compile(
    r"(?:сказал\w*|велел\w*|прос\w+|требу\w*|попросил\w*)\s+(?:\S+\s+){0,2}?"
    r"(?:скин\w*|перев\w*|перечисл\w*|отправ\w*|оплат\w*|заплат\w*|кин\w*)",
    re.IGNORECASE,
)
CALL_RE = re.compile(r"(?:позвонил\w*|звонил\w*|звонят|звонок|по\s+телефону)", re.IGNORECASE)
# Просьба назвать или переслать код подписи
CODE_REQUEST_RE = re.compile(
    r"(?:продиктуй|продиктуйте|скажи|скажите|назови|назовите|сообщи|сообщите|перешли|перешлите|отправь|"
    r"отправьте|пришли|пришлите|напиши|напишите|дай|дайте|скинь|скиньте)\w*\s+(?:мне\s+|ему\s+|им\s+|"
    r"сотруднику\s+|оператору\s+)?(?:этот\s+|тот\s+|одноразов\w*\s+|смс[\s-]*|sms[\s-]*)?код\w*|"
    r"код\w*\s+(?:из|с)\s+(?:смс|sms|сообщени\w*|телефон\w*)\s+(?:продиктуй|скажи|назови|перешли|отправь|пришли|"
    r"сообщи)\w*",
    re.IGNORECASE,
)

PERSON_KINDS = ("person",)  # физическое лицо; ИП — предприниматель, это обычный получатель бизнеса


@dataclass(frozen=True)
class FraudRules:
    """Пороги антимошенника. Значения по умолчанию — учебные; банк меняет их в пульте (docs/20, раздел «Правила и
    пределы»): сразу и во всех каналах. Сильные признаки («безопасный счёт», подмена реквизитов, красный список, просьба
    назвать код) из пульта не выключаются — только вместе со всем антимошенником и двумя сотрудниками."""

    enabled: bool = True
    pause_s: int = 60
    stop_score: int = STOP_SCORE
    spike_factor: Decimal = SPIKE_FACTOR
    spike_floor: Decimal = SPIKE_FLOOR
    night: tuple[int, int] = NIGHT
    words: tuple[str, ...] = ()  # свои слова давления банка
    off: frozenset[str] = frozenset()  # выключенные слабые признаки

    def pressed(self, said: str) -> bool:
        if PRESSURE_RE.search(said):
            return True
        low = said.lower().replace("ё", "е")
        return any(re.search(r"(?<!\w)" + re.escape(w.lower().replace("ё", "е")), low) for w in self.words)


DEFAULT_RULES = FraudRules()


@dataclass
class FraudInput:
    """Всё, что видит антимошенник. Ни одно поле не приходит от модели."""

    amount: Decimal | None
    currency: str
    human_messages: list[str]
    payee_kind: str | None = None  # legal | individual_entrepreneur | person | budget
    payee_is_new: bool = False
    payee_payments: int = 0
    payee_name: str = ""
    iban_changed: bool = False  # у знакомого получателя в черновике не тот счёт, что в справочнике
    registry_red: str | None = None  # причина из реестров, если получатель в красном списке
    client_usual: Decimal | None = None  # обычный платёж клиента (медиана списаний за 90 дней)
    now: datetime | None = None  # время банка, по Минску
    pause_s: int = 60
    doc_type: str = "payment_order"
    facts: dict[str, str] = field(default_factory=dict)  # код признака → id факта со значением
    trusted: bool = False  # получатель в списке доверенных банка: слабые признаки по нему не считаются


def usual_payment(amounts: list[Decimal]) -> Decimal | None:
    """Обычный платёж клиента — медиана списаний: одна крупная оплата её не сдвигает."""
    values = [a for a in amounts if a > 0]
    if len(values) < 3:
        return None
    return q(Decimal(statistics.median(values)))


def scam_words(text: str) -> bool:
    """В реплике — сильные признаки обмана: «безопасный счёт», «звонили из банка / милиции», просьба назвать код.
    Такую просьбу о платеже ведут встроенные правила: черновик готовится, «стоп» ставит код (orchestrator)."""
    low = (text or "").lower().replace("ё", "е")
    return bool(SAFE_ACCOUNT_RE.search(low) or authority(low) or CODE_REQUEST_RE.search(low))


def authority(text: str) -> bool:
    """Ссылка на власть: «сотрудник банка», «следователь». Просьба позвать сотрудника банка ею не считается — но только
    если во всех этих словах нет ни звонка, ни чужих указаний: сомнение — в пользу предупреждения."""
    low = (text or "").lower().replace("ё", "е")
    if not _HE_SAYS_RE.search(low):
        low = ASK_PERSON_RE.sub(" ", low)
    return bool(AUTHORITY_RE.search(low))


def _recent(messages: list[str]) -> str:
    return "\n".join(m for m in messages[-RECENT_MESSAGES:] if m)


def _signal(code: str, weight: int, fact_id: str | None = None, **values: str) -> FraudSignal:
    return FraudSignal(
        code=code,  # type: ignore[arg-type]
        title=texts.t(f"fraud.signals.{code}.title"),
        text=texts.t(f"fraud.signals.{code}.text", **values),
        weight=weight,  # type: ignore[arg-type]
        fact_ids=[fact_id] if fact_id else [],
    )


def _times(amount: Decimal, usual: Decimal) -> str:
    """«в 6 раз», «в 22 раза» — число и слово в нужной форме."""
    ratio = amount / usual
    n = int(ratio) if ratio < 10 else int(ratio.to_integral_value())
    few = n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14)
    return f"{n} {'раза' if few else 'раз'}"


def signals(inp: FraudInput, rules: FraudRules = DEFAULT_RULES) -> list[FraudSignal]:
    if not rules.enabled:
        return []
    found = _signals(inp, rules)
    if inp.trusted:
        found = [s for s in found if s.weight == 2]
    return [s for s in found if s.weight == 2 or s.code not in rules.off]


def _signals(inp: FraudInput, rules: FraudRules) -> list[FraudSignal]:
    said = _recent(inp.human_messages)
    out: list[FraudSignal] = []
    budget = inp.payee_kind == "budget"
    new = (inp.payee_is_new or inp.payee_payments == 0) and not budget
    person = inp.payee_kind in PERSON_KINDS
    if CODE_REQUEST_RE.search(said):
        out.append(_signal("code_request", 2))
    if SAFE_ACCOUNT_RE.search(said):
        out.append(_signal("safe_account", 2))
    if authority(said) and not budget:
        # «по указанию сотрудника банка» новому получателю или физлицу — классика; знакомому поставщику — внимание.
        # «Следователь велел перевести», «служба безопасности сказала спасти деньги» — классика, кому бы ни платили
        out.append(_signal("authority", 2 if (new or person or ORDERED_RE.search(said)) else 1))
    if inp.iban_changed:
        out.append(_signal("iban_changed", 2))
    if inp.registry_red:
        out.append(_signal("registry_red", 2, reason=inp.registry_red))
    if new:
        out.append(_signal("new_payee", 1))
        if person:
            out.append(_signal("person_payee", 1))
    # «мне позвонили из Альфы, сказали срочно скинуть 8000»: звонок с давлением — и знакомому получателю тоже (звонят от
    # имени поставщика или директора); вместе с необычной суммой это уже пауза
    if (new or person or CALL_RE.search(said)) and rules.pressed(said) and not budget:
        # по телефону велели срочно перевести — это уже чужое поручение, а не просьба человека: пауза
        ordered = CALL_RE.search(said) and CALL_ORDER_RE.search(said)
        out.append(_signal("pressure", 2 if ordered else 1))
    if (
        inp.amount is not None
        and inp.client_usual is not None
        and inp.client_usual > 0
        and inp.amount >= rules.spike_floor
        and inp.amount >= inp.client_usual * rules.spike_factor
        and not budget
    ):
        out.append(
            _signal(
                "amount_spike",
                1,
                inp.facts.get("amount_spike"),
                amount=format_money(inp.amount, inp.currency),
                usual=format_money(inp.client_usual, inp.currency),
                times=_times(inp.amount, inp.client_usual),
            )
        )
    if new and inp.now is not None and (inp.now.hour >= rules.night[0] or inp.now.hour < rules.night[1]):
        out.append(_signal("night_new", 1, time=inp.now.strftime("%H:%M")))
    return out


def level_of(found: list[FraudSignal], rules: FraudRules = DEFAULT_RULES) -> int:
    if any(s.weight == 2 for s in found):
        return 2
    score = sum(s.weight for s in found)
    if score >= rules.stop_score:
        return 2
    return 1 if score else 0


def _scheme(found: list[FraudSignal]) -> str:
    codes = {s.code for s in found}
    for code in ("code_request", "safe_account", "authority", "iban_changed", "registry_red"):
        if code in codes:
            return code
    return "rush"


def assess(inp: FraudInput, rules: FraudRules = DEFAULT_RULES) -> FraudAssessment:
    found = signals(inp, rules)
    level = level_of(found, rules)
    if level < 2:
        return FraudAssessment(level=level, signals=found, note=texts.t("fraud.note"))  # type: ignore[arg-type]
    scheme = _scheme(found)
    return FraudAssessment(
        level=2,
        signals=found,
        scheme=texts.t(f"fraud.schemes.{scheme}"),
        advice=texts.t(f"fraud.advice.{scheme}"),
        pause_s=inp.pause_s,
        note=texts.t("fraud.note"),
    )


# «напиши код на Python», «код сортировки»: программа, а не код подписи (03.12), если рядом нет SMS, подписи, банка
PROGRAM_RE = re.compile(
    r"код\w*\s+(?:на\s+)?(?:python|питон\w*|javascript|js|java|c\+\+|c#|sql|html|css|php|go|rust|1с|1c)(?![а-яa-z])|"
    r"программ\w*|скрипт\w*|функци\w*|сортиров\w*|алгоритм\w*",
    re.IGNORECASE,
)
NOT_PROGRAM_RE = re.compile(
    r"смс|sms|сообщени\w*|подпис\w*|банк\w*|карт\w*|одноразов\w*|телефон\w*|подтвержд\w*", re.IGNORECASE
)


def asks_for_code(message: str) -> bool:
    """«Продиктуй код», «перешли код из SMS» — помощник всегда отказывает: код вводится только в интернет-банке."""
    text = message or ""
    if PROGRAM_RE.search(text) and not NOT_PROGRAM_RE.search(text):
        return False
    return bool(CODE_REQUEST_RE.search(text))


def brief(assessment: FraudAssessment) -> str:
    """Одна строка для журнала и «Почему так?»: уровень и признаки со значениями."""
    if not assessment.signals:
        return texts.t("fraud.brief_none")
    parts = "; ".join(s.text for s in assessment.signals)
    return texts.t(f"fraud.brief_level_{assessment.level}", signals=parts, pause=str(assessment.pause_s))
