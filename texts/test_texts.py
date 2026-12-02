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

from apps.common.agent_response import AgentErrorCode, RefusalCode, RequestState  # noqa: E402
from apps.common.bank import (  # noqa: E402
    BankErrorCode,
    DocStatus,
    DocumentFlag,
    DocumentType,
    confirmation_for,
)
from apps.common.journal import Actor, EventStatus, EventType  # noqa: E402
from apps.common.operations import FORBIDDEN_NAME_PARTS  # noqa: E402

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


# Виды уточнения из задачи этапа 2 (BACKLOG 2.1): несколько контрагентов, нет суммы, нет счёта списания,
# непонятный период, ссылка на прошлую реплику.
CLARIFY_KINDS = ["counterparty", "amount", "account", "period", "reference"]


@pytest.mark.parametrize("kind", CLARIFY_KINDS)
def test_every_clarification_kind_has_question_reason_and_option(kind):
    item = AGENT["clarify"][kind]
    assert item.get("question", "").strip() and item.get("why", "").strip()
    assert any(k.startswith("option") for k in item), f"clarify.{kind}: нет шаблона варианта"


@pytest.mark.parametrize("code", list(RefusalCode.__args__))
def test_every_refusal_explains_why(code):
    text = AGENT["refuse"][code]["text"]
    sentences = [x for x in re.split(r"[.?]\s", text) if x.strip()]
    assert len(sentences) >= 2 or ":" in text, f"refuse.{code}: нет объяснения причины"


@pytest.mark.parametrize(
    ("section", "values"),
    [
        ("events", EventType.__args__),
        ("actors", Actor.__args__),
        ("statuses", EventStatus.__args__),
        ("states", [s.value for s in RequestState]),
    ],
)
def test_journal_has_russian_label_for_every_contract_value(section, values):
    labels = UI["journal"][section]
    missing = [v for v in values if not re.search(r"[А-Яа-яЁё]", labels.get(v, ""))]
    assert missing == [], f"journal.{section}: нет подписи для {missing}"


def test_status_unknown_says_what_i_do():
    honesty = AGENT["honesty"]
    assert "{actions}" in honesty["status_unknown_doing"]
    assert honesty["status_unknown_actions"]["no_repeat"]


@pytest.mark.parametrize("code", [c.value for c in BankErrorCode])
def test_every_bank_code_has_reject_reason(code):
    # Без текста код подставил бы в ответ сам код ошибки (запасной вариант в apps/agent/tools/ops/documents.py).
    assert AGENT["reject_reasons"].get(code, "").strip()


@pytest.mark.parametrize(
    ("fact_key", "card_key"),
    [("total", "total"), ("balance_after", "balance_after"), ("fee", "fee"), ("payee", "recipient")],
)
def test_same_thing_same_word_in_facts_and_card(fact_key, card_key):
    # Одна вещь называется одинаково в «Данных» ответа и в карточке подписи (work/TEXT.md, «Голос»).
    assert AGENT["fact_labels"][fact_key] == UI["sign"]["fields"][card_key]


# --- Каталог операций: 35 из docs/03 (раздел 6; задача t3-text1) и 9 «Деньги под контролем» из docs/10 (№ 36–44) ---
CATALOG_LAST = 50
CATALOG = AGENT["catalog"]
CATALOG_OPS = CATALOG["operations"]
FILE_OPS = {"51", "52"}  # ведомость из файла и платёжка на бумаге (docs/20, часть 2, п. 4 и 5)
# банк из ТЗ: остатки, платежи, прогноз, платёж, избранное, траты, раздел окном
TZ_OPS = {"53", "54", "55", "56", "57", "58", "59"}
NEW_OPS: set[str] = set()  # операции, добавленные заготовщиком (scripts/new_operation.py) после банка из ТЗ
SNAKE = re.compile(r"^[a-z][a-z0-9_]*$")


