"""Банк из ТЗ: фразы семи операций понятны коду целиком (work/tz/TZ-ANALYSIS.md, разделы 5 и 7).

Внешней модели у этого банка нет (контур закрыт, `apps/agent/llm/contour.py`), поэтому просьбы приёмки разбирает
код: какая операция нужна и с какими аргументами. Операцию он вызывает сам — так же, как это делает модель: через
реестр, с шагами, фактами и журналом. Чего код не понял, идёт обычным путём.

Здесь же ответ на «почему ты так решил?»: три блока всегда в одном порядке — что получил из банка, что из этого
вывел, что предположил и чего не знает. После сбоя — что не смог и почему, после вопроса — почему спросил.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.core import bank_caps, dialog, intent, offtopic, payees, tz_more, tz_open, tz_talk
from apps.agent.llm.base import ToolCall
from apps.agent.tools.context import Clarification
from apps.agent.tools.tz.pay import LATER_RES, repeat_delta
from apps.common.agent_response import AgentResponse, Option
from apps.common.bank import EDITABLE_STATUSES, BankError, DocStatus
from apps.common.money import format_money

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

BANK = "tz"
A = r"(?<![а-я])"
Z = r"(?![а-я])"
WHY_RE = re.compile(
    A + r"(?:почему\s+(?:ты\s+)?(?:так|именно)|почему\s+(?:он|она|это|такой|такая|столько|не\s+хватит|хватит|спросил|спрашиваешь|отказал)|"
    r"объясни\w*\s+(?:сво[еи]\s+)?(?:решение|ответ|расч[её]т|выбор)|поясни\w*|обоснуй\w*|"
    r"как\s+(?:ты\s+)?(?:это\s+)?(?:посчитал|решил|понял|получил|нашел|определил)|"
    r"откуда\s+(?:ты\s+)?(?:эт\w+\s+)?(?:взял|знаешь|цифр\w*|числ\w*|данны\w*|сумм\w*)|на\s+основании\s+чего|из\s+чего\s+(?:это\s+)?следует)"
)
MONEY_RE = re.compile(
    A + r"(?:сколько\s+(?:у\s+меня\s+|сейчас\s+|всего\s+)*(?:денег|средств|на\s+сч[её]т\w*)|остат(?:ок|ки|ка)|баланс\w*|что\s+на\s+сч[её]т\w*|какие\s+у\s+меня\s+счета|что\s+(?:там\s+)?по\s+деньгам|деньги\s+(?:на\s+сч[её]т\w*\s+)?есть|есть\s+(?:ли\s+)?деньги)"
)
FORECAST_RE = re.compile(A + r"(?:с[ао]?колько\s+(?:я\s+|мне\s+|нам\s+)?(?:ещё\s+|еще\s+)?(?:заплачу|заплати(?=\s+(?:в|за|до|на)\s)|заплатим|потрач(?:у|ку|им)(?![а-я])|израсходую|придётся\s+(?:за)?платить|придется\s+(?:за)?платить|предстоит\s+(?:за)?платить|нужно\s+(?:будет\s+)?(?:за)?платить|надо\s+(?:будет\s+)?(?:за)?платить|уйд[её]т\s+(?:до\s+конца|в\s+этом))|хват(?:ит|ает)\s+ли|хватит\s+(?:мне\s+)?денег|останется\s+ли|сколько\s+останется|уйду\s+(?:ли\s+)?в\s+минус|прогноз\w*|хватит(?![а-я])|смогу\s+ли\s+(?:я\s+)?(?:\S+\s+){0,2}?(?:сделать|заплатить|перевести|оплатить|позволить)|могу\s+ли\s+(?:я\s+)?(?:себе\s+)?позволить)")
# «смогу ли я сделать два перевода по 30 000», «могу ли я себе позволить перевод на 600» — тот же вопрос «хватит ли» (№ 067, 069)
TIMES_EACH_RE = re.compile(A + r"(?P<n>\d{1,2}|два|две|три|четыре|пять)\s+(?:плат[её]ж\w*|перевод\w*|оплат\w*|раз\w*)\s+по\s+(?P<x>\d[\d\s]*(?:[.,]\d{1,2})?)")
# «сделай черновик по образцу последней оплаченной Бете платёжки» — тот же повтор (№ 050)
REPEAT_RE = re.compile(A + r"(?:повтор\w*|продублир\w*|по\s+образц\w*|то\s+же\s+самое|как\s+в\s+прошлый\s+раз|так(?:ой|ую)\s+же|так\s+же|еще\s+раз|снова|опять|как\s+обычно|как\s+всегда)")
FIND_RE = re.compile(A + r"(?:найди|найти|покажи|показать|выведи|посмотри|какой|какие|когда|был[аи]?\s+ли|есть\s+ли|ищи|поиск|история|список)" + Z)
PAYMENT_RE = re.compile(A + r"(?:плат[её]ж\w*|оплат\w*|перевод\w*|операци\w*|списани\w*|платил\w*)")
PAID_RE = re.compile(
    A + r"(?:сколько\s+(?:я\s+|мы\s+)?(?:всего\s+)?(?:за|у|вы|пере|от|о)?плати(?:л|ла|ли)|сколько\s+(?:\S+\s+){0,3}?(?:заплатил|перев[её]л|перечислил|отправил|ушло)\w*|сумм[ау]\s+(?:\S+\s+){1,3}?за\s+|сколько\s+(?:я\s+|мы\s+)?(?:всего\s+)?(?:ушло|перечисл\w+|перев[её]л\w*|отправ\w+)|на\s+какую\s+сумму)"
)
PAY_RE = re.compile(A + r"(?:(?:за|о|у)?плати(?:те|ть)?|переведи(?:те)?|перевести|перечисли(?:те)?|перечислить|отправь(?:те)?|отправить|кинь|скинь|закинь|перекинь|кинуть|скинуть|закинуть|перекинуть)" + Z)
# «создай платёжку», «подготовь платёж», «сделай оплату» — тоже просьба заплатить
# «готовлю платёжку Альфе», «нужен перевод Бете»: от первого лица и «нужен» — та же просьба (GigaChat и правила, № 123)
CREATE_RE = re.compile(A + r"(?:созда\w+|подготов\w+|сделай\w*|сформир\w+|оформ\w+|выстав\w+|готовл\w+|готовим)\s+(?:\S+\s+){0,2}?(?:плат[её]ж\w*|оплат\w+|перевод\w*)"
                       r"|" + A + r"нуж(?:ен|на|но)\s+(?:нов\w+\s+|ещ[её]\s+(?:один|одна|одно)\s+)?(?:плат[её]ж|платежк[ау]|перевод|оплата)(?![а-яё])")
# слово, после которого человек называет получателя: «платежи омеге», «заплати омеге», «повтори омеге»
BEFORE_NAME_RE = re.compile(r"плат[её]ж\w*|оплат\w*|(?:за|о)?плати\w*|повтор\w*|перевед\w*|перев[её]л\w*|переводил\w*|перечисл\w*|отправ\w*|ушло|операци\w*|продублир\w*|рассчита\w*|закин\w*|кинь|скинь|перекин\w*")
AFTER_PREP_RE = re.compile(r"(?<![а-яё])(?:для|с|со)\s+([а-яё][а-яё-]{2,})")
REGULAR_RE = re.compile(A + r"(?:регулярн\w*|постоянн\w*|ежемесячн\w*|обязательн\w*)")
PURPOSE_RE = re.compile(r"(?<![а-яё])(за\s+[а-яё].{2,120})$")
LEGAL_FORMS = frozenset("ооо оао зао одо ип уп чуп чтуп куп руп ао пао".split())
WHOM_RE = re.compile(A + r"кому" + Z)
LAST_RE = re.compile(A + r"(?:последн\w+|крайн\w+|свеж\w+)")
EVERY_RE = re.compile(A + r"(?:мои|все|всю|любые|вообще)" + Z)
GENERIC_RE = re.compile(A + r"(?:поставщик\w*|контрагент\w*|партн[её]р\w*|подрядчик\w*|получател\w*|кому-нибудь|кому-то)")
# о документе по номеру или о его судьбе — это общий путь (статус, отмена, печать), а не поиск платежей контрагенту
ABOUT_DOC_RE = re.compile(A + r"(?:статус\w*|состояни\w*|исполн\w*|прош[её]л\w*|дош[её]л\w*|уш[её]л\w*|отмен\w*|удал\w*|распечат\w*|измени\w*|исправ\w*)|№\s*\d|\d{7,}")
# судьба платежа: «где мой платёж?», «дошли ли деньги Альфе?», «почему платёж не прошёл?», «что с документом № …»
TRACK_RE = re.compile(
    A + r"(?:(?:как|что)\s+(?:там\s+)?(?:с\s+)?(?:мо\w+\s+)(?:плат[её]ж\w*|перевод\w*)|^статус\s+(?:плат[её]ж\w*|перевод\w*)|где\s+(?:сейчас\s+)?(?:мо[йяи]\s+)?(?:плат[её]ж\w*|деньги|оплат\w*|перевод\w*|документ\w*)|дош(?:ли|[её]л|ла)\s+ли|"
    r"(?:плат[её]ж\w*|оплат\w*|деньги|перевод\w*|документ\w*)\s+(?:\S+\s+){0,3}?(?:не\s+)?(?:дош|прош|уш|завис|потерял|исполн|застрял)\w*|"
    r"почему\s+(?:\S+\s+){0,3}?не\s+(?:прош|дош|уш|исполн)\w*|что\s+с\s+(?:мо\w+\s+)?(?:плат[её]ж\w*|документ\w*|оплат\w*)|"
    r"статус\w*\s+(?:у\s+|по\s+)?(?:\S+\s+)?(?:плат[её]ж\w*|документ\w*|операци\w*|перевод\w*|№|\d)|на\s+каком\s+этапе|почему\s+(?:плат[её]ж\w*|документ\w*)\s+(?:\S+\s+){0,3}?(?:отклон|приостанов|не\s+исполн)\w*|"
    # «почему банк отклонил платёж Ипсилону», «что на подписи и что висит в обработке», «какие документы ждут подписи» (К1, К5)
    r"почему\s+(?:\S+\s+){0,3}?(?:отклон|приостанов|вернул|отказал|заблокир|задерж)\w*|(?:отклон[её]нн|приостановленн|отказанн)\w*\s+(?:\S+\s+){0,2}?(?:плат|документ|перевод)\w*|"
    r"на\s+подпис\w*|ждут?\s+(?:\S+\s+)?подпис\w*|(?:вис\w*|наход\w*|лежит|лежат|застрял\w*)\s+(?:\S+\s+)?в\s+(?:обработк|работ)\w*|в\s+обработк\w*|"
    r"неподписанн\w*|что\s+(?:\S+\s+){0,2}?в\s+работе)"
)
# --- запись документа (B): черновик словом «черновик», сумма ноль, валюта без пересчёта, три знака, две суммы на выбор
DRAFT_ASK_RE = re.compile(A + r"(?:(?:созда\w+|подготов\w+|сделай\w*|сформир\w+|оформ\w+|заведи\w*|составь\w*|готовл\w+)\s+(?:\S+\s+){0,2}?черновик\w*|в\s+черновик\w*\s+(?:для|на)\s)|нуж(?:ен|на|но)\s+(?:нов\w+\s+)?черновик(?![а-яё])")
ZERO_RE = re.compile(r"(?<![\d.,])0(?:[.,]0{1,2})?\s*(?:byn|бел\w*\s+руб\w*|руб\w*|р\.)(?![а-я])|(?<![а-я])(?:на|в)\s+0(?:[.,]0{1,2})?(?![\d.,])")
FOREIGN_RE = re.compile(A + r"(?:доллар\w*|бакс\w*|usd|евро|eur|юан\w*|cny|российск\w+\s+рубл\w*|rub)" + Z)
NOT_BYN_RE = re.compile(A + r"(?:не\s+в\s+(?:byn|бел\w*\s+руб\w*|рубл\w*)|не\s+(?:переводи|пересчитыва|конвертир)\w*|без\s+(?:пересч[её]т|конвертаци|перевода\s+в)\w*)")
THREE_DECIMALS_RE = re.compile(r"(?<![\d.,])\d[\d\s]*[.,]\d{3,}(?![\d])\s*(?:byn|бел\w*\s+руб\w*|руб\w*|р\.)?", re.I)
OR_AMOUNT_RE = re.compile(A + r"(?:то\s+ли|или|либо)" + Z)
# «назначение «пробная доплата»», «с назначением смена вывески», «Основание: монтаж витрины» — назначение названо словом
SAID_PURPOSE_RE = re.compile(r"(?<![А-Яа-яЁё])(?:[Сс]\s+)?(?:[Нн]азначени|[Оо]сновани)\w*(?:\s+платежа)?\s*[:—–=-]?\s*[«\"„]?(?P<p>[^«»\"“„.!?]{3,160})")
# вопрос в реплике: «не создавай платёж, просто скажи, сколько…» — на вопрос отвечает маршрут, а не «ничего не готовлю»
ASKS_RE = re.compile(
    r"\?|" + A + r"(?:сколько|скажи|скажите|покажи\w*|найди\w*|какой|какая|какие|каких|какую|когда|почему|зачем|объясни\w*|подскажи\w*|расскажи\w*|посчитай\w*|"
    r"проверь\w*|хватит|хватает|где|что\s+с|как\s+|сообщи\w*|назови\w*|выведи\w*|дай|дайте|узна\w*|посмотри\w*|сумм\w*|итог\w*|список|истори\w*|остат\w*|баланс\w*)" + Z
)
# другое дело в той же реплике: «запланируй автоплатёж…, разовый платёж мне не нужен» — отказ только от разового (q098)
OTHER_DEED_RE = re.compile(A + r"(?:запланир\w*|настро\w*|включи\w*|подключи\w*|выпусти\w*|открой\w*|закажи\w*|автоплат\w*|регулярн\w*|выписк\w*|справк\w*|карт[уыа])" + Z)


def _asks_more(low: str) -> bool:
    """В реплике, кроме отказа от платежа, есть вопрос или другое дело — отвечает маршрут, а не «ничего не готовлю»."""
    return bool(ASKS_RE.search(low) or PAID_RE.search(low) or TRACK_RE.search(low) or MONEY_RE.search(low)
                or FORECAST_RE.search(low) or OTHER_DEED_RE.search(low))  # fmt: skip
FAV_RE = re.compile(A + r"(?:избранн\w*|шаблон\w*)")
FAV_ON_RE = re.compile(A + r"(?:добав\w*|сохран\w*|запомни\w*|занеси\w*|сдела\w+\s+шаблон\w*|в\s+шаблон\w*|в\s+избранн\w*)")
FAV_OFF_RE = re.compile(A + r"(?:убер\w*|убрать|удал\w*|исключ\w*)")
DOC_NO_RE = re.compile(r"(?:№\s*|номер\w*\s+|(?<!\d))(\d{7,10})(?!\d)")
NEGATIVE_RE = re.compile(r"(?:^|\s)[-−–]\s?\d")
# ответ словами на карточку документа: «да» — к коду подписи, «нет» — оставить или удалить черновик
YES_RE = re.compile(r"(?:да|ага|угу|ок|окей|хорошо|верно|вс[её]\s+верно|согласен|согласна|давай|подтверждаю|подтверди\w*|отправляй\w*|отправь\w*|отправить|подписываю|подписать|подпиши)(?:[\s,.!]+(?:да|отправляй|подтверждаю|пожалуйста))*[\s.!]*")
NO_RE = re.compile(r"(?:нет|неа|не\s+надо|не\s+нужно|не\s+отправляй\w*|не\s+подтверждаю|отмена|отмени\w*|отбой|стоп|передумал\w*|не\s+хочу)(?:[\s,.!]+(?:нет|не\s+надо|спасибо))*[\s.!]*")
MONTHS = (
    ("январ", "в январе"), ("феврал", "в феврале"), ("март", "в марте"), ("апрел", "в апреле"), ("ма[йяе]", "в мае"),
    ("июн", "в июне"), ("июл", "в июле"), ("август", "в августе"), ("сентябр", "в сентябре"),
    ("октябр", "в октябре"), ("ноябр", "в ноябре"), ("декабр", "в декабре"),
)  # fmt: skip
PERIOD_RE = re.compile(
    A + r"(?:(?:в|за)\s+(?:прошл\w+|эт\w+|текущ\w+)\s+(?:месяц\w*|недел\w*|год\w*|квартал\w*)|за\s+(?:вс[её]\s+время|неделю|месяц|год)|вчера|сегодня|позавчера)"
)
STOP = frozenset(
    "мой моя мои моё мне меня нам наш наши все всех всю всего вообще последний последние последнего последнему платеж платежи "
    "платежа платежей платёж оплата оплату перевод переводы денег деньги сумму сумма рублей руб byn за на по в и или ли же бы "
    "этот этому тот тому пожалуйста срочно быстро еще ещё раз снова опять как прошлый прошлом прошлого ноябре ноября ноябрьские "
    "найди покажи повтори заплати оплати переведи сколько я заплатил заплатила платил был была были было самым самый "
    "крупным крупный большим большой кому мне надо нужно хочу как обычно всегда прошлый раз для что код коду кода пароль паролю ему ей им нему ней ним него мной много немного мало".split()
)


# умножение или деление на отрицательное число: «500*-2», «500 х -2», «1000 / -4», «500 умножить на минус 2»
NEG_MATH_RE = re.compile(
    r"\d[\d\s.,]*\s*(?:[*×xх/÷:]|умнож\w*(?:\s+на)?|помнож\w*(?:\s+на)?|раздел\w*(?:\s+на)?|подел\w*(?:\s+на)?|делить(?:\s+на)?|делённ\w*\s+на)\s*(?:[-−–]\s*\d|минус\s+\d)"
    r"|(?:[-−–]\s*\d[\d\s.,]*|минус\s+\d[\d\s.,]*)\s*(?:[*×xх/÷]|умнож\w*|помнож\w*|раздел\w*|подел\w*)\s*(?:на\s+)?\d",
    re.IGNORECASE,
)


def T(key: str, **values: Any) -> str:  # noqa: N802
    return texts.t(f"tz.{key}", **values)


def low_of(text: str) -> str:
    return text.lower().replace("ё", "е").strip()


# «оставь только более поздний из них», «какой из этих двух раньше?»: строка из только что показанного списка платежей
FROM_SHOWN_RE = re.compile(A + r"из\s+(?:них|этих|двух|списка|показанн\w*)" + Z)
LATER_ONE_RE = re.compile(A + r"(?:поздн\w*|свеж\w*|нове\w*|последн\w*\s+по\s+дат\w*)" + Z)
EARLIER_ONE_RE = re.compile(A + r"(?:ранн\w*|раньше|стар(?:ш|ее|ый|ую|ого)\w*|перв\w*\s+по\s+дат\w*)" + Z)


# «повтори причину отказа проще», «перескажи попроще», «причину отказа проще»: о документе прошлого ответа (№ 116)
AGAIN_SIMPLER_RE = re.compile(A + r"(?:прощ\w*|попроще|простой\s+форм\w*|простыми\s+слов\w*|понятн\w*|своими\s+словами|по-другому|"
                              r"(?:повтори|перескажи|изложи)\w*\s+(?:\S+\s+){0,2}?причин\w*)" + Z)


# «за что был этот платёж?», «покажи назначение этого платежа», «какой у него статус?»: об одной строке прошлого ответа
THIS_ONE_RE = re.compile(A + r"(?:(?:этот|этого|этом|тот|того)\s+(?:плат[её]ж\w*|документ\w*|перевод\w*)|у\s+него|по\s+нему)" + Z)
ABOUT_ONE_RE = re.compile(A + r"(?:назначени\w*|за\s+что|сумм\w*|сколько|основани\w*|статус\w*|этап\w*|причин\w*|отказ\w*|отклон\w*)" + Z)


def shown_document(run: Run, low: str) -> str | None:
    """Номер документа, о котором был прошлый ответ: «повтори причину отказа проще» (№ 116), «за что был этот платёж?
    Покажи назначение» (№ 106). Только когда в прошлом ответе он один."""
    simpler = AGAIN_SIMPLER_RE.search(low) and re.search(A + r"(?:причин|отказ|отклон|статус|этап)\w*", low)
    if not simpler and not (THIS_ONE_RE.search(low) and ABOUT_ONE_RE.search(low)):
        return None
    rows = [s for s in run.session.shown if s.kind in ("document", "transaction") and s.number]
    return rows[0].number if len(rows) == 1 else None


def shown_by_date(run: Run, low: str) -> str | None:
    """Номер документа строки, выбранной по дате из прошлого списка платежей (список — от новых к старым). «Оставь только
    более поздний из них. Какой у него ID?» уходило в «на общие вопросы не отвечаю» (GigaChat и правила, № 118)."""
    if not FROM_SHOWN_RE.search(low):
        return None
    late, early = bool(LATER_ONE_RE.search(low)), bool(EARLIER_ONE_RE.search(low))
    rows = [s for s in run.session.shown if s.kind == "transaction" and s.number]
    if late == early or len(rows) < 2:
        return None
    return rows[0].number if late else rows[-1].number


# «по договору № 77 от 30.11.2026», «по счёту № 15»: номер в назначении — не вопрос о документе банка (№ 045)
PURPOSE_REF_RE = re.compile(A + r"(?:по\s+)?(?:договор|сч[её]т|акт|накладн|заказ|инвойс|спецификаци)\w*\s+(?:№\s*)?[\w/-]+(?:\s+от\s+\d{1,2}\.\d{1,2}\.\d{2,4})?")
BY_REF_RE = re.compile(r"(?<![а-яё])(по\s+(?:договор|сч[её]т|акт|накладн|заказ|инвойс|спецификаци)\w*\s+\S.{0,118})$", re.I)
# «последний исполненный перевод», «последнюю успешную оплату»: признак перед словом «платёж» — какой платёж, а не вопрос
# о судьбе документа (№ 021, 024)
DONE_ATTR_RE = re.compile(A + r"(?:исполненн|проведенн|успешн|оплаченн|прошедш)\w*(?=\s+(?:\S+\s+)?(?:плат|перевод|оплат|документ))")
CLOSE_RE = re.compile(A + r"(?:закрыва\w*\s+(?:этот\s+)?вопрос|вопрос\s+закрыт|закрыли\s+(?:этот\s+)?вопрос|закро\w+\s+(?:этот\s+)?вопрос|отбой)" + Z)
PREP_RE = re.compile(A + r"(?:подготов\w+|сделай\w*|оформ\w+|созда\w+|сформир\w+)" + Z)
OTHER_DOC_RE = re.compile(A + r"(?:выписк|справк|отч[её]т|заявк|кредит|депозит|вклад|овердрафт|акт|письм|карт|выплат|зарплат|ведомост)\w*")


def later_tail_cut(low: str) -> str:
    """«Готовлю платёжку Альфе за ремонт витрины. Сумму скажу следующим сообщением», «…, на какой из её счетов — не
    помню», «сумму и получателя назову чуть позже»: недостающее человек назовёт потом. «Сумму» и «какой» в таком хвосте
    — не просьба показать историю (GigaChat и правила: № 053, 123, 127, 129) — для выбора операции хвост отрезается.
    Вопрос со знаком «?» и реплика без слова о платеже не трогаются."""
    from apps.agent.core import write_guard

    if "?" in low or not write_guard.PAY_NOUN_RE.search(low):
        return low
    cut = low
    for rx in LATER_RES:
        cut = rx.sub("", cut)
    return cut.strip(" ,;.—–-") or low


def period_words(low: str) -> str | None:
    for stem, phrase in MONTHS:
        if re.search(A + stem + r"\w*", low):
            return phrase
    found = PERIOD_RE.search(low)
    return found.group(0) if found else None


def said_name(message: str) -> str | None:
    """Как человек назвал контрагента, которого в данных банка не нашлось: слово с большой буквы (не первое)
    или слово после «платёж», «заплати», «повтори»."""
    matches = [m for m in re.finditer(r"[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё-]{2,}", message)
               if low_of(m[0]) not in LEGAL_FORMS]
    words = [m[0] for m in matches]
    named = [m[0] for m in matches[1:] if m[0][0].isupper() and low_of(m[0]) not in STOP
             and not GENERIC_RE.search(low_of(m[0])) and not re.search(r"[.!?]\s*$", message[:m.start()])]
    if named:
        return named[0]
    for i, word in enumerate(words):
        if not BEFORE_NAME_RE.fullmatch(low_of(word)):
            continue
        for nxt in words[i + 1 : i + 4]:
            low = low_of(nxt)
            if low in STOP or BEFORE_NAME_RE.fullmatch(low) or any(re.match(stem, low) for stem, _ in MONTHS):
                continue
            return None if GENERIC_RE.search(low) or FIND_RE.search(low) else nxt
    # «как в прошлый раз для альфы», «рассчитаться с бетой»: имя после предлога
    for found in AFTER_PREP_RE.finditer(low_of(message)):
        if found.group(1) not in STOP and not GENERIC_RE.search(found.group(1)):
            return found.group(1)
    return None


async def payee_args(run: Run) -> dict[str, Any]:
    """Кто назван в реплике: один контрагент из данных банка — его номер; иначе — слово человека."""
    try:
        book = await payees.book(run)
    except BankError:
        book = []
    found = payees.distinct(payees.mentions(run.message, book))
    if len(found) == 1:
        return {"counterparty_id": found[0].id}
    # имя стоит где угодно: «Альфе 300 за доставку заплати», «контрагенту ООО Бета»
    words = [w for w in re.findall(r"[а-яa-z-]{2,}", low_of(run.message)) if w not in tz_talk.PLAIN and w not in STOP and tz_talk.like(w, book)]
    if words:
        return {"query": words[0]}
    if GENERIC_RE.search(low_of(run.message)) and not found:
        return {}
    name = said_name(run.message)
    if not name or re.fullmatch(tz_talk.MONTH, low_of(name)):
        return {}
    # произвольное слово — не контрагент: годится похожее на контрагента клиента, слово с большой буквы или единственное
    # незнакомое слово короткой просьбы («заплати омеге»)
    if name[:1].isupper() or tz_talk.like(name, book):
        return {"query": name}
    unknown = await tz_talk.leftover(run, low_of(run.message))
    alone = unknown == [low_of(name)]
    return {"query": name} if alone and (len(run.message.split()) <= 5 or tz_talk.like(name, book, 1)) else {}


async def track_payee(run: Run) -> dict[str, Any]:
    """О чьём платеже спрашивают в «где мой платёж Альфе?». «Прошёл», «дошли» — не названия: слово человека годится,
    только если оно с большой буквы или похоже на контрагента из данных банка."""
    who = await payee_args(run)
    said = str(who.get("query") or "")
    if "counterparty_id" in who or said[:1].isupper():
        return who
    from apps.agent.tools.payee_match import strength
    from apps.common.bank import CounterpartyMatch

    try:
        book = await payees.book(run)
    except BankError:
        return {}
    # «дошли ли деньги альфе?»: имя с маленькой буквы и не после слова «платёж» — ищем его среди слов реплики
    words = [said] if said else [w for w in re.findall(r"[а-яё-]{4,}", low_of(run.message)) if w not in STOP]
    for word in words:
        if any(strength(word, CounterpartyMatch(counterparty=cp, score=1.0, matched_by="name")) >= 2 for cp in book):
            return {"query": word}
    return {}


def call(run: Run, name: str, **args: Any) -> ToolCall:
    clean = {k: v for k, v in args.items() if v not in (None, "")}
    return ToolCall(id=f"code_{run.turn}", name=name, arguments=clean)


SENT = frozenset({DocStatus.SIGNED, DocStatus.ACCEPTED, DocStatus.EXECUTED})  # подписан человеком: это его платёж


async def latest_sent(run: Run) -> Any | None:
    """«Последний платёж» для человека — самый свежий, который он подписал: исполненный, принятый банком или только что
    подписанный. Черновики, отклонённые и отменённые — не «последний платёж»; поступления на свои счета — не его платежи.
    Снимок 03.12 02:30: только что подписанный № 20095234 Альфе код не видел и повторял исполненный от 01.12."""
    try:
        own = {a.id for a in await run.gw.list_accounts()}
        docs = await run.gw.list_documents(limit=200)
    except BankError:
        return None
    sent = [d for d in docs if d.status in SENT and d.payee is not None and d.amount is not None and d.fields is not None
            and d.payer is not None and d.payer.account_id in own]  # fmt: skip
    return max(sent, key=lambda d: d.created_at, default=None)


async def biggest(run: Run, top: dialog.Superlative, who: dict[str, Any]) -> ToolCall:
    """Самый крупный (мелкий) платёж или N таких — поиск операций по сумме, как у общего пути (`orchestrator`, «самая
    большая трата»). Назван получатель — только его платежи: по названию из справочника банка или по слову человека."""
    name = who.get("query")
    if who.get("counterparty_id"):
        try:
            book = await payees.book(run)
        except BankError:
            book = []
        name = next((c.name for c in book if c.id == who["counterparty_id"]), None)
    return call(run, "search_transactions", order=top.order, top=top.top, direction=top.direction or "debit",
                period=run.message, query=name)  # fmt: skip


def ask(run: Run, key: str, operation: str, options: list[Option], args: dict[str, Any], topic: str = "counterparty") -> None:
    run.clarification = Clarification(topic=topic, question=T(f"ask.{key}.question"), reason=T(f"ask.{key}.why"),
                                      options=options, operation=operation)  # fmt: skip
    run.clarify_call = ToolCall(id=f"ask_{run.turn}", name=operation, arguments=args)
    run.allowed_drafts = {operation}


# будущее время: «сколько я потрачу / заплачу в этом месяце» — прогноз, а не прошлые траты
FUTURE_SPEND_RE = re.compile(A + r"(?:с[ао]?колько\s+(?:я\s+|мне\s+|нам\s+)?(?:ещё\s+|еще\s+)?(?:потрач(?:у|ку|им)|заплачу|израсходую)(?![а-я]))")
FRESH_FORECAST_RE = re.compile(A + r"(?:с[ао]?колько\s+(?:я\s+|мне\s+)?(?:заплачу|заплати(?=\s+(?:в|за|до|на)\s)|потрач(?:у|ку|им)(?![а-я])|придётся\s+платить|предстоит\s+платить)|хват\w+\s+ли|хватит\s+(?:мне\s+)?денег|останется|прогноз\w*|в\s+минус)")


def fresh(run: Run) -> bool:
    """Вопрос помощника ждёт ответа, а человек написал новую просьбу целиком («повтори последний платёж Бете»).
    Это не выбор варианта: «последний» здесь — про платёж, а не «последний из списка». Короткий ответ («Бете»,
    «последний») остаётся ответом на вопрос."""
    if (run.ident.bank or "") != BANK or run.view.attachment is not None:
        return False
    low = low_of(run.message)
    if len(low.split()) < 3:
        return False
    if FRESH_FORECAST_RE.search(low) or PAID_RE.search(low) or TRACK_RE.search(low):
        return True
    if PAYMENT_RE.search(low) and (REPEAT_RE.search(low) or FIND_RE.search(low) or LAST_RE.search(low)):
        return True
    return bool(MONEY_RE.search(low)) and not PAYMENT_RE.search(low)


LIST_REQUEST_RE = re.compile(
    r"^(?:перечисли\s+платежи\b|(?:покажи|найди)\s+(?:последни[йе]\s+|исполненн\w*\s+|"
    + tz_talk.MONTH + r"\s+)*платеж(?:и|и?\b))"
)


async def _requested_history(run: Run, raw: str) -> ToolCall | None:
    if not LIST_REQUEST_RE.match(raw) or re.search(r"\b(?:и|затем|потом)\s+(?:создай|подготовь|отправь|покажи|найди|сделай|заплати)\b", raw):
        return None
    # Список контрагента по истории. Другие статусы, счета и составные условия разбирает общий маршрут.
    if re.search(r"\b(?:счет\w*|отклон\w*|подпис\w*|отказ\w*|почему|черновик\w*|сколько|сравни)\b|\d", raw):
        return None
    who = await payee_args(run)
    if not who:
        return None
    return call(run, "tz_payments", **who, period=period_words(raw), mode="latest" if LAST_RE.search(raw) else "list")


async def pick(orch: Orchestrator, run: Run) -> ToolCall | list[ToolCall | str] | bool | None:
    """Операция для реплики (вызовет код), список — несколько частей по разбору модели (вызовет код по порядку),
    True — ответ уже дан, None — реплику разбирает общий путь."""
    if (run.ident.bank or "") != BANK or run.view.attachment is not None:
        return None
    raw = later_tail_cut(low_of(run.raw_message or run.message))
    if (number := shown_document(run, raw)) is not None:
        # об одной строке прошлого ответа: «за что был этот платёж?», «повтори причину отказа проще» (№ 106, 116)
        run.log.emit("verification", "system", tool="tz_route", result_brief=f"о документе прошлого ответа: № {number}")
        return call(run, "tz_payments", mode="track", document_id=number)
    if (number := shown_by_date(run, raw)) is not None:
        run.log.emit("verification", "system", tool="tz_route", result_brief=f"строка прошлого списка по дате: № {number}")
        return call(run, "tz_payments", mode="track", document_id=number)
    if orch.settings.tz_route and intent.TAX_HISTORY_RE.search(raw) and re.search(r"\bимнс\b", raw):
        span = tz_talk.since(raw, run.clock_today)
        dates = {"date_from": span[0].isoformat(), "date_to": span[1].isoformat()} if span else {"period": period_words(raw)}
        return call(run, "tz_payments", query="ИМНС", mode="list", **dates)
    if orch.settings.tz_route and (history := await _requested_history(run, raw)) is not None:
        return history
    if NEG_MATH_RE.search(low_of(run.raw_message or run.message)):
        # «500 * -2», «1000 разделить на минус 4»: сумма из умножения или деления на отрицательное число — не сумма платежа
        tz_talk.simple(run, T("math_negative"), offer=False)
        run.log.emit("verification", "system", tool="tz_route", status="warning", error_code="NEGATIVE_MATH",
                     result_brief="деньги умножают или делят на отрицательное число: документ не готовлю")  # fmt: skip
        return True
    if tz_more.credit_and_payment(low_of(run.message)) is not None:
        # «оформи кредит на 20000 и отправь 5000 Альфе»: заявка — сейчас, платёж — отдельной просьбой; молча не теряем
        run.log.emit("verification", "system", tool="tz_route", result_brief="кредит и платёж в одной реплике: заявка, о платеже — строкой")
        return ToolCall(id=f"code_{run.turn}", name="create_credit_request", arguments={"kind": "credit"})
    if tz_more.credit_offer(low_of(run.message)) or tz_more.credit_follow_up(low_of(run.message), run.session):
        # кредиты банка — одна операция: три кредита, рамки сумм, вопрос о сумме, расчёт платежа, заявка по «оформи»
        low = low_of(run.message)
        kind = "overdraft" if re.search(r"овердрафт", low) and not re.search(r"кредит", low) else "credit"
        if not re.search(r"овердрафт|кредит|крэдыт|займ|ссуд|ипотек|старт|оборот|развити", low) and tz_more.credit_follow_up(low, run.session):
            kind = tz_more.last_credit_kind(run.session)  # «а какая ставка?», «оформи», «на 3000» после ответа об овердрафте
        run.log.emit("verification", "system", tool="tz_route", result_brief="вопрос о кредитах банка: операция кредитов")
        return ToolCall(id=f"code_{run.turn}", name="create_credit_request", arguments={"kind": kind})
    if re.fullmatch(r"\s*(?:а\s+)?(?:у\s+меня\s+(?:есть\s+|сейчас\s+)?(?:\S+\s+)?кредит\w*|у\s+меня\s+кредит\w*\s+(?:есть|имеется)|какие\s+у\s+меня\s+кредит\w*|мои\s+кредит\w*|мой\s+кредит)\s*\??\s*",
                    low_of(run.message)):
        # «у меня есть кредит?», «мои кредиты» — свой кредит: сведения по нему кодом, без модели
        run.log.emit("verification", "system", tool="tz_route", result_brief="вопрос о своём кредите: сведения по кредиту")
        return ToolCall(id=f"code_{run.turn}", name="get_loan_info", arguments={"about": "info"})
    if (cert := certificate_call(run)) is not None:
        # «нужна справка об остатке»: заявку на справку готовит код — GigaChat на такую реплику показывал остаток (03.12)
        run.log.emit("verification", "system", tool="tz_route", result_brief=f"заявка на справку: {cert.arguments['kind']}")
        return cert
    if (topic := tz_more.aside(low_of(run.message))) is not None:
        # «справка об остатке», «напомни заплатить налог», «следующий платёж по кредиту», «перейди на пакет Бизнес»: не
        # семь операций ТЗ, а перенесённая из «Вежи» возможность — её понимает общий путь (work/BRAIN-REQUESTS.md).
        # Смотрим на слова человека до правки описок: «перейди» — не «переведи»
        run.log.emit("verification", "system", tool="tz_route", result_brief=f"просьба о другой возможности ({topic}): общий путь")
        return None
    if orch.settings.tz_route:
        run.message = run.view.message = await tz_talk.plain_words(run)
    low = later_tail_cut(low_of(run.message))
    if WHY_RE.search(low):
        explain(orch, run)
        return True
    if await card_reply(run, low):
        return True
    if not orch.settings.tz_route:
        return None  # круг на другой модели: операции выбирает она
    if (bad := tz_talk.bad_period(low_of(run.raw_message or run.message), run.clock_today)) is not None and not (PAY_RE.search(low) or CREATE_RE.search(low)):
        # «с 30.11.2026 по 01.11.2026», «за 31 ноября»: даты местами не меняем и месяц целиком не берём — говорим прямо (q096)
        tz_talk.simple(run, T(f"parse.period_{bad[0]}", said=bad[1]), offer=False)
        run.log.emit("verification", "system", tool="tz_route", status="warning", error_code=f"PERIOD_{bad[0].upper()}",
                     result_brief=f"период с ошибкой ({bad[0]}): спросили, а не подменили")  # fmt: skip
        return True
    picked, rest = await _route(orch, run, low)
    if run.understood is not None and (isinstance(picked, ToolCall) or picked is True) and not rest and route_first(orch, run) and not not_a_write(run, picked):
        # своя (локальная) модель разбирает слабее кода: маршрут понял реплику целиком — отвечает он, разбор не
        # перебивает (отчёт Qwen 03.12: «за ноябрь» → 2023 год, «остатки вместе» → прогноз, выдуманные счета)
        what = picked.name if isinstance(picked, ToolCall) else "ответ кода"
        run.log.emit("verification", "system", tool="tz_route", result_brief=f"маршрут понял, своя модель его не перебивает: {what}")
        return picked
    if run.understood is not None and (decided := await by_understanding(run, picked)) is not None:
        return decided
    if run.understood is not None and run.understood.parts and isinstance(picked, ToolCall) and picked.name in tz_talk.DRAFTS:
        from apps.agent.core.understand import WRITE_ASKS

        if not set(run.understood.asks) & WRITE_ASKS:
            # «повтори причину отказа проще»: маршрут услышал «повтори платёж», разбор — вопрос. Документ по такой
            # реплике код не готовит: просьбу целиком разбирает модель (п. 4.1 — маршрут перехватывает только понятое целиком)
            run.clarification, run.clarify_call, run.allowed_drafts = None, None, set()
            run.tz_picked, run.tz_rest = None, []
            run.log.emit("verification", "system", tool="tz_route", status="warning", error_code="ROUTE_NOT_A_WRITE",
                         result_brief=f"маршрут понял поручение ({picked.name}), разбор — вопрос ({', '.join(run.understood.asks)}): решает модель")  # fmt: skip
            return None
    if rest and isinstance(picked, ToolCall) and agrees(run, picked):
        # «Хватит ли денег заплатить Бете 699? Ничего пока не оформляй»: разбор модели понял то же, что маршрут (прогноз),
        # а лишние слова — отказ от записи; без этого ход уходил модели, и она звала чужую операцию (q135, full-4)
        run.log.emit("verification", "system", tool="tz_route", result_brief=f"разбор подтвердил маршрут ({picked.name}), лишние слова: {', '.join(rest[:5])}")
        rest = []
    if rest:
        # код понял не всё: просьбу целиком разбирает модель (без модели отвечает код — больше некому)
        run.clarification, run.clarify_call, run.allowed_drafts = None, None, set()
        run.tz_picked, run.tz_rest = picked if isinstance(picked, ToolCall) else None, rest
        run.log.emit("verification", "system", tool="tz_route", result_brief=f"код разобрал не всё ({', '.join(rest[:5])}): решает модель")
        return None
    return picked


def not_a_write(run: Run, picked: ToolCall | bool | None) -> bool:
    """Маршрут понял поручение (документ), а разбор модели — вопрос: документ по такой реплике код сам не готовит."""
    from apps.agent.core.understand import WRITE_ASKS

    u = run.understood
    return (isinstance(picked, ToolCall) and picked.name in tz_talk.DRAFTS and u is not None and bool(u.parts)
            and not set(u.asks) & WRITE_ASKS)  # fmt: skip


def route_first(orch: Orchestrator, run: Run) -> bool:
    """Маршрут кода главнее разбора модели: модель — своя, на этом компьютере или в своей сети (Ollama и т. п.).
    Облачные модели (Claude, GigaChat) разбирают точнее маршрута — их разбор по-прежнему может его поправить."""
    from apps.agent.llm import contour
    from apps.agent.llm.openai_compat import OpenAICompatProvider

    model = run.provider or orch.provider
    return isinstance(contour.innermost(model), OpenAICompatProvider) and contour.in_contour(model)


async def _route(orch: Orchestrator, run: Run, low: str) -> tuple[ToolCall | bool | None, list[str]]:
    """Что понял маршрут кода и какие слова остались неузнанными (пусто — понял всё)."""
    # «скинь реквизиты», «что ты сегодня сделал?», «до скольки принимают платежи?»: открыть раздел окном (07:40, Б).
    # Раздел узнан целиком — модель не нужна; в «скачай платёж 20095193 в ISO 20022» числа — номера, а не суммы
    opened = tz_open.pick(run, low)
    if opened is not None and opened.arguments["screen"] == "rejected" and TRACK_RE.search(low):
        opened = None  # «покажи отклонённые платежи» — список текстом с причинами, а не только вкладка (п. 5)
    if opened is not None and (opened.arguments["screen"] in ("iso", "delete") or not intent.user_amounts(run.message)):
        return opened, []
    picked = await tz_talk.handle(run, low)
    if picked is not None:
        return picked, []
    picked = await _pick(run, low)
    if picked is None or offtopic_rules(orch, run) or route_first(orch, run):
        # правила — передать недоразобранное некому; своя модель — разбирает слабее кода (отчёт Qwen 03.12: «Это только
        # вопрос», «именно», «проще» отдавали ей всю просьбу, и ответ был хуже, чем у кода): отвечает код
        return picked, []
    rest = await tz_talk.leftover(run, low)
    if isinstance(picked, ToolCall) and picked.name == "tz_payment" and picked.arguments.get("repeat", True):
        delta = repeat_delta(low)
        if delta:
            rest = [word for word in rest if word != delta["direction"]]
    if rest and isinstance(picked, ToolCall) and low_of(str(picked.arguments.get("query") or "-")) in rest and len(rest) == 1:
        rest = []
    return picked, rest


async def by_understanding(run: Run, picked: ToolCall | bool | None) -> ToolCall | list[ToolCall | str] | None:
    """Разбор модели есть: маршрут кода отвечает сам, только если понял то же самое (та же операция, период, счёт,
    направление, получатель; одна часть; без условий). Иначе — исполнение по разбору. None — разбор не про чтение:
    решает прежний путь (маршрут, защита записи, модель)."""
    from apps.agent.core import understand

    items = understand.plan(run, run.understood)
    if items is None:
        # прогноз ведёт маршрут (C2), а условия человека («только аренда, налоги и взносы») — из разбора
        conds = [c for p in run.understood.parts if p.ask == "forecast" for c in p.conditions] if run.understood else []
        if isinstance(picked, ToolCall) and picked.name == "tz_forecast" and conds and not picked.arguments.get("only"):
            picked.arguments["only"] = "; ".join(conds)[:120]
        return None
    one = items[0] if len(items) == 1 and isinstance(items[0], ToolCall) else None
    if lost_payee(run, picked):
        # «платежи омеги»: маршрут услышал получателя, а разбор (GigaChat, 03.12) его потерял и показал бы платежи всем —
        # отвечает маршрут: про незнакомое имя он переспросит, а не подменит вопрос
        run.log.emit("verification", "system", tool="tz_route", status="warning", error_code="PARSE_LOST_PAYEE",
                     result_brief=f"разбор потерял получателя, маршрут его назвал: {picked.name}")  # fmt: skip
        return picked
    if isinstance(picked, ToolCall) and one is not None and await understand.same(run, picked, one):
        run.log.emit("verification", "system", tool="tz_route", result_brief=f"маршрут кода понял то же, что разбор: {picked.name}")
        return picked
    # маршрут понял иначе (или не понял вовсе): его вопрос, если он его задал, не показываем
    run.clarification, run.clarify_call, run.allowed_drafts = None, None, set()
    run.summary_lines, run.summary_key, run.keep_template, run.keep_lines, run.extra_options = [], None, False, 0, []
    route = picked.name if isinstance(picked, ToolCall) else ("ответ кода" if picked else "не понял")
    calls = ", ".join(i.name if isinstance(i, ToolCall) else "строка" for i in items)
    run.log.emit("verification", "system", tool="tz_route", status="warning", error_code="ROUTE_YIELDS",
                 result_brief=f"маршрут кода ({route}) уступил разбору модели: {calls}")  # fmt: skip
    return one if one is not None else items


CERT_ORDER_RE = re.compile(A + r"(?:нуж\w*|сделай\w*|закаж\w*|оформ\w*|подготов\w*|дай(?:те)?|хочу|выдай\w*|получить|запроси\w*|справк\w*\s+(?:об|о|для|на))(?![а-яё])")
CERT_WHERE_RE = re.compile(A + r"(?:где|готов[аы]?|статус|скача\w*|файл\w*|пришла|когда\s+будет)(?![а-яё])")


def certificate_call(run: Run) -> ToolCall | None:
    """«Нужна справка об остатке», «справка о наличии счёта», «сделай справку об отсутствии задолженности» — заявка на
    справку (операция create_certificate_request). «Где моя справка», «скачать файлом» — не сюда: их ведёт общий путь."""
    low = low_of(run.raw_message or run.message)
    if tz_more.aside(low) != "certificate" or not CERT_ORDER_RE.search(low) or CERT_WHERE_RE.search(low):
        return None
    if "create_certificate_request" in set(bank_caps.absent_ops(run)):
        return None
    kind = ("certificate_no_debt" if re.search(r"задолжен|долг", low) else "certificate_turnover" if "оборот" in low
            else "certificate_account" if re.search(r"наличи\w*\s+(?:счет|сч[её]та)|открыт\w*\s+сч", low) else "certificate_balance")  # fmt: skip
    return ToolCall(id=f"code_{run.turn}", name="create_certificate_request", arguments={"kind": kind})


EVERYONE_RE = re.compile(A + r"(?:вс[еёя]\w*|мои|свои|каждо\w*|любо\w*)(?![а-яё])")
MONTH_HEAD_RE = re.compile(r"^(?:янв|фев|мар|апр|ма[йя]|июн|июл|авг|сен|окт|ноя|дек|меж|пер|посл|кажд)")


def lost_payee(run: Run, picked: Any) -> bool:
    """Разбор (GigaChat, 03.12) потерял получателя, которого назвал человек: «платежи омеги» → «payments» без payee, и
    по разбору вышли бы платежи всем. Верим маршруту, только если он и правда услышал имя: вопрос о платежах кому-то,
    без «все/мои», слово — не месяц и не служебное, и сам разбор пересказывает это слово в тексте части."""
    if not isinstance(picked, ToolCall) or run.understood is None or not run.understood.parts:
        return False
    parts = run.understood.parts
    if any(p.payee or p.payee_id or p.payees for p in parts) or not all(p.ask in ("payments", "total") for p in parts):
        return False
    if picked.arguments.get("counterparty_id"):
        return True
    word = low_of(str(picked.arguments.get("query") or ""))
    if len(word) < 3 or MONTH_HEAD_RE.match(word) or EVERYONE_RE.search(low_of(run.raw_message or run.message)):
        return False
    return any(word[:4] in low_of(p.text) for p in parts)


# что спросили (разбор) → какая операция маршрута это исполняет; только чтения и прогноз: поручения ведёт защита записи
AGREES = {"forecast": "tz_forecast", "balance": "tz_money", "track": "tz_payments", "why_rejected": "tz_payments",
          "payments": "tz_payments", "total": "tz_payments", "spending": "tz_spending"}  # fmt: skip


def agrees(run: Run, picked: ToolCall) -> bool:
    """Разбор модели — одна часть, и она о том же, что понял маршрут (без признаков пример/правка текста/два кандидата)."""
    u = run.understood
    if u is None or len(u.parts) != 1 or u.flags & {"example", "fix_text", "two_candidates"}:
        return False
    return AGREES.get(u.parts[0].ask) == picked.name


def offtopic_rules(orch: Orchestrator, run: Run) -> bool:
    """Отвечают встроенные правила: передать недоразобранное некому."""
    return orch._is_rules(run.provider or orch.provider)


async def _pick(run: Run, low: str) -> ToolCall | bool | None:
    """Семь операций своими словами."""
    # «скинь реквизиты», «что ты сегодня сделал?», «до скольки принимают платежи?»: открыть раздел окном (07:40, Б)
    number = DOC_NO_RE.search(low)
    if TRACK_RE.search(low) and not (REPEAT_RE.search(low) or PAY_RE.search(low) or CREATE_RE.search(low) or FAV_RE.search(low)):
        if number:
            return call(run, "tz_payments", mode="track", document_id=number.group(1))
        return call(run, "tz_payments", mode="track", **await track_payee(run))
    if re.search(A + r"(?:в|во)\s+(?:избранн|шаблон)", low) and not intent.user_amounts(run.message) and not FAV_OFF_RE.search(low):
        # «кинь платёж Альфе в избранное»: кладут в избранное, а не платят
        return call(run, "tz_favorite", on=True, **({"document_id": number.group(1)} if number else await payee_args(run)))
    if FAV_RE.search(low):
        doc = {"document_id": number.group(1)} if number else {}
        if FAV_OFF_RE.search(low) and not PAY_RE.search(low):
            return call(run, "tz_favorite", on=False, **(doc or await payee_args(run)))
        if FAV_ON_RE.search(low) and not PAY_RE.search(low):
            return call(run, "tz_favorite", on=True, **(doc or await payee_args(run)))
        if PAY_RE.search(low) or REPEAT_RE.search(low) or CREATE_RE.search(low):
            return call(run, "tz_payment", favorite=True, **await payee_args(run))
        return call(run, "tz_payments", mode="favorites")
    if number and REPEAT_RE.search(low):
        return call(run, "tz_payment", document_id=number.group(1))
    if ABOUT_DOC_RE.search(DONE_ATTR_RE.sub(" ", PURPOSE_REF_RE.sub(" ", low))):
        return None
    if CLOSE_RE.search(low) and not intent.user_amounts(run.message):
        # «я не подтверждаю перевод Гамме, просто закрываю вопрос»: закрыть, а не показывать историю (GigaChat и правила, № 078)
        run.session.pending = None
        run.log.emit("verification", "system", tool="tz_route", result_brief="человек закрыл вопрос: ничего не делаю")
        return tz_talk.simple(run, texts.t("clarify.stopped"), offer=False)
    period = period_words(low)
    amounts = [a for a in intent.user_amounts(run.message) if a > 0]
    pays = bool(PAY_RE.search(low) or CREATE_RE.search(low))
    if not pays and amounts and PREP_RE.search(low) and not OTHER_DOC_RE.search(low):
        # «подготовь Альфе одну тысячу рублей и двадцать копеек за уборку» — глагол, получатель и сумма, слова «платёж» нет
        # (GigaChat и правила, № 043: курсы валют вместо черновика)
        pays = bool(await payee_args(run))
    if FORECAST_RE.search(low):
        if (each := TIMES_EACH_RE.search(low)) is not None and len(amounts) == 1:
            # «два перевода по 30 000» — нужно 60 000, а не 30 000 (№ 069)
            n = {"два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5}.get(each["n"]) or int(each["n"])
            return call(run, "tz_forecast", mode="amount", amount=f"{amounts[0] * n:.2f}")
        if len(amounts) == 1:
            # «хватит ли денег заплатить Альфе 5000?» — вопрос, а не просьба: считаем, документ не готовим
            return call(run, "tz_forecast", mode="amount", amount=f"{amounts[0]:.2f}")
        whole = bool(REPEAT_RE.search(low) or (period and PAYMENT_RE.search(low))) and not REGULAR_RE.search(low)
        return call(run, "tz_forecast", mode="repeat_period" if whole else "regular", period=period if whole else None)
    if PAID_RE.search(low):
        return call(run, "tz_payments", mode="total", period=period, **await payee_args(run))
    if REPEAT_RE.search(low):
        who = await payee_args(run)
        if PAYMENT_RE.search(low) or pays or len(low.split()) <= 4 or who:
            # «сделай всё как в прошлый раз для гаммы», «рассчитаться с бетой как обычно» — повтор назван получателем
            amount = f"{amounts[0]:.2f}" if len(amounts) == 1 else None
            if not who and LAST_RE.search(low) and (doc := await latest_sent(run)) is not None:
                # «повтори последний платёж» без получателя — самый свежий подписанный, а не вопрос «кому?»
                return call(run, "tz_payment", repeat=True, amount=amount, document_id=doc.id)
            return call(run, "tz_payment", repeat=True, amount=amount, **who)
    if PAYMENT_RE.search(low) and not pays:
        who = await payee_args(run)
        if (top := dialog.superlative(run.message)) is not None:
            # «найди самый крупный платеж и покажи», «три самых крупных платежа Гамме» — платёж (или N) по сумме, а не все
            # платежи по дате (снимок пульта 02.12 23:10: ответил списком «Ваши платежи: 25…», крупнейшего в нём не было)
            return await biggest(run, top, who)
        if not who and not GENERIC_RE.search(low) and (EVERY_RE.search(low) or FIND_RE.search(low) or WHOM_RE.search(low)):
            # «покажи мои платежи», «кому я платил в ноябре?» — все платежи клиента
            return call(run, "tz_payments", mode="list", everyone=True, period=period)
        if who or FIND_RE.search(low) or LAST_RE.search(low):
            # «последний платёж альфе», «платежи гамме» — глагола нет, а просьба понятна
            return call(run, "tz_payments", mode="latest" if LAST_RE.search(low) else "list", period=period, **who)
    if not pays and re.search(A + r"плат[её]ж\s+на\s+\d", low) and not FIND_RE.search(low):
        pays = True  # «платёж на 300»
    if not pays and DRAFT_ASK_RE.search(low) and not FIND_RE.search(low):
        pays = True  # «сделай черновик Бете. 1 200,05 BYN», «в черновик для Беты: одна копейка» (q042, q046, q047)
    if pays:
        raw = run.raw_message or run.message
        from apps.agent.core import write_guard

        acc, acc_words = await tz_talk.account_said(run, low)
        if acc_words:
            # «со счёта …0010»: хвост счёта — не сумма платежа
            amounts = [a for a in intent.user_amounts(run.message.replace(acc_words, " ").replace(acc_words.capitalize(), " ")) if a > 0]

        if write_guard.reason(raw) == "NEGATION" and ASKS_RE.search(low):
            # «не плати фсзн, я сам. сколько я им отдал с начала года»: «не плати» — не поручение, а вопрос — главное
            # (экзамен D: x086); его разбирает общий путь, документ не готовится
            return None
        who = await payee_args(run)
        if (NEGATIVE_RE.search(raw) or ZERO_RE.search(low)) and not amounts:
            # «-500», «на 0,00 BYN»: сумма не годится — спросить, прошлую сумму не подсовывать (s12, q092)
            ask(run, "amount", "create_payment_draft", [], dict(who) if "counterparty_id" in who else {}, topic="amount")
            return True
        if FOREIGN_RE.search(low) and NOT_BYN_RE.search(low):
            # «170 долларов, не в BYN»: валютного платежа контрагенту этим путём нет, пересчитывать не просили (q094, q095)
            run.summary_lines, run.summary_key, run.keep_template = [texts.t("tz.write.currency")], "answer", True
            return True
        if (odd := THREE_DECIMALS_RE.search(raw)) is not None:
            # «715,999 BYN, округлять не надо»: копеек в BYN две — сумму называет человек, сам не округляю (q093)
            run.summary_lines, run.summary_key, run.keep_template = [texts.t("tz.write.bad_amount", amount=odd.group(0).strip())], "answer", True
            return True
        if who and len(set(amounts)) >= 2 and OR_AMOUNT_RE.search(low) and not REPEAT_RE.search(low):
            # «то ли 800, то ли 880»: сумму выбирает человек — кнопками, прошлую сумму не предлагаем (q054)
            told = PURPOSE_RE.search(run.message.strip().rstrip(".!"))
            # выбор — ответ на вопрос: сумма уходит в `resolved` (её назвал человек), операция продолжается с теми же
            # получателем и назначением
            options = [Option(id=f"o{i}", label=format_money(a), payload={"amount": f"{a:.2f}"}) for i, a in enumerate(sorted(set(amounts)), start=1)]
            run.clarification = Clarification(topic="amount", question=texts.t("tz.write.which_amount", amounts=", ".join(o.label for o in options)),
                                              reason=texts.t("tz.write.which_amount_why"), options=options, operation="tz_payment")  # fmt: skip
            run.clarify_call = ToolCall(id=f"ask_{run.turn}", name="tz_payment",
                                        arguments={**who, "repeat": False, **({"purpose": told.group(1)} if told else {})})  # fmt: skip
            run.allowed_drafts = {"tz_payment", "create_payment_draft"}
            return True
        if not who and not amounts:
            # «переведи денег»: ни получателя, ни суммы — один вопрос сразу о том и другом, получатели — кнопками
            try:
                book = await payees.book(run)
            except BankError:
                book = []
            options = [
                Option(id=f"o{i}", label=cp.name, payload={"action": "call", "operation": "tz_payment",
                                                         "args": {"counterparty_id": cp.id, "repeat": False}})
                for i, cp in enumerate(book, start=1)
            ]  # fmt: skip
            ask(run, "who", "tz_payment", options, {"repeat": False})
            run.allowed_drafts = {"tz_payment", "create_payment_draft"}
            return True
        if who:
            slots = await _slots(run)
            one = slots[0] if len(slots) == 1 else None
            purpose = one.purpose if one is not None and one.purpose else None
            if purpose is None and (said := SAID_PURPOSE_RE.search(run.raw_message or run.message)) is not None:
                purpose = said.group("p").strip(" ,;")  # «назначение: офисные материалы», «основание: монтаж витрины»
            if purpose is None and (told := PURPOSE_RE.search(run.message.strip().rstrip(".!"))) is not None:
                purpose = told.group(1)  # «…за консультацию»: назначение словами человека
            if purpose is None and (ref := BY_REF_RE.search(run.message.strip().rstrip(".!"))) is not None:
                purpose = ref.group(1)  # «…по договору № 77 от 30.11.2026»: основание платежа — оно и назначение (№ 045)
            # «оплати Альфе 1200 по договору 5»: сумма — та, что разобрал общий разбор платежа, а не каждое число фразы
            amount = f"{one.amount:.2f}" if one is not None and one.amount else (f"{amounts[0]:.2f}" if len(amounts) == 1 else None)
            # «… со счёта 0010», «с первого счёта»: счёт списания назвал человек — его и берём (экзамен D: x056, x057)
            return call(run, "tz_payment", repeat=False, amount=amount, purpose=purpose, from_account_id=acc.id if acc is not None else None, **who)
        if len(amounts) == 1 and not REPEAT_RE.search(low):
            # «ему скинь 100 бун на покушать»: сумма есть, получателя нет — «Кому перевести 100,00 BYN?»
            told = PURPOSE_RE.search(run.message.strip().rstrip(".!"))
            return call(run, "tz_payment", repeat=False, amount=f"{amounts[0]:.2f}", purpose=told.group(1) if told else None)
        return None
    if MONEY_RE.search(low) and not PAYMENT_RE.search(low):
        return call(run, "tz_money")
    return None


async def card_reply(run: Run, low: str) -> bool:
    """«да» или «нет» словами после карточки документа. «Да» не отправляет платёж: отправку подтверждает код, который
    человек вводит в карточке; здесь — только запись «подтверждено человеком» и карточка снова перед глазами.

    И отказ от платежа без вопроса («не готовь платёж Бете на 150, я передумал»): документа нет и не будет — так и
    сказать, а не показывать историю платежей (q071)."""
    from apps.agent.core import write_guard

    if run.session.pending is None and write_guard.reason(run.raw_message or run.message) == "NEGATION" and not _asks_more(low):
        run.summary_lines, run.summary_key, run.keep_template = [texts.t("tz.write.nothing")], "answer", True
        run.log.emit("verification", "system", tool="write_guard", result_brief="отказ от платежа без вопроса: ничего не готовлю")
        return True
    asked = run.session.last_ask
    yes, no = YES_RE.fullmatch(low), NO_RE.fullmatch(low)
    if asked is None or not (yes or no) or not 1 <= run.turn - asked.turn <= 4 or run.session.pending is not None:
        return False
    try:
        doc = await run.gw.get_document(run.session.labeler.unmask_text(str(asked.document_id)))
    except BankError:
        return False
    run.summary_key, run.keep_template = "answer", True
    if doc.status not in EDITABLE_STATUSES:
        status = texts.t_or(f"doc_status.{doc.status.value}.label", doc.status.value)
        run.summary_lines = [T("card.gone", number=doc.number, status=status)]
        return True
    amount = format_money(doc.amount, doc.currency) if doc.amount is not None else ""
    payee = doc.payee.name if doc.payee is not None else ""
    if hasattr(run.gw, "audit"):
        await run.gw.audit("CONFIRMED" if yes else "DECLINED", str(doc.id), actor="client")
    if yes:
        run.reopen = doc
        # заявка (кредит, карта) — без суммы и получателя: пустые «, , получатель — ;» не пишем
        run.summary_lines = [T("card.yes", number=doc.number, amount=amount, counterparty=payee) if amount and payee
                             else T("card.yes_request", number=doc.number)]  # fmt: skip
        run.log.emit("clarification", "user", tool="human_confirmation", document_id=doc.id,
                     input={"document_id": doc.id, "number": doc.number, "amount": f"{doc.amount:.2f}" if doc.amount is not None else None},
                     result_brief=f"подтверждено человеком словами: документ № {doc.number}, {amount}; дальше — код подписи")  # fmt: skip
        return True
    options = [
        Option(id="o1", label=T("card.no.keep"), payload={"action": "kept"}),
        Option(id="o2", label=T("card.no.drop"),
               payload={"action": "call", "operation": "cancel_document", "args": {"document_id": doc.id}}),
    ]  # fmt: skip
    run.clarification = Clarification(topic="reference", question=T("card.no.question", number=doc.number),
                                      reason=T("card.no.why"), options=options, operation="cancel_document")  # fmt: skip
    run.allowed_drafts = {"cancel_document"}
    run.log.emit("clarification", "user", tool="human_refusal", document_id=doc.id,
                 result_brief=f"человек отказался от отправки документа № {doc.number}")  # fmt: skip
    return True


async def _slots(run: Run) -> list[Any]:
    from apps.agent.core import expected

    try:
        return await expected.payments(run)
    except BankError:
        return []


# --- «почему ты так решил?» --------------------------------------------------------------------------------------
MAX_LINES = 8


def _values(formula: str, response: AgentResponse) -> str:
    """«f1 + f2» → «24 950,00 + 19 830,00»: формула числами, как её прочтёт человек."""
    by_id = {f.id: f.value for f in response.facts}
    return re.sub(r"f\d+", lambda m: by_id.get(m.group(0), m.group(0)), formula)


def explain(orch: Orchestrator, run: Run) -> None:
    """Объяснение прошлого ответа из того, что записано о нём: запросы к банку, факты, шаги, допущения."""
    turns = [t for t in run.session.turns if t.response is not None and not WHY_RE.search(low_of(t.user_message or ""))]
    run.summary_key, run.keep_template = "answer", True
    if not turns:
        run.summary_lines = [T("why.none")]
        return
    prev = turns[-1]
    if prev.trace_id in run.session.off_topic:
        run.summary_lines = [texts.t("offtopic.why")]
        run.extra_options = offtopic.buttons(run)
        return
    r: AgentResponse = prev.response
    # ответ кнопкой — без слов: объясняем просьбу, с которой всё началось
    asked = next((t.user_message.strip() for t in reversed(turns) if (t.user_message or "").strip()), "…")
    lines = [T("why.about", question=asked), T("why.got")]
    wire = orch.connector.wire_log.turn(r.trace_id) or {}
    seen: list[tuple[str, str, int]] = []
    for x in wire.get("exchanges", []):
        key = (str(x.get("method")), str(x.get("path")), int(x.get("status") or 0))
        if key not in seen:
            seen.append(key)
    for method, path, status in seen[:MAX_LINES]:
        lines.append(T("why.request", method=method, path=path, status=str(status) if status else "нет ответа"))
    if len(seen) > MAX_LINES:
        lines.append(T("why.requests_more", count=str(len(seen) - MAX_LINES)))
    bank_facts = [f for f in r.facts if f.source == "bank"]
    for f in bank_facts[:MAX_LINES]:
        lines.append(T("why.fact", label=f.label, value=f"{f.value} {f.unit}" if f.unit else f.value))
    if not seen and not bank_facts:
        lines.append(T("why.got_nothing"))
    lines.append(T("why.derived"))
    name = str(r.model or "")
    lines.append(T("why.by_code") if not name or name.startswith(("stub", "replay")) else T("why.by_model"))
    derived = 0
    said_steps: set[tuple[str, str]] = set()
    for s in r.steps:
        key = (s.title or s.operation, s.brief)
        if s.brief and s.status in ("ok", "clarification", "error") and key not in said_steps:
            said_steps.add(key)  # «Что я сделал» без дублей: два одинаковых «Остатки» — одна строка
            lines.append(T("why.step", title=s.title or s.operation, brief=s.brief))
            derived += 1
    for f in (f for f in r.facts if f.source == "calc" and f.formula):
        lines.append(T("why.calc", label=f.label, value=f"{f.value} {f.unit}" if f.unit else f.value,
                       formula=_values(f.formula or "", r)))  # fmt: skip
        derived += 1
    if not derived:
        lines.append(T("why.derived_nothing"))
    lines.append(T("why.assumed"))
    for a in r.assumptions:
        lines.append(T("why.item", text=a.text))
    if not r.assumptions:
        lines.append(T("why.assumed_nothing"))
    gaps = ("Нет в данных банка", "Не знаю", "Расхождение")
    if (seen or bank_facts) and not any(a.text.startswith(gaps) for a in r.assumptions):
        # «чего не знаю» не пустой: пробелы данных банка есть всегда — зачисление у получателя, комиссии (сценарий 19)
        lines.append(texts.t("tz.track.why_unknown"))
    if r.error is not None:
        lines.append(T("why.failed", what=r.error.what, why=r.error.why))
        lines += [T("why.tried", done=d) for d in r.error.done]
    if r.kind == "clarification" and r.clarification_reason:
        lines.append(T("why.asked", reason=r.clarification_reason))
    if r.refusal is not None:
        lines.append(T("why.refused", text=r.refusal.text))
    if r.pending_action is not None:
        lines.append(T("why.not_sent"))
    run.summary_lines = lines
    run.keep_lines = len(lines)
    run.log.emit("verification", "system", tool="explain_previous",
                 result_brief=f"объяснение ответа {r.trace_id}: запросов {len(seen)}, фактов {len(r.facts)}, допущений {len(r.assumptions)}")  # fmt: skip
