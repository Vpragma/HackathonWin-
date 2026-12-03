"""Разбор просьбы для GigaChat (03.12): та же инструкция разборщика, что у Claude, — когда основная модель хода GigaChat.

До этого разбор делала только Claude Haiku: при GigaChat его не было вовсе, и маршрут кода отвечал сам на то, чего не
понял («реквизиты второго счёта» — реквизиты первого, «сколько пришло на 0020 за три месяца» — «ничего не нашёл»,
«сравни октябрь и ноябрь» — только октябрь). Сеть не нужна: GigaChat подставной, его ответ — JSON, как вернул бы он.
"""

# ruff: noqa: E501  — фразы и ожидания длинными строками

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from apps.agent.core import understand
from apps.agent.core.understand import from_json
from apps.agent.llm.base import LLMRequest, LLMResponse, LLMUsage
from apps.agent.llm.budget import BudgetGuard, SpendLedger
from apps.agent.llm.gigachat import GigaChatProvider
from apps.agent.llm.stub import StubProvider
from apps.agent.tests.tz_site import TzSite

ROOT = Path(__file__).resolve().parents[3]
V2 = ROOT / "work" / "tz" / "data-v2"
need_v2 = pytest.mark.skipif(not (V2 / "clients.json").is_file(), reason="нет своего набора данных (work/tz/data-v2)")
NOV = {"date_from": "2026-11-01", "date_to": "2026-11-30"}
OCT = {"date_from": "2026-10-01", "date_to": "2026-10-31"}


def text_of(r: dict) -> str:
    got = "\n".join([r.get("summary") or "", *((r.get("view") or {}).get("more_text") or [])])
    return got.replace(" ", " ").replace("\xa0", " ")


class FakeGiga(GigaChatProvider):
    """GigaChat без сети: на разбор — заранее записанный JSON (можно обернуть, как это делает GigaChat), на ход — текст."""

    def __init__(self) -> None:
        super().__init__(SecretStr("test-key"), transport=httpx.MockTransport(lambda r: httpx.Response(500)))
        self.parse: dict[str, Any] | str = {}
        self.parse_requests: list[LLMRequest] = []
        self.turn_requests: list[LLMRequest] = []

    async def complete(self, req: LLMRequest) -> LLMResponse:
        if req.system == understand.SYSTEM:
            self.parse_requests.append(req)
            parse = self.parse(req) if callable(self.parse) else self.parse
            text = parse if isinstance(parse, str) else json.dumps(parse, ensure_ascii=False)
            return LLMResponse(text=text, model="GigaChat:2.0.28.2", usage=LLMUsage(input_tokens=10, output_tokens=10))
        self.turn_requests.append(req)
        return LLMResponse(
            text="Ответ GigaChat.", model="GigaChat:2.0.28.2", usage=LLMUsage(input_tokens=10, output_tokens=5)
        )


@pytest.fixture
def giga() -> FakeGiga:
    return FakeGiga()


@pytest.fixture
def site(tmp_path, giga):
    made = TzSite(tmp_path, provider=giga, now="2026-12-02T12:00:00+03:00", isolated=False,
                  HW_TZ_DATA_DIR=str(V2), HW_TZ_CLOUD_MODEL=True)  # fmt: skip
    with made.http:
        yield made


def say(
    site: TzSite, giga: FakeGiga, phrase: str, parts: list[dict[str, Any]], *, wrap: str = "", **extra: Any
) -> dict:
    answer = {"language": extra.pop("language", "ru"), "kind": extra.pop("kind", "question"),
              "flags": extra.pop("flags", ["question"]), "parts": parts}  # fmt: skip
    giga.parse = wrap.replace("{}", json.dumps(answer, ensure_ascii=False)) if wrap else answer
    return site.chat(phrase, **extra)


# --- кто разбирает -------------------------------------------------------------------------------------------------
class _Run:
    def __init__(self, provider: Any) -> None:
        self.provider = provider


class _Orch:
    def __init__(self, provider: Any, settings: Any) -> None:
        self.provider = provider
        self.settings = settings


def test_gigachat_parses_through_the_same_budget_guard(tmp_path) -> None:
    from apps.common.settings import load_settings

    giga = FakeGiga()
    ledger = SpendLedger(tmp_path / "spend.json")
    guard = BudgetGuard(giga, StubProvider(), ledger, "5")
    got = understand.fast_provider(_Orch(guard, load_settings(HW_DATA_DIR=str(tmp_path))), _Run(None))
    assert isinstance(got, BudgetGuard) and got.inner is giga and got.ledger is ledger
    assert understand.giga_of(guard) is giga


def test_rules_and_local_model_do_not_parse(tmp_path) -> None:
    from apps.agent.llm.openai_compat import OpenAICompatProvider
    from apps.common.settings import load_settings

    settings = load_settings(HW_DATA_DIR=str(tmp_path))
    assert understand.fast_provider(_Orch(StubProvider(), settings), _Run(None)) is None
    local = OpenAICompatProvider("http://127.0.0.1:1/v1", "local")
    assert understand.fast_provider(_Orch(local, settings), _Run(None)) is None


