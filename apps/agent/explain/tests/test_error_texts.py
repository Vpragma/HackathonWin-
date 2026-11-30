"""Разбор ошибки никогда не показывает сломанный шаблон: «№ сейчас», «Попыток:.», «по запросу «»», «{amount}»."""

from __future__ import annotations

import re

import pytest

from apps.agent import texts
from apps.agent.explain.errors import explain_bank_error
from apps.common.agent_response import AgentErrorCode
from apps.common.bank import BankError, BankErrorCode
from apps.common.money import normalize_spaces

BROKEN = [
    (re.compile(r"№\s*(?!\d)"), "№ без номера"),
    (re.compile(r":\s*[,.;]"), "двоеточие без значения"),
    (re.compile(r"«\s*»"), "пустые кавычки"),
    (re.compile(r"\{[a-z_]+\}"), "неподставленный ключ"),
    (re.compile(r"\s[,.;]"), "пробел перед знаком"),
    (re.compile(r"[{}]"), "фигурная скобка"),
    (re.compile(r"(?i)(?<![а-яё])(?:в|во|по|на|для|от|у|с|к|из|за|о)\s*[:.,;]"), "предлог без слова"),
]


def _cases():
    for code in [*(c.value for c in BankErrorCode), *(c.value for c in AgentErrorCode)]:
        node = texts.node(f"errors.{code}")
        stages = [None, *list((node.get("variants") or {}).keys())]
        reasons = [None, *list((node.get("reasons") or {}).keys())]
        for stage in stages:
            for reason in reasons:
                yield code, stage, reason


@pytest.mark.parametrize(("code", "stage", "reason"), list(_cases()))
def test_no_empty_substitutions_without_values(code, stage, reason):
    info = texts.error_info(code, stage=stage, reason=reason, values={})
    for part in [info.what, info.why, *info.done, info.next_text or "", *[o.label for o in info.next]]:
        text = normalize_spaces(part)
        for rx, what in BROKEN:
            assert not rx.search(text), f"{code}/{stage}/{reason}: {what} — «{text}»"
    assert info.what


def test_status_unknown_names_number_and_attempts():
    err = BankError(BankErrorCode.STATUS_UNKNOWN, details={"attempts": 2})
    info = explain_bank_error(err, values={"doc_number": "139"})
    assert "№ 139" in info.what
    assert "Попыток: 2" in info.why


def test_bank_unavailable_attempts():
    info = explain_bank_error(BankError(BankErrorCode.BANK_UNAVAILABLE, details={"attempts": 3}))
    assert "3" in info.why and ":," not in info.why


def test_status_unknown_without_number_reads_naturally():
    info = explain_bank_error(BankError(BankErrorCode.STATUS_UNKNOWN))
    assert info.what.startswith("Статус документа сейчас неизвестен")


@pytest.mark.parametrize("code", [c for c in BankErrorCode])
def test_bank_errors_with_empty_details_read_cleanly(code):
    info = explain_bank_error(BankError(code))
    for part in [info.what, info.why, *info.done, info.next_text or "", *[o.label for o in info.next]]:
        text = normalize_spaces(part)
        for rx, what in BROKEN:
            assert not rx.search(text), f"{code}: {what} — «{text}»"


def _explained_cases():
    """Все разборы так, как их получает человек: через explain_bank_error / explain_agent_error."""
    from apps.agent.explain.errors import explain_agent_error

    bank_codes = {c.value for c in BankErrorCode}
    for code, stage, reason in _cases():
        if code in bank_codes:
            details = {"reason": reason} if reason else {}
            yield code, stage, reason, explain_bank_error(BankError(BankErrorCode(code), details=details), stage=stage)
        elif stage is None and reason is None:
            yield code, stage, reason, explain_agent_error(code)


@pytest.mark.parametrize(("code", "stage", "reason", "info"), list(_explained_cases()))
def test_main_phrase_reads_whole_when_value_is_missing(code, stage, reason, info):
    """«Не нашёл .» — не фраза (возврат auditor по t9390): пропала подстановка — берётся запасная фраза целиком."""
    from apps.agent.explain.errors import _what_templates

    what = normalize_spaces(info.what)
    template, _ = _what_templates(code, stage, reason)
    assert " ." not in what and not re.search(r"—\s*[.,;:!?]", what), f"{code}/{stage}/{reason}: «{what}»"
    if texts.PLACEHOLDER_RE.search(template):
        assert len(what.split()) >= 3, f"{code}/{stage}/{reason}: главная фраза короче трёх слов — «{what}»"
    for rx, problem in BROKEN:
        assert not rx.search(what), f"{code}/{stage}/{reason}: {problem} — «{what}»"


def test_not_found_without_details_is_a_sentence():
    info = explain_bank_error(BankError(BankErrorCode.NOT_FOUND))
    assert info.what == "Ничего не нашёл по этому запросу."
    err = BankError(BankErrorCode.NOT_FOUND, details={"entity": "document"})
    full = explain_bank_error(err, values={"query": "999"})
    assert full.what.startswith("Не нашёл ") and "«999»" in full.what


def test_plain_phrase_keeps_known_document_number():
    info = explain_bank_error(BankError(BankErrorCode.ALREADY_PROCESSED), values={"doc_number": "139"})
    assert info.what.startswith("Документ № 139 уже обработан банком")
    signed = explain_bank_error(BankError(BankErrorCode.LIMIT_EXCEEDED), stage="sign")
    assert signed.what == "Банк отклонил документ: превышен лимит."
    err = BankError(BankErrorCode.INSUFFICIENT_FUNDS)
    numbered = explain_bank_error(err, stage="sign", values={"doc_number": "57"})
    assert numbered.what.startswith("Банк отклонил документ № 57: не хватило денег")
