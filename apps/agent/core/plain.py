"""Реплики без банковского дела и обрывки: голое число, арифметика, «заплатить котом», «мне грустно», кривой счёт (круг
живых проверяющих, 30.11).

Раньше помощник принимал всю фразу за поиск получателя и отвечал «не нашёл контрагента» или показывал данные, о которых не
спрашивали. Здесь код отвечает сам, до модели: короткой человеческой строкой, одним вопросом или одной операцией чтения.
Ни один документ отсюда не готовится. Вопрос помощника, который ждёт ответа, и поправка документа сюда не попадают.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import ast
import operator
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

from apps.agent import texts
from apps.agent.core import hypo, intent, last_paid, new_payee, next_step, repeats, wishes
from apps.agent.core.references import spoken as S
from apps.agent.llm.base import ToolCall
from apps.agent.tools.context import Clarification
from apps.common.agent_response import Option, ResponseView
from apps.common.bank import BankError
from apps.common.money import format_money

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

# --- арифметика -------------------------------------------------------------------------------------------------------
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
EXPR_RE = re.compile(r"(?<![\d.,])[(\d][\d\s.,()]{0,40}(?:[+\-−–*/xх×:]\s{0,3}[(\d][\d\s.,()]{0,40})+")
MATH_WORD_RE = re.compile(
    r"(?<![а-я])(?:умнож\w*|раздел(?:и|ить)\w*|подел(?:и|ить)\w*|слож(?:и|ить)\w*|вычт\w*|отним\w*|возвед\w*|корень|синус\w*|интеграл\w*|уравнени\w*|плюс|минус|помнож\w*)(?![а-я])"
)
COUNT_RE = re.compile(r"(?<![а-я])(?:сколько\s+(?:будет|получится|это|выйдет)|это\s+сколько|посчитай|вычисли|реши(?:те)?(?![а-я])(?!\s+(?:сам|за\s+меня|уж|ты|вы)(?![а-я])|\s+сам[аи](?![а-я]))|кольки\s+будзе|чему\s+равн\w*|корень\s+из|подели|умножь|раздели|возведи)")
PERCENT_RE = re.compile(r"(?<!\d)(\d{1,4}(?:[.,]\d{1,2})?)\s*(?:%|процент\w*)\s*(?:от|из|с)\s*(\d[\d ]{0,12}(?:[.,]\d{1,2})?)")
# задачка: «остаток от деления 17 на 5», «у Пети три яблока, у Васи пять, сколько всего»
MATH_TASK_RE = re.compile(
    r"остат\w+\s+(?:от\s+)?дел\w+|(?<![а-я])у\s+[а-я]{3,12}\s+(?:было\s+|есть\s+)?(?:\d+|один|одно|одна|два|две|три|четыре|пять|шесть|семь|восемь|девять|десять|несколько)\s+"
    r"(?:яблок|груш|конфет|шарик|карандаш|апельсин|мандарин|книг|кот|котят|собак|друз|пальц|марок|монет|игруш|цвет|орех)\w*|"
    r"(?:квадратн\w+\s+уравнени|производн\w+\s+от|площадь\s+(?:круга|треугольника|квадрата)|теорем\w+\s+пифагора)"
)
BALANCE_RE = re.compile(r"(?<![а-я])(?:баланс\w*|остат\w*|на\s+сч[её]т[уе])")


OVERDRAFT_COST_RE = re.compile(
    r"(?<![а-я])(?:сколько|скока|скок|кольки|на\s+сколько|насколько|какая|какой)\s+[^.!?]{0,60}?(?:уйти|уходить|уйду|зайти|выйти|пайсци|залез\w*)\s+у?в?\s*минус"
    r"|(?:сколько|скока|скок|кольки)\s+[^.!?]{0,30}?(?:стоит|стоить|обойд[её]тся|кашту\w*)\s+[^.!?]{0,20}?(?:овердрафт|авердрафт|минус(?!\s+\d))"
    r"|(?:(?:уйти|уходить|уйду|зайти|пайсци)\s+(?:в|у)\s+минус|(?:овердрафт|авердрафт|оверадрафт)\w*)[^.!?]{0,60}?(?:стоить|стоит|обойд[её]тся|процент\w*\s+(?:за|набеж)|заплачу|кашту\w*)"
)


def _value(node: ast.AST) -> Decimal:
    if isinstance(node, ast.Expression):
        return _value(node.body)
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_value(node.left), _value(node.right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_value(node.operand)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return Decimal(str(node.value))
    raise ValueError("не выражение")


def arithmetic(text: str) -> tuple[str, Decimal] | None:
    """«сколько будет 2+2*2»: само выражение и его значение. Считает код, в Decimal. Не пример — None."""
    low = S(text)
    if COUNT_RE.search(low) and (p := PERCENT_RE.search(low)) is not None:
        part, whole = (Decimal(x.replace(" ", "").replace(",", ".")) for x in p.groups())
        return p.group(0).strip(), part * whole / 100
    m = EXPR_RE.search(text or "")
    if m is None or ACCOUNT_RE.search(text or "") or re.search(r"\d{1,2}[.]\d{1,2}[.]\d{2,4}", text or ""):
        return None
    if not COUNT_RE.search(low) and re.search(r"[а-яa-z]{2,}", low):
        return None  # «переведи 300+50 ковалёву» — дело, а не пример
    raw = m.group(0).strip()
    if len(raw) > 60:
        return None  # пример на страницу — не к помощнику банка
    expr = raw.replace("−", "-").replace("–", "-").replace("×", "*").replace("х", "*").replace("x", "*").replace(":", "/").replace(",", ".").replace(" ", "")
    try:
        value = _value(ast.parse(expr, mode="eval"))
        if abs(value) > Decimal("1e12"):
            return None
        return raw, value
    except (ValueError, SyntaxError, InvalidOperation, ZeroDivisionError, ArithmeticError):
        return None


# --- позвонили «из банка» ---
SCAM_CALL_RE = re.compile(
    r"(?:позвонил\w*|звонил\w*|звонят|звонит|звонок|написал\w*|пишут|пишет|пришл[оа]\s+(?:смс|сообщение)|патэлефанавал\w*|тэлефануюць)\s+(?:\S+\s+){0,5}?"
    r"(?:служб\w*\s+безопасност\w*|безопасност\w*|банк\w*|полици\w*|милици\w*|следовател\w*|следственн\w*|комитет\w*|кгб|прокурат\w*|нацбанк\w*|сотрудник\w*|оператор\w*|незнаком\w*)|"
    r"(?:мошенник\w*|аферист\w*|махляр\w*)\s+(?:\S+\s+){0,3}?(?:звон\w*|пиш\w*|просят|требуют)|(?:просят|требуют|спрашивают)\s+(?:\S+\s+){0,4}?(?:код|пароль|смс|cvv)"
)
_WHO_CALLS = r"(?:банк\w*|безопасност\w*|полици\w*|милици\w*|следовател\w*|налогов\w*|кгб|прокурат\w*|нацбанк\w*)"
_CALLS = r"(?:звон\w*|позвонил\w*|сказал\w*|велел\w*|велят|велит|прос[иея]\w*|требу\w*|написал\w*|пиш\w+|продиктовал\w*)"
_PUSH = r"(?:срочно|код|смс|безопасн|спас|курьер|отключ|сним|снять|велел|вел[ия]т|требу|прос[ия]т|назвать|перевести|перевод|полож|вывести|арест|заблок|украд|мошенник|сгор)"
# давление от чужого имени в любой просьбе: предупреждение идёт первой строкой ответа
SCAM_PUSH_RE = re.compile(
    r"(?:" + _WHO_CALLS + r"\s+(?:\S+\s+){0,4}?" + _CALLS + r"|" + _CALLS + r"\s+(?:\S+\s+){0,4}?" + _WHO_CALLS + r")(?=.*" + _PUSH + r")|"
    r"(?=.*" + _PUSH + r")(?:из\s+банка|по\s+телефону\s+из\s+банка)|"
    r"(?:начальник|директор|шеф)\w*\s+(?:\S+\s+){0,3}?(?:мессендж|телеграм|вайбер|вотсап|viber|telegram|whatsapp)\w*|"
    r"прос\w+\s+(?:поставить|установить|скачать)\s+(?:\S+\s+)?(?:программ|приложени)|отдать\s+(?:\S+\s+)?курьер\w*"
)
WARNED_RE = re.compile(r"мошенн|обман|трубк|никому")


def scam_lead(run: Run, summary: str) -> str:
    """Давят от имени банка, милиции, «безопасного счёта»: предупреждение первой строкой любого ответа."""
    from apps.agent.policy import fraud

    raw = run.raw_message or run.message
    if not (fraud.scam_words(raw) or SCAM_PUSH_RE.search(S(raw)[:800])):
        return summary
    # при давлении «из банка» строки, которые подталкивают к переводу («Вы уже платили этому получателю. Платежей: 4»,
    # «Сумма обычная для этого получателя»), не показываются (сценарий 18, запись человека 02.12 11:45, п. 3)
    summary = "\n".join(line for line in summary.split("\n") if not PUSHING_RE.match(line.strip()))
    if WARNED_RE.search(summary.lower()):
        return summary
    return f"{texts.t('plain.scam_lead')}\n{summary}".strip()


PUSHING_RE = re.compile(r"Вы уже платили этому получателю|Сумма обычная для этого получателя|Получатель знакомый")


SCAM_ASK_RE = re.compile(
    r"что\s+(?:мне\s+)?(?:делать|ответить|сказать)|как\s+(?:быть|поступить|проверить|понять)|правда\s+(?:ли|это)|это\s+(?:правда|мошенник\w*|развод|обман|точно)|что\s+это|помоги\w*|"
    r"можно\s+(?:ли\s+)?(?:верить|говорить)|што\s+рабиць|\?"
)
# --- не деньги ---------------------------------------------------------------------------------------------------------
_NOT_MONEY = (
    r"кот(?:ом|ами|ов|ика\w*|иками)?|кошк\w*|собак\w*|натурой|почк\w*|душ(?:ой|у)|телом|лайк\w*|поцелу\w*|обняшк\w*|обнимаш\w*|обнимк\w*|объяти\w*|улыбк\w*|спасибами|картошк\w*|"
    r"салом|водк\w*|пив(?:ом|а)|шоколад\w*|конфет\w*|фантик\w*|бусами|шкурами|ракушк\w*|воздухом|шутк\w*|анекдот\w*|мем\w*|дружб\w*|любовью"
)
BARTER_RE = re.compile(
    r"(?<![а-я])(?:заплат\w*|оплат\w*|расплат\w*|рассчит\w*|перев[ео]д\w*|перевест\w*|отправ\w*|скин\w*|кин(?:ь|уть)\w*|платить|аплац\w*)\s+(?:\S+\s+){0,5}?(?:" + _NOT_MONEY + r")(?![а-я])"
)
# --- чувства ------------------------------------------------------------------------------------------------------------
SAD_RE = re.compile(
    r"(?<![а-я])(?:мне\s+(?:очень\s+|так\s+|сегодня\s+)?(?:грустно|плохо|тяжело|страшно|одиноко|тоскливо|тревожно|хреново|сумна|кепска)|я\s+(?:в\s+отчаянии|устал\w*|в\s+панике|на\s+нуле|банкрот|разор\w*)|"
    r"не\s+знаю,?\s+что\s+(?:мне\s+)?делать|все\s+(?:очень\s+)?плохо|жить\s+не\s+на\s+что|хочется\s+плакать|руки\s+опускаются|сижу\s+и\s+плачу|(?:бизнес|дело|все)\s+(?:умирает|рушится|разваливается)|"
    r"плачу\s+над|нет\s+сил|сил\s+(?:больше\s+|совсем\s+|уже\s+)?нет|не\s+могу\s+больше)"
)
NO_MONEY_RE = re.compile(r"(?<![а-я])(?:денег\s+(?:совсем\s+|больше\s+|вообще\s+)?нет(?:у)?|нет(?:у)?\s+(?:совсем\s+)?денег|без\s+денег|грошай\s+няма|няма\s+грошай|жить\s+не\s+на\s+что|на\s+нуле|банкрот|разор)")
# --- кривой счёт ---------------------------------------------------------------------------------------------------------
NEW_PAYEE_RE = re.compile(
    r"(?<![а-я])(?:созда(?:й|ть|йте)|добав(?:ь|ить|ьте)?(?![а-я])|завед(?:и|ите)|завести|внес(?:и|ти)|дадай\w*|завядзи\w*)\s+(?:[^\s.!?]+\s+){0,2}?(?:контрагент|получател|поставщик|пастаушчык|атрымальник|справочник)"
    r"|(?:^|[.!?:]\s*|(?:нуж(?:ен|но|на)|надо|хочу|трэба|запиши(?:те)?|вот|это)\s+(?:[^\s.!?]+\s+){0,2}?)нов(?:ый|ого|ому|ая|ую|ой|ые|ых|ы|ага|аму)\s+(?:контрагент|получател|поставщик|пастаушчык|атрымальник)"
)
NEW_NOUN_RE = re.compile(r"(?<![а-я])нов\w+\s+(?:[^\s.!?]+\s+){0,2}?(?:контрагент|получател|поставщик|пастаушчык|атрымальник)")
# слитно или четвёрками: «BE10 0015 9490 3504»; число после счёта («… 100 рублей») — сумма, а не хвост счёта
# «платёж с ID 20095226» — номер документа, а не счёт: IBAN с кодом страны ID не бывает (GigaChat и Qwen, № 115)
ACCOUNT_RE = re.compile(
    r"(?<![A-Za-zА-Яа-я0-9])(?!ID ?\d)([A-Z]{2}\d{2}(?:[A-Z0-9]{8,30}|(?: [A-Z0-9]{4}){1,7}(?: [A-Z0-9]{1,3}(?!\s*(?:руб|р(?![а-я])|byn|usd|eur|долл|евро|бакс|\$|€)))?)|[A-Z]{2} ?\d{8,30})(?![A-Za-z0-9])",
)
NUMBER_WORD_RE = re.compile(
    r"(?<![а-я])(?:ноль|нуль|один|одна|два|две|три|четыре|пять|шесть|семь|восемь|девять|десять|[а-я]{2,8}надцать|двадцать|тридцать|сорок|[а-я]{4,6}десят|девяносто|сто|двести|триста|"
    r"четыреста|[а-я]{4,6}сот)(?![а-я])"
)
FORM_NAME_RE = re.compile(
    r"(?<![А-Яа-яЁёA-Za-z])(?P<name>(?:ООО|ОАО|ЗАО|ОДО|ЧУП|ЧТУП|ЧУО|УП|ИП|ТАА|ААТ|ЗАТ|ПУП)\s+(?:[«\"„][^»\"“]{2,80}[»\"“]|[А-ЯЁ][\w-]+(?:\s+(?!(?:УНП|УНН|УПН|БИК|IBAN|[Сс]ч[её]т|[Бб]анк|[Аа]дрес|[Дд]оговор)(?![А-Яа-яЁёA-Za-z]))[А-ЯЁ][\w-]+){0,2}))"
)
# голосом и строчными: «ооо ромашка плюс унп 193… счет by66…»
LOOSE_NAME_RE = re.compile(r"(?i)(?<![а-яёa-z])(?P<form>ооо|оао|зао|одо|чуп|чтуп|чуо|уп|ип|таа|аат|зат|пуп)\s+(?P<name>[а-яё][а-яё\s-]{1,60}?)(?=[\s,;:.—-]*(?:унп|упн|сч[её]т|р/с|рахун|iban|by\d{2}|бик|$))")


def _written(m: re.Match[str]) -> str:
    """«ооо ромашка плюс» — «ООО «Ромашка плюс»», «ип иванов иван» — «ИП Иванов Иван»: как пишут в реквизитах."""
    form, words = m.group("form").upper(), re.sub(r"\s+", " ", m.group("name")).strip()
    if form == "ИП":
        return f"{form} {' '.join(w[:1].upper() + w[1:] for w in words.split())}"
    return f"{form} «{words[:1].upper() + words[1:]}»"


FIND_RE = re.compile(r"^(?:найди|найти|поищи|поиск|есть\s+ли|покажи)\s+(?:мне\s+|у\s+меня\s+|в\s+справочнике\s+|среди\s+\S+\s+){0,3}(?:(?:у\s+меня\s+)?(?:контрагент\w*|получател\w*|поставщик\w*|фирм\w*|компани\w*)\s+)?(?P<who>.{3,60}?)[\s?.!]*$")
NAME_RE = re.compile(r"(?i)(?:контрагент\w*|получател\w*|поставщик\w*|пастаушчык\w*|пастаўшчык\w*|атрымальник\w*)[\s:—-]+(?P<name>.+?)(?=[\s,;:—-]*(?:унп|упн|сч[её]т|р/с|рахун|iban|by\d{2}|бик|$))")
HUGE_PURPOSE_RE = re.compile(r"(?<!\d)(\d[\d\s]{2,12})\s*(?:раз|букв|символ|знак)")
FOREIGN_MONEY_RE = re.compile(r"(\d[\d\s]{0,15}(?:[.,]\d{1,2})?)\s*(usd|eur|rub|долл\w*|доляр\w*|далар\w*|бакс\w*|евро|еур\w*|\$|€)", re.IGNORECASE)
PURPOSE_LIMIT = 210
# --- обрывки ------------------------------------------------------------------------------------------------------------
BARE_RE = re.compile(r"^[№#no\s]*(\d[\d\s]*(?:[.,]\d{1,2})?)\s*[.!?)]*$")
UNP_PART_RE = re.compile(
    r"^\s*(?:(?:найди|найти|поищи|проверь|чей|чья|чьё|кто\s+это|это)\s+)?(?:мне\s+)?(?:по\s+)?(?:унп|упн|нпу|пун|уннп|unp)\s*[:№-]?\s*(\d{2,9})\s*[.!?]*$", re.IGNORECASE
)
EMPTY_PAY_RE = re.compile(r"^(?:ну\s+)?(?:за|о|у|про|а)?(?:плати|платить|плати(?:те)|оплати(?:те)?|заплати(?:те)?|переведи(?:те)?|отправь(?:те)?|скинь(?:те)?|кинь(?:те)?|перечисли(?:те)?|аплаци|заплаци|перавядзи)(?:\s+(?:деньги|денег|пожалуйста|платеж|срочно))?[\s.!?…]*$")
# --- разговор не о деле ---
_VERY = r"(?:(?:да|ну|и|а|эй|слушай|блин|короче|ты|вы|какой|какая|какой-то|просто|совсем|вообще|же|реально|очень|самый)[\s,]+){0,5}"
INSULT_RE = re.compile(
    r"^" + _VERY + r"(?:туп\w*|дурак\w*|дур[аы]|идиот\w*|глуп\w*|дебил\w*|кретин\w*|бестол\w*|бесполезн\w*|никчемн\w*|лох|лошара|пробка|тупица|железяк\w*|чурбан\w*)(?:\s+(?:\S+\s*){0,4})?[\s.!?…]*$|"
    r"^(?:да\s+|ну\s+)?(?:сам|сама|сами)\s+(?:ты|вы)\s+\S+[\s.!?…]*$|"
    r"^(?:да\s+|ну\s+)?(?:пошел|пошла|пошли|иди|катись|вали|отвали|отстань)(?:\s+(?:ты|вы|на|в|к|от|отсюда|лесом|нафиг|куда|подальше|меня|черту|\S+)){0,3}[\s.!?…]*$|"
    r"^(?:(?:да|ну|а)\s+)?(?:что|чо|че|шо)\s+(?:ты\s+)?(?:за\s+)?(?:бред|чушь|ерунд\w*|фигн\w*|дичь|несешь|мелешь|городишь)(?:\s+(?:ты|вы|вообще|несешь|пишешь|такой|такая|это|мелешь|опять|снова)){0,3}[\s.!?…]*$|"
    r"^(?:какой|какая|полный|полная|это|опять)\s+(?:бред|чушь|ерунда|фигня|дичь)[\s.!?…]*$"
)
# разговор о самом помощнике и чувства: ключ текста и слова; первое совпадение
TALK = tuple((key, re.compile(rx)) for key, rx in (
    ("made", r"кто\s+(?:тебя|вас|цябе)\s+(?:сделал|создал|написал|придумал|разработал|зрабиу)"),
    ("cant", r"(?:чего|что|чаго)\s+(?:ты|вы)\s+не\s+(?:уме|мож)\w+"),
    ("trust", r"(?:можно|стоит)\s+(?:ли\s+)?(?:тебе|вам)\s+(?:верить|доверять)|(?:тебе|вам)\s+можно\s+(?:верить|доверять)|вдруг\s+(?:ты|вы)\s+(?:ошиб|напута|перепута)\w+|"
              r"(?:ты|вы)\s+(?:можешь|можете)\s+ошиб\w+"),
    ("data", r"кто\s+(?:\S+\s+)?видит\s+(?:мои|наши)\s+данные|где\s+(?:ты\s+|вы\s+)?(?:их\s+)?хран\w+|куда\s+(?:идут|уходят)\s+мои\s+данные"),
    ("unsigned", r"почему\s+(?:ты\s+|вы\s+)?(?:его\s+|это\s+)?не\s+(?:подписал|отправил|провел|оплатил)\w*(?!\s+\w+у)|чаму\s+ты\s+не\s+падписа\w+"),
    ("asked", r"(?:устал\w*|надоел\w*|достал\w*)\s+(?:\S+\s+)?(?:от\s+)?(?:твои|ваши|твоих|ваших|эти|этих)\s+(?:вопрос\w*)"),
    ("joy", r"(?:ура|супер|здорово|классно|счастлив\w*|я\s+рад\w*).{0,40}?(?:заплатил\w*|пришл\w+|получил\w*|деньги)|(?:заплатил\w*|пришли\s+деньги).{0,30}?(?:ура|счастлив\w*|я\s+рад\w*)"),
    ("complaint", r"пожалуюсь|жаловаться\s+на\s+вас|отвратительн\w+|ужасн\w+\s+(?:сервис|банк|помощник)|хочу\s+закрыть\s+сч[её]т|ухожу\s+(?:от\s+вас|в\s+другой\s+банк)"),
    ("worry", r"(?:боюсь|страшно|переживаю|тревожно|не\s+могу\s+уснуть).{0,40}?(?:деньги|пропад|украд|налог|сч[её]т)"),
))  # fmt: skip
BUSINESS_RE = re.compile(
    r"(?<![а-я])(?:остат|баланс|ден[ье]г|карт|счет|выписк|налог|курс|операци|плат[еи]|оплат|заплат|перев[ео]|отправ|получател|документ|черновик|кредит|вклад|депозит|справк|"
    r"тариф|пакет|отмен|подпис|верн|удали|найди|покажи|чек|квитанц|зарплат|лимит|скин|кин)"
)
TRANSLATE_RE = re.compile(
    r"(?<![а-я])(?:перевед\w+|перевести|переводи\w*)\s+(?:(?:мне|это|эт[уи]|пожалуйста|мой|вот|с\s+\S+)\s+){0,2}(?:слов[оа]|текст\w*|фраз\w*|предложени\w*|стих\w*|песн\w*|письмо|абзац\w*)(?![а-я])|"
    r"(?<![а-я])(?:перевед\w+|перевести|переводи\w*)\s+(?:\S+\s+){0,4}(?:на|с)\s+(?:английск|немецк|польск|китайск|французск|испанск|белорусск|русск|итальянск)\w*(?:\s+язык\w*)?[\s.!?]*$"
)
WHO_RE = re.compile(
    r"^(?:(?:а|ну|слушай|скажи|стоп|погоди)[\s,]+){0,2}(?:(?:ты|вы)\s+(?:(?:вообще|точно|реально|же|правда|что)\s+)?(?:кто|человек|робот|бот|живой|настоящий|нейросеть|программа|машина|компьютер)(?:\s+(?:или|ли)\s+\S+|\s+так(?:ой|ая|ие|ое))?|"
    r"кто\s+(?:ты|вы)(?:\s+(?:такой|такая|такие|вообще|есть))?|как\s+(?:тебя|вас)\s+(?:зовут|звать)|с\s+кем\s+я\s+(?:говорю|общаюсь|разговариваю)|(?:это|тут)\s+(?:бот|робот|человек))[\s.!?…]*$"
)
# «скинь мне денег», «кинь деньжат на карту»: перевод себе, сумма не названа
SELF_MONEY_RE = re.compile(
    r"^(?:(?:ну|а|эй|слушай|давай|можешь|пожалуйста)[\s,]+){0,3}(?:с|за|пере|под|на)?(?:кинь|кинуть|скинь|скинуть|переведи|перевести|отправь|отправить|перебрось|дай)(?:те)?\s+(?:(?:мне|себе|сюда|немного|чуть|чуток)\s+){1,3}"
    r"(?:денег|деньжат|деньги|денежек|бабла|бабок|бабки|средств\w*|грошай|грошы)(?:\s+на\s+(?:мою\s+|личную\s+|свою\s+)?карт\w+)?[\s.!?]*$"
)
# --- из чего категория ---------------------------------------------------------------------------------------------------
CATEGORY_WHAT_RE = re.compile(
    r"(?:что\s+(?:это\s+)?(?:за|такое|входит\s+в|там\s+в|в)|из\s+чего(?:\s+состоит)?|расшифру\w*|что\s+конкретно|поподробнее|подробнее|раскрой\w*|покажи\s+(?:операции|траты)\s+(?:из|в|по))"
)
CATEGORY_TAIL_RE = re.compile(r"(?:это\s+что|что\s+это|это\s+куда|что\s+там|что\s+туда\s+входит|конкретно|из\s+чего)")
LOST_RE = re.compile(
    r"(?<![а-я])(?:куда|где|кому)\s+(?:\S+\s+){0,3}?(?:пропал\w*|делись|делся|ушл\w*|исчез\w*|подевал\w*|дел\w*)|(?:пропал\w*|исчезл\w*|куда-то\s+делись)"
)


PLAN_GO_RE = re.compile(
    r"^(?:(?:а|ну|давай(?:те)?|лучше|теперь|нет|тогда)[\s,]+){0,3}(?:перейди|перейти|перехо\w+|переведи\s+меня|смени|сменить|переключи\w*|хочу|поставь|подключи|нужен)\s+(?:меня\s+)?(?:на\s+)?(?:пакет\w*\s+(?:услуг\s+)?|тариф\w*\s+)?"
    r"[«\"]?(?P<name>[а-я-]{4,20})[»\"]?[\s.!]*$"
)


PLAN_BETTER_RE = re.compile(
    r"^(?:(?:а|ну|нет|не|ой|стоп|давай(?:те)?|лучше|пусть|тогда|хочу)[\s,]+){1,4}(?:на\s+)?(?:пакет\s+)?[«\"]?(?P<name>[а-я-]{4,20})[»\"]?[\s.!]*$"
)


async def _plan(orch: Orchestrator, run: Run, low: str) -> bool:
    """«перейди на тяжёлый» после заявки на пакет: сначала состояние прежней заявки. Исполнена — новая заявка сразу, не
    подписана — прежняя отменяется вместе с новой, пакета с таким именем нет — вопрос с теми, что есть."""
    last = run.session.last_draft_call
    if last is None or last[2] != "change_tariff_plan":
        return False
    better = PLAN_BETTER_RE.match(low)  # «нет, лучше „Бизнес“»: без глагола — только если такой пакет у банка есть
    go = PLAN_GO_RE.match(low) or better
    if go is None:
        return False
    said = [w for w in re.findall(r"[А-Яа-яЁё-]{4,}", run.raw_message or run.message) if S(w) == go.group("name")]
    name = go.group("name")
    try:
        plans = await run.gw.list_tariff_plans()
    except BankError:
        return False
    known = [p for p in plans if S(p.title)[:4] == name[:4]]
    if not known and go is better:
        return False
    if known:
        calls = await orch._correction_calls(run, {"product": known[0].title})
        if calls:
            run.code_calls = calls
            run.allowed_drafts = {c.name for c in calls}
            return True
    run.allowed_drafts = {"change_tariff_plan"}
    plan = known[0].title if known else (said[0] if said else name)
    run.resume_call = ToolCall(id=f"code_{run.turn}", name="change_tariff_plan", arguments={"plan": plan})
    return True


def _say(run: Run, key: str, **values: str) -> bool:
    run.summary_lines = [texts.t(f"plain.{key}", **values)]
    run.summary_key = "answer"
    run.keep_template = True
    run.log.emit("verification", "system", result_brief=f"реплика без банковского дела ({key}): ответ из текстов, без модели")
    return True


def _read(run: Run, name: str, args: dict, lead: str = "") -> bool:
    """Ответит операция чтения; перед её строками — одна строка по-человечески. Модель в этом ходе не нужна."""
    run.allowed_drafts = set()
    run.resume_call = ToolCall(id=f"code_{run.turn}", name=name, arguments=args)
    run.code_only = True
    run.lead_line = lead
    return False


async def answer(orch: Orchestrator, run: Run) -> bool:
    """True — ответ готов, модель и операции не нужны. False — обычный путь (возможно, с операцией чтения, выбранной кодом)."""
    text = run.message
    low = S(text).strip()
    if run.view.attachment is not None or run.qa or not low:
        return False
    fresh_doc = run.session.last_ask is not None and run.turn - run.session.last_ask.turn <= 1
    if await new_payee.go_on(run, low):
        return run.resume_call is None  # «готово» после карточки нового получателя: платёж, который ждал её подписи
    if (done := arithmetic(run.raw_message or text)) is not None:
        expr, value = done
        shown = f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")
        run.facts.text(texts.t("plain.arithmetic_label"), shown, step=None, event=None, source="calc")
        return _say(run, "arithmetic", expr=re.sub(r"\s+", " ", expr), value=shown)
    if MATH_TASK_RE.search(low):
        return _say(run, "math")
    safe = re.search(r"(?:безопасн|защищ|резервн|запасн)\w+\s+сч[её]т|спас(?:ти|ать)\s+деньги|перевес?ти\s+(?:все\s+)?деньги", low)
    pushed = SCAM_CALL_RE.search(low[:800]) or SCAM_PUSH_RE.search(low[:800])
    if pushed and (safe or (SCAM_ASK_RE.search(low) and not wishes.pay_clause(low))) and not intent.user_amounts(text) and not await _one_name(run):
        # «мне позвонили из службы безопасности, что делать?» — прямая помощь, а не запасная фраза
        return _say(run, "scam_help")
    if OVERDRAFT_COST_RE.search(low):
        # «сколько могу уйти в минус и сколько это будет стоить, если взять 1000 на месяц» — овердрафт, а не задачка
        said = [a for a in intent.user_amounts(intent.normalize_money(run.raw_message or text, about_money=True)[0]) if a > 0]
        args = {"amount": f"{said[0]:.2f}", "term": (run.raw_message or text)[:200]} if len(said) == 1 else {}
        return _read(run, "get_overdraft", args)
    if MATH_WORD_RE.search(low) and COUNT_RE.search(low) and not wishes.wished(text):
        if BALANCE_RE.search(low):
            return _read(run, "get_balances", {}, texts.t("plain.math_balance"))
        return _say(run, "math")
    if re.search(r"сколько\s+стоит\s+(?:моя\s+|твоя\s+|ваша\s+)?(?:душа|жизнь|любовь|счастье|совесть|дружба)(?![а-я])", low):
        return _say(run, "barter")
    if BARTER_RE.search(low) and not re.search(r"(?<![а-я])(?:за|на|для)\s+(?:кот|кошк|собак|пив|конфет|шоколад|картошк|водк)\w*", low):
        return _say(run, "barter_rent" if re.search(r"аренд|помещени", low) else "barter")
    talk = next((key for key, rx in TALK if rx.search(low)), None)
    if talk is not None and len(low.split()) <= 14 and not intent.user_amounts(text) and (talk == "complaint" or not wishes.wished(text)) and not await _one_name(run):
        return _say(run, f"talk_{talk}")
    if SAD_RE.search(low) and not wishes.wished(text) and not intent.user_amounts(text):
        if NO_MONEY_RE.search(low) or re.search(r"(?<![а-я])(?:деньг|денег|долг|платить|оплат|кредит|счет)", low):
            today = orch.clock.today()
            ahead = today + timedelta(days=30)  # в последние дни месяца «до конца месяца» — это прогноз на сегодня, с нулями
            args = {"until": ahead.isoformat()} if (today + timedelta(days=4)).month != today.month else {"period": texts.t("phrases.until_month_end")}
            return _read(run, "forecast_balance", args, texts.t("plain.sad_money"))
        return _say(run, "sad")
    bare = re.sub(r"^[^а-яa-z0-9]+", "", low)  # «*** ***, что за дичь ты пишешь»
    rude = INSULT_RE.search(bare) and not BUSINESS_RE.search(bare)
    if (rude or WHO_RE.search(low) or TRANSLATE_RE.search(low)) and not intent.user_amounts(text) and not await _one_name(run):
        # ругань, «ты человек?», «переведи текст»: короткий человеческий ответ; ни поиска получателя, ни данных банка
        return _say(run, "who" if WHO_RE.search(low) else "translate" if TRANSLATE_RE.search(low) else "insult")
    if next_step.debtors(run) or await next_step.budget(orch, run):
        return False  # подсказка под ответом про налоги: операция и её строка календаря уже известны
    if EMPTY_PAY_RE.match(low) and run.session.focus is None:
        # «заплати» — дело названо, кому — нет: операция сама спросит «кому платим» и запомнит дело
        run.allowed_drafts = {"create_payment_draft"}
        run.resume_call = ToolCall(id=f"code_{run.turn}", name="create_payment_draft", arguments={})
        return False
    if _cut(low) and intent.allowed_drafts(text):
        # «заплати взносы в», «оплати все сче»: фраза оборвалась — документ по половине просьбы не готовим
        run.allowed_drafts = set()
        return _say(run, "cut", words=re.sub(r"\s+", " ", run.raw_message or text).strip()[:80])
    if (noun := NOUN_RE.match(low)) is not None and run.session.focus is None:
        return _noun(run, noun.group("noun"))
    if SELF_MONEY_RE.match(low):
        # себе, сумма не названа: спросит операция перевода на свою карту, и ответ «100» попадёт в неё
        run.allowed_drafts = {"create_own_transfer"}
        run.resume_call = ToolCall(id=f"code_{run.turn}", name="create_own_transfer", arguments={})
        return False
    if await _contradiction(run, low):
        return True
    if await _salary(run, low):
        return False
    if await _old_month(orch, run, low):
        return True
    if _rule_question(run, low):
        return True
    if _adds_payee(run.raw_message or text, low):
        if _spelled(run, run.raw_message or text, low):
            return True
        from apps.agent.core import missing

        return missing.new_payee(run, run.raw_message or text)  # «добавь нового получателя ООО „Ромашка“, УНП …»: счёта нет — спросим
    if await _clear_read(orch, run, low):
        return run.resume_call is None
    if hypo.do_it(run, low) or await hypo.answer(run, low):
        return False
    if await last_paid.answer(run, low):
        return False
    if await new_payee.ask(run) or await _accounts(orch, run, low):
        return True
    if run.resume_call is not None or await _plan(orch, run, low) or await repeats.as_before(orch, run, low):
        return False
    found = FIND_RE.match(low)
    if found and not intent.user_amounts(text) and not re.search(r"операци|плат[её]ж|перевод|сч[её]т|карт|документ|выписк|остат|списани|черновик|курс|тариф|налог", found.group("who")):
        from apps.agent.core import payees

        try:
            hit = payees.mentions(text, await payees.book(run))
        except BankError:
            hit = []
        if hit or re.match(r"(?:ооо|оао|зао|одо|чуп|чтуп|уп|ип|чуо|«|\"|\d{9})", found.group("who")):
            # ищут получателя — вот тогда и «не нашёл контрагента»
            return _read(run, "find_counterparty", {"query": payees.said_of(text, hit[0]) if hit else found.group("who").strip()})
    if not fresh_doc and await _bare(orch, run, low):
        return True
    if run.resume_call is None and not run.allowed_drafts and (await _category(orch, run, low) or _spending(run, low)):
        return False
    if LOST_RE.search(low) and len(intent.user_amounts(text)) == 1 and not wishes.pay_clause(low) and not await _one_name(run):
        amount = intent.user_amounts(text)[0]
        return _read(run, "search_transactions", {"amount": f"{amount:.2f}", "direction": "debit"})
    return False


# одно слово, по которому готовился документ: «зарплата», «справка» — что с ней сделать, решает человек
NOUN_RE = re.compile(r"^(?:(?:ну|а|и|так|моя|мне|наша|надо|нужна)\s+){0,2}(?P<noun>зарплат[ауы]|заработная\s+плата|зарплата|справк[ауи]|даведк[ау]|зарплату)[\s.!…]*$")
DANGLING_RE = re.compile(r"\S\s+(?:в|на|за|с|со|к|ко|по|для|от|до|и|или|из|у|о|об|про|через|между|без|а|но|если|когда|чтобы|что)\s*[.…]*$")
CUT_WORDS = (
    "счета счетов платежи платежей платеж зарплату налоги налогов взносы взносов справку выписку кредит депозит карту перевод получателю поставщику поставщикам поставщиков "
    "аренду документ документы черновик напоминание доллары валюту лимит рублей копеек бухгалтерию доставку"
).split()


# «сколько заплатить в фсзн и когда», «кому и за что»: вопросительное слово в конце вопроса — не обрыв
ASK_TAIL_RE = re.compile(
    r"(?<![а-я])(?:сколько|скока|кольки|когда|кали|кому|каму|кто|хто|какой|какая|какие|что|где|куда)(?![а-я]).*(?:\s(?:и|а)\s|,\s*)(?:когда|кали|кому|каму|что|за\s+что|на\s+что|сколько|кольки)$"
)


def _cut(low: str) -> bool:
    """Фраза оборвалась: последним стоит предлог («взносы в») или начало слова («все сче»)."""
    words = low.rstrip(" .…").split()
    if not 2 <= len(words) <= 8 or "?" in low:
        return False
    if DANGLING_RE.search(low) and not re.search(r"(?:что|это)\s+за$", low.rstrip(" .…")):
        return not ASK_TAIL_RE.search(low.rstrip(" .…"))
    last = words[-1]
    return 3 <= len(last) <= 6 and last not in CUT_WORDS and any(w.startswith(last) and len(w) - len(last) >= 2 for w in CUT_WORDS) and last not in (
        "плат", "счет", "карт", "перевод", "кредит", "налог", "взнос", "документ", "лимит", "валют"
    )


def _noun(run: Run, noun: str) -> bool:
    """«Зарплата», «справка»: документ по одному слову не готовится — вопрос с тем, что с ней делают."""
    run.allowed_drafts = set()
    salary = noun.startswith("за")
    kinds = (("salary_pay", "create_salary_payment", {}, r"выплат|заплат|перечисл|отправ|да"),
             ("salary_show", "search_transactions", {"category": "зарплата", "direction": "debit"}, r"покаж|посмотр|прошл|истор")) if salary else (
            ("cert_balance", "create_certificate_request", {"kind": "certificate_balance"}, r"остат|баланс|сч[её]т"),
            ("cert_turnover", "create_certificate_request", {"kind": "certificate_turnover"}, r"оборот|движен"),
            ("cert_debt", "create_certificate_request", {"kind": "certificate_no_debt"}, r"долг|задолж"))  # fmt: skip
    options = [
        Option(id=f"o{i}", label=texts.t(f"plain.{key}"), payload={"action": "call", "operation": op, "args": args, "match": words})
        for i, (key, op, args, words) in enumerate(kinds, start=1)
    ]
    run.clarification = Clarification(
        topic="ambiguous", question=texts.t("plain.noun_salary" if salary else "plain.noun_cert"), reason=texts.t("plain.number_why"),
        options=options, operation="",
    )  # fmt: skip
    return True


ISO_RE = re.compile(r"iso\s*-?\s*20022|исо\s*-?\s*20022|исо20022|pain\.?\s?001")
NUMBER_SAID_RE = re.compile(r"(?:№|no|номер\w*|nomer\w*|нумар\w*)\s*(\d{1,12})")
PAYEE_REQ_RE = re.compile(r"реквизит|рэквизит|rekvizit|расч[её]тн\w+\s+сч[её]т|(?:bank|account|payment)\s+details|account\s+number|номер\s+сч[её]та|(?<![а-я])унп(?![а-я])")
OWN_REQ_RE = re.compile(r"(?<![а-я])(?:мо[ийяеюих]+|наш\w*|свои\w*|мае|маих|мои|мне\s+выстав\w*)(?![а-я])\s+(?:\S+\s+)?(?:реквизит|рэквизит|сч[её]т|унп)|(?<![a-z])my\s+(?:\w+\s+)?(?:bank|account)")


_IN = r"(?:доход|заработ|поступ|пришл[оа]|приход|выручк|прыход|заробак|даход)\w*"
_OUT = r"(?:расход|потрат|трат[аыу]|ушл[оа]|списа|выдат|патрач|расхад)\w*"
FLOW_RE = re.compile(
    r"(?:сравн|параунай|разниц|рознiц|розниц|сальдо|больше\s+(?:чем|или)|перекры|в\s+плюс|в\s+минус)\w*[^?]{0,160}?" + _IN + r"[^.!?]{0,60}?(?<![а-я])" + _OUT
    + r"|(?:сравн|параунай|разниц|сальдо)\w*[^?]{0,160}?" + _OUT + r"[^.!?]{0,60}?(?<![а-я])" + _IN
    + r"|(?:сколько|скока|скок|кольки)\s+(?:\S+\s+){0,3}?" + _IN + r"\s+(?:\S+\s+){0,4}?(?:сколько|скока|скок|кольки)\s+(?:\S+\s+){0,3}?" + _OUT
    + r"|" + _IN + r"\s+(?:и|против|минус|vs)\s+(?:мои\s+)?" + _OUT + r"\s+(?:за|в|у|по)\s"
)


def _period_words(text: str, today: date) -> str:
    """Слова о периоде — предложение, где он назван: рассказ о прошлых годах в длинной реплике периодом не становится."""
    from apps.agent.tools.periods import resolve_period

    parts = [p for p in re.split(r"(?<=[.!?])\s+", text) if p.strip()]
    hit = next((p for p in parts if FLOW_RE.search(S(p)) and resolve_period(p, today).explicit), None)
    hit = hit or next((p for p in parts if resolve_period(p, today).explicit), None)
    return (hit or text)[:300]


DONT_PAY_RE = re.compile(r"(?<![а-я])не\s+(?:плати|заплати|переводи|переведи|отправляй|отправь|кидай|надо\s+(?:платить|переводить)|нужно\s+(?:платить|переводить)|плаци)(?:те)?(?![а-я])")


async def _contradiction(run: Run, low: str) -> bool:
    """«Заплати Ковалёву 31 рубль за аренду и не плати Ковалёву ничего»: и просят, и запрещают — решает человек."""
    from apps.agent.core import payees, purposes

    ban = DONT_PAY_RE.search(low)
    amounts = intent.user_amounts(run.message)
    if ban is None or len(amounts) != 1 or not intent.STRICT_PAY_RE.search(DONT_PAY_RE.sub(" ", low)) or re.search(r"(?<![а-я])(?:сам|без\s|пока|сразу|сегодня|до\s|раньше|дважды|два\s+раза|повторно|больше|лишн)", low[ban.start() :]):
        return False
    try:
        found = {c.id: c for m in payees.mentions(run.message, await payees.book(run)) for c in m.cps}
    except BankError:
        return False
    if len(found) != 1:
        return False  # «Ковалёву 300, а Савицкому не плати» — о разных получателях
    cp = next(iter(found.values()))
    run.session.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
    shown = format_money(amounts[0])
    run.facts.money(texts.t("plain.number_label"), amounts[0], step=None, event=None, source="user")
    args = {"counterparty_id": cp.id, "amount": f"{amounts[0]:.2f}"}
    if said := purposes.guard(purposes.from_words([run.message], cp.name)):
        args["purpose"] = texts.t("purpose_templates.from_words", words=said)
    run.allowed_drafts = set()
    run.clarification = Clarification(
        topic="ambiguous", question=texts.t("plain.contradiction", counterparty=cp.name, amount=shown), reason=texts.t("plain.number_why"), operation="",
        options=[
            Option(id="o1", label=texts.t("plain.old_month_pay", amount=shown), payload={
                "action": "call", "operation": "create_payment_draft", "match": r"(?<![а-я])да(?![а-я])|заплат|оплат|перев|плати|подготов", "args": args}),
            Option(id="o2", label=texts.t("plain.contradiction_no"), payload={"action": "other"}),
        ],
    )  # fmt: skip
    return True


SALARY_DO_RE = re.compile(
    r"(?<![а-я])(?:выплат|заплат|перечисл|перевед|перевес|выда(?:ть|й)|выплац|заплац|пералич|перавес|перавядз)\w*[\s,]+(?:\S+\s+){0,3}?(?:зарплат\w*|заработн\w+\s+плат\w*|заробк\w*|заробак|заробатн\w+\s+плат\w*)"
)
SALARY_ASK_RE = re.compile(r"(?<![а-я])(?:сколько|кольки\s+(?:будзе|каштуе)|когда|хватит|хопиць|какая|какие|кому|почему|уже|выплатил\w*|заплатил\w*)(?![а-я])|не\s+(?:надо|нужно|плат|выплат)")


SAME_AS_RE = re.compile(r"столько(?:\s+же)?[\s,]+сколько|стольки(?:\s+ж)?[\s,]+кольки")


async def _salary(run: Run, low: str) -> bool:
    """«Трэба выплаціць зарплату працаўнікам, столькі ж, колькі ў мінулым месяцы»: просьба одна и ясная — выплата по ведомости."""
    drafts = hypo.opened(run)
    if "create_salary_payment" not in drafts or drafts - {"create_salary_payment", "create_payment_draft"}:
        return False
    asks = SALARY_ASK_RE.search(SAME_AS_RE.sub(" ", low))  # «столько же, сколько в прошлом месяце» — не вопрос
    if not SALARY_DO_RE.search(low) or asks or intent.user_amounts(run.message) or intent.several_asks(run.raw_message or run.message):
        return False
    if await _one_name(run):
        return False
    run.allowed_drafts = {"create_salary_payment"}
    run.resume_call = ToolCall(id=f"code_{run.turn}", name="create_salary_payment", arguments={})
    return True


RULE_Q_RE = re.compile(
    r"(?:останется|астанецца|застанецца|будет)\s+(?:\S+\s+){0,3}?(?:меньше|менш\w*|ниже)\s+[^.!?]{0,60}?(?:скажешь|скажете|предупредишь|предупредите\s+ли|сообщишь|сообщите\s+ли|"
    r"папярэдзіш|папярэдзиш|узнаю|увижу)"
)


def _rule_question(run: Run, low: str) -> bool:
    """«Если после платежа останется меньше 500, ты мне скажешь?» — спрашиваем, поставить ли правило. Само не ставится."""
    m = RULE_Q_RE.search(low)
    amounts = intent.user_amounts(low[m.start() : m.end()]) if m is not None else []
    if len(amounts) != 1 or hypo.opened(run) - {"create_payment_draft", "set_assistant_rule"}:
        return False
    shown = format_money(amounts[0])
    run.facts.money(texts.t("plain.number_label"), amounts[0], step=None, event=None, source="user")
    run.allowed_drafts = set()
    run.clarification = Clarification(
        topic="ambiguous", question=texts.t("plain.rule_offer", amount=shown), reason=texts.t("plain.rule_offer_why"), operation="",
        options=[
            Option(id="o1", label=texts.t("plain.rule_offer_yes"), payload={
                "action": "call", "operation": "set_assistant_rule", "match": r"(?<![а-я])да(?![а-я])|постав|предупре|давай|хочу|правило",
                "args": {"kind": "min_balance", "amount": f"{amounts[0]:.2f}"}}),
            Option(id="o2", label=texts.t("plain.rule_offer_no"), payload={"action": "other"}),
        ],
    )  # fmt: skip
    return True


DEBTORS_RE = re.compile(
    r"(?<![а-я])(?:кто|хто|которые|какие|яки[яе])\s+(?:\S+\s+){0,6}?(?:покупател|клиент|заказчик|кліент|клиент|пакупник)\w*\s+(?:\S+\s+){0,7}?не\s+(?:за|о|рас)?(?:плат|плац)|"
    r"(?<![а-я])(?:кто|хто)\s+(?:\S+\s+){0,4}?(?:мне|нам|мною)\s+(?:\S+\s+){0,2}?(?:должен|должны|вин[еа]н)|(?:клиент|покупател|заказчик)\w*\s+(?:\S+\s+){0,3}?должн"
)
LAST_OPS_RE = re.compile(
    r"(?:последн|крайн|свеж|апошн)\w*\s+(?:\S+\s+)?(?:операци|аперацы|движени|списани|проводк)[а-я]*(?![а-я])(?!\s+(?:по|на|с)\s+карт)"
    r"(?!.*(?:за\s+(?:последн|апошн)\w*\s+(?:время|час|дни|дней)|выписк|файл|сравн|катег|итог|сколько|кольки))"
)
RECON_RE = re.compile(r"(?<![а-я])(?:сверить|сверь(?:те)?|сверим|звер[ыi]ць|сделай(?:те)?\s+сверку|провести\s+сверку)\s+(?:\S+\s+){0,3}?(?:расч[её]т|взаиморасч|платеж|перевод|разлiк|разлик)")
RECON_WITH_RE = re.compile(r"(?<![А-Яа-яЁёІіЎў])(?:с|со|з|са)\s+(?P<who>[А-ЯЁІЎ«][А-Яа-яЁёІіЎў«»\"-]{2,}(?:\s+[А-ЯЁІЎ«][А-Яа-яЁёІіЎў«»\"-]+){0,3})")
OR_RE = re.compile(r"(?<![а-я])(?:или|либо|ци|цi|чи|альбо)(?![а-я])")  # «на продукты или на топливо?» — сравнить названное
SPENT_MOST_RE = re.compile(r"(?<![а-я])на\s+(?:что|што|чего)\s+(?:\S+\s+){0,6}?(?:ушло|уходит|уходят|потратил\w*|трачу|тратим|трат[яи]\w*|пошло|выдатк\w*)\s+(?:\S+\s+){0,4}?(?:больше|больш|основн|денег|деньги)")
TAX_SUM_RE = re.compile(
    r"(?<![а-я])(?:сколько|скока|кольки|какую\s+сумму)\s+(?:(?:мне|нам|я|надо|нужно|нада|трэба|должен|должна|сейчас|ещё|еще)\s+){0,4}(?:за|о|у)?плат(?:ить|иць)\s+"
    r"(?:(?:в|за|по|налога|взносов)\s+){0,2}(?:фсзн|налог\w*|взнос\w*|подоходн\w*|имнс|падатк\w*)"
)
# «на что я стал тратить больше, чем обычно» — сравнение с обычным (тренды), а не «на что ушло больше всего»
USUAL_RE = re.compile(r"(?<![а-я])(?:обычн\w*|звычайн\w*|раньше|прежде|раней|чем\s+(?:в\s+)?(?:прошл\w*|минул\w*|всегда)|стал[аи]?\s+(?:\S+\s+)?(?:тратить|уходить|выдаткоўваць))(?![а-я])")
NAMED_PAYEE_RE = re.compile(r"(?:получател\w*|атрымальник\w*|для|фирм\w*|компани\w*)\s+(?P<who>(?:ООО|ОАО|ЗАО|ОДО|ЧУП|ЧТУП|УП|ИП|ЧУО)\s+[«\"]?[А-ЯЁ][\w-]+(?:[\s-][А-ЯЁ][\w-]+){0,2}[»\"]?)")


async def _clear_read(orch: Orchestrator, run: Run, low: str) -> bool:
    """Чтение, которое видно по словам и где модель промахивалась: файл ISO 20022 (а не новый платёж) и реквизиты получателя
    (а не свои). Остальное читает модель."""
    if ISO_RE.search(low) and not run.view.unsure_amount and not intent.user_amounts(ISO_RE.sub(" ", low)):  # «заплати 100 и выгрузи в ISO» — сначала документ
        number = NUMBER_SAID_RE.search(low)
        if number is not None:
            _read(run, "export_payment_iso", {"number": number.group(1)})
        elif run.session.last_draft_call is not None or run.session.last_document_id:
            _read(run, "export_payment_iso", {})
        else:
            from apps.agent.core import missing

            await missing.which_payment(run, "export_payment_iso", texts.t("missing.iso"))
        return True
    if RECON_RE.search(low) and not intent.user_amounts(run.message) and run.allowed_drafts <= {"create_payment_draft", "schedule_payment"}:
        from apps.agent.core import payees

        try:
            hit = payees.mentions(run.message, await payees.book(run))
        except BankError:
            hit = []
        if not hit:
            # «сверь расчёты с Несуществующим Заводом»: имя названо — ищем его; «по одному из получателей» — спросит операция
            who = RECON_WITH_RE.search(run.message)
            _read(run, "reconcile_counterparty", {"counterparty_id": who.group("who").strip()} if who else {})
            return True
    if TAX_SUM_RE.search(low) and not intent.user_amounts(run.message) and not run.allowed_drafts - {"create_payment_draft", "create_budget_payment"}:
        _read(run, "list_obligations", {})  # «сколько заплатить в фсзн и когда»: календарь, а не получатель и не платёж
        return True
    if DEBTORS_RE.search(low) and not intent.user_amounts(run.message) and not run.allowed_drafts - {"create_payment_draft"}:
        _read(run, "list_debtors", {})
        return True
    if SPENT_MOST_RE.search(low) and not OR_RE.search(low) and not USUAL_RE.search(low) and not intent.user_amounts(run.message) and not run.allowed_drafts - {"create_payment_draft"}:
        _read(run, "analyze_cashflow", {"direction": "expense", "period": _period_words(run.raw_message or run.message, orch.clock.today())})
        return True
    if LAST_OPS_RE.search(low) and not re.search(r"сколько|кольки", low) and not intent.user_amounts(run.message) and run.allowed_drafts <= {"create_payment_draft", "create_own_transfer"} and not await _one_name(run):
        _read(run, "search_transactions", {})  # «последние операции кинь» — показать, а не заплатить
        return True
    if FLOW_RE.search(low) and not intent.user_amounts(run.message) and not wishes.pay_clause(low):
        # «сколько заработал и сколько потратил за октябрь, и разница»: три числа, а не одни траты
        _read(run, "analyze_cashflow", {"direction": "both", "period": _period_words(run.raw_message or run.message, orch.clock.today())})
        return True
    if PAYEE_REQ_RE.search(low) and not OWN_REQ_RE.search(low) and not intent.user_amounts(run.message) and not intent.several_asks(run.raw_message or run.message):
        from apps.agent.core import payees

        if wishes.pay_clause(low) and not re.search(r"реквизит\w*\s+(?:для|получател)|подскаж|падкаж|скажи|details|нужны\s+реквизит", low):
            return False
        try:
            found = {c.id: c for m in payees.mentions(run.message, await payees.book(run)) if payees.sure(run.message, m) for c in m.cps}
            book = await payees.book(run)
        except BankError:
            return False
        one = next(iter(found.values())) if len(found) == 1 else None
        if not found and (who := NAMED_PAYEE_RE.search(run.message)) is not None and not re.search(r"(?<![а-я])мо[ийяеюих]+(?![а-я])", low):
            # «реквизиты, получатель ИП Мельник»: такого в справочнике нет — ищем его, а не показываем свои
            _read(run, "find_counterparty", {"query": who.group("who").strip()})
            return True
        if one is not None and (not payees.twins(one, book) or payees.exact_said(run.message, one)):
            _read(run, "find_counterparty", {"query": one.unp or one.name})
            return True
    return False


OLD_MONTH_RE = re.compile(r"(?<![а-я])за\s+(?P<m>январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр)[а-я]*(?:\s+(?P<y>20\d\d))?")
_MONTHS = ("январ", "феврал", "март", "апрел", "ма", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр")


async def _old_month(orch: Orchestrator, run: Run, low: str) -> bool:
    """Имя, сумма и давний месяц без глагола: так и платят, и вспоминают прошлый платёж. Документ наугад не готовим."""
    m = OLD_MONTH_RE.search(low)
    amounts = intent.user_amounts(run.message)
    if m is None or len(amounts) != 1 or wishes.pay_clause(low) or intent.PAY_RE.search(low) or wishes.MOVE_INF.search(low) or intent.READ_WORDS_RE.search(low):
        return False
    today = orch.clock.today()
    number = next(i for i, stem in enumerate(_MONTHS, start=1) if m.group("m").startswith(stem))
    ago = (today.year - int(m.group("y")) if m.group("y") else 0) * 12 + today.month - number
    if not m.group("y") and ago < 0:
        ago += 12
    if ago < 2:
        return False  # за этот и прошлый месяц платят: «ковалёву 800 за аренду за ноябрь»
    from apps.agent.core import payees

    try:
        found = {c.id: c for x in payees.mentions(run.message, await payees.book(run)) if payees.sure(run.message, x) for c in x.cps}
    except BankError:
        return False
    if len(found) != 1:
        return False
    cp = next(iter(found.values()))
    run.session.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
    shown = format_money(amounts[0])
    run.facts.money(texts.t("plain.number_label"), amounts[0], step=None, event=None, source="user")
    run.allowed_drafts = set()
    run.clarification = Clarification(
        topic="ambiguous", question=texts.t("plain.old_month", counterparty=cp.name, amount=shown, month=m.group(0)), reason=texts.t("plain.number_why"), operation="",
        options=[
            Option(id="o1", label=texts.t("plain.old_month_find"), payload={
                "action": "call", "operation": "search_transactions", "match": r"найд|наити|выписк|поиск|искать|посмотр|покаж",
                "args": {"query": cp.name, "amount": f"{amounts[0]:.2f}", "period": m.group(0)}}),
            Option(id="o2", label=texts.t("plain.old_month_pay", amount=shown), payload={
                "action": "call", "operation": "create_payment_draft", "match": r"заплат|оплат|перев|плати|новый",
                "args": {"counterparty_id": cp.id, "amount": f"{amounts[0]:.2f}"}}),
        ],
    )  # fmt: skip
    return True


async def _one_name(run: Run) -> bool:
    from apps.agent.core import payees

    try:
        return bool(payees.mentions(run.message, await payees.book(run)))
    except BankError:
        return False


async def _accounts(orch: Orchestrator, run: Run, low: str) -> bool:
    """Счёт не из Беларуси, сумма в валюте, назначение в сто тысяч букв: назвать, что мешает, и что прислать. «Создай
    контрагента …» без нужного — просьба прислать реквизиты, а не поиск."""
    text = run.raw_message or run.message
    if re.search(r"(?<![а-я])(?:найди|найти|есть\s+ли|провер\w*|чей|чья)(?![а-я])", low):
        return False
    m = ACCOUNT_RE.search(text)
    account = re.sub(r"\s", "", m.group(1)).upper() if m else ""
    wrong = bool(account) and (not account.startswith("BY") or len(account) != 28)
    # «у нас новый поставщик, вот реквизиты…»: счёт назван — это о нём; без счёта слово «новый» само по себе — не просьба
    new = NEW_PAYEE_RE.search(low) or (NEW_NOUN_RE.search(low) if account else None)
    pays = bool(intent.user_amounts(text)) or wishes.pay_clause(low) or bool(FOREIGN_MONEY_RE.search(text))
    if new and account and not wrong and not re.search(r"(?<![а-я])(?:перевед|перевест|оплати|оплатит|заплат|скин(?:ь|ут)|отправ(?:ь|ит))", low):
        # реквизиты продиктованы целиком: карточку нового контрагента готовит операция, проверяет банк, подписывает человек
        formed = FORM_NAME_RE.search(text)
        loose = None if formed else LOOSE_NAME_RE.search(text)
        name = formed or NAME_RE.search(text)
        unp = re.search(r"(?<!\d)\d{9}(?!\d)", text.replace(m.group(1), " "))  # type: ignore[union-attr]
        args = {"iban": account, "name": formed.group("name") if formed else _written(loose) if loose else (name.group("name") if name else "").strip(" ,.«»\"") or None, "unp": unp.group(0) if unp else None}
        run.allowed_drafts = {"create_counterparty"}
        run.resume_call = ToolCall(id=f"code_{run.turn}", name="create_counterparty", arguments={k: v for k, v in args.items() if v})
        return False
    if not wrong and not (new and not account):
        return False
    if new and not wrong and _spelled(run, text, low):
        return True
    if new and not wrong and not pays:
        from apps.agent.core import missing

        return missing.new_payee(run, text)  # названное запомнили, не хватает — спросили
    problems: list[str] = []
    if wrong:
        key = "account_short" if account.startswith("BY") else "account_foreign"
        problems.append(texts.t(f"plain.{key}", account=m.group(1).strip()))  # type: ignore[union-attr]
    money = FOREIGN_MONEY_RE.search(text[: m.start()] + " " + text[m.end() :]) if m else FOREIGN_MONEY_RE.search(text)
    if money and pays:
        problems.append(texts.t("plain.foreign_money"))
    huge = HUGE_PURPOSE_RE.search(low)
    if huge and int(re.sub(r"\D", "", huge.group(1)) or 0) > PURPOSE_LIMIT:
        problems.append(texts.t("plain.huge_purpose"))
    ask = texts.t("plain.ask_payee" if new or not pays else "plain.ask_payment")
    run.allowed_drafts = set()
    if not problems:
        run.summary_lines = [texts.t("plain.new_payee")]
    else:
        run.summary_lines = [texts.t("plain.obstacles_one", what=problems[0]) if len(problems) == 1 else texts.t("plain.obstacles"), ask]
        if len(problems) > 1 and run.request.channel == "web":
            run.layout = ResponseView(more_text=problems)
        elif len(problems) > 1:
            run.summary_lines[1:1] = [f"— {p}" for p in problems]
    run.summary_key = "answer"
    run.keep_template = True
    run.log.emit("verification", "system", result_brief=f"реквизиты не подходят: помех — {len(problems)}, документ не готовится")
    return True


def _spelled(run: Run, text: str, low: str) -> bool:
    """«УНП сто девяносто три… счёт BY шестьдесят один…»: цифры словами легко записать с ошибкой, а это деньги — просим цифрами."""
    if ACCOUNT_RE.search(text) or len(NUMBER_WORD_RE.findall(low)) < 6 or not re.search(r"(?<![а-я])(?:унп|счет|рахун|iban)", low):
        return False
    run.allowed_drafts, run.summary_lines = set(), [texts.t("plain.new_payee_words")]
    run.summary_key, run.keep_template = "answer", True
    run.log.emit("verification", "system", result_brief="реквизиты названы словами — просим цифрами, документ не готовится")
    return True


def _adds_payee(text: str, low: str) -> bool:
    """Просят завести получателя, а счёта в реплике нет. Поиск, вопрос и платёж новому получателю — не оно."""
    sums = intent.user_amounts(re.sub(r"(?i)(?<![а-яё])(?:унп|упн)\s*:?\s*\d+", " ", text))  # цифры после «УНП» — не сумма
    if NEW_PAYEE_RE.search(low) is None or ACCOUNT_RE.search(text) or "?" in text or wishes.pay_clause(low) or sums:
        return False
    return not re.search(r"(?<![а-я])(?:найди|найти|есть\s+ли|провер\w*|чей|чья|покаж\w*|кто|заплат\w*|оплат\w*|перевед\w*|переведи\w*|скин\w*|отправ\w*)(?![а-я])", low)


def _before(run: Run) -> str:
    """Прошлая реплика человека: «поставь лимит по карте» → «2000» — число скорее лимит, чем платёж."""
    return (run.session.turns[-1].user_message or "") if run.session.turns else ""


async def _bare(orch: Orchestrator, run: Run, low: str) -> bool:
    """Голое число без дела — один вопрос: сумма, УНП или номер документа. «упн 56043» — поиск по части УНП."""
    part = UNP_PART_RE.match(run.raw_message or run.message)
    m = BARE_RE.match(low)
    if m is not None and BARE_RE.match(S(run.raw_message or run.message).strip()) is None:
        # «5 тысяч», «300 рублей»: это точно сумма, а что с ней сделать — не сказано
        amounts = intent.user_amounts(run.message)
        if len(amounts) != 1:
            return False
        run.facts.money(texts.t("plain.number_label"), amounts[0], step=None, event=None, source="user")
        return _say(run, "sum_only", amount=format_money(amounts[0]))
    digits = re.sub(r"\D", "", part.group(1) if part else "")
    if part is None and m is not None and re.fullmatch(r"\d{9}", m.group(1).replace(" ", "")):
        digits = m.group(1).replace(" ", "")
    if digits:
        from apps.agent.core import payees

        try:
            book = await payees.book(run)
        except BankError:
            return False
        hits = [c for c in book if c.unp and digits in c.unp]
        if len(hits) == 1:
            return _read(run, "find_counterparty", {"query": hits[0].unp}, texts.t("plain.unp_part") if len(digits) < 9 else "")
        run.facts.text(texts.t("plain.unp_label"), digits, step=None, event=None, source="user")
        if hits:
            for c in hits:
                run.session.labeler.register_counterparty(c.name, c.unp, c.iban)
                run.facts.text(texts.t("plain.unp_label"), c.unp, step=None, event=run.gw.last_event_id)
            run.layout = ResponseView(more_text=[texts.t("plain.unp_line", name=c.name, unp=c.unp) for c in hits[:8]])
            return _say(run, "unp_many", digits=digits)
        return _say(run, "unp_none" if len(digits) < 9 else "unp_none_full", digits=digits)
    if m is None or run.allowed_drafts - {"create_payment_draft"}:
        return False
    raw = m.group(1).strip()
    whole = re.sub(r"\s", "", raw)
    if not re.search(r"^[№#]|^no\s", low) and len(whole) > 12:
        return _say(run, "number_long")
    options: list[Option] = []
    if re.search(r"^[№#]|^no\s", low):
        return _read(run, "get_document_status", {"number": whole})
    value = None
    try:
        value = Decimal(whole.replace(",", "."))
    except InvalidOperation:
        return False
    run.facts.text(texts.t("plain.number_label"), raw, step=None, event=None, source="user")
    if value and value < Decimal("10000000"):
        options.append(Option(id="o1", label=texts.t("plain.number_sum"), payload={
            "action": "call", "operation": "create_payment_draft", "args": {"amount": f"{value:.2f}"}, "match": r"сумм|деньг|рубл|перв"}))  # fmt: skip
    if whole.isdigit():
        if len(whole) <= 9:
            options.append(Option(id=f"o{len(options) + 1}", label=texts.t("plain.number_doc"), payload={
                "action": "call", "operation": "get_document_status", "args": {"number": whole}, "match": r"документ|номер|черновик|плат[её]жк"}))  # fmt: skip
        options.append(Option(id=f"o{len(options) + 1}", label=texts.t("plain.number_unp"), payload={
            "action": "call", "operation": "find_counterparty", "args": {"query": whole}, "match": r"унп|упн|контрагент|получател"}))  # fmt: skip
    about_limit = re.search(r"лимит", S(_before(run))) or run.session.last_read_op == "list_cards"
    if value and about_limit and whole.isdigit():
        options.insert(0, Option(id="limit", label=texts.t("plain.number_limit"), payload={
            "action": "call", "operation": "manage_card", "args": {"action": "set_limit", "new_limit": f"{value:.2f}"}, "match": r"лимит|карт"}))  # fmt: skip
    run.allowed_drafts = set()
    run.clarification = Clarification(
        topic="ambiguous", question=texts.t("plain.number_question", number=raw), reason=texts.t("plain.number_why"),
        options=options, operation="",
    )  # fmt: skip
    return True


REVIEW_RE = re.compile(
    r"(?:разбери|разбор|разобрать|почему|отчего|из-за\s+чего|чаму|что\s+выросло)(?![а-я]).{0,60}?(?:трат\w*|расход\w*|выросл\w*|больше|увеличил\w*|подорожал\w*|выдатк\w*)|"
    r"(?:выросл\w*|подорожал\w*|увеличил\w*).{0,40}?(?:почему|отчего|чаму|из-за\s+чего)"
)
NEXT_SPEND_RE = re.compile(r"^(?:а|и|ну\s+а|а\s+если|а\s+ещ[её]|а\s+сколько)\s+(?:на|за|по)\s+(?P<what>[а-я]{4,20}(?:\s+и\s+[а-я]{4,20})?)(?:\s+(?:сколько|ушло|потратил\w*|кольки))?[\s?.!]*$")
SPEND_OPS = ("analyze_spending", "analyze_cashflow", "get_spending_trends")
SPEND_STEMS = (
    ("rent", "аренд|арэнд"), ("taxes", "налог|падатк|взнос|узнос|фсзн|подоходн"), ("salary", "зарплат|заработн|сотрудник"), ("suppliers", "поставщик|товар|пастаушчык|материал"),
    ("fees", "комисси|камиси"),
)  # fmt: skip


def spend_category(text: str) -> str | None:
    """Категория трат по слову: «аренду» — rent, «топливо» — fuel. Две разные — None."""
    from apps.agent.tools.money.stub_rules import categories

    found = [key for key, stems in SPEND_STEMS if re.search(r"(?<![а-я])(?:" + stems + ")", text)] + categories(text)
    return found[0] if len(set(found)) == 1 else None


def spend_period(op: str, layout: ResponseView | None) -> tuple[str, str] | None:
    """Период ответа о тратах — для следующей реплики «а на аренду?»."""
    if op not in SPEND_OPS or layout is None or not layout.period_text:
        return None
    days = re.findall(r"(\d{2})\.(\d{2})\.(\d{4})", layout.period_text)
    return (f"{days[0][2]}-{days[0][1]}-{days[0][0]}", f"{days[1][2]}-{days[1][1]}-{days[1][0]}") if len(days) == 2 else None


def _spending(run: Run, low: str) -> bool:
    """«Разбери траты на «Топливо» за октябрь» — разбор этой категории; «а на аренду?» следом — тот же ответ, что о рекламе,
    за тот же период."""
    if intent.user_amounts(run.message):
        return False
    if REVIEW_RE.search(low):
        from apps.agent.tools.money.reads import named_category

        key = named_category(run.raw_message or run.message) or spend_category(low)
        if key is not None:
            return not _read(run, "get_spending_trends", {"category": key, "period": (run.raw_message or run.message)[:200]})
    m = NEXT_SPEND_RE.match(low)
    if m is not None and run.session.last_read_op in SPEND_OPS:
        key = spend_category(m.group("what"))
        if key is not None:
            args: dict = {"categories": [key]}
            if run.session.last_spend_period is not None:
                args["date_from"], args["date_to"] = run.session.last_spend_period
            return not _read(run, "analyze_spending", args)
    return False


async def _category(orch: Orchestrator, run: Run, low: str) -> bool:
    """«Прочее — это что конкретно», «что входит в комиссии»: операции категории, а не её итог."""
    from apps.agent.tools.ops.transactions import category_code

    if not (CATEGORY_WHAT_RE.search(low) or CATEGORY_TAIL_RE.search(low)) or len(low.split()) > 12 or intent.user_amounts(run.message):
        return False
    for word in re.findall(r"[а-я]{5,}", low):
        if word.startswith(("конкрет", "подроб", "операц", "расшиф", "входит", "состо", "котор", "покаж", "можно", "сколько")):
            continue
        code = category_code(word)
        if code in ("customer", "acquiring", "own_transfer", "deposit", "fx", "loan"):
            return False
        if code is not None:
            _read(run, "search_transactions", {"category": word, "direction": "debit"})
            return True
    return False