# --- форма ответа GigaChat -----------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw",
    [
        '```json\n{"kind":"question","parts":[{"ask":"balance"}]}\n```',
        'Вот разбор:\n{"kind":"question","parts":[{"ask":"balance",},],}',
        "{“kind”: “question”, “parts”: [{“ask”: “balance”}]}",
    ],
)
def test_gigachat_json_quirks_are_read(raw: str) -> None:
    u = from_json(raw)
    assert u is not None and u.asks == ("balance",), raw


# --- сквозные: GigaChat основная модель ------------------------------------------------------------------------------
@need_v2
def test_parse_request_has_the_full_instruction_and_json_reminder(site, giga) -> None:
    say(site, giga, "Дай реквизиты моего второго счёта", [{"ask": "requisites", "accounts": ["0020"]}])
    assert giga.parse_requests, "GigaChat не получил разбор просьбы"
    req = giga.parse_requests[-1]
    assert req.system == understand.SYSTEM
    sent = req.messages[-1].content or ""
    assert sent.endswith(understand.GIGA_TAIL) and "…0010" in sent and "…0020" in sent and "2026-12-02" in sent
    assert req.timeout_s == understand.GIGA_TIMEOUT_S


@need_v2
def test_second_account_requisites(site, giga) -> None:
    got = text_of(say(site, giga, "Дай реквизиты моего второго счёта", [{"ask": "requisites", "accounts": ["0020"]}]))
    assert "BY28 UCHB 3013 1692 7105 3933 0020" in got and "…0010" not in got, got


@need_v2
def test_compound_question_all_three_parts(site, giga) -> None:
    parts = [{"ask": "spending", **NOV, "direction": "out"}, {"ask": "top_payee", **NOV},
             {"ask": "income", **NOV, "direction": "in"}]  # fmt: skip
    got = text_of(say(site, giga, "Сколько я потратил в ноябре с обоих счетов, кому ушло больше всего и сколько пришло?",
                      parts, wrap="```json\n{}\n```"))  # fmt: skip
    assert "20 386,30" in got and "10 950,80" in got and "10 670,75" in got, got


@need_v2
def test_compare_two_months(site, giga) -> None:
    parts = [{"ask": "compare", **OCT, "periods": [{**OCT, "said": "в октябре"}, {**NOV, "said": "в ноябре"}],
              "direction": "out"}]  # fmt: skip
    got = text_of(say(site, giga, "Сравни траты в октябре и ноябре", parts))
    assert "8 765,00" in got and "20 386,30" in got, got


@need_v2
def test_bad_parse_keeps_the_old_path(site, giga) -> None:
    giga.parse = "Извините, не могу помочь с этим."
    r = site.chat("Сколько у меня денег?")
    assert r["kind"] == "answer" and "BYN" in text_of(r), text_of(r)


# --- настоящие ответы GigaChat с сайта (03.12 05:05): разбор сверяется со словами человека ----------------------------
REAL = {
    "Проверь, могу ли я себе позволить перевод Бете на 600. Не создавай документ.": '{"language":"ru","kind":"question","flags":["question","negation"],"parts":[{"ask":"create_payment","text":"проверь, могу ли я себе позволить перевод Бете на 600","payee":"Бете","amount":"600","conditions":[]}]}',
    "Повтори последний платёж Бете": '{"language":"ru","kind":"instruction","flags":["change_payee"],"parts":[{"ask":"payments","text":"повтори последний платёж","payee":"Бета"}]}',
    "Входящие поступления в ноябре, покажи ID двух исполненных документов": '{"language":"ru","kind":"question","flags":["question"],"parts":[{"ask":"income","text":"входящие поступления в ноябре","date_from":"2026-11-01","date_to":"2026-11-30","direction":"in","statuses":["executed"],"document":null},{"ask":"statements","text":"ID двух исполненных документов","documents":[]}]}',
    "сколько я потратил с 15 по 20 ноября": '{"language":"ru","kind":"question","flags":["question"],"parts":[{"ask":"spending","text":"сколько потратил с 15 по 20 ноября","period_said":"с 15 по 20 ноября","period_error":"reversed","direction":"out"}]}',
}


@need_v2
def test_real_gigachat_question_about_affording_is_a_forecast_not_a_payment(site, giga) -> None:
    phrase = "Проверь, могу ли я себе позволить перевод Бете на 600. Не создавай документ."
    giga.parse = REAL[phrase]
    r = site.chat(phrase)
    got = text_of(r)
    assert "600,00" in got and "Кому платите" not in got, got
    assert not r.get("pending_action"), got


@need_v2
def test_real_gigachat_repeat_last_payment_prepares_it(site, giga) -> None:
    phrase = "Повтори последний платёж Бете"
    giga.parse = REAL[phrase]
    r = site.chat(phrase)
    assert r["kind"] == "confirmation_required", text_of(r)
    assert "1 950,00" in text_of(r)


