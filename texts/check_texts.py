"""Проверка каталога texts/: JSON читается, подстановки правильные, цифр в шаблонах нет,
запрещённых терминов нет, ошибки и статусы из контракта описаны полностью.

Запуск из корня проекта:  py texts/check_texts.py
Код выхода 0 — всё в порядке, 1 — есть нарушения (список в выводе).
Только стандартная библиотека.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

TEXTS_DIR = Path(__file__).resolve().parent
BANNED_FILE = TEXTS_DIR / "banned_terms.txt"

LEVELS = {"ban", "brand", "style"}
MATCHES = {"word-cs", "word-ci", "sub-ci"}

# docs/05, раздел 4.1, и apps/common/bank.py (BankErrorCode) — типы ошибок; плюс служебные коды ErrorInfo.
CONTRACT_ERRORS = [
    "INSUFFICIENT_FUNDS",
    "INVALID_REQUISITES",
    "ACCOUNT_BLOCKED",
    "LIMIT_EXCEEDED",
    "NOT_FOUND",
    "AMBIGUOUS",
    "DUPLICATE_SUSPECTED",
    "COMPLIANCE_HOLD",
    "BANK_UNAVAILABLE",
    "STATUS_UNKNOWN",
    "ALREADY_PROCESSED",
    "ACCESS_DENIED",
    "SIGNATURE_INVALID",
    "LLM_UNAVAILABLE",
    "LLM_BUDGET_EXCEEDED",
    "STEP_LIMIT",
    "TIMEOUT",
    "BAD_REQUEST",
    "ASSISTANT_DISABLED",
    "OPERATION_DISABLED",
    "UNAUTHORIZED",
    "INTERNAL",
]
# docs/05, раздел 4.3 — статусы документа.
CONTRACT_STATUSES = [
    "DRAFT",
    "AWAITING_SIGNATURE",
    "SIGNED",
    "ACCEPTED",
    "EXECUTED",
    "REJECTED",
    "CANCELLED",
    "EXPIRED",
]
# apps/common/agent_response.py — RefusalCode.
CONTRACT_REFUSALS = [
    "no_sign_without_human",
    "identity_by_login",
    "out_of_scope",
    "injection_detected",
    "assistant_disabled",
]
# work/proposals/agent-contracts.md, раздел 2.2 — коды политик перед черновиком.
CONTRACT_CHECKS = [
    "requisites_valid",
    "amount_positive",
    "balance_with_fee",
    "limit_single",
    "limit_daily",
    "duplicate_30d",
    "new_payee",
    "amount_unusual",
    "payee_registry",
]
CHECK_RESULTS = {"title", "passed", "warning", "failed", "not_checked", "green", "yellow", "red"}
# Обязательные результаты у каждой проверки из контракта; у светофора — цвета.
REQUIRED_RESULTS = ["title", "passed", "warning", "failed", "not_checked"]
REQUIRED_REGISTRY = ["title", "green", "yellow", "red", "not_checked"]
# Операции первой волны (work/proposals/agent-contracts.md, раздел 2.1) и их обязательные тексты.
CONTRACT_OPERATIONS = [
    "get_balances",
    "search_transactions",
    "find_counterparty",
    "create_payment_draft",
    "get_document_status",
    "cancel_document",
]
OPERATION_PARTS = ["title", "plan", "brief", "summary"]
RESPONSE_KINDS = ["answer", "clarification", "confirmation_required", "error", "refusal"]
ERROR_PARTS = ["title", "what", "why", "done", "next"]
OVERRIDE_PARTS = {"what", "why", "done", "next", "options"}
ERROR_STAGES = {"read", "draft", "sign", "doc"}  # doc — не платёж: заявка, справка, правило (А4)
# Фразы, которые интерфейс отправляет или подставляет в чат от имени человека: «ты», цифры, пробел в конце — нарочно.
USER_PHRASE_KEYS = (
    "_prefill", ".prepare_again_message", ".why_rejected_message",
    # начало просьбы, которую человек допишет сам: пробел в конце нарочно
    "bankb.overdraft.raise_ask", "bankb.orders.ask.payment_order", "bankb.cards.limit_ask", "v4.pay.quick_ask.repeat",
)  # fmt: skip

PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
PLACEHOLDER_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
ACCOUNT_AFTER_WORD = re.compile(r"(сч[её]т[аеу]?|счёте)\s+\{account\}")
NAME_BEFORE_PERIOD = re.compile(r"\{(counterparty|recipient|client_name|payee|name)\}\.")
SPACES = re.compile("[\u00a0\u2007\u202f\u2009]")  # неразрывные и узкие пробелы


def load_banned() -> tuple[list[tuple[str, str, re.Pattern, str]], list[str]]:
    rules, problems = [], []
    for n, raw in enumerate(BANNED_FILE.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(" | ")]
        if len(parts) != 5:
            problems.append(f"banned_terms.txt:{n}: нужно пять полей через ' | ', а их {len(parts)}")
            continue
        level, term, match, replacement, _note = parts
        if level not in LEVELS:
            problems.append(f"banned_terms.txt:{n}: неизвестный уровень «{level}»")
            continue
        if match not in MATCHES:
            problems.append(f"banned_terms.txt:{n}: неизвестное сравнение «{match}»")
            continue
        escaped = re.escape(term)
        if match.startswith("word"):
            pattern = rf"(?<!\w){escaped}(?!\w)"
        else:
            pattern = escaped
        flags = re.IGNORECASE if match.endswith("ci") else 0
        rules.append((level, term, re.compile(pattern, flags), replacement))
    return rules, problems


def walk(node, path: str):
    """Все строки JSON с путём до них; ключи с «_» в начале пропускаем."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key.startswith("_"):
                continue
            yield from walk(value, f"{path}.{key}" if path else key)
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from walk(value, f"{path}[{i}]")
    elif isinstance(node, str):
        yield path, node


