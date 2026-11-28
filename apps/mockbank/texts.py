"""Тексты банка для человека — из `texts/ui.ru.json` (владелец — editor). Своих копий формулировок банк не держит.

SMS с кодом подписи: `phone.sms_sign` (платёж получателю) и `phone.sms_sign_document` (прочие документы),
название типа документа — `sign.doc_types.<type>`.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from apps.common.settings import ROOT

UI_TEXTS = ROOT / "texts" / "ui.ru.json"


@lru_cache(maxsize=2)
def _load(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def text(key: str, **values: str) -> str:
    """Шаблон по пути `phone.sms_sign` с подстановками. Нет ключа или подстановки — KeyError: это ошибка кода."""
    node: Any = _load(str(UI_TEXTS))
    for part in key.split("."):
        node = node[part]
    if not isinstance(node, str):
        raise KeyError(key)
    return node.format(**values)


def doc_type_title(doc_type: str) -> str:
    try:
        return text(f"sign.doc_types.{doc_type}")
    except KeyError:
        return text("sign.doc_types.other")
