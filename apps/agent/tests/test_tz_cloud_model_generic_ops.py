"""Банк из ТЗ, операции выбирает облачная модель (отчёт «GigaChat на Railway», 03.12: 106 из 150).

Общих операций платежа в наборе модели нет, но GigaChat знает их имена и зовёт `create_payment_draft` всё равно:
1. общий платёж не знает счёта прошлого платежа — «С какого счёта списать?» вместо черновика (№ 137, 139, 141, 149);
2. вместе со своей операцией — два одинаковых черновика на одну просьбу (№ 147).
Вызов общей операции идёт в операцию банка; тот же платёж второй раз за ход не создаётся.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import pytest

from apps.agent.llm.openai_compat import OpenAICompatProvider
from apps.agent.tests.tz_site import TzSite

ROOT = Path(__file__).resolve().parents[3]


def cloud_model(drafts: list[dict]) -> OpenAICompatProvider:
    """Модель как GigaChat в отчёте: ищет получателя, затем одним ответом зовёт запись — общий `create_payment_draft`
    (поле `name` в словаре задаёт другую операцию: `tz_payment` и общий вместе — два черновика в № 147)."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        msgs = body.get("messages") or []
        tools = [m for m in msgs if m.get("role") == "tool"]
        if not body.get("tools"):
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "{}"}}]})
        if not tools:
            # получателя модель берёт из реплики как есть — метку обезличивания или слово, без поиска (№ 137)
            said = " ".join(str(m.get("content") or "") for m in msgs if m.get("role") == "user")
            label = re.findall(r"\[[А-ЯЁA-Z_]+_\d+\]", said)
            cp = label[0] if label else "Альфа"
            calls = []
            for i, d in enumerate(drafts, start=1):
                args = {k: v for k, v in d.items() if k != "name"}
                name = d.get("name", "create_payment_draft")
                who = {"counterparty_id": cp}
                if name == "tz_payment":  # у своей операции название получателя — в query, номер — в counterparty_id
                    args["repeat"], who = False, {"query": cp}
                calls.append({"id": f"d{i}", "type": "function",
                              "function": {"name": name, "arguments": json.dumps({**who, **args}, ensure_ascii=False)}})
        else:
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "Готово."}}]})
        message = {"role": "assistant", "content": None, "tool_calls": calls}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    return OpenAICompatProvider("https://cloud-model.invalid/v1", "giga-like", transport=httpx.MockTransport(handler))


def site_with(tmp_path: Path, provider: OpenAICompatProvider) -> TzSite:
    if not (ROOT / "work/tz/data/clients.json").is_file():
        pytest.skip("нет набора данных work/tz/data")
    # облачная модель в банке из ТЗ — как на Railway: человек включил её настройкой HW_TZ_CLOUD_MODEL=1
    return TzSite(tmp_path, provider, now="2026-12-03T12:00:00+03:00", HW_TZ_DATA_DIR="work/tz/data",
                  HW_TZ_CLOUD_MODEL="1")


def text(r: dict) -> str:
    parts = [r.get("summary") or "", (r.get("clarification") or {}).get("question") or ""]
    return "\n".join(parts).replace(" ", " ").replace(" ", " ")


def test_generic_draft_call_uses_bank_payment_without_account_question(tmp_path: Path) -> None:
    site = site_with(tmp_path, cloud_model([{"amount": "666,30", "purpose": "смена вывески"}]))
    with site.http:
        r = site.chat("Подготовь черновик Альфе на 666,30 BYN с назначением смена вывески.")
    assert "С какого счёта списать" not in text(r), text(r)
    assert r["kind"] == "confirmation_required" and "666,30 BYN" in text(r), text(r)
    assert "в прошлый раз" in text(r), text(r)


def test_same_payment_twice_in_one_turn_makes_one_draft(tmp_path: Path) -> None:
    site = site_with(tmp_path, cloud_model([{"name": "tz_payment", "amount": "575", "purpose": "за доставку принтера"},
                                            {"amount": "575", "purpose": "Оплата за доставку принтера",
                                             "from_account_id": "acc_e5d17dba6c"}]))
    with site.http:
        r = site.chat("Подготовь платёж Альфе на 575 BYN за доставку принтера.")
    assert r["kind"] == "confirmation_required" and "575,00 BYN" in text(r), text(r)
    assert "Подготовил документов: 2" not in text(r), text(r)
    got = site.http.get(f"/v1/traces/{r['trace_id']}", headers=site.head()).json()
    events = got if isinstance(got, list) else (got.get("events") or [])
    made = [e for e in events if (e.get("kind") or e.get("event")) == "bank_response"
            and e.get("tool") == "create_payment_draft" and e.get("status") == "ok"]
    assert len(made) == 1, [e.get("result_brief") for e in made]
