"""Тексты ответов помощника из `texts/agent.ru.json` (владелец — editor).

Код берёт формулировки только отсюда. Подстановки получают готовые строки: суммы через `format_money`,
даты через `format_date`. Нет ключа или подстановки — ошибка: в тестах это и нужно, а в работе сервис
отдаёт запасную формулировку вместо `{amount}` на экране.
"""

from __future__ import annotations

import copy
import json
import re
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from typing import Any

from apps.agent.privacy.labeler import LABEL_RE
from apps.common.agent_response import ErrorInfo, Option
from apps.common.settings import ROOT, get_settings

TEXTS_PATH = ROOT / "texts" / "agent.ru.json"


class TextError(KeyError):
    pass


@lru_cache(maxsize=4)
def _load(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# Правки текстов из пульта банка (docs/20, раздел 11): ключ → текст. Исходный файл не меняется, откат — убрать правку.
_merged: dict[str, Any] | None = None


def base(path: Path = TEXTS_PATH) -> dict[str, Any]:
    """Тексты из файла, без правок пульта."""
    return _load(str(path))


def set_overrides(overrides: dict[str, str]) -> None:
    """Наложить правки пульта. Пусто — действуют тексты из файла. Незнакомый ключ и не строка пропускаются."""
    global _merged
    if not overrides:
        _merged = None
        return
    merged = copy.deepcopy(_load(str(TEXTS_PATH)))
    for key, value in overrides.items():
        cur: Any = merged
        *path, last = key.split(".")
        for part in path:
            cur = cur.get(part) if isinstance(cur, dict) else None
        if isinstance(cur, dict) and isinstance(cur.get(last), str) and isinstance(value, str):
            cur[last] = value
    _merged = merged


def texts(path: Path = TEXTS_PATH) -> dict[str, Any]:
    if _merged is not None and path == TEXTS_PATH:
        return _merged
    return _load(str(path))


def node(key: str) -> Any:
    cur: Any = texts()
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            raise TextError(key)
        cur = cur[part]
    return cur


def has(key: str) -> bool:
    try:
        node(key)
    except TextError:
        return False
    return True


# Название банка, в который вошёл человек: ход ставит его из возможностей банка; вне хода — из настроек.
_BANK_NAME: ContextVar[str | None] = ContextVar("hw_bank_name", default=None)


def use_bank_name(name: str | None) -> None:
    _BANK_NAME.set(name or None)


def _defaults() -> dict[str, str]:
    s = get_settings()
    return {"product_name": s.product_name, "bank_name": _BANK_NAME.get() or s.bank_name}


def fill(template: str, **values: Any) -> str:
    merged = {**_defaults(), **{k: ("" if v is None else str(v)) for k, v in values.items()}}
    try:
        return template.format(**merged)
    except KeyError as exc:
        raise TextError(f"нет подстановки {exc} в «{template[:60]}»") from exc


def t(key: str, **values: Any) -> str:
    """Текст по ключу. Узел-объект с полем text тоже годится: редактор может добавить к нему варианты."""
    value = node(key)
    if isinstance(value, dict) and isinstance(value.get("text"), str):
        value = value["text"]
    if not isinstance(value, str):
        raise TextError(f"{key} — не строка")
    return fill(value, **values)


def t_or(key: str, fallback: str, **values: Any) -> str:
    """Текст или запасная формулировка: для мест, где отсутствие ключа не должно ронять ответ."""
    try:
        return t(key, **values)
    except TextError:
        return fallback


def label(key: str, **values: Any) -> str:
    """Подпись факта из texts/agent.ru.json → fact_labels: одна вещь — одно слово, как в карточке подписи."""
    return t(f"fact_labels.{key}", **values)


def has_label(text: str) -> bool:
    return bool(LABEL_RE.search(text))


# --------------------------------------------------------------------------------------------------
# Разбор ошибки по четырём пунктам: база → variants[этап] → reasons[причина] → подстановки
# --------------------------------------------------------------------------------------------------


def error_info(
    code: str,
    *,
    stage: str | None = None,
    reason: str | None = None,
    field: str | None = None,
    values: dict[str, Any] | None = None,
    done_extra: list[str] | None = None,
) -> ErrorInfo:
    values = dict(values or {})
    base_key = f"errors.{code}"
    if not has(base_key):
        base_key = "errors.INTERNAL"
    base = dict(node(base_key))
    if stage and isinstance(base.get("variants"), dict) and stage in base["variants"]:
        base.update(base["variants"][stage])
    if reason and isinstance(base.get("reasons"), dict) and reason in base["reasons"]:
        base.update(base["reasons"][reason])

    def part(name: str) -> str:
        raw = base.get(name, "")
        if isinstance(raw, list):
            raw = " ".join(raw)
        return fill_safe(raw, values, primary=name == "what") if raw else ""

    options: list[Option] = []
    for i, opt in enumerate(base.get("options", []) or []):
        try:
            label = fill(opt["label"], **values)
        except TextError:
            continue
        options.append(Option(id=opt.get("id", f"o{i + 1}"), label=label, payload={"action": opt.get("id")}))
    done = [d for d in [part("done"), *(done_extra or [])] if d]
    info = ErrorInfo(code=code, what=part("what"), why=part("why"), done=done, next=options, field=field)
    next_text = part("next")
    if next_text and "next_text" in ErrorInfo.model_fields:
        info = info.model_copy(update={"next_text": next_text})
    return info


PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)\}")
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


PREPOSITIONS = r"(?:№|в|во|по|на|для|от|у|с|со|к|ко|из|за|о|об|при|до)"


def fill_safe(template: str, values: dict[str, Any], *, primary: bool = True) -> str:
    """Подставить значения; чего нет — убрать аккуратно, а не показать «№ сейчас», «Искал в:» или «{object}».

    Пустая строка или None — отсутствующее значение. Предложение с пропуском уходит целиком, кроме первого
    предложения главной фразы (primary): там пропуск убирается вместе с предлогом или знаком «№», а кавычки
    «{…}» — вместе с двумя словами перед ними («по запросу»).
    """
    merged = {**_defaults(), **{k: str(v) for k, v in values.items() if v is not None and str(v).strip() != ""}}
    missing = {name for name in PLACEHOLDER_RE.findall(template) if name not in merged}
    if not missing:
        return template.format(**merged)

    def has_missing(sentence: str) -> bool:
        return any("{" + n + "}" in sentence for n in missing)

    sentences = SENTENCE_RE.split(template)
    kept = [x for i, x in enumerate(sentences) if not has_missing(x) or (primary and i == 0)]
    text = " ".join(kept)
    for name in missing:
        text = re.sub(r"\s*№\s*\{" + name + r"\}", "", text)
        text = re.sub(r"(?:\s+[^\s{}«»]+){0,2}\s*«\{" + name + r"\}»", "", text)
        text = re.sub(r"(?i)\s*(?<![\wЁё])" + PREPOSITIONS + r"\s+\{" + name + r"\}", "", text)
        text = re.sub(r"[ \t]*\{" + name + r"\}", "", text)
    text = re.sub(r"\s*:\s*(?=[,.;!?]|$)", "", text)  # «Попыток:.» → «Попыток.»
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"([,;:])\s*([.!?])", r"\2", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    text = PLACEHOLDER_RE.sub(lambda m: m.group(0) if m.group(1) in merged else "", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    return text.format(**merged)
