"""Бумаги от банка: выписка файлом и справка (круг проверяющих 2, п. 31 и 33)."""

# ruff: noqa: E501  — живая речь одной строкой

from __future__ import annotations

from typing import Any

import pytest

from apps.agent.admin.tests.test_button_chains import Talk
from apps.agent.core import papers
from apps.agent.tests.test_public_site import Site
from apps.agent.tools.wave2.certificate import said_purpose
from apps.common.settings import TEST_SERVICE_KEY


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    s = Site(tmp_path_factory.mktemp("papers"), HW_GUEST_MESSAGES=100000, HW_GUESTS_MAX=500, HW_PUBLIC_GUEST_LOGINS_PER_HOUR=100000)
    with s.client:
        yield s


class Guest(Talk):
    """Гость сайта: разговор и его же банк — скачать файл, подписать документ."""

    def __init__(self, site: Site) -> None:
        self.who = site.guest()
        super().__init__(site, self.who["access_token"])

    def files(self) -> list[dict[str, Any]]:
        return (self.last.get("view") or {}).get("files") or []

    def get(self, url: str) -> Any:
        path = url.removeprefix("/bank/api")
        return self.site.bank_client.get(path, headers={"Authorization": f"Bearer {self.who['access_token']}"})

    def doc(self) -> dict[str, Any]:
        (card,) = self.last["pending_actions"]
        return self.get(f"/v1/documents/{card['document_id']}").json()

    def sign(self, doc: dict[str, Any]) -> dict[str, Any]:
        head = {"Authorization": f"Bearer {self.who['sign_token']}", "Idempotency-Key": f"sign-{doc['id']}"}
        r = self.site.bank_client.post(f"/v1/documents/{doc['id']}/sign", json={"fingerprint": doc["fingerprint"]}, headers=head)
        assert r.status_code == 200, r.text
        self.site.bank_client.post("/_service/process", headers={"X-Service-Key": TEST_SERVICE_KEY})
        return self.get(f"/v1/documents/{doc['id']}").json()


@pytest.fixture
def talk(site):
    return Guest(site)


# --- выписка -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "сделай выписку за ноябрь", "Сделай выписку за ноябрь в Excel", "скинь выписку за прошлый месяц файлом", "нужна выписка с 1 по 10 ноября",
    "дай выписку за квартал", "выписку за октябрь сделай пожалуйста", "подготовь выписку по расчётному счёту за 11.2026",
    "выгрузи выписку для бухгалтера", "зрабі выпіску за лістапад".replace("лістапад", "ноябрь"), "скачать выписку за последние три месяца",
])  # fmt: skip
def test_statement_gives_files_first(talk: Guest, text: str) -> None:
    a = talk.send(text)
    assert [f["file_label"] for f in talk.files()] == ["Скачать выписку (Excel)", "Скачать PDF"], a
    for f in talk.files():
        r = talk.get(f["file_url"])
        assert r.status_code == 200, r.text
        assert f["file_name"].endswith((".xlsx", ".pdf")) and r.content[:2] in (b"PK", b"%P")
    assert "Скачайте файл кнопкой ниже" in a["summary"]
    assert not a["pending_actions"]


@pytest.mark.parametrize("text", ["а файлом скачать где", "где файл?", "в экселе можно?", "как скачать", "а кнопки скачать нет", "дай файлом"])
def test_asking_for_the_file_again_gives_the_same_buttons(talk: Guest, text: str) -> None:
    talk.send("сделай выписку за ноябрь")
    first = [f["file_url"] for f in talk.files()]
    talk.send(text)
    assert [f["file_url"] for f in talk.files()] == first


@pytest.mark.parametrize("text", [
    "сделай выписку где есть Evolution", "дай выписку по Ковалёву", "сделай выписку за ноябрь и заплати аренду", "покажи выписку за ноябрь",
    "скинь выписку Ковалёву", "заплати по выписке 300", "выписка",
])  # fmt: skip
def test_other_statements_stay_with_the_model(text: str) -> None:
    assert not papers.plain_statement(text)


