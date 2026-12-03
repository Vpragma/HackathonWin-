"""Проверщик ответа — последняя сверка перед отправкой (запись человека 02.12.2026 11:45, п. 4.2; банк из ТЗ).

Ответ сверяется с вопросом и с данными банка этого хода. Вопрос — это разбор модели (`run.understood`, контракт
`core/understand.py`), а без него — слова самой реплики. Данные — шаги, аргументы операций и факты этого хода.

Что проверяется и что делается, если не сходится:
- этапы документов («что на подписи», «почему отклонили», «в обработке») — ответ дал не список документов в работе:
  один повторный вызов `tz_payments(mode=track)` с тем же получателем, и ответ заменяется;
- вопрос «хватит ли» без расчёта (вместо него — вопрос «готовить ли платёж») — один вызов `tz_forecast`, расчёт идёт в
  ответ, вопрос с кнопками остаётся;
- остаток ответила общая операция банка («Расчётный счёт BYN: доступно…» дважды) — ответ `tz_money`: по каждому счёту
  под его номером, дублей строк и шагов нет;
- «нашёл N» — показано N: строка «И ещё N» заменяется строками из фактов этого хода;
- период: спросили одни даты, ответ — за другие — один повторный вызов с точными датами; не вышло — первой строкой
  честно «Посчитал за …, а не за …»; даты в обратном порядке или несуществующие — сказано первой строкой;
- счёт: спросили один счёт — строки других счетов и общий итог убираются; «единственный счёт», а счетов два — сказано;
- номер документа: спросили о № X, а в ответе его нет — один вызов `tz_payments(mode=track, document_id=X)`;
- запись: документ создан, хотя по разбору это вопрос, отрицание или пример — в журнал и пульт (запрет — в write_guard);
- нет данных — нет чисел: шаг «Остатки получены» при пустом ответе банка называет пробел прямо;
- ошибка — полностью текстом: «ничего не изменено», банк не ответил вовремя — так и сказано, с числом попыток;
- язык: вопрос по-английски или по-белорусски — главные строки ответа (остатки, итоги, списки, отказы) на его языке;
- склонение: «Контрагента «Омеге» нет» — «Омега».

Ни одной молчаливой подмены: каждое срабатывание — событие журнала `verification` (tool=answer_check, status=warning) и
оценка «плохо» в пульте банка («Оценки», пользователь «проверщик»). Пульта нет — ход не ломается.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи и шаблоны

from __future__ import annotations

import inspect
import json
import re
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.llm.base import ToolCall
from apps.agent.tools.tz import work
from apps.common.operations import RiskClass

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

BANK = "tz"
USER = "проверщик"
A = r"(?<![а-яёa-z])"
Z = r"(?![а-яёa-z])"
MONTHS = ("январ", "феврал", "март", "апрел", "ма[йяе]", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр")
MONTH_RE = "(" + "|".join(m + r"\w*" for m in MONTHS) + ")"
DATE_RE = re.compile(r"(?<!\d)(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?(?!\d)")
SPAN_RE = re.compile(r"(\d{2}\.\d{2}\.\d{4})\s*[–—-]\s*(\d{2}\.\d{2}\.\d{4})")
SPAN_WORDS_RE = re.compile(r"с\s+(\d{2}\.\d{2}\.\d{4})\s+по\s+(\d{2}\.\d{2}\.\d{4})")
DOC_NO_RE = re.compile(r"(?:№\s*|номер\w*\s+|(?<!\d))(\d{8})(?!\d)")
TRACK_MARK = "track.source"
PAYMENTS_RE = re.compile(A + r"(?:плат[её]ж\w*|платёжк\w*|платежк\w*|документ\w*|перевод\w*|оплат\w*|поручени\w*|что\s+(?:у\s+меня\s+)?(?:сейчас\s+)?(?:на|в)\s+|что\s+(?:там\s+)?вис\w*)")
FORECAST_RE = re.compile(A + r"(?:хват(?:ит|ает|ило)|останется|остан(?:усь|емся)\s+(?:ли\s+)?(?:с|в)|не\s+хватать|не\s+хватит|смогу\s+ли|могу\s+ли\s+(?:я\s+)?себе\s+позволить|уйду\s+(?:ли\s+)?в\s+минус|в\s+минус)")
UNKNOWN_PAYEE_RE = re.compile(r"Контрагента «([^»]+)» нет")
# имя, которого нет в данных банка, в любом тексте ответа: «Контрагента «Омеге» нет», «…по запросу «Омеге» не нашёл»
UNKNOWN_ANY_RE = re.compile(r"(?:Контрагента|контрагента|получателя|Получателя)(?:\s+по\s+запросу)?\s+«([^»]{3,40})»\s+(?:нет|не\s+наш[её]л)")
MORE_RE = re.compile(r"^И ещё (?:платежей|документов): (\d+)\.$")
ROW_RE = re.compile(r"^№ (\d+) от (\d{2}\.\d{2}\.\d{4})")
ACC_IN_TEXT_RE = re.compile(r"(?:сч[её]т\w*|рахун\w*|account)\s+(?:с\s+окончанием\s+|на\s+|№\s*)?(?:…|\.\.\.)?(\d{4})(?!\d)", re.IGNORECASE)
ONLY_ONE_RE = re.compile(A + r"(?:единственн\w*|одн(?:ом|ого)\s+(?:моём\s+|моем\s+)?(?:банковском\s+)?сч[её]т\w*)")
BALANCE_OPS = frozenset({"get_balances", "get_balance", "get_account_summary"})
GENERAL_DOC_OPS = ("get_document_status", "list_documents")
PERIOD_SAID_RE = re.compile(r"(?i)обратн\w*\s+порядк|раньше\s+начала|такой\s+даты\s+нет|нет\s+в\s+календаре|несуществующ\w*\s+дат")
# операции, чей успешный ответ — уже ответ на вопрос: проверщик его не подменяет списком документов в работе
ANSWER_OPS = frozenset({"tz_money", "tz_spending", "tz_open", "tz_payments", "tz_forecast", "tz_favorite"})
MONEY_IN_LINE_RE = re.compile(r"\d,\d{2}[\s\u00a0\u202f]*(?:BYN|USD|EUR)")
# поручение или отказ от него: «заплати», «подготовь», «создай», «не создавай», «стоп» — не вопрос о документах в работе
ORDER_WORDS_RE = re.compile(A + r"(?:за|о)?плати(?:те)?(?![а-яё])|переведи|перечисли|подготов\w*|созда\w*|сдела\w*\s+(?:плат|черновик|документ)|оформ\w*|не\s+(?:нужно|надо|созда\w*|готов\w*)|стоп(?![а-яё])|передумал\w*|отмен\w*|удали\w*")
TRACK_WORDS_RE = re.compile(A + r"(?:что\s+(?:там\s+)?с\s+(?:мо\w+\s+)?(?:плат[её]ж\w*|оплат\w*|перевод\w*|документ\w*)|где\s+(?:мо[йяи]\s+)?(?:плат[её]ж\w*|перевод\w*|деньги)|статус\w*\s+(?:плат|док))")  # общие операции документов: этапов банка из ТЗ не знают
# вопрос об остатке по-английски и по-белорусски: правила его не узнают — остаток всё равно должен быть (m1, m2)
FOREIGN_MONEY_RE = {
    "en": re.compile(r"\b(?:how\s+much\s+(?:money|cash)|balances?|my\s+accounts?|money\s+(?:do\s+i\s+have|on\s+my|in\s+my))\b", re.I),
    "be": re.compile(r"(?:колькі\s+(?:у|ў)?\s*(?:мяне\s+)?грош|грошай\s+на\s+рахунк|рэшт\w*|баланс\w*)", re.I),
}


@dataclass
class Finding:
    rule: str
    what: str  # что не сошлось — в журнал и в пульт
    fixed: bool = False  # исправлено кодом (повторный вызов, недостающие строки)
    line: str = ""  # честная первая строка, если исправить нельзя


def T(key: str, **values: Any) -> str:  # noqa: N802 — как `texts.t`
    return texts.t(f"check.{key}", **values)


def mine(run: Run) -> bool:
    return (run.ident.bank or "") == BANK and run.direct is None


def said(run: Run) -> str:
    """Реплика человека, как он её написал (до перевода раскладки и «тыщ»): по ней судим о языке и о спрошенном."""
    return (run.request.message or run.raw_message or run.message or "").strip()


def low(text: str) -> str:
    return (text or "").lower().replace("ё", "е")


def kind_of(run: Run) -> str:
    if run.refusal is not None:
        return "refusal"
    if run.error is not None:
        return "error"
    if run.clarification is not None:
        return "clarification"
    if run.drafts:
        return "confirmation_required"
    return "answer"


def calls_made(run: Run) -> list[tuple[str, dict[str, Any]]]:
    """Вызовы операций этого хода с аргументами (успешные, по журналу хода `done_calls`), по порядку."""
    out: list[tuple[str, dict[str, Any]]] = []
    for key in run.done_calls:
        at = key.find("{")
        if at <= 0:
            continue
        try:
            out.append((key[:at], json.loads(key[at:])))
        except ValueError:
            continue
    for call in (run.resume_call, *run.code_calls, run.clarify_call):
        if call is not None and all(name != call.name or args != call.arguments for name, args in out):
            out.append((call.name, dict(call.arguments)))
    return out


def ops_done(run: Run) -> list[str]:
    return [s.operation for s in run.steps if s.operation]


def answer_lines(run: Run) -> list[str]:
    if run.summary_lines:
        return list(run.summary_lines)
    if run.clarification is not None:
        return run.clarification.question.split("\n")
    if run.error is not None:
        return [run.error.what]
    if run.refusal is not None:
        return [run.refusal.text]
    return (run.model_text or "").split("\n")


# --- язык ответа = язык вопроса ---------------------------------------------------------------------------------------
def language(run: Run) -> str:
    """ru, en или be. Разбор модели знает лучше; без него — по буквам: латиница — английский, і/ў — белорусский."""
    found = getattr(run.understood, "language", None) if run.understood is not None else None
    if found in ("ru", "en", "be"):
        return found
    text = said(run)
    cyrillic = len(re.findall(r"[А-Яа-яЁёІіЎў]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if re.search(r"[іІўЎ]", text):
        return "be"
    # «ты Claude?», «покажи IBAN» — русская реплика с латинским словом; английская — без кириллицы вовсе
    return "en" if cyrillic == 0 and latin >= 3 else "ru"


def _pattern(template: str) -> re.Pattern[str] | None:
    """Шаблон «Счёт {acc}: {amount}.» → выражение, которое узнаёт строку ответа и достаёт подстановки."""
    parts = re.split(r"(\{[a-z_]+\})", template)
    seen: set[str] = set()
    out = []
    for part in parts:
        m = re.fullmatch(r"\{([a-z_]+)\}", part)
        if m:
            name = m.group(1)
            out.append(f"(?P={name})" if name in seen else f"(?P<{name}>.+?)")
            seen.add(name)
        else:
            out.append(re.escape(part))
    if not seen and not template:
        return None
    return re.compile("^" + "".join(out) + "$", re.S)


def _lang_keys(lang: str) -> list[tuple[re.Pattern[str], str]]:
    """Пары «выражение русского шаблона → шаблон на языке вопроса» из texts (tz.lang.<язык>.<ключ шаблона>)."""
    node = texts.node(f"tz.lang.{lang}") if texts.has(f"tz.lang.{lang}") else {}
    pairs: list[tuple[int, re.Pattern[str], str]] = []

    def walk(prefix: str, sub: Any) -> None:
        if isinstance(sub, dict):
            for k, v in sub.items():
                if not k.startswith("_"):
                    walk(f"{prefix}.{k}" if prefix else k, v)
            return
        key = next((k for k in (f"tz.{prefix}", prefix) if texts.has(k) and isinstance(texts.node(k), str)), None)
        if isinstance(sub, str) and key is not None:
            source = texts.node(key)
            rx = _pattern(source)
            if rx is not None:
                pairs.append((len(re.sub(r"\{[a-z_]+\}", "", source)), rx, sub))

    walk("", node)
    pairs.sort(key=lambda p: -p[0])
    return [(rx, target) for _, rx, target in pairs]


def translate(lines: list[str], lang: str) -> tuple[list[str], int]:
    """Строки ответа на язык вопроса. Возвращает строки и сколько из них переведено. Значения (суммы, номера, имена из
    данных банка) остаются как есть."""
    if lang == "ru":
        return lines, 0
    pairs = _lang_keys(lang)
    out: list[str] = []
    done = 0
    for line in lines:
        new = line
        for rx, target in pairs:
            m = rx.match(line)
            if m:
                try:
                    new = texts.fill(target, **m.groupdict())
                    done += 1
                except texts.TextError:
                    new = line
                break
        out.append(new)
    return out, done


# --- период ----------------------------------------------------------------------------------------------------------
def _month(word: str) -> int | None:
    for i, stem in enumerate(MONTHS, start=1):
        if re.match(stem, word):
            return i
    return None


@dataclass
class Asked:
    start: date
    end: date
    reversed: bool = False
    words: str = ""


def asked_period(run: Run) -> Asked | None:
    """Период, который назвал человек: из разбора модели, а без него — точными датами из реплики. Месяц целиком
    («за ноябрь») сюда не попадает — его понимают и операции; здесь — дни, которые легко подменить месяцем."""
    if run.understood is not None:
        for part in run.understood.parts:
            if part.period is not None:
                return Asked(part.period.start, part.period.end, False, part.period.label)
    text = low(said(run))
    year = run.clock_today.year if run.clock_today else date.today().year  # noqa: DTZ011 — запасной год, если часов нет
    m = re.search(A + r"с\s+(\d{1,2})\s+(?:" + MONTH_RE + r"\s+)?по\s+(\d{1,2})\s+" + MONTH_RE + r"(?:\s+(\d{4}))?", text)
    if m:
        d1, m1, d2, m2, y = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
        mon2 = _month(m2)
        mon1 = _month(m1) if m1 else mon2
        yy = int(y) if y else year
        try:
            a, b = date(yy, mon1 or 1, int(d1)), date(yy, mon2 or 1, int(d2))
        except ValueError:
            return None
        return Asked(min(a, b), max(a, b), a > b, m.group(0))
    m = re.search(r"с\s+(\d{1,2}\.\d{1,2}(?:\.\d{4})?)\s+по\s+(\d{1,2}\.\d{1,2}(?:\.\d{4})?)", text)
    if m:
        got = [_date(x, year) for x in (m.group(1), m.group(2))]
        if None in got:
            return None
        a, b = got  # type: ignore[misc]
        return Asked(min(a, b), max(a, b), a > b, m.group(0))
    m = re.search(A + r"(?:за|на)\s+(\d{1,2}\.\d{1,2}(?:\.\d{4})?)(?![\d.]|\s*[–—-]|\s+по)", text)
    if m and (one := _date(m.group(1), year)) is not None:
        return Asked(one, one, False, m.group(0))
    return None


def _date(text: str, year: int) -> date | None:
    parts = text.split(".")
    try:
        return date(int(parts[2]) if len(parts) > 2 and parts[2] else year, int(parts[1]), int(parts[0]))
    except (ValueError, IndexError):
        return None


def bad_dates(run: Run) -> list[str]:
    """«За 31.11» — такой даты нет."""
    out = []
    for m in DATE_RE.finditer(said(run)):
        day, month = int(m.group(1)), int(m.group(2))
        year = int(m.group(3)) if m.group(3) else 2026
        try:
            date(year, month, day)
        except ValueError:
            if 1 <= month <= 12:
                out.append(m.group(0))
    return out


def used_period(lines: list[str], run: Run) -> tuple[date, date] | None:
    """Период, за который посчитан ответ: «01.11.2026–30.11.2026», «с 01.11.2026 по 30.11.2026» или допущение операции."""
    for line in [*lines, *(a.text for a in run.assumptions)]:
        m = SPAN_RE.search(line) or SPAN_WORDS_RE.search(line)
        if m:
            a, b = (_date(x, 2026) for x in (m.group(1), m.group(2)))
            if a and b:
                return a, b
    return None


def fmt(d: date) -> str:
    return d.strftime("%d.%m.%Y")


# --- проверщик -------------------------------------------------------------------------------------------------------
class Checker:
    def __init__(self, orch: Orchestrator, run: Run) -> None:
        self.orch, self.run = orch, run
        self.findings: list[Finding] = []
        self.calls = 0  # повторных вызовов операций: не больше двух за ход

    def note(self, rule: str, what: str, *, fixed: bool = False, line: str = "") -> None:
        self.findings.append(Finding(rule, what, fixed, line))

    async def call(self, name: str, args: dict[str, Any], replace: set[str] | None = None) -> bool:
        """Повторный вызов операции тем же путём, что у модели (шаг, факты, журнал). Строки ответа операций из `replace`
        уходят — остаётся ответ нового вызова. False — не вышло (ошибка банка, вопрос), ответ прежний."""
        run = self.run
        if self.calls >= 2:
            return False
        self.calls += 1
        before = (list(run.summary_blocks), list(run.summary_block_ops), run.layout, run.clarification, run.error)
        call = ToolCall(id=f"check_{run.turn}_{self.calls}", name=name, arguments=args)
        try:
            await self.orch._execute(run, [call])  # noqa: SLF001 — тот же путь, что у модели и кода
        except Exception as exc:  # noqa: BLE001 — повторный вызов не должен ронять ответ
            run.log.emit("verification", "system", tool="answer_check", status="warning",
                         result_brief=f"повторный вызов {name} не удался: {type(exc).__name__}")  # fmt: skip
            run.summary_blocks, run.summary_block_ops, run.layout, run.clarification, run.error = before
            run.summary_lines = [x for b in run.summary_blocks for x in b]
            return False
        drop = replace or set()
        old_ids = {id(b) for b in before[0]}
        fresh = [(b, o) for b, o in zip(run.summary_blocks, run.summary_block_ops, strict=False) if id(b) not in old_ids]
        asked_back = run.clarification is not None and before[3] is None and run.clarification.operation == name
        if asked_back and not fresh and run.error is None:
            # «Платежей Бете с 03.11 по 12.11 нет. Показать за всё время?» — это и есть ответ на спрошенные дни (x036)
            kept_old = [(b, o) for b, o in zip(before[0], before[1], strict=False) if o not in drop]
            run.summary_blocks, run.summary_block_ops = [b for b, _ in kept_old], [o for _, o in kept_old]
            run.summary_lines = [x for b in run.summary_blocks for x in b]
            return True
        if run.error is not None or not fresh:
            run.summary_blocks, run.summary_block_ops, run.layout, run.clarification, run.error = before
            run.summary_lines = [x for b in run.summary_blocks for x in b]
            return False
        kept = [(b, o) for b, o in zip(run.summary_blocks, run.summary_block_ops, strict=False) if id(b) in old_ids and o not in drop]
        # новый ответ — первым, прежние блоки других операций (не заменённые) — после
        keep = [*fresh, *kept]
        run.summary_blocks, run.summary_block_ops = [b for b, _ in keep], [o for _, o in keep]
        run.summary_lines = [x for b in run.summary_blocks for x in b]
        run.summary_key, run.keep_template = "answer", True
        run.keep_lines = max(run.keep_lines, len(run.summary_lines))
        if run.clarification is not None and (before[3] is None or before[3].operation in drop):
            # вопрос задавала операция, чей ответ заменён: на него уже ответил новый вызов
            run.clarification, run.clarify_call = None, None
            run.extra_options = []
        if not before[0]:
            # прежний ответ — не операция («на общие вопросы не отвечаю» и кнопки): его заменил ответ банка
            run.extra_options = []
            run.session.off_topic.discard(run.trace_id)
        return True

    # --- правила ----------------------------------------------------------------------------------------------------
    async def foreign_question(self) -> None:
        """Вопрос об остатке по-английски или по-белорусски, а ответа нет (правила сочли его «не о банке») — остатки."""
        run = self.run
        lang = language(run)
        if lang == "ru" or run.drafts or run.error is not None or lang not in FOREIGN_MONEY_RE:
            return
        if any(o in BALANCE_OPS or o == "tz_money" for o in ops_done(run)) or not FOREIGN_MONEY_RE[lang].search(said(run)):
            return
        if await self.call("tz_money", {}, replace=set(ops_done(run))):
            run.extra_options = []
            run.session.off_topic.discard(run.trace_id)
            self.note("lang", f"вопрос об остатке на языке «{lang}» остался без ответа — показаны остатки", fixed=True)

    async def statuses(self) -> None:
        """«Что на подписи и в обработке», «почему отклонили», «найди принятый банком платёж»: ответ — документы в работе
        (`tz_payments(mode=track)`). Общая операция документов в банке из ТЗ этапов не знает: «Черновик» вместо «Готов к
        подписанию», «совпадений нет» по получателю (К1, q037, q039) — её ответ заменяется."""
        run = self.run
        text = said(run)
        groups = work.asked_groups(text)
        if run.understood is not None:
            asked = {s for p in run.understood.parts for s in p.statuses}
            if asked and not groups:
                groups = [g for g, stages in work.GROUPS.items() if asked & set(stages)] or groups
        # Правило C1 и главного: заменяем, только если ответ дала общая операция документов или ответа нет вовсе.
        # «успешные», «проведённые», «завершённые» — об исполненных: сами по себе замену не запускают
        groups = [g for g in groups if g != "executed"]
        if any(self.orch._risk(st.operation) is RiskClass.DRAFT for st in run.steps):  # noqa: SLF001
            return  # в ходе была запись или отмена («удали этот черновик»): её ответ не подменяем
        from apps.agent.core import write_guard

        if ORDER_WORDS_RE.search(low(text)) or write_guard.reason(text) is not None:
            return  # «заплати…, нет, стоп, не создавай черновик» — поручение или отказ от него, а не вопрос о документах (q075)
        answered = [st for st in run.steps if st.status == "ok" and st.operation in ANSWER_OPS]
        tracked = any(n == "tz_payments" and a.get("mode") == "track" for n, a in calls_made(run))
        why_rejected = "rejected" in groups and bool(work.WHY_RE.search(low(text)))
        if answered and not tracked and not why_rejected:
            return  # ответ чтения уже есть (остатки, траты, раздел, платежи не в режиме track) — он и есть ответ (q016, q024, q027, q149)
        # «почему отклонили платёж Ипсилону» — нужен сам отказ с кодом и причиной (К5), даже если ответила другая операция
        general = [st for st in run.steps if st.operation in GENERAL_DOC_OPS]
        about_docs = PAYMENTS_RE.search(low(text)) or re.search(r"подп\w{0,2}с|обработ|обрабатыва|отклон|черновик", low(text))
        # «что там с платежом на 720», «где мой платёж Бете» без ответа операцией — тоже о документах в работе (x158)
        fate = TRACK_WORDS_RE.search(low(text)) and not any(o.startswith("tz_") for o in ops_done(run))
        if not about_docs or not groups and not general and not fate:
            return
        failed_general = run.error is not None and general and general[-1].status == "error"
        if run.drafts or run.refusal is not None or self.track_shown() or run.error is not None and not failed_general:
            return
        if run.clarification is not None and run.clarification.operation not in ("tz_payments", *GENERAL_DOC_OPS, "tz_open", ""):
            return  # вопрос операции записи — его не перебиваем
        if FORECAST_RE.search(low(text)):
            return  # «хватит ли с учётом документов на подписи» — это прогноз
        if "tz_open" in ops_done(run) and not work.WHY_RE.search(low(text)):
            return  # «какие платежи отклонены?» — раздел «Отказанные» с кнопкой перехода; «почему» — нужен сам отказ
        args: dict[str, Any] = {"mode": "track"}
        for name, got in reversed(calls_made(run)):
            who = {k: got[k] for k in ("counterparty_id", "query") if got.get(k)}
            if not who and got.get("counterparty_query"):
                who = {"query": got["counterparty_query"]}
            if (name.startswith("tz_") or name in GENERAL_DOC_OPS) and who:
                args.update(who)
                break
        else:
            from apps.agent.core import tz_route

            try:
                args.update(await tz_route.track_payee(run))  # «ипсилону платёж отклонён — почему?»: о чьём платеже
            except Exception:  # noqa: BLE001, S110 — получателя не узнали: покажем все документы в работе
                pass
        number = DOC_NO_RE.search(text)
        if number:
            args = {"mode": "track", "document_id": number.group(1)}
        error = run.error
        if failed_general:
            run.error = None  # «совпадений нет» общей операции — не ответ банка о документах: спросим документы заново
        replace = set(ops_done(run)) | {"tz_payments"}
        what = ", ".join(groups) or "документы"
        if await self.call("tz_payments", args, replace=replace):
            if failed_general:
                run.steps = [s for s in run.steps if s not in general]  # ошибка общей операции — не шаг ответа
            self.note("statuses", f"спросили о документах ({what}), ответ был не списком документов в работе — показан список", fixed=True)
        else:
            run.error = error
            self.note("statuses", f"спросили о документах ({what}), список документов в работе получить не удалось")

    def track_shown(self) -> bool:
        mark = texts.t(f"tz.{TRACK_MARK}")
        return mark in self.run.summary_lines

    async def forecast(self) -> None:
        """«Хватит ли…», «сколько останется…» — без расчёта (вопрос «готовить ли платёж», «С какого счёта?») — посчитать."""
        run = self.run
        text = said(run)
        if not FORECAST_RE.search(low(text)) or "tz_forecast" in ops_done(run) or run.drafts or run.error is not None:
            return
        guard = texts.t_or("guard.question", "")
        asked_pay = run.clarification is not None and (run.clarification.question == guard or run.clarification.operation in ("tz_payment", "create_payment_draft"))
        if run.clarification is not None and not asked_pay:
            return
        answered = [o for o in ops_done(run) if o.startswith("tz_")]
        if run.clarification is None and any(o not in ("tz_payments", "tz_money") for o in answered):
            return  # на вопрос ответила другая операция банка (траты, раздел, платёж) — её не перебиваем
        if run.clarification is None and "tz_payments" in answered and any(a.get("mode") == "track" for n, a in calls_made(run) if n == "tz_payments"):
            return  # «хватит ли с учётом документов в обработке» — уже показаны документы
        from apps.agent.core.intent import normalize_money, user_amounts

        spoken, _ = normalize_money(text, about_money=True)  # «18 тыщ», «пятихатка» — суммой, а не «18»
        amounts = [a for a in user_amounts(spoken) if a > 0]
        args: dict[str, Any] = {"mode": "amount", "amount": f"{amounts[0]:.2f}"} if len(amounts) == 1 else {"mode": "regular"}
        question = run.clarification
        if not await self.call("tz_forecast", args, replace=set(ops_done(run))):
            self.note("forecast", "вопрос «хватит ли» остался без расчёта: расчёт не получился")
            return
        if question is not None:
            # расчёт — ответ на вопрос; «готовить ли платёж» с кнопками остаётся следом: документа нет без явной просьбы
            lines = run.read_lines.get("tz_forecast") or run.summary_lines
            question.question = "\n".join([*lines, question.question])
            run.clarification = question
            run.summary_lines, run.summary_blocks, run.summary_block_ops = [], [], []
        self.note("forecast", "вопрос «хватит ли» был без расчёта — посчитано", fixed=True)

    def balances(self) -> None:
        """Остаток ответила общая операция («Расчётный счёт BYN: доступно…» — у двух счетов одно название): ответ —
        `tz_money`, строки и шаги общей операции — убрать (m2, q081–q084, «Что я сделал» без дублей)."""
        run = self.run
        ops = ops_done(run)
        dup = [o for o in ops if o in BALANCE_OPS]
        if not dup or "tz_money" not in ops:
            return
        keep = [(b, o) for b, o in zip(run.summary_blocks, run.summary_block_ops, strict=False) if o not in BALANCE_OPS]
        run.summary_blocks, run.summary_block_ops = [b for b, _ in keep], [o for _, o in keep]
        run.summary_lines = [x for b in run.summary_blocks for x in b]
        gone = {s.id for s in run.steps if s.operation in BALANCE_OPS}
        run.steps = [s for s in run.steps if s.operation not in BALANCE_OPS]
        if run.layout is not None:
            own = {f.id for f in run.facts.facts if f.source_step_id and f.source_step_id.split(".")[0] in gone}
            items = [i for i in run.layout.items if i.fact_id not in own]
            theirs = {x for o in dup for x in run.read_lines.get(o) or []}
            more = [x for x in run.layout.more_text if x not in theirs and not x.startswith("Ещё:")]
            table = [f for f in run.layout.table_fact_ids if f not in own]
            run.layout = run.layout.model_copy(update={"items": items, "more_text": more, "table_fact_ids": table})
        self.note("balances", f"остаток дважды: {', '.join(sorted(set(dup)))} и tz_money — оставлен ответ по каждому счёту", fixed=True)

    async def general_balance(self) -> None:
        """Остаток в банке из ТЗ ответила только общая операция (без номеров счетов) — один вызов `tz_money`."""
        run = self.run
        ops = ops_done(run)
        if not any(o in BALANCE_OPS for o in ops) or "tz_money" in ops or run.drafts or run.error is not None or run.clarification is not None:
            return
        if await self.call("tz_money", {}, replace=set(BALANCE_OPS)):
            run.steps = [s for s in run.steps if s.operation not in BALANCE_OPS]
            if run.layout is not None:
                run.layout = run.layout.model_copy(update={"more_text": [x for x in run.layout.more_text if not x.startswith("Ещё:")]})
            self.note("balances", "остаток ответила общая операция без номеров счетов — ответ по каждому счёту (tz_money)", fixed=True)

    def rows(self) -> None:
        """«И ещё платежей: N» — строки из фактов этого хода: «нашёл N» = показано N (К1, q083, q089)."""
        run = self.run
        lines = run.summary_lines
        at = next((i for i, x in enumerate(lines) if MORE_RE.match(x)), None)
        if at is None:
            return
        shown = {m.group(1) for x in lines if (m := ROW_RE.match(x))}
        label = texts.t("tz.label.payment", number="{n}", date="{d}")
        rx = _pattern(label)
        extra: list[str] = []
        for f in run.facts.facts:
            m = rx.match(f.label) if rx is not None and f.kind == "money" else None
            if m and m.group("n") not in shown:
                shown.add(m.group("n"))
                extra.append(texts.t("tz.payments.row", number=m.group("n"), date=m.group("d"), amount=f"{f.value} {f.unit or ''}".strip()))
        want = int(MORE_RE.match(lines[at]).group(1))  # type: ignore[union-attr]
        if len(extra) >= want:
            run.summary_lines = [*lines[:at], *extra[:want], *lines[at + 1 :]]
            run.keep_lines = max(run.keep_lines, len(run.summary_lines))
            run.summary_blocks = [list(run.summary_lines)]
            run.summary_block_ops = run.summary_block_ops[:1]
            self.note("rows", f"«И ещё {want}» — показаны все строки из данных хода", fixed=True)
        else:
            self.note("rows", f"«И ещё {want}»: строк в данных хода {len(extra)} — список неполный",
                      line=T("rows_short", shown=str(len(shown)), total=str(len(shown) + want - len(extra))))  # fmt: skip

    def accounts(self) -> None:
        """Спросили один счёт — строки других счетов и итог убрать; «единственный счёт», а их два — сказать."""
        run = self.run
        if "tz_money" not in ops_done(run) or run.error is not None:
            return
        text = said(run)
        named = {m.group(1) for m in ACC_IN_TEXT_RE.finditer(text)}
        if run.understood is not None:
            named |= {a for p in run.understood.parts for a in p.accounts if p.ask == "balance"}
        acc_rx = _pattern(texts.t("tz.money.account", acc="{acc}", amount="{amount}"))
        none_rx = _pattern(texts.t("tz.money.no_balance", acc="{acc}"))
        rows = [(i, m.group("acc")) for i, x in enumerate(run.summary_lines) if acc_rx and (m := acc_rx.match(x) or (none_rx and none_rx.match(x)))]
        tails = {acc[-4:] for _, acc in rows}
        if len(named) == 1 and len(rows) > 1 and (one := next(iter(named))) in tails:
            total_rx = _pattern(texts.t("tz.money.total", amount="{amount}"))
            drop = {i for i, acc in rows if acc[-4:] != one} | {i for i, x in enumerate(run.summary_lines) if total_rx and total_rx.match(x)}
            run.summary_lines = [x for i, x in enumerate(run.summary_lines) if i not in drop]
            run.summary_blocks, run.summary_block_ops = [list(run.summary_lines)], ["tz_money"]
            if run.layout is not None:
                keep = [f.id for f in run.facts.facts if f.label.endswith(one) and f.kind == "money"]
                run.layout = run.layout.model_copy(update={"table_fact_ids": keep, "total_fact_id": None})
            self.note("accounts", f"спросили счёт …{one} — строки других счетов и общий итог убраны", fixed=True)
        elif ONLY_ONE_RE.search(low(text)) and len(rows) > 1:
            names = ", ".join(sorted({acc for _, acc in rows}))
            self.note("accounts", "человек думает, что счёт один, а их несколько", line=T("accounts_many", count=str(len(rows)), names=names))

    async def period(self) -> None:
        """Спросили дни — ответ за месяц: один повторный вызов с точными датами; не вышло — честная первая строка."""
        run = self.run
        if run.error is not None or run.refusal is not None or run.drafts:
            return
        if any(PERIOD_SAID_RE.search(x) for x in answer_lines(run)):
            return  # ответ уже назвал ошибку периода — молчим
        for bad in bad_dates(run):
            self.note("period", f"даты {bad} нет в календаре", line=T("period_invalid", date=bad))
        asked = asked_period(run)
        if asked is None:
            return
        if any(n == "tz_forecast" for n, _ in calls_made(run)):
            return  # прогноз: история за прошлые месяцы — его основа, а не подмена спрошенных дат (проверка 02.12)
        lines = answer_lines(run)
        if any(PERIOD_SAID_RE.search(x) for x in lines):
            return  # операция сама сказала, что даты в обратном порядке или такой даты нет: вторая строка только собьёт
        used = used_period(lines, run)
        if used == (asked.start, asked.end):
            if asked.reversed:
                self.note("period", "даты названы в обратном порядке", line=T("period_reversed", start=fmt(asked.start), end=fmt(asked.end)))
            return
        if used is None and not any(n in ("tz_payments", "tz_spending") for n, _ in calls_made(run)):
            return  # ответ не о платежах за период — сверять не с чем
        words = f"с {fmt(asked.start)} по {fmt(asked.end)}"
        for name, args in reversed(calls_made(run)):
            if name == "tz_spending" or name == "tz_payments" and args.get("mode", "list") in ("list", "total", "latest"):
                new = {**args, "period": words}
                new.pop("date_from", None)
                new.pop("date_to", None)
                was = f"{fmt(used[0])}–{fmt(used[1])}" if used else T("all_time")
                if await self.call(name, new, replace={name}) and self.period_now(asked):
                    self.note("period", f"период был {was}, спросили {words} — посчитано заново", fixed=True)
                    if asked.reversed:
                        self.note("period", "даты названы в обратном порядке",
                                  line=T("period_reversed", start=fmt(asked.start), end=fmt(asked.end)))  # fmt: skip
                    return
                break
        was = f"{fmt(used[0])}–{fmt(used[1])}" if used else T("all_time")
        self.note("period", f"период {was} вместо {words}", line=T("period_other", used=was, asked=f"{fmt(asked.start)}–{fmt(asked.end)}"))

    def period_now(self, asked: Asked) -> bool:
        if self.run.clarification is not None:
            return True  # операция ответила вопросом о спрошенных днях («платежей нет — показать за всё время?»)
        """После повторного вызова ответ — за спрошенные дни: так написано в ответе, а если дат в нём нет («Ваши платежи:
        1 на …»), — все платежи последнего шага попадают в эти дни."""
        run = self.run
        used = used_period(run.summary_lines, run)
        if used is not None:
            return used == (asked.start, asked.end)
        last = run.steps[-1].id if run.steps else ""
        rx = _pattern(texts.t("tz.label.payment", number="{n}", date="{d}"))
        days = [_date(m.group("d"), asked.start.year) for f in run.facts.facts
                if f.source_step_id and f.source_step_id.split(".")[0] == last and rx is not None and (m := rx.match(f.label))]
        return all(d is not None and asked.start <= d <= asked.end for d in days)

    async def document(self) -> None:
        """Спросили о документе № X, а в ответе его нет — показать именно его (track по номеру)."""
        run = self.run
        if run.drafts or run.error is not None or run.refusal is not None or run.clarification is not None:
            return
        number = None
        if run.understood is not None:
            number = next((p.document for p in run.understood.parts if p.document), None)
        if number is None and (m := DOC_NO_RE.search(said(run))):
            number = m.group(1)
        if not number or number in "\n".join(answer_lines(run)):
            return
        if not any(o.startswith("tz_") or o in ("get_document_status", "list_documents") for o in ops_done(run)):
            return
        if await self.call("tz_payments", {"mode": "track", "document_id": number}, replace=set(ops_done(run))):
            self.note("document", f"спросили о № {number}, в ответе его не было — показан он", fixed=True)

    def one_method(self) -> None:
        """Один метод на один вопрос (С6, q069): прогноз посчитан дважды разными способами — остаётся последний (он уточняет
        первый); остатки рядом с прогнозом — лишние: прогноз сам называет остаток по каждому счёту."""
        run = self.run
        ops = run.summary_block_ops
        if "tz_forecast" in ops and ops[0] != "tz_forecast" and FORECAST_RE.search(low(said(run))):
            # «смогу ли я сделать два перевода…»: первым — расчёт, а не тарифы или остатки (ответ — первой строкой)
            at = ops.index("tz_forecast")
            run.summary_blocks.insert(0, run.summary_blocks.pop(at))
            run.summary_block_ops.insert(0, run.summary_block_ops.pop(at))
            run.summary_lines = [x for b in run.summary_blocks for x in b]
            ops = run.summary_block_ops
        if ops.count("tz_forecast") < 2 and not ("tz_forecast" in ops and "tz_money" in ops):
            return
        last = run.read_lines.get("tz_forecast") or []
        keep: list[tuple[list[str], str]] = []
        kept_forecast = False
        for block, op in zip(run.summary_blocks, ops, strict=False):
            if op == "tz_money":
                continue
            if op == "tz_forecast":
                if kept_forecast or (last and block != last):
                    continue
                kept_forecast = True
            keep.append((block, op))
        if not kept_forecast:
            return
        run.summary_blocks, run.summary_block_ops = [b for b, _ in keep], [o for _, o in keep]
        run.summary_lines = [x for b in run.summary_blocks for x in b]
        run.keep_lines = max(run.keep_lines, len(run.summary_lines))
        self.note("parts", "прогноз и остатки посчитаны несколькими способами — оставлен один расчёт", fixed=True)

    def second_noise(self) -> None:
        """«На второй вопрос из этой фразы ответить не получилось» — ложная строка, когда «второй вопрос» — слова условия
        прогноза («…если заплачу только аренду, налоги и взносы»): на них уже ответил сам прогноз (c6)."""
        run = self.run
        line = texts.t_or("clarify.second_failed", "")
        if not line or line not in run.summary_lines or "tz_forecast" not in ops_done(run):
            return
        from apps.agent.core import second

        covered = {"forecast_balance", "list_obligations", "get_balances", "get_tariffs_and_limits"}
        if all(c.name in covered for c in second.asks(said(run))):
            run.summary_lines = [x for x in run.summary_lines if x != line]
            run.summary_blocks = [[x for x in b if x != line] for b in run.summary_blocks]
            self.note("parts", "строка «на второй вопрос ответить не получилось» — ложная: условие прогноза учтено в нём", fixed=True)

    def writes(self) -> None:
        run = self.run
        if run.understood is not None and run.understood.no_write and run.drafts:
            numbers = ", ".join(d.number for d, _ in run.drafts)
            self.note("write", f"документ № {numbers} создан, хотя по разбору это не поручение ({', '.join(sorted(run.understood.flags)) or run.understood.kind})")

    def no_data(self) -> None:
        """Нет данных — нет чисел (К3): шаг остатков при пустом ответе банка не говорит «получены»."""
        run = self.run
        gaps = [a.text for a in run.assumptions]
        empty = texts.t("tz.gap.no_balance", acc="{acc}")
        rx = _pattern(empty)
        missing = [g for g in gaps if rx is not None and rx.match(g)]
        if not missing:
            return
        # банк не вернул ни одного остатка — это пустой ответ банка, а не «в данных нет» (k3): сказать именно так, без чисел
        none_rx = _pattern(texts.t("tz.money.no_balance", acc="{acc}"))
        empty_accs = [m.group("acc") for x in run.summary_lines if none_rx and (m := none_rx.match(x))]
        # хоть одна сумма остатка в ответе есть (в том числе по счёту вне списка) — банк ответил, это не пустой ответ
        with_money = [x for x in run.summary_lines if re.search(r"\d,\d{2}[\s\u00a0\u202f]*(?:BYN|USD|EUR|RUB)", x)]
        if empty_accs and not with_money:
            first = next(i for i, x in enumerate(run.summary_lines) if none_rx and none_rx.match(x))
            rest = [x for x in run.summary_lines if not (none_rx and none_rx.match(x))]
            run.summary_lines = [*rest[:first], T("no_balances_all", accs=", ".join(empty_accs)), *rest[first:]]
            run.summary_blocks, run.summary_block_ops = [list(run.summary_lines)], run.summary_block_ops[:1]
            self.note("no_data", "банк не вернул ни одного остатка — сказано, что ответ банка пустой", fixed=True)
        money_facts = [f for f in run.facts.facts if f.kind == "money" and f.source == "bank" and f.label.startswith(texts.t("tz.label.balance", acc="").strip())]
        for s in run.steps:
            if s.operation in ("tz_money", "tz_forecast") and s.status == "ok" and not [f for f in money_facts if (f.source_step_id or "").split(".")[0] == s.id]:
                s.brief = T("no_balance_brief")
                self.note("no_data", "банк не отдал остатков, а шаг говорил «получены» — шаг назван честно", fixed=True)

    def error_text(self) -> None:
        """Ошибка — полностью текстом: «ничего не изменено»; банк не ответил вовремя — так и сказано, с попытками (s08, s09)."""
        run = self.run
        err = run.error
        if err is None:
            return
        failed = next((s for s in reversed(run.steps) if s.status in ("error", "running")), None)
        if err.code == "TIMEOUT" and failed is not None and failed.operation.startswith("tz_"):
            attempts = self.attempts(failed.id)
            seconds = max(1, round(failed.duration_ms / 1000)) if failed.duration_ms else None
            why = T("slow_why", seconds=str(seconds)) if seconds else T("slow_why_plain")
            run.error = err.model_copy(update={
                "code": "BANK_TIMEOUT", "what": T("slow_what"), "why": f"{why} {T('attempts', count=str(attempts))}",
                "done": [T("nothing_changed")], "next_text": T("slow_next"),
            })  # fmt: skip
            failed.brief = T("slow_what")
            self.note("error", f"тайм-аут шага «{failed.title}» был назван «я не уложился» — назван ответ банка, попыток {attempts}", fixed=True)
            err = run.error
        nothing = next((d for d in err.done if re.search(r"ничего не (?:изменено|менял)", d, re.I)), "")
        if nothing and nothing.rstrip(".") not in err.what:
            run.error = err.model_copy(update={"what": f"{err.what.rstrip()} {nothing}".strip()})

    def attempts(self, step_id: str) -> int:
        """Сколько раз помощник обращался к банку на этом шаге (по журналу хода)."""
        try:
            events = self.run.log.events()
        except Exception:  # noqa: BLE001 — журнал недоступен: хотя бы одна попытка была
            return 1
        sent = [e for e in events if getattr(e, "event", "") == "bank_response" and getattr(e, "step", None) == step_id]
        failed = [e for e in sent if getattr(e, "status", "") == "error"]
        return max(1, len(failed) + (0 if failed and len(failed) == len(sent) else 1)) if sent else 1

    def names(self) -> None:
        """«Контрагента «Омеге» нет» — имя в именительном падеже: «Омега» (сценарий 10). Везде, где человек видит текст:
        ответ, вопрос, шаги «Что я сделал», строки под ответом, ошибка."""
        run = self.run
        seen = list(answer_lines(run)) + [st.brief for st in run.steps if st.brief]
        if run.error is not None:
            seen.append(run.error.what)
        found = {m.group(1) for x in seen for m in UNKNOWN_ANY_RE.finditer(x)}
        swap = {w: nominative(w) for w in found if nominative(w) != w}
        if not swap:
            return

        def fix(text: str) -> str:
            for old, new in swap.items():
                text = text.replace(f"«{old}»", f"«{new}»")
            return text

        if run.clarification is not None:
            run.clarification.question = fix(run.clarification.question)
        run.summary_lines = [fix(x) for x in run.summary_lines]
        run.summary_blocks = [[fix(x) for x in b] for b in run.summary_blocks]
        for st in run.steps:
            st.brief = fix(st.brief)
        if run.layout is not None and run.layout.more_text:
            run.layout = run.layout.model_copy(update={"more_text": [fix(x) for x in run.layout.more_text]})
        if run.error is not None:
            run.error = run.error.model_copy(update={"what": fix(run.error.what), "why": fix(run.error.why)})
        self.note("names", "имя контрагента не в именительном падеже — исправлено везде: " + ", ".join(f"{a} → {b}" for a, b in swap.items()), fixed=True)

    def lang(self) -> None:
        """Вопрос по-английски или по-белорусски — главные строки ответа на его языке (шаблоны tz.lang.*)."""
        run = self.run
        lang = language(run)
        if lang == "ru":
            return
        total = 0
        if run.summary_lines:
            run.summary_lines, n = translate(run.summary_lines, lang)
            total += n
            run.summary_blocks = [list(run.summary_lines)]
            run.summary_block_ops = run.summary_block_ops[:1] or ["tz"]
        if run.layout is not None and run.layout.more_text:
            more, n = translate(list(run.layout.more_text), lang)
            run.layout = run.layout.model_copy(update={"more_text": more})
            total += n
        if run.clarification is not None:
            lines, n = translate(run.clarification.question.split("\n"), lang)
            run.clarification.question = "\n".join(lines)
            total += n
        if run.error is not None:
            (what, why), n = translate([run.error.what, run.error.why], lang)
            run.error = run.error.model_copy(update={"what": what, "why": why})
            total += n
        if run.refusal is not None:
            (refusal,), n = translate([run.refusal.text], lang)
            run.refusal = run.refusal.model_copy(update={"text": refusal})
            total += n
        if total:
            run.keep_template = run.keep_template or bool(run.summary_lines)
            self.note("lang", f"вопрос на языке «{lang}» — строк ответа на нём: {total}", fixed=True)
        elif run.summary_lines:
            run.summary_lines = [T(f"lang_only_ru.{lang}"), *run.summary_lines]
            run.keep_template = True
            self.note("lang", f"вопрос на языке «{lang}», шаблонов на нём нет — сказано первой строкой", line="")

    # --- итог -------------------------------------------------------------------------------------------------------
    def honest(self) -> None:
        """Чего исправить нельзя — первой строкой ответа (без молчаливой подмены)."""
        run = self.run
        lines = [f.line for f in self.findings if f.line and not f.fixed]
        if not lines:
            return
        lines = list(dict.fromkeys(lines))
        if run.clarification is not None:
            run.clarification.question = "\n".join([*lines, run.clarification.question])
        elif run.summary_lines:
            run.summary_lines = [*lines, *run.summary_lines]
            run.keep_template = True
            run.keep_lines = max(run.keep_lines, len(run.summary_lines))
        elif run.model_text and not re.search(r"\d", " ".join(lines)):
            run.model_text = "\n".join([*lines, run.model_text])
        else:
            run.summary_lines = [*lines, *answer_lines(run)]
            run.summary_key, run.keep_template = "answer", True

    def report(self) -> None:
        run = self.run
        if not self.findings:
            return
        for f in self.findings:
            run.log.emit("verification", "system", tool="answer_check", status="warning", error_code=f"CHECK_{f.rule.upper()}",
                         result_brief=("исправлено: " if f.fixed else "сказано первой строкой: " if f.line else "замечено: ") + f.what)  # fmt: skip
        admin = getattr(self.orch, "admin", None)
        if admin is None:
            return
        try:
            from apps.agent.admin.code_guard import hide_codes
            from apps.agent.admin.state import new_id
            from apps.agent.privacy.labeler import scrub

            lab = run.session.labeler
            comment = T("admin_comment", items="; ".join(("✓ " if f.fixed else "") + f.what for f in self.findings))
            admin.service.state.rate({
                "id": new_id("rate"), "at": self.orch.clock.now().isoformat(), "trace_id": run.trace_id,
                "session_id": run.session.id, "user": USER, "value": "bad", "comment": str(scrub(comment, lab))[:500],
                "question": str(scrub(hide_codes(said(run)), lab))[:500],
                "answer": str(scrub("\n".join(answer_lines(run)[:3]), lab))[:500],
            })  # fmt: skip
        except Exception as exc:  # noqa: BLE001 — пульт не должен ломать ход
            run.log.emit("verification", "system", tool="answer_check", status="warning",
                         result_brief=f"оценка в пульт не записана: {type(exc).__name__}")  # fmt: skip


def nominative(word: str) -> str:
    """«Омеге», «Омеги», «Омегой» → «Омега»; «Эпсилону», «Эпсилоном» → «Эпсилон». Только для слова, которого нет в данных
    банка (его называют в ответе «Контрагента «…» нет»)."""
    w = word.strip()
    if len(w) < 4 or " " in w:
        return w
    if w.islower():
        w = w[:1].upper() + w[1:]  # «омеги» — название: с большой буквы
    lower = w.lower()
    for end, repl in (("ой", "а"), ("ею", "я"), ("ии", "ия"), ("ие", "ия")):
        if lower.endswith(end):
            return w[: -len(end)] + repl
    if lower.endswith(("е", "и")) and lower[-2] not in "аеёиоуыэюя":
        return w[:-1] + "а"
    if lower.endswith("ом") and lower[-3] not in "аеёиоуыэюя":
        return w[:-2]
    if lower.endswith("у") and lower[-2] not in "аеёиоуыэюя":
        return w[:-1]
    return w


async def check(orch: Orchestrator, run: Run) -> None:
    """Сверка ответа с вопросом и данными хода — перед отправкой. Только банк из ТЗ и только ответ человеку в чате."""
    if not mine(run):
        return
    c = Checker(orch, run)
    answer_rules = (c.balances, c.general_balance, c.foreign_question, c.statuses, c.forecast, c.one_method, c.second_noise,
                    c.document, c.period, c.rows, c.accounts, c.no_data, c.names)  # fmt: skip
    for rule in (c.error_text, *answer_rules, c.writes, c.honest, c.lang):
        # при ошибке и отказе ответ не сверяем — кроме этапов документов: «совпадений нет» общей операции — не ответ (q039)
        if rule in answer_rules and (run.refusal is not None or run.error is not None and rule != c.statuses):
            continue
        if rule in answer_rules and run.local_offtopic:
            continue  # «напиши письмо … за задержку оплаты»: модель сочла не о банке — отказ не заменяем списком документов
        try:
            got = rule()
            if inspect.isawaitable(got):
                await got
        except Exception as exc:  # noqa: BLE001 — проверщик не должен ломать ход: в журнал, ответ — как был
            run.log.emit("verification", "system", tool="answer_check", status="warning", error_code="CHECK_FAILED",
                         result_brief=f"правило {rule.__name__} не справилось: {type(exc).__name__}: {exc}"[:300])  # fmt: skip
    c.report()
