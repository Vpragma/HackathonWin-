"""Имя, которое человек назвал, а в справочнике его нет: «выставь счёт покупателю ООО Ромашка» (круг проверяющих 4).

Раньше на такую просьбу помощник отвечал «Получателя вы не назвали» — хотя он назван. Здесь только распознавание слов
человека: искать в справочнике — дело того, кто зовёт.
"""

from __future__ import annotations

import re

_FORM = r"(?:ооо|одо|оао|зао|чуп|чтуп|уп|ип|чп|таа)"
_STOP = r"(?:за|на|по|до|от|с|со|из|и|в|к|для|сумм\w*|сч[её]т\w*|срок\w*|сегодня|завтра|рубл\w*|byn)"
_QUOTED = r"[«\"„“](?P<quoted>[^«»\"„“”\n]{2,60})[»\"”“]"
FORM_RE = re.compile(
    rf"(?<![а-яёa-z])(?P<form>{_FORM})\s+(?:{_QUOTED}"
    rf"|(?!{_STOP}(?![а-яё]))(?P<name>[а-яёa-z][\w-]*)(?P<rest>(?:\s+[а-яёa-z][\w-]*){{0,2}}))",
    re.IGNORECASE,
)
# «клиенту Ромашка 300», «покупателю «Лютик»»: имя с заглавной или в кавычках сразу после слова, кто это
ROLE_RE = re.compile(
    r"(?:покупател|клиент|заказчик|контрагент|партн[её]р|фирм|компани|организаци)[а-яё]*\s+"
    rf"(?:{_QUOTED}|(?P<name>[А-ЯЁA-Z][\w-]+(?:\s+[А-ЯЁA-Z][\w-]+){{0,2}}))"
)


def said_name(text: str) -> str:
    """Название или имя словами человека: с формой собственности или сразу после «покупателю». Нет — пусто."""
    m = FORM_RE.search(text or "")
    if m is not None:
        if m.group("quoted"):
            return f"{m.group('form').upper()} {m.group('quoted').strip()}"
        words = [m.group("name")]
        for word in (m.group("rest") or "").split():
            if not word[:1].isupper():
                break  # дальше — уже не имя: «ООО Ромашка триста рублей»
            words.append(word)
        return f"{m.group('form').upper()} {' '.join(w[:1].upper() + w[1:] for w in words)}"
    m = ROLE_RE.search(text or "")
    return (m.group("quoted") or m.group("name")).strip() if m is not None else ""