@need_v2
def test_real_gigachat_refinement_part_is_merged(site, giga) -> None:
    phrase = "Входящие поступления в ноябре, покажи ID двух исполненных документов"
    giga.parse = REAL[phrase]
    got = text_of(site.chat(phrase))
    assert "10 670,75" in got and "20095150" in got and "20095223" in got, got


@need_v2
def test_real_gigachat_false_reversed_dates_are_not_believed(site, giga) -> None:
    phrase = "сколько я потратил с 15 по 20 ноября"
    giga.parse = REAL[phrase]
    got = text_of(site.chat(phrase))
    assert "13 144,40" in got and "обратном порядке" not in got, got


REAL["если перевести альфе 18 тыщ — хватит? просто спрашиваю"] = (
    '{"language":"ru","kind":"question","flags":["hypothetical"],"parts":[{"ask":"balance","text":"хватит ли денег для перевода 18 тысяч контрагенту 1"}]}'
)
REAL["платежи омеги"] = (
    '{"language":"ru","kind":"question","flags":["question"],"parts":[{"ask":"payments","text":"платежи Омеги"}]}'
)


@need_v2
def test_real_gigachat_will_it_cover_with_slang_thousands(site, giga) -> None:
    phrase = "если перевести альфе 18 тыщ — хватит? просто спрашиваю"
    giga.parse = REAL[phrase]
    r = site.chat(phrase)
    got = text_of(r)
    assert "18 000,00" in got and "3 050,35" in got and "18,00 BYN;" not in got, got
    assert not r.get("pending_action")


@need_v2
def test_real_gigachat_lost_payee_does_not_show_everyone(site, giga) -> None:
    phrase = "платежи омеги"
    giga.parse = REAL[phrase]
    r = site.chat(phrase)
    assert r["kind"] == "clarification" and "Омега" in text_of(r), text_of(r)
    assert "Ваши платежи: 24" not in text_of(r)


REAL["сравни расходы окт и нояб"] = (
    '{"language":"ru","kind":"question","flags":["question"],"parts":[{"ask":"compare","text":"сравни расходы окт и нояб","date_from":"2026-10-01","date_to":"2026-10-31","periods":[{"date_from":"2026-10-01","date_to":"2026-10-31","said":"окт"},{"date_from":"2026-11-01","date_to":"2026-11-30","said":"нояб"},"direction":"out"}]}]}'
)
REAL["есть дубли платежей с сентября?"] = (
    '{"language":"ru","kind":"question","flags":["question"],"parts":[{"ask":"duplicates","text":"есть дубли платежей с сентября","date_from":"2026-09-01","date_to":"2026-09-30"}]}'
)
REAL["почему банк вернул платёж ООО Ипсилон"] = (
    '{"language":"ru","kind":"question","flags":["question"],"parts":[{"ask":"why_rejected","text":"почему банк вернул платёж","payee":"|КОНТРАГЕНТ_1|,"}]}'
)


@need_v2
def test_real_gigachat_broken_json_brackets_are_fixed(site, giga) -> None:
    phrase = "сравни расходы окт и нояб"
    giga.parse = REAL[phrase]
    got = text_of(site.chat(phrase))
    assert "8 765,00" in got and "20 386,30" in got and "11 621,30" in got, got


@need_v2
def test_real_gigachat_since_september_runs_to_today(site, giga) -> None:
    phrase = "есть дубли платежей с сентября?"
    giga.parse = REAL[phrase]
    got = text_of(site.chat(phrase))
    assert "20095178" in got and "20095185" in got and "по 30.09.2026" not in got, got


@need_v2
def test_real_gigachat_mangled_label_never_reaches_the_client(site, giga) -> None:
    phrase = "почему банк вернул платёж ООО Ипсилон"

    def mangled(req: LLMRequest) -> str:
        # GigaChat переписал метку Ипсилона из реплики как «|КОНТРАГЕНТ_N|,» (номер — из таблицы меток этого разбора)
        number = re.search(r"\[КОНТРАГЕНТ_(\d+)\]", req.messages[-1].content or "").group(1)
        return REAL[phrase].replace("|КОНТРАГЕНТ_1|,", f"|КОНТРАГЕНТ_{number}|,")

    giga.parse = mangled
    got = text_of(site.chat(phrase))
    assert "КОНТРАГЕНТ" not in got and "|" not in got, got
    assert "20095226" in got and "AC04" in got, got


@need_v2
@pytest.mark.parametrize(
    "phrase",
    ["Нужна справка об остатке на счёте", "справка о наличии счёта", "сделай справку об отсутствии задолженности"],
)
def test_certificate_request_by_code_not_balance(site, giga, phrase: str) -> None:
    giga.parse = '{"language":"ru","kind":"question","flags":["question"],"parts":[{"ask":"balance"}]}'
    r = site.chat(phrase)
    got = text_of(r)
    assert "24 950,35" not in got or "справк" in got.lower(), got
    assert r["kind"] in ("clarification", "confirmation_required"), (r["kind"], got)
