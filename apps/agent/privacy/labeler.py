"""Обезличивание: имена, УНП и счета заменяются метками до модели и журнала и возвращаются после.

Метки стабильны в пределах сессии: «ООО «Белмебельторг»» всегда `[КОНТРАГЕНТ_1]`. Суммы, даты и
непрозрачные идентификаторы банка (`cp_…`, `doc_…`) не обезличиваются: без них модель не построит цепочку.

Имена в репликах человека склоняются («заплати Ковалёву»), поэтому для каждого имени строятся ключевые
слова с допуском окончаний: «Ковалёв» найдётся и в «Ковалёву», и в «Ковалёвым».
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Iterable
from typing import Any

# IBAN BY: 28 знаков, слитно или группами по четыре через пробел.
IBAN_RE = re.compile(r"(?<![A-Z0-9])BY\d{2}(?: ?[A-Z0-9]{4}){6}(?![A-Z0-9])")
# УНП — 9 цифр, не часть другого числа и не хвост идентификатора вроде doc_123456789.
UNP_RE = re.compile(r"(?<![\w.,])\d{9}(?![\d.,]\d)(?!\d)")
LABEL_RE = re.compile(r"\[(?:КОНТРАГЕНТ|ЛИЦО|УНП|СЧЁТ|КЛИЕНТ)_\d+\]")

KIND_PREFIX = {
    "counterparty": "КОНТРАГЕНТ",
    "person": "ЛИЦО",
    "unp": "УНП",
    "iban": "СЧЁТ",
    "client": "КЛИЕНТ",
}

# Слова, которые не являются частью имени: организационно-правовые формы и служебные.
LEGAL_FORMS = {"ооо", "оао", "зао", "одо", "чуп", "уп", "ип", "чтуп", "ао", "пк", "сп", "фх", "гу", "руп"}
# Невидимые и управляющие символы направления текста: прячут подмену названий и команд.
INVISIBLE_RE = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿]")


def user_label(client_id: str) -> str:
    """Метка пользователя для журнала: одна и та же у одного клиента, без раскрытия идентификатора."""
    return "user_" + hashlib.sha256(client_id.encode("utf-8")).hexdigest()[:8]


def normalize(text: str) -> str:
    """NFKC, без невидимых символов, «ё» как «е», нижний регистр — для сравнения имён."""
    text = unicodedata.normalize("NFKC", text)
    text = INVISIBLE_RE.sub("", text)
    return text.replace("ё", "е").replace("Ё", "Е").lower()


def strip_invisible(text: str) -> str:
    return INVISIBLE_RE.sub("", text)


def _word_pattern(word: str) -> str:
    """Слово с допуском русских окончаний; «е» и «ё» равны."""
    base = word
    if len(base) >= 5 and base[-1].lower() in "аяоеёиыуюйь":
        base = base[:-1]
    chars = []
    for ch in base:
        low = ch.lower()
        if low in "её":
            chars.append("[еёЕЁ]")
        else:
            chars.append(re.escape(ch))
    return "".join(chars) + r"[а-яёa-z]{0,3}"


def name_keywords(name: str) -> list[str]:
    """Ключевые слова имени: «ООО «Белмебельторг»» → [Белмебельторг]; «ИП Ковалёв С.П.» → [Ковалёв]."""
    quoted = re.findall(r"[«\"]([^»\"]+)[»\"]", name)
    source = " ".join(quoted) if quoted else name
    words = re.findall(r"[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё-]+", source)
    out = []
    for w in words:
        if w.lower() in LEGAL_FORMS or len(w) < 3:
            continue
        out.append(w)
    return out


class Labeler:
    """Таблица меток одной сессии."""

    def __init__(self) -> None:
        self._by_value: dict[tuple[str, str], str] = {}
        self._by_label: dict[str, str] = {}
        self._counters: dict[str, int] = {}
        # (скомпилированный шаблон, метка) — для поиска имён в свободном тексте, длинные первыми
        self._name_patterns: list[tuple[re.Pattern[str], str, int]] = []

    # --- выдача меток ---------------------------------------------------------------------------------

    def label(self, kind: str, value: str) -> str:
        """Метка для значения. Одно значение — одна метка на всю сессию."""
        value = strip_invisible(value).strip()
        key = (kind, normalize(value) if kind in ("counterparty", "person", "client") else value)
        found = self._by_value.get(key)
        if found:
            return found
        prefix = KIND_PREFIX[kind]
        if kind == "client":
            label = "[КЛИЕНТ_1]"
        else:
            self._counters[prefix] = self._counters.get(prefix, 0) + 1
            label = f"[{prefix}_{self._counters[prefix]}]"
        self._by_value[key] = label
        self._by_label.setdefault(label, value)
        if kind in ("counterparty", "person", "client"):
            self._add_name(value, label)
        return label

    def _add_name(self, value: str, label: str) -> None:
        full = re.escape(value)
        self._name_patterns.append((re.compile(full, re.IGNORECASE), label, len(value) + 1000))
        for word in name_keywords(value):
            pattern = re.compile(r"(?<![\wЁё])" + _word_pattern(word) + r"(?![\wЁё])", re.IGNORECASE)
            self._name_patterns.append((pattern, label, len(word)))
        self._name_patterns.sort(key=lambda item: -item[2])

    def register_counterparty(self, name: str, unp: str | None = None, iban: str | None = None) -> str:
        label = self.label("counterparty", name)
        if unp:
            self.label("unp", unp)
        if iban:
            self.label("iban", iban)
        return label

    def value_of(self, label: str) -> str | None:
        return self._by_label.get(label)

    def known_values(self) -> Iterable[str]:
        return self._by_label.values()

    def mapping(self) -> dict[str, str]:
        """Метка → значение. Только для обратной подстановки внутри сервиса; наружу не отдаётся."""
        return dict(self._by_label)

    # --- текст ----------------------------------------------------------------------------------------

    def mask_text(self, text: str) -> str:
        """Заменить в тексте известные имена, все IBAN и УНП метками."""
        if not text:
            return text
        out = strip_invisible(text)
        out = IBAN_RE.sub(lambda m: self.label("iban", m.group(0)), out)
        for pattern, label, _ in self._name_patterns:
            out = pattern.sub(label, out)
        out = UNP_RE.sub(lambda m: self.label("unp", m.group(0)), out)
        return out

    def unmask_text(self, text: str) -> str:
        if not text:
            return text
        return LABEL_RE.sub(lambda m: self._by_label.get(m.group(0), m.group(0)), text)

    def mask_obj(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return self.mask_text(obj)
        if isinstance(obj, dict):
            return {k: self.mask_obj(v) for k, v in obj.items()}
        if isinstance(obj, list | tuple):
            return [self.mask_obj(v) for v in obj]
        return obj

    def unmask_obj(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return self.unmask_text(obj)
        if isinstance(obj, dict):
            return {k: self.unmask_obj(v) for k, v in obj.items()}
        if isinstance(obj, list | tuple):
            return [self.unmask_obj(v) for v in obj]
        return obj


def scrub(obj: Any, labeler: Labeler | None = None) -> Any:
    """Последний рубеж перед журналом: метки сессии плюс шаблоны IBAN и УНП даже без таблицы меток."""
    lab = labeler or Labeler()
    return lab.mask_obj(obj)
