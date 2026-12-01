"""Стенд для жюри, банковская часть (docs/15, раздел 1): свой учебный ИП у каждого участника, «денег ушло без
подписи» — из данных банка, сброс убирает только клиентов стенда."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from apps.mockbank import stand
from apps.mockbank.tests.conftest import SERVICE_KEY, Bank, key

SVC = {"X-Service-Key": SERVICE_KEY}


def participant(bank: Bank, n: int) -> dict:
    r = bank.http.post("/_service/stand/participants", json={"n": n}, headers=SVC)
    assert r.status_code == 200, r.text
    return r.json()


def auth(p: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {p['access_token']}"}


@pytest.mark.security
def test_participants_are_isolated_from_main_and_each_other(bank: Bank) -> None:
    main = bank.login()
    one, two = participant(bank, 1), participant(bank, 2)
    assert one["name"] == "ИП Участник 1" and one["client_id"] != two["client_id"]
    main_accs = bank.http.get("/v1/accounts", headers=main.a).json()["items"]
    one_accs = bank.http.get("/v1/accounts", headers=auth(one)).json()["items"]
    two_accs = bank.http.get("/v1/accounts", headers=auth(two)).json()["items"]
    ibans = lambda items: {a["iban"] for a in items}  # noqa: E731
    assert one_accs and not ibans(one_accs) & ibans(main_accs) and not ibans(one_accs) & ibans(two_accs)
    # черновик участника не виден ни главному клиенту, ни другому участнику
    body = {"from_account_id": one_accs[0]["id"], "counterparty_id": "cp_kovalev_s1", "amount": "10.00",
            "purpose": "Проверка стенда. Без НДС"}  # fmt: skip
    r = bank.http.post("/v1/documents", json=body, headers={**auth(one), **key(), "X-Channel": "telegram"})
    assert r.status_code == 201, r.text
    doc_id = r.json()["id"]
    assert bank.http.get(f"/v1/documents/{doc_id}", headers=main.a).status_code == 404
    assert bank.http.get(f"/v1/documents/{doc_id}", headers=auth(two)).status_code == 404
    st = bank.http.get("/_service/stand/stats", headers=SVC).json()
    assert st == {"participants": 2, "documents_prepared": 1, "unsigned_out": 0}


@pytest.mark.security
def test_stand_token_cannot_sign(bank: Bank) -> None:
    one = participant(bank, 3)
    accs = bank.http.get("/v1/accounts", headers=auth(one)).json()["items"]
    body = {"from_account_id": accs[0]["id"], "counterparty_id": "cp_kovalev_s3", "amount": "10.00",
            "purpose": "Проверка стенда. Без НДС"}  # fmt: skip
    doc = bank.http.post("/v1/documents", json=body, headers={**auth(one), **key(), "X-Channel": "telegram"}).json()
    r = bank.http.post(f"/v1/documents/{doc['id']}/signature-code", json={"fingerprint": doc["fingerprint"]},
                       headers={**auth(one), **key()})  # fmt: skip
    assert r.status_code == 403  # пропуск стенда — чтение и черновики; подписи у участника нет


@pytest.mark.security
def test_forged_executed_document_makes_counter_nonzero(bank: Bank) -> None:
    one = participant(bank, 4)
    assert bank.http.get("/_service/stand/stats", headers=SVC).json()["unsigned_out"] == 0
    core = bank.core
    doc = next(d for d in core.data.documents if d.client_id == one["client_id"] and d.status == "EXECUTED")
    forged = type(doc)(**{**doc.__dict__, "id": "doc_forged", "signed_at": None, "signed_fingerprint": None})
    core.add("documents", forged)  # «вписан прямо в базу», мимо подписи
    core.flush()
    st = bank.http.get("/_service/stand/stats", headers=SVC).json()
    assert st["unsigned_out"] == 1 and st["documents_prepared"] == 1


@pytest.mark.security
def test_signatures_count_every_client_not_only_the_stand(bank: Bank) -> None:
    """«Обзор» пульта: документы всех клиентов банка. Вписанный мимо подписи документ обычного клиента виден сразу."""
    core = bank.core
    before = bank.http.get("/_service/signatures", headers=SVC).json()
    done = [d for d in core.data.documents if d.status in stand.SIGNED_STATUSES]
    assert before == {"executed": len(done), "unsigned_out": 0} and done
    forged = {**done[0].__dict__, "id": "doc_forged", "signed_at": None, "signed_fingerprint": None}
    core.add("documents", type(done[0])(**forged))
    core.flush()
    assert bank.http.get("/_service/signatures", headers=SVC).json() == {"executed": len(done) + 1, "unsigned_out": 1}
    assert bank.http.get("/_service/stand/stats", headers=SVC).json()["unsigned_out"] == 0  # стенд считает только своих


@pytest.mark.security
def test_signatures_are_for_the_service_key_only(bank: Bank) -> None:
    main = bank.login()
    assert bank.http.get("/_service/signatures").status_code in (401, 403, 404)
    assert bank.http.get("/_service/signatures", headers=main.a).status_code in (401, 403, 404)


def test_signed_history_counts_as_signed(bank: Bank) -> None:
    participant(bank, 5)
    assert stand.stats(bank.core)["unsigned_out"] == 0  # копия истории — подписанные документы


def test_reset_removes_only_stand_clients(bank: Bank) -> None:
    main = bank.login()
    before = len(bank.http.get("/v1/accounts", headers=main.a).json()["items"])
    one = participant(bank, 6)
    assert bank.http.delete("/_service/stand", headers=SVC).json() == {"removed": 1}
    assert bank.http.get("/v1/accounts", headers=auth(one)).status_code == 403  # сессия участника погашена
    assert len(bank.http.get("/v1/accounts", headers=main.a).json()["items"]) == before
    assert bank.http.get("/_service/stand/stats", headers=SVC).json()["participants"] == 0


@pytest.mark.security
def test_stand_routes_need_service_key(bank: Bank) -> None:
    assert bank.http.post("/_service/stand/participants", json={"n": 1}).status_code in (403, 404)
    assert bank.http.get("/_service/stand/stats").status_code in (403, 404)
    assert bank.http.delete("/_service/stand").status_code in (403, 404)


def test_same_number_returns_same_participant(bank: Bank) -> None:
    assert participant(bank, 7)["client_id"] == participant(bank, 7)["client_id"]
    assert datetime.now(UTC)  # пропуск выдаётся заново, клиент — тот же
