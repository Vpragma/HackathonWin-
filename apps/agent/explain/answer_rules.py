"""Правила ответа (docs/13, раздел 3) — в коде, на каждом ответе.

Тексты правил — `texts/agent.ru.json`, раздел `answer_rules`; те же пределы мерит корпус живой речи
(`evals/runner/corpus.py` берёт их отсюда). Что проверяется кодом:

1. Первая строка — ответ: вступление («Конечно!», «Хорошо,», «Сейчас посмотрю.») убирается.
3. Предел длины по виду ответа: простой факт — до двух строк; документ, аналитика, отказ, ошибка — до трёх;
   вопрос — до двух. Строка — до 120 знаков (столько помещается в колонке разговора).

Длиннее предела — текст укорачивается по целым предложениям: подробности уже стоят ниже — в карточке,
таблице или на графике (правило 2), а «Почему так?» раскрывает всё остальное.
"""

from __future__ import annotations

import math
import re

LINE_WIDTH = 120
LINE_LIMITS: dict[str, int] = {
    "fact": 2,
    "answer": 3,
    "confirmation_required": 3,
    "clarification": 2,
    "refusal": 3,
    "error": 3,
}
# Операции-«факты»: ответ на них — до двух строк. Проверка получателя — не факт, а вывод с причиной, источником
# и датой: до трёх строк
FACT_OPS = frozenset(
    {
        "get_balances",
        "find_counterparty",
        "get_document_status",
        "get_tariffs_and_limits",
        "get_fx_rates",
        "list_cards",
        "get_my_requisites",
        "get_loan_info",
    }
)

PREAMBLE_RE = re.compile(
    # «да» и «нет» — не вступление: это ответ на «хватит ли?»
    r"^\s*(?:конечно|хорошо|отлично|понял[а]?|ок(?:ей)?|итак|ага|секунду|сейчас\s+(?:посмотрю|проверю|гляну)"
    r"|давайте\s+(?:посмотрим|разберёмся|разберемся)|с\s+удовольствием)(?:\s*[,!.:…—-]+\s*|\s+(?=[А-ЯЁ]))",
    re.IGNORECASE,
)
SENTENCE_END_RE = re.compile(r"(?<=[.!?…])\s+(?=[А-ЯЁA-Z«\d])")


# Про кнопку помощник говорит, только когда она на экране есть: «кнопкой под ответом, если она там появилась» человек уже
# видел — и никакой кнопки не было (круг 2 проверяющих, 48). Кнопки показывает экран, гадать о них модели незачем.
BUTTON_RE = re.compile(r"кнопк\w*", re.IGNORECASE)
BUTTON_GUESS_RE = re.compile(
    r"(?<![а-яё])если\s+(?:\S+\s+){0,3}?(?:появ\w*|есть|нет|не\s+вид\w*|вид\w*|доступн\w*|отобра\w*|показ\w*|не\s+оказ\w*)"
    r"|(?<![а-яё])(?:возможно|вероятно|видимо)(?![а-яё])|(?<![а-яё])долж(?:на|ны|ен)\s+(?:быть|появ\w*|отобра\w*)",
    re.IGNORECASE,
)
BUTTON_FILE_RE = re.compile(r"скач|файл|pdf|csv|excel|xlsx|выгруз", re.IGNORECASE)


def button_guess(sentence: str, *, files: bool) -> bool:
    """Фраза гадает о кнопке («если она там появилась») или обещает кнопку файла, которой под ответом нет."""
    if not BUTTON_RE.search(sentence):
        return False
    return bool(BUTTON_GUESS_RE.search(sentence)) or (not files and bool(BUTTON_FILE_RE.search(sentence)))


def drop_button_guesses(text: str, *, files: bool) -> str:
    """Убрать такие фразы целиком; остальное — как было. Осталась пустота — ответит шаблон."""
    if not BUTTON_RE.search(text or ""):
        return text
    kept = []
    for paragraph in text.splitlines():
        phrases = [s for s in SENTENCE_END_RE.split(paragraph) if s and not button_guess(s, files=files)]
        if phrases or not paragraph.strip():
            kept.append(" ".join(phrases))
    return "\n".join(kept).strip()


def visual_lines(text: str) -> int:
    """Сколько строк займёт текст в колонке разговора: абзац длиннее 120 знаков — несколько строк."""
    total = 0
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            total += max(1, math.ceil(len(line) / LINE_WIDTH))
    return total


def line_limit(kind: str | None, ops: list[str] | None = None) -> int:
    """Предел строк для вида ответа. Ответ на чтение «факта» — две строки, остальные ответы — три."""
    ops = ops or []
    if kind == "answer":
        return LINE_LIMITS["fact"] if (not ops or all(o in FACT_OPS for o in ops)) else LINE_LIMITS["answer"]
    return LINE_LIMITS.get(kind or "answer", 3)


def split_head(text: str, limit: int) -> tuple[str, list[str]]:
    """Шаблон по строкам: первые строки, которые укладываются в предел, — и остальные строки отдельно."""
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    head: list[str] = []
    for i, line in enumerate(lines):
        if head and visual_lines("\n".join([*head, line])) > limit:
            return "\n".join(head), lines[i:]
        head.append(line)
    return "\n".join(head), []


def strip_preamble(text: str) -> str:
    """«Конечно! На счёте 4 870,40 BYN.» → «На счёте 4 870,40 BYN.»: первая строка — сам ответ."""
    stripped = PREAMBLE_RE.sub("", text or "", count=1)
    if stripped == text or not stripped.strip():
        return text
    return stripped[:1].upper() + stripped[1:]


def shorten(text: str, limit: int) -> str:
    """Оставить столько целых предложений, сколько помещается в `limit` строк. Первое предложение остаётся всегда."""
    if visual_lines(text) <= limit:
        return text
    lines: list[str] = []  # абзацы оставленного текста
    for paragraph in (p.strip() for p in (text or "").splitlines() if p.strip()):
        for first, sentence in ((i == 0, s) for i, s in enumerate(SENTENCE_END_RE.split(paragraph)) if s):
            trial = [*lines, sentence] if first else [*lines[:-1], f"{lines[-1]} {sentence}"]
            if lines and visual_lines("\n".join(trial)) > limit:
                return "\n".join(lines)
            lines = trial
    return "\n".join(lines)


def too_long(text: str, kind: str | None, ops: list[str] | None = None) -> bool:
    return visual_lines(text) > line_limit(kind, ops)


def apply(text: str, kind: str | None, ops: list[str] | None = None, *, preamble: bool = True) -> tuple[str, list[str]]:
    """Привести текст ответа к правилам. Возвращает текст и что поправлено — для журнала.

    `preamble=False` — текст из шаблона `texts/`: его «Хорошо, ничего не делаю» написал редактор, вступлением это
    не считается."""
    fixed: list[str] = []
    out = strip_preamble(text) if preamble else text
    if out != text:
        fixed.append("вступление убрано")
    limit = line_limit(kind, ops)
    if visual_lines(out) > limit:
        before = visual_lines(out)
        out = shorten(out, limit)
        fixed.append(f"строк {before} при пределе {limit}: оставлено главное")
    return out, fixed