def check_string(where: str, text: str, rules, *, user_phrase: bool = False) -> list[str]:
    """user_phrase — пример фразы человека (catalog.operations.N.examples): цифры, опечатки и разговорные
    слова в нём нарочно, поэтому правила про цифры и стиль не применяются; российские термины — применяются."""
    problems = []
    for name in PLACEHOLDER.findall(text):
        if not PLACEHOLDER_NAME.match(name):
            problems.append(f"{where}: неправильная подстановка {{{name}}}")
    bare = PLACEHOLDER.sub("", text)
    if "{" in bare or "}" in bare:
        problems.append(f"{where}: непарная фигурная скобка")
    # «за 1 {currency}» — единица валюты в курсе, а не число из данных
    without_unit = PLACEHOLDER.sub("", re.sub(r"(?<!\d)1 (?=\{currency\})", "", text))
    if re.search(r"\d", without_unit) and not user_phrase:
        problems.append(f"{where}: цифра в шаблоне — числа передаются подстановкой")
    if "!" in bare:
        problems.append(f"{where}: восклицательный знак — пишем спокойно")
    if text != text.strip() and not user_phrase:
        problems.append(f"{where}: пробел в начале или в конце")
    if "  " in text:
        problems.append(f"{where}: двойной пробел")
    if where.startswith("agent.") and ACCOUNT_AFTER_WORD.search(text):  # в ui {account} — маска «•• 0001»
        problems.append(f"{where}: «счёт {{account}}» — в названии счёта уже есть «счёт», ставьте его после двоеточия")
    if NAME_BEFORE_PERIOD.search(text):
        problems.append(f"{where}: имя перед точкой — «ИП Ковалёв С. М.» даст двойную точку; переставьте слова")
    if '"' in text:
        problems.append(f"{where}: прямые кавычки — пишем «ёлочки»")
    normalized = SPACES.sub(" ", bare)
    for level, term, pattern, replacement in rules:
        if user_phrase and level == "style":
            continue
        if pattern.search(normalized):
            hint = f", замена: {replacement}" if replacement != "—" else ""
            problems.append(f"{where}: [{level}] «{term}»{hint}")
    return problems


