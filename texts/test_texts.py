"""Тесты текстов помощника и интерфейса.

Запуск из корня проекта:  .venv/Scripts/python.exe -m pytest texts -q
Те же правила проверяет texts/check_texts.py, его запускает scripts/check.py --zone editor.
"""

from __future__ import annotations

import json
import re
import string
import sys
from pathlib import Path

import pytest

TEXTS_DIR = Path(__file__).resolve().parent
ROOT = TEXTS_DIR.parent
for p in (str(ROOT), str(TEXTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import check_texts  # noqa: E402

from apps.common.agent_response import AgentErrorCode, RefusalCode  # noqa: E402
from apps.common.bank import BankErrorCode, DocStatus, DocumentFlag, DocumentType  # noqa: E402

AGENT = json.loads((TEXTS_DIR / "agent.ru.json").read_text(encoding="utf-8"))
UI = json.loads((TEXTS_DIR / "ui.ru.json").read_text(encoding="utf-8"))

ALL_ERROR_CODES = [c.value for c in BankErrorCode] + [c.value for c in AgentErrorCode]
# apps/common/bank.py, ERROR_DETAILS[SIGNATURE_INVALID]: details.reason.
SIGNATURE_REASONS = [
    "code_wrong",
    "code_expired",
    "code_used",
    "fingerprint_changed",
    "other_document",
    "attempts_exceeded",
]
CODE_LIKE = re.compile(r"\b[A-Z]{2,}(?:_[A-Z]+)+\b")


class _Any(dict):
    """Подставляет любое имя: проверяем, что шаблон собирается, а не что значения верные."""

    def __missing__(self, key: str) -> str:
        return f"<{key}>"


def _all_strings():
    yield from (("agent", w, t) for w, t in check_texts.walk(AGENT, ""))
    yield from (("ui", w, t) for w, t in check_texts.walk(UI, ""))


def test_checker_finds_no_problems():
    problems, _ = check_texts.run()
    assert problems == []


@pytest.mark.parametrize("code", ALL_ERROR_CODES)
def test_every_error_code_has_four_parts(code):
    item = AGENT["errors"].get(code)
    assert item, f"нет текста для {code}"
    for part in ("what", "why", "done", "next"):
        assert item.get(part, "").strip(), f"{code}: пустая часть «{part}»"


@pytest.mark.parametrize("reason", SIGNATURE_REASONS)
def test_signature_reasons_have_text(reason):
    override = AGENT["errors"]["SIGNATURE_INVALID"]["reasons"].get(reason)
    assert override and override.get("what"), f"SIGNATURE_INVALID: нет текста для причины {reason}"


@pytest.mark.parametrize("status", [s.value for s in DocStatus])
def test_every_status_has_russian_label(status):
    item = AGENT["doc_status"][status]
    assert re.search(r"[А-Яа-яЁё]", item["label"]) and re.search(r"[А-Яа-яЁё]", item["path_label"])


@pytest.mark.parametrize("code", list(RefusalCode.__args__))
def test_every_refusal_code_has_text(code):
    item = AGENT["refuse"][code]
    text = item if isinstance(item, str) else item.get("text")
    assert text and text.strip()


def test_no_error_code_shown_to_human():
    leaked = [f"{f}: {w}" for f, w, t in _all_strings() if CODE_LIKE.search(t)]
    assert leaked == []


def test_every_template_formats():
    formatter = string.Formatter()
    for f, where, text in _all_strings():
        formatter.vformat(text, (), _Any())  # непарная скобка или пустая подстановка — исключение
        assert "{" not in formatter.vformat(text, (), _Any()), f"{f}: {where}"


def test_banned_terms_are_caught():
    rules, problems = check_texts.load_banned()
    assert problems == []
    caught = check_texts.check_string("t", "Укажите ИНН, оплата через СБП, К сожалению, платеж", rules)
    assert any("ИНН" in p for p in caught) and any("СБП" in p for p in caught)
    assert any("к сожалению" in p for p in caught) and any("платеж" in p for p in caught)
    assert check_texts.check_string("t", "Инна, укажите УНП получателя", rules) == []


def test_digits_in_template_are_caught():
    assert check_texts.check_string("t", "Сумма {amount}", []) == []
    assert check_texts.check_string("t", "Сумма 12 BYN", [])


@pytest.mark.parametrize("doc_type", list(DocumentType.__args__))
def test_every_document_type_has_title(doc_type):
    assert UI["sign"]["doc_types"].get(doc_type, "").strip(), f"нет заголовка для типа документа {doc_type}"


@pytest.mark.parametrize("flag", list(DocumentFlag.__args__))
def test_every_document_flag_has_warning(flag):
    assert UI["sign"]["flags"].get(flag, "").strip(), f"нет предупреждения для флага {flag}"