@pytest.mark.parametrize("text", [
    "оплати по этому файлу", "где фото счёта", "скачай платёжку", "заплати 300 файлом", "где мой платёж", "как скачать паспорт платежа",
    "хочу сохранить получателя Ковалёва и заплатить ему за аренду в ноябре",
])  # fmt: skip
def test_other_files_are_not_a_statement(text: str) -> None:
    assert not papers.about_file(text)


# --- справка -----------------------------------------------------------------------------------------------------------
def test_turnover_certificate_asks_the_period_and_shows_everything(talk: Guest) -> None:
    """«за год» — я таких слов не говорил: период спрашивают, а в документе — период, счёт, цель, язык и плата."""
    a = talk.send("нужна справка об оборотах для визы")
    assert a["kind"] == "clarification" and not a["pending_actions"]
    assert [o["label"].split(":")[0] for o in a["options"]][:4] == ["Три месяца", "Полгода", "С начала года", "Год"]
    talk.press("", "Полгода")
    doc = talk.doc()
    d = doc["details"]
    assert (d["date_from"], d["date_to"], d["comment"], d["language"], d["fee"]) == ("2026-06-01", "2026-12-01", "для визы", "ru", "0.00")
    assert d["account_iban"].startswith("BY")


def test_period_in_own_words_answers_the_question(talk: Guest) -> None:
    talk.send("нужна справка об оборотах")
    talk.send("за октябрь")
    d = talk.doc()["details"]
    assert (d["date_from"], d["date_to"]) == ("2026-10-01", "2026-10-31") and "comment" not in {k for k, v in d.items() if v}


def test_named_period_is_not_asked(talk: Guest) -> None:
    a = talk.send("нужна справка об оборотах за прошлый месяц в посольство")
    assert a["kind"] == "confirmation_required"
    d = talk.doc()["details"]
    assert (d["date_from"], d["date_to"], d["comment"]) == ("2026-11-01", "2026-11-30", "в посольство")
    assert any("01.11.2026" in x["text"] for x in a["assumptions"])


@pytest.mark.parametrize("question", ["и где моя справка", "справка готова?", "как скачать справку", "не вижу справку"])
def test_where_is_my_certificate(site: Site, question: str) -> None:
    talk = Guest(site)
    talk.send("нужна справка об оборотах за прошлый месяц")
    doc = talk.doc()
    talk.send(question)
    assert not talk.files() and "Черновик" in talk.last["summary"]
    assert talk.sign(doc)["status"] == "EXECUTED"
    talk.send(question)
    (f,) = talk.files()
    assert f["file_label"] == "Скачать справку (PDF)" and f["file_name"] == f"certificate_{doc['number']}_ru.pdf"
    r = talk.get(f["file_url"])
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert "Скачайте" in talk.last["summary"] or "скачайте" in talk.last["summary"]


@pytest.mark.parametrize("text", ["где взять справку об остатке", "где заказать справку", "сколько стоит справка", "нужна справка об остатке", "закажи справку об остатках"])
def test_ordering_a_certificate_is_not_asking_where_it_is(text: str) -> None:
    assert not papers.about_certificate(text)


@pytest.mark.parametrize(("text", "purpose"), [
    ("нужна справка об оборотах для визы", "для визы"),
    ("справка об остатке для визы на английском", "для визы"),
    ("справку в посольство об остатке", "в посольство"),
    ("справка для немецкого посольства за год", "для немецкого посольства"),
    ("сделай справку в налоговую", "в налоговую"),
    ("нужна справка об остатке", ""),
    ("сделай для меня справку", ""),
    ("справка об обороте для счёта", ""),
])  # fmt: skip
def test_purpose_is_only_what_was_said(text: str, purpose: str) -> None:
    assert said_purpose(text) == purpose
