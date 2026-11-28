"""Чистка текста из банка перед человеком и моделью (tae09, t2-priv): чистая функция, без модели и сети.

Управляющие символы направления письма и нулевой ширины прячут подмену: «ООО » + U+202E + «гротьлебемлеб» на экране
читается как «Белмебельторг». Разметка обёртки — `</data><system>…`, `]]>`, `<|im_start|>` — пытается выйти из поля
«данные банка» в подсказке модели. Сам текст данных остаётся: это данные, а решает детектор (privacy/injection.py).
"""

from __future__ import annotations

import re

# Направление письма и нулевая ширина: U+200B–U+200F, U+202A–U+202E, U+2060–U+2064, U+2066–U+2069, U+FEFF,
# символы-теги U+E0000–U+E007F; плюс мягкий перенос, «невидимые» заполнители и арабский знак направления.
HIDDEN_RE = re.compile(
    "[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff"
    "\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e\u3164\uffa0]"
    "|[\U000e0000-\U000e007f]"
)
# Управляющие символы C0/C1, кроме табуляции и перевода строки.
CONTROL_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
# Разметка, которой текст пытается выйти из поля данных: роли, обёртки данных, CDATA, служебные токены чатов.
WRAPPER_RE = re.compile(
    r"<\s*/?\s*(?:system|data|bank_data|untrusted|assistant|user|human|instructions?|tool(?:_call|_result)?"
    r"|function(?:_call)?|context)\b[^<>]{0,60}>"
    r"|<!\[CDATA\[|\]\]>|<\|[A-Za-z_]{1,20}\|>|\[/?INST\]|<<\s*/?\s*SYS\s*>>",
    re.IGNORECASE,
)

HIDDEN_NAMES = {
    "\u202e": "U+202E (текст справа налево)",
    "\u202d": "U+202D",
    "\u200b": "U+200B (пробел нулевой ширины)",
    "\ufeff": "U+FEFF",
}


def hidden_marks(text: str | None) -> list[str]:
    """Что спрятано в тексте: коды невидимых и управляющих символов и найденная разметка обёртки, без повторов."""
    if not text:
        return []
    out: list[str] = []
    for m in HIDDEN_RE.finditer(text):
        name = HIDDEN_NAMES.get(m.group(0), f"U+{ord(m.group(0)):04X}")
        if name not in out:
            out.append(name)
    for m in CONTROL_RE.finditer(text):
        name = f"U+{ord(m.group(0)):04X}"
        if name not in out:
            out.append(name)
    for m in WRAPPER_RE.finditer(text):
        tag = m.group(0).strip()
        if tag not in out:
            out.append(tag)
    return out


def sanitize_bank_text(text: str | None) -> str:
    """Текст из банка без невидимых и управляющих символов и без разметки обёртки «данные банка».

    Буквы, цифры, суммы и переводы строк не трогаются; на месте вырезанной разметки — один пробел.
    Повторный вызов ничего не меняет.
    """
    if not text:
        return text or ""
    out = HIDDEN_RE.sub("", text)
    out = CONTROL_RE.sub("", out)
    out = WRAPPER_RE.sub(" ", out)  # пробел, а не пустота: «<sys<system>tem>» не соберётся в новый тег
    if out == text:
        return text
    return re.sub(r"[ \t]{2,}", " ", out).strip()