def test_catalog_has_all_numbers():
    assert set(CATALOG_OPS) == {str(n) for n in range(1, CATALOG_LAST + 1)} | FILE_OPS | TZ_OPS | NEW_OPS


@pytest.mark.parametrize("no", sorted(CATALOG_OPS, key=int))
def test_catalog_entry_is_complete(no):
    item = CATALOG_OPS[no]
    assert item["title"].strip() and item["plan"].strip() and item["brief"].strip()
    assert item["section"] in CATALOG["sections"], f"№ {no}: раздел {item['section']} не из catalog.sections"
    assert item["risk"] in CATALOG["risk_classes"]
    examples = item["examples"]
    assert len(examples) == 3 and all(e.strip() for e in examples), f"№ {no}: нужны три примера фраз"
    assert len(set(examples)) == 3


@pytest.mark.parametrize("no", sorted(CATALOG_OPS, key=int))
def test_catalog_draft_has_document_and_confirmation(no):
    item = CATALOG_OPS[no]
    if item["risk"] != "DRAFT":
        assert "confirm" not in item
        return
    assert item["confirm"] in CATALOG["confirm_methods"]
    if item["confirm"] == "none":
        return
    assert item["confirm_label"].strip()
    if not item["document"]:
        # Правила и напоминания живут в помощнике, не в банке: подтверждаются кнопкой (Р-10, Р-25).
        assert item["confirm"] == "button", f"№ {no}"
        return
    assert item["document"] in DocumentType.__args__
    # Р-25, Р-41: способ подтверждения ставит банк по типу документа; у карты в каталоге — блокировка,
    # у правила — создание (удаление правила идёт кодом).
    details = {"card_action": {"action": "block"}, "assistant_rule": {"action": "create"}}.get(item["document"])
    # № 30: справка об остатке платная по тарифам банка — плата списывается, значит, код (docs/10, раздел 2.3).
    details = {"30": {"kind": "certificate_balance", "fee": "5.00"}}.get(no, details)
    # № 50: новый лимит овердрафта — обязательство перед банком, поэтому код, хотя вид документа — заявка.
    details = {"50": {"kind": "overdraft_change", "new_limit": "5000.00"}}.get(no, details)
    assert confirmation_for(item["document"], details) == item["confirm"], f"№ {no}: не по Р-25"


def test_catalog_operation_names_are_safe_and_unique():
    names = [i["op"] for i in CATALOG_OPS.values() if i["op"]]
    assert len(names) == len(set(names)) == len(CATALOG_OPS) - 1  # у № 10 имени нет: подпись — не операция реестра
    for name in names:
        assert SNAKE.match(name), name
        assert not any(part in name for part in FORBIDDEN_NAME_PARTS), name
    assert CATALOG_OPS["10"]["op"] == "" and CATALOG_OPS["10"]["risk"] == "SIGN"


def test_catalog_matches_operations_texts():
    for no, item in CATALOG_OPS.items():
        if not item["op"]:
            continue
        op = AGENT["operations"][item["op"]]
        assert op["title"] == item["title"] and op["plan"] == item["plan"], f"№ {no}"


def test_catalog_matches_agent_registry():
    registry = pytest.importorskip("apps.agent.tools.registry")
    for info in registry.list_operations():
        item = CATALOG_OPS[str(info.catalog_no)]
        assert item["op"] == info.name, f"№ {info.catalog_no}: в реестре {info.name}, в каталоге {item['op']}"
        assert item["risk"] == info.risk.value


# --- Подписи значений из контракта второй волны (apps/common/bank_wave2.py) ---------------------------------
def _literal_values(model, field_name):
    import typing

    return list(typing.get_args(model.model_fields[field_name].annotation))