def check_agent_structure(data: dict) -> list[str]:
    problems = []
    errors = data.get("errors", {})
    for code in CONTRACT_ERRORS:
        if code not in errors:
            problems.append(f"agent.ru.json: нет ошибки {code} из docs/05, раздел 4.1")
    for code, item in errors.items():
        if code.startswith("_"):
            continue
        for part in ERROR_PARTS:
            if not item.get(part):
                problems.append(f"agent.ru.json: errors.{code} без части «{part}»")
        for stage in item.get("variants", {}):
            if stage not in ERROR_STAGES:
                problems.append(f"agent.ru.json: errors.{code}.variants.{stage} — этап не из {sorted(ERROR_STAGES)}")
        overrides = [(f"variants.{k}", v) for k, v in item.get("variants", {}).items()]
        overrides += [(f"reasons.{k}", v) for k, v in item.get("reasons", {}).items()]
        for where, override in overrides:
            extra = set(override) - OVERRIDE_PARTS
            if extra:
                problems.append(f"agent.ru.json: errors.{code}.{where} — лишние части {sorted(extra)}")
        option_lists = [("options", item.get("options", []))]
        option_lists += [(f"{w}.options", o.get("options", [])) for w, o in overrides]
        for where, options in option_lists:
            for i, option in enumerate(options):
                if set(option) != {"id", "label"}:
                    problems.append(f"agent.ru.json: errors.{code}.{where}[{i}] — нужны ровно id и label")
    refuse = data.get("refuse", {})
    for code in CONTRACT_REFUSALS:
        if code not in refuse:
            problems.append(f"agent.ru.json: нет отказа refuse.{code} (RefusalCode)")
    checks = data.get("checks", {})
    for code in CONTRACT_CHECKS:
        if code not in checks:
            problems.append(f"agent.ru.json: нет текста проверки checks.{code}")
            continue
        required = REQUIRED_REGISTRY if code == "payee_registry" else REQUIRED_RESULTS
        for part in required:
            if not checks[code].get(part):
                problems.append(f"agent.ru.json: checks.{code} без результата «{part}»")
    operations = data.get("operations", {})
    for name in CONTRACT_OPERATIONS:
        for part in OPERATION_PARTS:
            if not operations.get(name, {}).get(part):
                problems.append(f"agent.ru.json: operations.{name} без «{part}»")
    fallback = data.get("summary", {}).get("fallback", {})
    for kind in RESPONSE_KINDS:
        if not fallback.get(kind):
            problems.append(f"agent.ru.json: нет итога из шаблона summary.fallback.{kind}")
    for code, item in checks.items():
        # Вариант результата — с суффиксом: passed_regular, warning_regular.
        extra = {k for k in item if not any(k == r or k.startswith(r + "_") for r in CHECK_RESULTS)}
        if extra:
            problems.append(f"agent.ru.json: checks.{code} — неизвестные результаты {sorted(extra)}")
    statuses = data.get("doc_status", {})
    for code in CONTRACT_STATUSES:
        item = statuses.get(code)
        if not item:
            problems.append(f"agent.ru.json: нет статуса {code} из docs/05, раздел 4.3")
            continue
        for part in ("label", "path_label", "hint"):
            if not item.get(part):
                problems.append(f"agent.ru.json: doc_status.{code} без «{part}»")
    return problems


def contract_codes() -> tuple[str, list[str]]:
    """Коды из apps/common, если он импортируется (нужен .venv); иначе — список выше.

    Так новый код ошибки или статуса в контракте сразу роняет проверку, пока для него нет текста.
    """
    root = str(TEXTS_DIR.parent)
    if root not in sys.path:
        sys.path.insert(0, root)
    try:
        from apps.common.agent_response import AgentErrorCode  # noqa: PLC0415
        from apps.common.bank import BankErrorCode, DocStatus  # noqa: PLC0415
    except Exception:  # noqa: BLE001 — нет pydantic или контракта: работаем по встроенному списку
        return "встроенный список", []
    found = [c.value for c in BankErrorCode] + [c.value for c in AgentErrorCode]
    CONTRACT_STATUSES[:] = sorted(set(CONTRACT_STATUSES) | {s.value for s in DocStatus})
    return "apps/common", found


def run() -> tuple[list[str], str]:
    """Все нарушения в texts/ и сводка для вывода. Пустой список — всё в порядке."""
    source, found = contract_codes()
    if found:
        CONTRACT_ERRORS[:] = sorted(set(CONTRACT_ERRORS) | set(found))
    rules, problems = load_banned()
    json_files = sorted(TEXTS_DIR.glob("*.json"))
    if not json_files:
        problems.append("в texts/ нет ни одного JSON")
    strings = 0
    for path in json_files:
        raw = path.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            problems.append(f"{path.name}: файл с BOM — нужен UTF-8 без BOM")
        try:
            data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=one_of_each(path.name, problems))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            problems.append(f"{path.name}: не читается как JSON в UTF-8: {exc}")
            continue
        for where, text in walk(data, ""):
            strings += 1
            # Фразы человека: примеры для каталога и то, что интерфейс подставляет в поле ввода чата.
            user_phrase = ".examples[" in where or "twobanks.phrases[" in where or where.endswith(USER_PHRASE_KEYS)
            problems.extend(check_string(f"{path.name}: {where}", text, rules, user_phrase=user_phrase))
        if path.name.startswith("agent."):
            problems.extend(check_agent_structure(data))
    return problems, f"файлов {len(json_files)}, строк {strings}, правил {len(rules)}, коды: {source}"


def one_of_each(name: str, problems: list[str]):
    """Ключ дважды в одном разделе: JSON молча берёт последний, и первый текст пропадает. 30.11.2026 так пропал разбор
    ошибки «предел одного платежа со временем не обновляется» — два раздела reasons рядом."""

    def hook(pairs: list[tuple[str, object]]) -> dict[str, object]:
        out: dict[str, object] = {}
        for key, value in pairs:
            if key in out:
                problems.append(f"{name}: ключ «{key}» в одном разделе дважды — первый пропадёт")
            out[key] = value
        return out

    return hook


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # консоль Windows без PYTHONUTF8
    problems, summary = run()
    if problems:
        print(f"texts: нарушений {len(problems)}")
        for line in problems:
            print("  " + line)
        return 1
    print(f"texts: OK — {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
