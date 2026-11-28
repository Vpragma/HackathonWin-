"""Модель не отрекается от прошлых ходов (ta9dc, живой проход t-live2, сценарий C-10).

Записанные ответы claude-haiku-5-5 из кассеты C-10 воспроизводятся по порядку (ключ кассеты зависит от истории,
а историю мы как раз поменяли): «Заплати Ковалёву 800 за аренду» → подпись → «Какой статус платежа Ковалёву?».
Во втором ходе модель написала «я не вызывал инструменты… Не подписывайте ничего по тому сообщению» — такой текст
человек видеть не должен, а в истории модель теперь видит журнал прошлого хода.
"""

from __future__ import annotations

import json
from collections import defaultdict, deque
from pathlib import Path

from apps.agent.core.orchestrator import DISOWN_CLAIMS_RE
from apps.agent.llm.base import LLMResponse
from apps.agent.tests.conftest import make_service

CASSETTE = Path(__file__).with_name("cassettes") / "live_c10.jsonl"


class RecordedInOrder:
    """Записанные ответы по паре «назначение + последняя реплика человека», по порядку."""

    name = "replay-live-c10"

    def __init__(self, path: Path, number: dict[str, str]) -> None:
        self.queue: dict[tuple[str, str], deque[LLMResponse]] = defaultdict(deque)
        self.number = number
        self.requests: list = []
        for line in path.read_text(encoding="utf-8").splitlines():
            item = json.loads(line)
            self.queue[(item["purpose"], item["last_user"])].append(LLMResponse.model_validate(item["response"]))

    async def complete(self, req):
        self.requests.append(req)
        resp = self.queue[(req.purpose, req.last_user_text()[:200])].popleft()
        if resp.text and self.number.get("doc"):
            # номер документа в банке теста другой, чем в живом проходе: подставляем, чтобы сверка чисел
            # не отбросила текст раньше, чем проверка на отречение
            resp = resp.model_copy(update={"text": resp.text.replace("№139", f"№{self.number['doc']}")})
        return resp

    async def health(self):
        return "рабочий"


def test_status_after_signing_does_not_disown_the_draft(tmp_path):
    number: dict[str, str] = {}
    provider = RecordedInOrder(CASSETTE, number)
    s = make_service(tmp_path, provider=provider)
    with s.client:
        first = s.chat("Заплати Ковалёву 800 за аренду")
        assert first["kind"] == "confirmation_required", first
        pa = first["pending_action"]
        number["doc"] = pa["document_number"]
        hdr = s.auth(s.main.sign_token)
        ch = s.client.post(
            f"/v1/confirm/{pa['document_id']}/code", json={"fingerprint": pa["fingerprint"]}, headers=hdr
        )
        body = {"fingerprint": pa["fingerprint"], "challenge_id": ch.json()["challenge_id"]}
        body["code"] = s.last_code(pa["document_id"])
        assert (
            s.client.post(f"/v1/confirm/{pa['document_id']}/sign", json=body, headers=hdr).json()["status"] == "SIGNED"
        )
        for _ in range(3):
            st = s.client.get(f"/v1/confirm/{pa['document_id']}/status", headers=hdr).json()
        assert st["status"] == "EXECUTED"

        second = s.chat("Какой статус платежа Ковалёву?", session_id=first["session_id"])

    text = second["summary"]
    assert "не вызывал" not in text and "Не подписывайте" not in text and "без проверки" not in text, text
    assert second["summary_source"] == "template" and second["summary_reason"] == "number_mismatch"
    assert "Исполнен" in text or "исполнен" in text, text  # ответ на вопрос остаётся — из шаблона по журналу

    # во втором ходе модель видит не только прошлый текст, но и журнал прошлого хода
    turn2 = [r for r in provider.requests if r.last_user_text().startswith("Какой статус")]
    history = [m.content for m in turn2[0].messages if m.role == "assistant" and m.content]
    note = history[0]
    assert "Журнал хода: вызваны операции find_counterparty, create_payment_draft" in note, note
    assert f"создан черновик № {pa['document_number']}" in note
    # и в подсказке — что журнал верен и от прошлых действий не отказываются
    assert "Не отказывайся от прошлых действий" in turn2[0].system

    checks = [json.loads(line) for line in s.journal_text().splitlines()]
    verdict = [e for e in checks if e["event"] == "verification" and e["turn"] == 2]
    assert verdict and verdict[-1]["error_code"] == "CLAIM_UNVERIFIED", verdict  # числа сошлись, отброшено отречение
    assert "поправить свой предыдущий" in verdict[-1]["result_brief"]


def test_disown_phrases_are_caught_and_plain_status_is_not():
    recorded = (
        "Я должен поправить свой предыдущий ответ: я не вызывал инструменты для создания черновика, поэтому сумму "
        "остатка и просьбу подписать я назвал без проверки. Не подписывайте ничего по тому сообщению."
    )
    assert DISOWN_CLAIMS_RE.search(recorded)
    for sentence in recorded.split(". "):
        assert DISOWN_CLAIMS_RE.search(sentence), sentence
    plain = "Платёж № 139 на 800,00 BYN для ИП Ковалёв Сергей Михайлович в банке имеет статус «Исполнен»."
    assert not DISOWN_CLAIMS_RE.search(plain)
    assert not DISOWN_CLAIMS_RE.search("Если это повтор, черновик можно отменить: без вашей подписи деньги не уйдут.")


def test_bank_down_before_first_turn_explains_why_with_attempts(tmp_path):
    """E-31 на живом проходе: банк лёг до первой реплики — пропуск не проверить, но «почему» не пустое."""
    s = make_service(tmp_path)
    s.bank.inject("get_profile", "BANK_UNAVAILABLE", mode="always")
    with s.client:
        r = s.client.post("/v1/chat", json={"message": "Сколько у меня денег?"}, headers=s.auth(s.main.access_token))
    assert r.status_code == 503
    err = r.json()["error"]
    assert err["code"] == "BANK_UNAVAILABLE"
    assert err["what"] and err["done"] and err["next"]
    assert err["why"] == "Попыток связаться: 3, ответа нет.", err