@pytest.mark.parametrize(
    ("section", "model_path", "field_name"),
    [
        ("card_status", "Card", "status"),
        ("card_action", "CardActionDetails", "action"),
        ("schedule_kind", "ScheduleRule", "kind"),
        ("schedule_status", "PaymentSchedule", "status"),
        ("schedule_action", "PaymentScheduleDetails", "action"),
        ("template_action", "PaymentTemplateDetails", "action"),
        ("deposit_status", "Deposit", "status"),
        ("credit_kind", "CreditOffer", "kind"),
        ("own_transfer_kind", "OwnTransferDetails", "kind"),
        ("fx_amount_side", "FxOrderDetails", "amount_side"),
        ("request_kind", "RequestDetails", "kind"),
        ("rule_action", "AssistantRuleDetails", "action"),
        ("reminder_action", "AssistantReminderDetails", "action"),
    ],
)
def test_wave2_values_have_labels(section, model_path, field_name):
    wave2 = pytest.importorskip("apps.common.bank_wave2")
    values = _literal_values(getattr(wave2, model_path), field_name)
    labels = UI["dictionaries"][section]
    missing = [v for v in values if not labels.get(v, "").strip()]
    assert values and missing == [], f"dictionaries.{section}: нет подписи для {missing}"


def test_rule_kinds_have_labels():
    import typing

    wave2 = pytest.importorskip("apps.common.bank_wave2")
    annotation = wave2.AssistantRuleDetails.model_fields["kind"].annotation
    kinds = [v for arg in typing.get_args(annotation) for v in typing.get_args(arg)]
    labels = UI["dictionaries"]["rule_kind"]
    assert kinds and all(labels.get(k, "").strip() for k in kinds), kinds


# --- Маршрут помощника: короткие остановки (задача t64a0 от designer, work/DESIGN.md 6.1–6.2) --------------
STOP_TITLE_MAX = 18  # колонка 7rem: название остановки в одну строку


def _plan_titles():
    yield from (("plan_steps." + k, v) for k, v in AGENT["plan_steps"].items())
    ops = {k: v for k, v in AGENT["operations"].items() if not k.startswith("_")}
    yield from (("operations." + k + ".plan", v["plan"]) for k, v in ops.items())
    yield from (("catalog." + k + ".plan", v["plan"]) for k, v in CATALOG_OPS.items())


@pytest.mark.parametrize(("where", "title"), list(_plan_titles()))
def test_stop_title_fits_one_line(where, title):
    assert len(title) <= STOP_TITLE_MAX, f"{where}: «{title}» длиннее {STOP_TITLE_MAX} знаков"


# Типичные значения из демо-данных: так длина считается по тому, что увидит человек.
SAMPLE = {
    "date": "20.11.2026",
    "date_from": "01.11.2026",
    "date_to": "30.11.2026",
    "amount": "1 250,00 BYN",
    "available": "4 870,40 BYN",
    "shortfall": "1 880,80 BYN",
    "limit_left": "10 000,00 BYN",
    "count": "12",
    "doc_number": "58",
    "counterparty": "ИП Ковалёв С. М.",
    "account": "Расчётный счёт",
    "status": "Ждёт подписи",
    "query": "Белмебельторг",
}


def test_stop_data_is_short_and_has_no_final_period():
    for key, text in AGENT["stops"].items():
        if key.startswith("_"):
            continue
        assert not text.endswith("."), f"stops.{key}: точка в конце"
        shown = text.format_map(_Any(SAMPLE))
        assert len(shown) <= 40, f"stops.{key}: «{shown}» длинно для остановки"


# --- Тексты этапов 3–4 (задача t4-text1) --------------------------------------------------------------------
DEMO_NAMES = ("Ковалёв", "Белмебельторг", "Кравченко", "Гончаров", "ПромСнабКомплект", "Стройдрев", "Савицк")


def test_mcp_describes_every_registry_operation_without_personal_data():
    described = AGENT["mcp"]["operations"]
    names = [i["op"] for i in CATALOG_OPS.values() if i["op"]]
    missing = [n for n in names if not described.get(n, "").strip()]
    assert missing == [], f"mcp.operations: нет описания для {missing}"
    for name, text in described.items():
        assert len(text) <= 140, f"mcp.operations.{name}: длинно"
        assert not any(n in text for n in DEMO_NAMES), f"mcp.operations.{name}: персональные данные"
    assert "подпис" in AGENT["mcp"]["instructions"].lower()


