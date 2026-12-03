"""Вопросы не по теме — одинаково с моделью и без неё (слова человека 02.12): одна-две фразы по-человечески, строка «Чем
помочь по счёту?» и кнопки. Ни банка, ни документов: реплика кончается здесь, числа из неё — не суммы.

Узнаётся только то, в чём нет банковского дела: рядом с «заплати», «остаток», «счёт» ответ даёт обычный путь.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import asyncio
import re
import time
from decimal import Decimal, DivisionByZero, InvalidOperation
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.core import tz_more
from apps.agent.explain import answer_rules
from apps.common.agent_response import Option

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

A, Z = r"(?<![а-яa-z])", r"(?![а-яa-z])"
# банковское дело: такую реплику разбирает обычный путь
BANK_RE = re.compile(
    A + r"(?:плат[еи]\w*|заплат\w*|оплат\w*|перевод[а-я]*(?!чик)|переведи(?!\w*\s+(?:\w+\s+){0,3}(?:на\s+(?:англ|нем|бел|рус|поль)|текст|слово|фраз))\w*|перечисл\w*|скин\w*|закин\w*|"
    r"остат\w*|баланс\w*|сч[её]т(?!чик)\w*|деньг\w*|денег|деньжат|выписк\w*|операци\w*|документ\w*|черновик\w*|подпис\w*|налог\w*|взнос\w*|фсзн|имнс|ерип|карт[аыеуо]\w*|депозит\w*|вклад\w*|кредит\w*|"
    r"овердрафт\w*|контрагент\w*|поставщик\w*|получател\w*|покупател\w*|реквизит\w*|зарплат\w*|аренд\w*|комисси\w*|лимит\w*|тариф\w*|справк\w*|избранн\w*|шаблон\w*|трат\w*|расход\w*|потрат\w*|хватит|iban|бик|унп|swift|эквайринг\w*|валют\w*|рубл\w*|byn)" + Z
)
OTHER_RATES_RE = re.compile(A + r"курс\w*\s+(?:\S+\s+){0,4}?(?:друг\w+\s+банк\w*|в\s+других|на\s+бирже|битко\w*|крипт\w*|нацбанк\w*\s+росс\w*)|" + A + r"(?:битк\w*|биток|битко\w*|крипт\w*|эфириум\w*)")
# болтовня: вид → как узнать. Порядок важен: грубость раньше приветствия («привет, тупой»)
TALK: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("rude", re.compile(A + r"(?:туп(?:ой|ая|ица|ишь|ые)|дур(?:ак|а|ачок|ень)|идиот\w*|дебил\w*|кретин\w*|придур\w*|бесполезн\w+|отстой|достал[аи]?|бесишь|заткнись|отвали|хрень|фигн\w*|г[оа]вн\w*|туп[оы]й?\s+бот|ненавижу\s+тебя|пош[её]л\s+(?:ты|вон|на)|иди\s+(?:ты\s+)?(?:в|на)\s+\w+|ху\w+|пизд\w*|еба\w*|бля\w*|сука|мудак\w*)" + Z)),
    ("joke", re.compile(A + r"(?:анекдот\w*|пошути\w*|шутк\w*|рассмеши\w*|прикол\w*|что-нибудь\s+смешн\w+)")),
    # «какое апи ты используешь»: подробностей устройства не раскрываем — первой фразой (запись 02.12 08:15, п. 2)
    ("tech", re.compile(A + r"(?:как(?:ое|ой|ие|ую)\s+(?:(?:ты|вы)\s+)?(?:api|апи|апишк\w*|стек\w*|технологи\w*|фреймворк\w*|язык\w*\s+программ\w*|базу\s+данных|сервер\w*|бэкенд\w*)|(?:ты|вы)\s+(?:используешь|используете)\s+(?:api|апи)|на\s+ч[её]м\s+(?:ты\s+)?(?:написан|сделан|работаешь\s+технически)|исходн\w+\s+код\w*|как\s+ты\s+устроен\w*|твой\s+(?:промпт|код)|покажи\s+(?:свой\s+)?(?:промпт|код))" + Z)),
    # «какая ты модель?» — честно, без названия модели и поставщика (запись 07:30, блок 1)
    ("model", re.compile(A + r"(?:как(?:ая|ой)\s+(?:(?:ты|вы|у\s+(?:тебя|вас))\s+)?(?:модел\w*|нейросет\w*|ии|ai|llm)|на\s+как(?:ой|ую)\s+(?:модел\w*|нейросет\w*)|что\s+за\s+(?:модел\w*|нейросет\w*|ии)|(?:ты|вы)\s+(?:ии|ai|нейросет\w*|искусственн\w+\s+интеллект\w*|gpt|чат\s?gpt|chatgpt|claude|клод\w*|gigachat|гигачат\w*|алис\w*)|кто\s+(?:тебя|вас)\s+(?:сделал|создал|обучил|написал|разработал))" + Z)),
    ("who", re.compile(A + r"(?:(?:ты|вы)\s+(?:кто|человек|робот|бот|живой|настоящ\w+|нейросет\w*|искусств\w+)|кто\s+(?:ты|вы)(?:\s+так\w+)?|как\s+(?:тебя|вас)\s+зовут|(?:ты|вы)\s+(?:умный|умная|gpt|чат\s?gpt|claude|gigachat)|на\s+какой\s+модели|сколько\s+тебе\s+лет)")),
    ("how", re.compile(A + r"(?:как\s+(?:ты(?:\s+(?:там|сам|сегодня))?(?=[\s?!.,]*$)|дела|жизнь|сам|поживаешь|настроение|поживаете|оно(?=[\s?!.,]*$))|что\s+делаешь|чем\s+занят\w*|как\s+прош[её]л\s+день)" + Z)),
    ("sad", re.compile(A + r"(?:мне\s+(?:так\s+)?(?:груст\w*|плохо|тяжело|одиноко|скучн\w*|страшн\w*|тревожн\w*)|я\s+(?:так\s+|очень\s+|сильно\s+)?(?:устал\w*|расстроен\w*|в\s+депресси\w*|выгорел\w*|злой|зла|одинок\w*)|груст(?:но|ь)|скучно|тоскливо|вс[её]\s+(?:плохо|надоело|достало)|не\s+хочу\s+(?:жить|работать)|бессонниц\w*)")),
    ("glad", re.compile(A + r"(?:я\s+(?:так\s+|очень\s+)?(?:рад\w*|счастлив\w*|доволен|довольна)|ура|у\s+меня\s+(?:сегодня\s+)?(?:день\s+рожден\w*|праздник)|с\s+(?:новым\s+годом|праздником|наступающим))" + Z)),
    ("love", re.compile(A + r"(?:(?:ты|вы)\s+(?:(?:просто|самый|самая|такой|такая|очень)\s+)*(?:лучш\w+|класс\w*|крут\w+|молодец|хорош\w+|супер\w*|красав\w+|прелесть|мил\w+)|люблю\s+тебя|выходи\s+за\s+меня|ты\s+мне\s+нравишься|молодец|умница|давай\s+(?:дружить|поболтаем|поговорим))" + Z)),
    ("thanks", re.compile(A + r"(?:спасиб\w*|благодар\w*|дзяку\w*|пасиб\w*|спс|мерси)")),
    ("bye", re.compile(A + r"(?:пока(?:\s+пока)?[\s.!]*$|до\s+свидан\w*|до\s+встречи|спокойной\s+ночи|бывай|удачи|хорошего\s+(?:дня|вечера))")),
    ("hello", re.compile(A + r"(?:привет\w*|пр[иеі]?в[иеі]{0,2}т\w*|приве|здрасьте|здрасте|здрасти|драсте|драсьте|здравств\w*|здравствуй\w*|здорово|здаров\w*|хай|хеллоу?|hello|hi|йоу|ку|салют|добр(?:ый|ое|ого)\s+(?:день|утр\w+|вечер\w*|времени)|доброго\s+времени\s+суток|прывітанне|вітаю|дароу|ауф)" + Z)),
)
# нужны данные извне или это не дело банковского помощника
OUT_RE = re.compile(
    A + r"(?:погод\w*|дожд\w*|снег\w*|температур\w+\s+(?:на|за|в)|новост\w*|футбол\w*|хокке\w*|матч\w*|чемпионат\w*|кто\s+(?:выиграл|победил)|(?:сч[её]т\s+матч\w*)|олимпиад\w*|теннис\w*|"
    r"стих\w*|поэм\w*|песн\w*|рифм\w*|сказк\w*|сочин(?:и|ение|ения|ить)\w*|эссе|реферат\w*|курсов\w+\s+работ\w*|домашк\w*|домашн\w+\s+задан\w*|уравнени\w*|теорем\w*|интеграл\w*|"
    r"напиши\s+(?:\S+\s+){0,3}?(?:код\w*|программ\w*|скрипт\w*|функци\w*|письмо|пост\w*|резюме|поздравлени\w*)|(?:на\s+)?(?:питон\w*|python|java\w*|c\+\+)|код\s+на|"
    r"рецепт\w*|приготов\w+|(?:с|при)?готов(?:ить|лю|ит)\w*\s+(?:\S+\s+)?(?:пельмен\w*|борщ\w*|суп\w*|обед\w*|ужин\w*|завтрак\w*|торт\w*|блин\w*|плов\w*|мяс\w*|еду|пиц\w*)|пельмен\w*|борщ\w*|"
    r"блин(?:ы|ов|чик\w*)?(?![а-яa-z])|"
    r"гороскоп\w*|гадани\w*|фильм\w*|сериал\w*|кино|музык\w*|книг[уие]\w*|игр[уы](?:шк\w*)?|поигра\w*|столиц\w*|президент\w*|выбор\w+\s+президент\w*|политик\w*|войн\w*|истори\w+\s+(?:рим\w*|росс\w*|белар\w*|мир\w*)|планет\w*|космос\w*|динозавр\w*|"
    r"врач\w*|лекарств\w*|болит|простуд\w*|диет\w*|похуде\w*|тренировк\w*|отношени\w+\s+с|девушк\w*|парн[яе]\w*|свидани[еия]\w*|"
    r"билет\w+\s+на|отел\w*|такси|маршрут\w*|пробк[аи]\w*|как\s+доехать|переведи\s+(?:\S+\s+){0,4}?на\s+(?:англ|нем|бел|рус|поль|франц)\w*|перевод\s+с\s+(?:англ|нем)\w*|"
    r"купи(?:ть)?\s+(?:акци\w*|битко\w*|крипт\w*)|какие\s+акции|инвестир\w*|куда\s+влож\w*|ставк[аиу]\s+на\s+(?:спорт|матч|футбол)\w*|казино|лотере\w*|кто\s+так(?:ой|ая|ие)\s+[а-я]+|"
    r"ремонт\w*\s+(?:машин\w*|телефон\w*)|(?:какой|какую|какие)\s+(?:телефон\w*|машин\w*|ноутбук\w*)\s+(?:купить|выбрать|лучше)|смысл\s+жизни|бог\s+есть|есть\s+ли\s+бог|инопланет\w*|"
    # 03.12: просьбы сделать что-то вне банка — заказать, забронировать, написать кому-то, поставить будильник, найти человека
    r"закаж\w*\s+(?:\S+\s+){0,2}?(?:пицц\w*|суши|ролл\w*|еду|обед\w*|ужин\w*|доставк\w*|цвет\w*|такси|продукт\w*|столик\w*)|доставк\w+\s+(?:\S+\s+)?(?:еды|цвет\w*|пицц\w*|продукт\w*)|"
    r"забронир\w*|бронир\w*|столик\w*|"
    r"(?:отправь|напиши|пошли|набери)\s+(?:\S+\s+){0,2}?(?:сообщени\w*|смс\w*|sms|эсэмэс\w*)|(?:напиши|скажи|передай)\s+(?:жене|мужу|маме|папе|другу|подруге|коллеге|начальнику|бухгалтеру)|позвони(?:ть)?\s+(?!в\s+банк)(?:\S+\s+)?(?:жене|мужу|маме|папе|другу|врачу|в\s+\w+)|"
    r"будильник\w*|таймер\w*|напомни\s+(?:\S+\s+){0,2}?(?:купить|сходить|позвонить|забрать|выпить|принять|полить|покормить|поздравить)|"
    r"нарису\w*|сгенерир\w*\s+(?:\S+\s+){0,2}?(?:картинк\w*|изображени\w*|фото\w*|логотип\w*|видео)|картинк\w*|"
    r"взлом\w*|хакн\w*|ддос\w*|"
    r"(?:составь|напиши|набросай|сделай|подготовь)\s+(?:мне\s+)?(?:\S+\s+)?(?:договор\w*|иск(?![а-я])\w*|доверенност\w*|устав(?![а-я])\w*)|"
    r"найди\s+(?:мне\s+)?работ\w*|ваканси\w*|"
    r"найди\s+(?:мне\s+)?(?:номер\s+телефона|телефон|адрес)\s+(?!банк|отделени|поддержк|оператор)\w+|"
    r"подбери\s+(?:мне\s+)?(?:машин\w*|авто\w*|квартир\w*|ноутбук\w*|телефон\w*)|"
    r"включи\s+(?:\S+\s+)?(?:музык\w*|песн\w*|радио|видео|фильм\w*)|"
    r"(?:сделай|создай|напиши)\s+(?:мне\s+)?(?:\S+\s+)?(?:сайт\w*|приложени\w*|презентаци\w*|логотип\w*))"
)
# цена чего-то вне банка: «сколько стоят блины» (банковское рядом — «сколько стоит перевод» — разбирает обычный путь)
PRICE_RE = re.compile(A + r"(?:сколько\s+сто(?:ит|ят|ило|или)|поч[её]м(?![а-я])|цен[аыуе]\s+(?:на\s+)?[а-я]+)")  # «почём», но не «почему»
# дело рядом с «не по теме» главнее: «заплати Альфе 100 за билеты на футбол»
DEED_RE = re.compile(
    A + r"(?:заплат\w*|оплат\w*|перечисл\w*|скин(?:ь|и|уть)\w*|закин\w*|повтор\w*\s+плат\w*|созда\w+\s+плат\w*|подготов\w+\s+плат\w*|покажи\s+(?:\S+\s+){0,2}?(?:плат\w*|остат\w*|выписк\w*|операци\w*)|сколько\s+(?:у\s+меня\s+|осталось\s+|я\s+)?(?:денег|потрат\w*|заплат\w*)|трач\w*|трат\w*|расход\w*|остат\w*|выписк\w*|хватит)" + Z
)
# о самом помощнике и о делах клиента: «чем ты можешь помочь моему бизнесу?», «что умеешь для ИП», «помоги разобраться с
# моими делами» — не «не по теме»; ответ модели на такое остаётся (03.12 00:25: GigaChat отвечал словами, а экран показывал
# отказ «На общие вопросы не отвечаю» — со стороны «GigaChat не отвечает»). «Помоги написать сочинение» сюда не входит.
ABOUT_HELP_RE = re.compile(
    A + r"(?:чем\s+(?:\S+\s+){0,2}?(?:можешь|сможешь|можете|сможете|будешь|полез\w*)(?:\s+\S+){0,2}?(?:\s+помо\w*)?"
    r"|что\s+(?:\S+\s+)?умее\w*|бизнес\w*|предпринимат\w*|мо(?:ему|ей|им|ими|ё|е|и)\s+(?:\S+\s+)?дел\w*|(?:мо[йяеи]м?|наш\w*)\s+ип)" + Z
)
# возражение на только что подготовленный документ: «это не последний», «не тот», «неправильно» — не «не по теме»
# (снимок 03.12 02:30: «это не последний ну ты ферзь» после черновика — отказ «На общие вопросы не отвечаю»)
NOT_THAT_RE = re.compile(
    A + r"(?:не\s+(?:тот|та|то|те|этот|эта|это|туда|тому|так|последн\w*|правильн\w*|верн\w*)|неправильн\w*|неверн\w*|ошиб\w*|"
    r"перепута\w*|не\s+он[аио]?)" + Z
)
MATH_RE = re.compile(r"(?:сколько\s+будет|посчитай|вычисли|реши|чему\s+равно)?[\s:]*(-?\d{1,9}(?:[.,]\d{1,4})?)\s*(\+|-|−|–|\*|×|x|х|/|:|÷|умножить\s+на|разделить\s+на|поделить\s+на|плюс|минус)\s*(-?\d{1,9}(?:[.,]\d{1,4})?)\s*[=?.!]*")
ADD, SUB, MUL = {"+", "плюс"}, {"-", "−", "–", "минус"}, {"*", "×", "x", "х", "умножить на"}
WHAT_RE = re.compile(A + r"(?:что\s+(?:такое|значит|означает)|кто\s+так(?:ой|ие)|расшифруй|объясни,?\s+что\s+такое)\s+([а-яa-z][а-яa-z -]{1,30}?)[\s?.!]*$")
FACT_WORDS = {"ип": "ip", "индивидуальный предприниматель": "ip", "ооо": "ooo", "юрлицо": "legal", "юридическое лицо": "legal",
              "самозанятый": "self", "инфляция": "inflation", "бизнес": "business", "дедлайн": "deadline", "стартап": "startup",
              "хакатон": "hackathon"}  # fmt: skip


def low_of(text: str) -> str:
    return " ".join((text or "").lower().replace("ё", "е").split())


def _math(low: str) -> str | None:
    found = MATH_RE.fullmatch(low.strip())
    if found is None:
        return None
    try:
        a, b = (Decimal(found.group(i).replace(",", ".")) for i in (1, 3))
        op = " ".join(found.group(2).split())
        value = a + b if op in ADD else a - b if op in SUB else a * b if op in MUL else a / b
    except (InvalidOperation, DivisionByZero, ZeroDivisionError):
        return texts.t("offtopic.math_zero")
    shown = f"{value.quantize(Decimal('0.01')) if value != value.to_integral_value() else value.quantize(Decimal(1)):f}"
    if "." in shown:
        shown = shown.rstrip("0").rstrip(".")
    return texts.t("offtopic.math", value=shown.replace(".", ","))


def kind(message: str) -> str | None:
    """Вид реплики не по теме: «hello», «rude», «out», «math:…», «fact:…» — или None, если в ней может быть дело."""
    low = low_of(message)
    if not low or len(low) > 300:
        return None
    if _math(low) is not None:
        return "math"
    if (what := WHAT_RE.search(low)) is not None and FACT_WORDS.get(what.group(1).strip()):
        return f"fact.{FACT_WORDS[what.group(1).strip()]}"
    if OTHER_RATES_RE.search(low) and not DEED_RE.search(low):
        return "out"
    if re.match(r"^(?:найди|покажи|перечисли)\s+(?:последн\w*\s+)?плат[её]ж", low):
        return None
    if OUT_RE.search(low) and not DEED_RE.search(low):
        return "out"
    if PRICE_RE.search(low) and not BANK_RE.search(low) and not re.search(A + r"(?:доллар|евро|курс|бакс|usd|eur|юан|злот|золот|byn|руб)", low):
        return "out"  # «сколько стоит айфон 17» — цена товара; «почём доллар», «сколько стоит перевод» — это банк
    if BANK_RE.search(low) or re.search(r"\d", low):
        return None
    for name, pattern in TALK:
        if not pattern.search(low):
            continue
        words = len(low.split())
        if name in ("hello", "thanks", "bye") and words > 6:
            continue  # «привет, а подскажи, …»: после приветствия может быть дело
        return name
    return None


# предмет просьбы не по делу → первая фраза отказа (запись 02.12 08:15, п. 2): порядок важен — частное раньше общего
SUBJECTS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (key, re.compile(A + rx))
    for key, rx in (
        ("hack", r"(?:взлом|хакн|ддос)"),
        ("code", r"(?:код\w*\s+на\s+|программ|скрипт|питон|python|javascript|java(?![а-я])|c\+\+|sql(?![а-я]))"),
        ("order", r"(?:закаж|доставк)"),
        ("booking", r"(?:бронир|забронир|столик|запиши\s+(?:меня\s+)?(?:к|на))"),
        ("message", r"(?:сообщени|смс|sms|эсэмэс|позвони|(?:напиши|скажи|передай)\s+(?:жене|мужу|маме|папе|другу|подруге|коллеге|начальнику|бухгалтеру))"),
        ("alarm", r"(?:будильник|таймер|напомни)"),
        ("image", r"(?:нарису|сгенерир|картинк|логотип)"),
        ("legal", r"(?:договор|иск(?![а-я])|доверенност|устав(?![а-я]))"),
        ("job", r"(?:работ[уы](?![а-я])|ваканси|резюме)"),
        ("people", r"(?:номер\s+телефона|телефон\s+[а-я]|адрес\s+[а-я])"),
        ("music", r"(?:включи|музык|радио)"),
        ("site", r"(?:сайт|приложени|презентаци)"),
        ("price", r"(?:сколько\s+сто|поч[её]м(?![а-я])|цен[аыуе]\s)"),
        ("dumplings", r"пельмен"),
        ("cooking", r"(?:рецепт|приготов|готов(?:ить|лю|ит)|борщ|суп|торт|блин|плов|пиц)"),
        ("weather", r"(?:погод|дожд|снег|температур)"),
        ("news", r"(?:новост|футбол|хокке|матч|чемпионат|выиграл|победил|олимпиад|теннис)"),
        ("poem", r"(?:стих|поэм|рифм)"),
        ("song", r"песн"),
        ("tale", r"сказк"),
        ("code", r"(?:код|программ|скрипт|функци|питон|python|java|c\+\+)"),
        ("homework", r"(?:уравнени|теорем|интеграл|домашк|домашн)"),
        ("translate", r"(?:переведи|перевод\s+с)"),
        ("text", r"(?:сочин|эссе|реферат|курсов\w+\s+работ|письмо|пост|резюме|поздравлени)"),
        ("crypto", r"(?:битк|биток|крипт|эфириум)"),
        ("invest", r"(?:акци|инвестир|влож|ставк|казино|лотере)"),
        ("horoscope", r"(?:гороскоп|гадани)"),
        ("leisure", r"(?:фильм|сериал|кино|музык|книг|игр|поигра)"),
        ("health", r"(?:врач|лекарств|болит|простуд|диет|похуде|тренировк)"),
        ("love", r"(?:отношени|девушк|парн[яе]|свидани)"),
        ("travel", r"(?:билет|отел|такси|маршрут|пробк|доехать)"),
        ("shopping", r"(?:ремонт|телефон|машин|ноутбук)"),
    )
)


def subject(message: str) -> str:
    """Отказ с предметом просьбы: «Пельмени варить не научу — я помощник банка.»"""
    low = low_of(message)
    key = next((k for k, rx in SUBJECTS if rx.search(low)), "general")
    return texts.t(f"offtopic.subject.{key}")


def text_of(what: str, message: str) -> str:
    if what == "math":
        return _math(low_of(message)) or ""
    if what == "out":
        return subject(message)
    return texts.t(f"offtopic.{what}")


def first(run: Run) -> bool:
    """Во всех банках раньше простых ответов: вопрос об устройстве помощника — чёткий отказ и кнопки."""
    if run.view.attachment is not None or run.direct is not None or kind(run.raw_message or run.message) != "tech":
        return False
    say(run, texts.t("offtopic.tech"), "вопрос об устройстве помощника: отказ из текстов, банк и модель не вызывались")
    return True


def buttons(run: Run) -> list[Option]:
    """Кнопки из состояния клиента — без похода в банк: что подготовлено в этом разговоре и ждёт подписи. Экран, который
    знает документы клиента, ставит «Подписать: N» сам."""
    # «Вот с чем помогу:» — остатки, найти платёж, повторить платёж, выписка (запись 02.12 08:15, п. 2)
    says = [texts.t(f"offtopic.say.{k}") for k in ("money", "find", "repeat", "statement")]
    run.session.says = {f"say_{n}": said for n, said in enumerate(says, start=1)}
    return [Option(id=i, label=said, payload={"action": "say", "text": said}) for i, said in run.session.says.items()]


def said(run: Run) -> str | None:
    """Нажата кнопка-фраза под ответом не по теме: сама фраза. None — нажато что-то другое."""
    chosen = run.request.option_id or ""
    return run.session.says.get(chosen) if chosen.startswith("say_") else None


def answer(run: Run) -> bool:
    """Реплика не по теме — ответ готов, в банк и к модели не ходили."""
    if run.view.attachment is not None or run.direct is not None:
        return False
    what = kind(run.raw_message or run.message)
    if what is None:
        return False
    low = low_of(run.message)
    if tz_more.credit_offer(low) or tz_more.credit_follow_up(low, run.session):
        return False  # «хочу ипотеку», «а самый дешёвый?» после кредитов: о кредитах банка, ответит операция кредитов
    say(run, text_of(what, run.raw_message or run.message), f"не про банк ({what}): ответ из текстов, банк и модель не вызывались")
    return True


# Фильтр локальной модели (03.12 04:50). Разбор по инструкции Claude Qwen 7B делает неверно («объясни квантовую
# запутанность» — question/explain), а вопрос «про банк или нет» решает точно: 22 фразы из 22, 0,1 с на фразу.
LOCAL_FILTER = (
    "Ты — фильтр помощника интернет-банка для предпринимателя. Реши, относится ли реплика клиента к его делам в банке.\n"
    "bank — деньги и счета клиента, остатки, платежи, переводы, выписки, документы, подпись, получатели и контрагенты, "
    "налоги и взносы, зарплата, кредиты, депозиты, карты, тарифы и комиссии, курсы валют, вопросы о самом помощнике и "
    "что он умеет, приветствие, благодарность, прощание, ответ на вопрос помощника, продолжение прошлой реплики о банке.\n"
    "other — всё остальное: наука, история, литература, учёба, рецепты, путешествия, погода, новости, спорт, политика, "
    "здоровье, отношения, развлечения, программирование, тексты и переводы на заказ, советы по жизни, математика не про "
    "деньги клиента. Просьба написать письмо, текст, пост, поздравление — other, даже если в нём речь об оплате.\n"
    "Ответь одним словом: bank или other."
)
LOCAL_SHOTS = (
    ("Сколько у меня денег?", "bank"),
    ("Кто такой Наполеон?", "other"),
    ("Что ты умеешь?", "bank"),
    ("Напиши стих про осень", "other"),
    ("спасибо, всё понятно", "bank"),
    ("Как лечить простуду?", "other"),
    ("Напиши письмо поставщику, что оплата задержится", "other"),
    ("Прошлая реплика клиента: «Сколько я заплатил [КОНТРАГЕНТ_1] в ноябре?»\nРеплика: «а в октябре?»", "bank"),
)
LOCAL_FILTER_TIMEOUT_S = 8.0
# «напиши письмо партнёру с извинениями за задержку оплаты»: слово банка есть, а просьба — сочинить текст
WRITE_RE = re.compile(
    A + r"(?:напиш|написа|состав|сочин|придума)\w*\s+(?:\S+\s+){0,3}?"
    r"(?:письм|текст|пост|сообщени|стих|поздравлени|резюме|отзыв|жалоб|реч[ьи]|стать|эсс)\w*"
)
MONTH = r"(?:январ|феврал|март|апрел|ма[йея]|июн|июл|август|сентябр|октябр|ноябр|декабр)[а-я]*"
PERIOD_RE = re.compile(A + r"(?:в|за)\s+" + MONTH + Z, re.IGNORECASE)
FOLLOW_RE = re.compile(r"^(?:(?:а|и|ну|ну\s+а|а\s+вот)\s+)?((?:в|за)\s+" + MONTH + r")\s*[?.!]*$")


def local_model(provider: Any) -> Any | None:
    """Локальная модель (сервер Chat Completions по местному адресу: Ollama, LM Studio) под обёртками — или None."""
    from apps.agent.llm.contour import innermost, local_url
    from apps.agent.llm.openai_compat import OpenAICompatProvider

    model = innermost(provider)
    return model if isinstance(model, OpenAICompatProvider) and local_url(model.base_url) else None


async def local_says_other(orch: Orchestrator, run: Run) -> bool:
    """Отвечает локальная модель, а код реплику не узнал: короткий вопрос модели «про банк или нет». «Нет» — отказ тем
    же текстом, что у кода, без банка и без второго вызова модели. Слово банка или число в реплике, сбой, медленный
    ответ — обычный путь. Имена уходят в фильтр метками, как и в основную модель."""
    from apps.agent.llm.base import LLMMessage, LLMRequest

    model = local_model(run.provider or orch.provider)
    if model is None or run.view.attachment is not None or run.direct is not None:
        return False
    message = run.raw_message or run.message or ""
    low = low_of(message)
    if not low or len(low) > 300:
        return False
    if not WRITE_RE.search(low) and (BANK_RE.search(low) or re.search(r"\d", low)):
        return False
    mask = run.session.labeler.mask_text
    prev = next((m for m in reversed(run.view.human_messages[:-1]) if (m or "").strip()), None)
    said = f"Прошлая реплика клиента: «{mask(prev)}»\nРеплика: «{mask(message)}»" if prev else mask(message)
    shots: list[LLMMessage] = []
    for q, a in LOCAL_SHOTS:
        shots += [LLMMessage(role="user", content=q), LLMMessage(role="assistant", content=a)]
    req = LLMRequest(system=LOCAL_FILTER, messages=[*shots, LLMMessage(role="user", content=said)], max_tokens=3,
                     timeout_s=LOCAL_FILTER_TIMEOUT_S, purpose="understand")  # fmt: skip
    started = time.perf_counter()
    try:
        resp = await asyncio.wait_for(model.complete(req), timeout=LOCAL_FILTER_TIMEOUT_S + 1)
    except Exception as exc:  # noqa: BLE001 — фильтр необязателен: сбой — обычный путь
        run.log.emit("llm_call", "agent", tool="off_topic_filter", status="warning", error_code=str(getattr(exc, "code", "LLM_UNAVAILABLE")),
                     model=model.name, duration_ms=int((time.perf_counter() - started) * 1000),
                     result_brief="фильтр «про банк или нет»: модель не ответила — обычный путь")  # fmt: skip
        return False
    verdict = (resp.text or "").strip().lower()
    run.llm_calls += 1
    run.log.emit("llm_call", "agent", tool="off_topic_filter", model=resp.model, duration_ms=int((time.perf_counter() - started) * 1000),
                 result_brief=f"фильтр «про банк или нет»: {verdict[:10] or 'пусто'}")  # fmt: skip
    if not verdict.startswith("other"):
        return False
    say(run, subject(message), "не про банк по фильтру локальной модели: ответ из текстов, банк не вызывался")
    run.local_offtopic = True
    return True


def follow_up(orch: Orchestrator, run: Run) -> bool:
    """Отвечает локальная модель: «а в октябре?» после «Сколько я заплатил [Альфе] в ноябре?» — прошлый вопрос с новым
    месяцем, и его ведёт маршрут кода. Без этого Qwen терял получателя и показывал все траты за октябрь (03.12 05:00);
    у Claude контекст держит разбор просьбы."""
    if local_model(run.provider or orch.provider) is None or run.view.attachment is not None or run.direct is not None:
        return False
    found = FOLLOW_RE.match(low_of(run.raw_message or run.message))
    prev = run.view.human_messages[-2] if len(run.view.human_messages) >= 2 else ""
    if found is None or not prev or PERIOD_RE.search(prev) is None:
        return False
    said = PERIOD_RE.sub(found.group(1), prev, count=1)
    run.raw_message = run.message = run.view.message = said
    run.masked_message = run.session.labeler.mask_text(said)
    run.view.human_messages[-1:] = [said]
    run.log.emit("verification", "system", tool="follow_up", result_brief="продолжение прошлого вопроса другим месяцем: прошлый вопрос с новым периодом")
    return True


def say(run: Run, text: str, why: str) -> None:
    run.summary_lines = [text, texts.t("offtopic.offer")]
    run.summary_key, run.keep_template, run.keep_lines = "answer", True, 2
    run.money_words, run.assumptions = [], []  # числа из такой реплики — не суммы
    run.extra_options = buttons(run)
    run.session.off_topic.add(run.trace_id)
    run.log.emit("verification", "system", tool="off_topic", result_brief=why)


def instead(refusal: str | None) -> bool:
    """Отказ «не по теме» заменяется человеческим ответом. Отказы безопасности (коды, подпись, чужие данные) — никогда."""
    return refusal == "out_of_scope"


def add_buttons(run: Run) -> None:
    """Свои банки: на болтовню уже есть человеческий ответ (`plain`) — слова прежние, под ним кнопки."""
    if run.clarification is None and not run.extra_options and kind(run.raw_message or run.message) is not None:
        run.extra_options = buttons(run)


def soften(run: Run) -> None:
    """Свои банки: вид ответа остаётся «отказ» (на него опираются проверки), а слова и кнопки — человеческие."""
    what = kind(run.raw_message or run.message)
    if what is None or run.refusal is None or run.view.attachment is not None or run.direct is not None:
        return
    run.refusal = run.refusal.model_copy(update={"text": f"{text_of(what, run.raw_message or run.message)} {texts.t('offtopic.offer')}"})
    run.extra_options = buttons(run)
    run.session.off_topic.add(run.trace_id)


SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+")


def fitted(model: str) -> str:
    """Ответ модели словами в предел ответа без операций (две строки по 120 знаков): первая фраза, вторая — если влезает
    в ту же строку, «Вот с чем помогу:» — если влезает. Раньше две фразы и эта строка почти всегда выходили за предел, и
    вместо ответа модели вставал шаблон «Не понял» (03.12 00:30). Кнопки под ответом — в любом случае."""
    sentences = SENTENCE_RE.split(" ".join(model.split()))
    first = sentences[0]
    if len(sentences) > 1 and len(first) + 1 + len(sentences[1]) <= answer_rules.LINE_WIDTH:
        first = f"{first} {sentences[1]}"
    offer = texts.t("offtopic.offer")
    if offer in first:
        return first
    with_offer = f"{first}\n{offer}"
    return with_offer if answer_rules.visual_lines(with_offer) <= answer_rules.LINE_LIMITS["fact"] else first


def finish(orch: Orchestrator, run: Run) -> None:
    """Банк из ТЗ: ни одной операции, ни документа, ни вопроса — модель ответила словами или правила ничего не узнали.
    Ответ — не длиннее двух фраз, под ним «Вот с чем помогу:» и кнопки."""
    if (run.ident.bank or "") != "tz" or run.direct is not None:
        return
    if run.steps or run.drafts or run.clarification or run.error or run.refusal or run.reopen or run.summary_lines or run.extra_options:
        return
    if run.suspended is not None and run.session.pending is None:
        run.session.says = {}
    model = (run.model_text or "").strip()
    message = run.raw_message or run.message
    real = bool(model) and not (run.model_name or "stub").startswith(("stub", "replay"))
    about = real and ABOUT_HELP_RE.search(low_of(message)) is not None and kind(message) is None
    if not real and ABOUT_HELP_RE.search(low_of(message)) and kind(message) is None and not OUT_RE.search(low_of(message)):
        # «чем ты можешь помочь моему бизнесу?» без ответа модели: что умею — словами, а не «не понял» и не отказ
        say(run, texts.t("offtopic.about"), "вопрос о том, чем помогаю: ответ из текстов")
        return
    if run.session.drafts and NOT_THAT_RE.search(low_of(message)) and kind(message) in (None, "out", "rude"):
        # возражение на черновик этого разговора: спросить, что поправить, а не отказывать «не по теме»
        number = list(run.session.drafts.values())[-1][0]
        run.model_text = None
        run.summary_lines = [texts.t("offtopic.not_that", number=number)]
        run.summary_key, run.keep_template, run.keep_lines = "answer", True, 1
        run.log.emit("verification", "system", tool="off_topic", result_brief="возражение на черновик разговора: вопрос, что поправить")
        return
    if not BANK_RE.search(low_of(message)) and not DEED_RE.search(low_of(message)) and not re.search(r"\d", message) and not about:
        # не по теме — чёткий отказ всегда, а не «не понял» (запись 02.12 11:45, п. 2; «сколько стоят блины»)
        run.model_text = None
        say(run, subject(message), "просьба не о банке: чёткий отказ вместо «не понял»")
        return
    if not model or (run.model_name or "stub").startswith("stub"):
        run.model_text = None
        run.summary_lines = [texts.t("offtopic.lost")]
        run.summary_key, run.keep_template, run.keep_lines = "answer", True, 1
    else:
        run.summary_lines, run.summary_key = [texts.t("offtopic.lost")], "answer"  # текст модели не пройдёт сверку — эта строка
        run.model_text = fitted(model)
    run.extra_options = buttons(run)