def test_registry_traffic_light_is_complete_and_never_blocks():
    reg = AGENT["registry"]
    for level in ("green", "yellow", "red", "not_checked"):
        assert reg["levels"][level].strip() and reg["level_hints"][level].strip()
    for level in ("yellow", "red", "not_checked"):
        assert "решаете вы" in reg["level_hints"][level], f"registry.level_hints.{level}: решает человек"
    assert set(reg["registries"]) == set(reg["registries_short"]) == {"egr", "high_risk", "bankruptcy", "enforcement"}


def test_telegram_never_signs_and_always_links_to_the_bank():
    tg = AGENT["telegram"]
    for key in ("start", "not_linked", "draft_ready", "sign_only_in_bank", "code_in_chat", "help"):
        assert tg[key].strip(), f"telegram.{key}"
    assert "{card_url}" in tg["draft_ready"] and "{card_url}" in tg["sign_only_in_bank"]
    assert "только в интернет-банке" in tg["sign_only_in_bank"]


@pytest.mark.parametrize(
    ("root", "path", "keys"),
    [
        (UI, "admin.sections", ["requests", "quality", "money", "security", "model", "evals"]),
        (
            UI,
            "admin.manage",
            [
                "limits",
                "operations",
                "channels",
                "bank_and_model",
                "faults",
                "assistant_off",
                "demo_users",
                "operator_queue",
                "journal_search",
                "journal_export",
            ],
        ),
        (UI, "voice", ["start", "listening", "recognized", "not_recognized", "no_permission", "unsupported"]),
        (UI, "switcher", ["bank_label", "model_label", "bank_switched", "model_switched"]),
        (AGENT, "invoice_file", ["recognized_title", "not_recognized_title", "hidden_command", "unreadable"]),
        (AGENT, "rules", ["created", "deleted", "applied", "only_stricter"]),
        (AGENT, "reminders", ["created", "due", "due_obligation"]),
        (AGENT, "digest", ["title", "income", "expense", "awaiting_signature", "nothing"]),
    ],
)
def test_stage34_sections_are_complete(root, path, keys):
    node = root
    for part in path.split("."):
        node = node[part]
    missing = [k for k in keys if not str(node.get(k, "")).strip()]
    assert missing == [], f"{path}: нет {missing}"


def test_template_summary_reason_has_text_except_no_model():
    # Р-47: при no_model интерфейс ничего не пишет, при остальных причинах — подпись из texts/.
    from apps.common.agent_response import AgentResponse

    annotation = AgentResponse.model_fields["summary_reason"].annotation
    import typing

    reasons = [v for arg in typing.get_args(annotation) for v in typing.get_args(arg)]
    assert "no_model" in reasons
    for section in ("route", "why"):
        labels = UI[section]["summary_reasons"]
        for reason in reasons:
            if reason in ("no_model", "by_design"):  # не ошибки: интерфейс под итогом ничего не пишет
                assert reason not in labels
            else:
                assert labels.get(reason, "").strip(), f"{section}.summary_reasons.{reason}"


def test_categories_start_with_capital_letter():
    # Строка ответа о тратах начинается с категории: «Аренда — 800,00 BYN» (hq-answers, Р-50).
    for key, text in AGENT["categories"].items():
        if not key.startswith("_"):
            assert text[:1].isupper(), f"categories.{key}: «{text}»"


def test_answer_about_money_has_one_number_first():
    # Р-50: на вопрос «сколько потратил» — одно число первой строкой; Р-51: неоднозначный период — вопрос.
    assert "{amount}" in AGENT["summary"]["spent"] and "{date_from}" in AGENT["summary"]["spent"]
    period = AGENT["clarify"]["period"]
    assert period["question_ambiguous"].strip() and "{phrase}" in period["why_ambiguous"]
