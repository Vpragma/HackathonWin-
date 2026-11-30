"""Имитация реестров: записи по УНП из исходных данных банка, цвет «светофора», отказ на неверный УНП."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank.seed import generate
from apps.registry.app import RECORDS, create_app, level_of, records_for

NOW = "2026-11-25T10:00:00+03:00"
TODAY = date(2026, 11, 25)


def unp_of(cp_id: str) -> str:
    return next(cp.unp for cp in generate(TODAY).counterparties if cp.id == cp_id)


@pytest.fixture
def api() -> TestClient:
    return TestClient(create_app(load_settings(), FixedClock(NOW)))


def test_health_names_the_registries(api: TestClient) -> None:
    body = api.get("/health").json()
    assert body["status"] == "ok" and body["registries"] == ["egr", "high_risk", "bankruptcy", "enforcement"]


@pytest.mark.parametrize(
    ("cp_id", "level", "finding"),
    [
        ("cp_promsnab", "yellow", "high_risk"),
        ("cp_savitsky_o", "red", "excluded"),
        ("cp_steklodekor", "yellow", "enforcement"),
        ("cp_kovalev", "green", "active"),
        ("cp_belmebeltorg", "green", "active"),
    ],
)
def test_known_counterparties(api: TestClient, cp_id: str, level: str, finding: str) -> None:
    body = api.get("/v1/check", params={"unp": unp_of(cp_id)}).json()
    assert body["level"] == level and finding in {r["finding"] for r in body["records"]}
    assert all(r["registry"] in ("egr", "high_risk", "bankruptcy", "enforcement") for r in body["records"])
    assert all(date.fromisoformat(r["as_of"]) <= TODAY for r in body["records"])  # сведения не из будущего
    assert body["checked_at"].startswith("2026-11-25")


def test_unknown_unp_has_no_records_and_bad_unp_is_refused(api: TestClient) -> None:
    body = api.get("/v1/check", params={"unp": "999999999"}).json()
    assert body["records"] == [] and body["level"] == "green"
    for bad in ("12345", "99100001a", "", "9910000160"):
        assert api.get("/v1/check", params={"unp": bad}).status_code == 422, bad


def test_service_can_be_down(api: TestClient) -> None:
    api.app.state.down = True
    assert api.get("/v1/check", params={"unp": unp_of("cp_kovalev")}).status_code == 503


def test_every_record_points_to_a_real_seed_counterparty() -> None:
    ids = {cp.id for variant in (None, "b") for cp in generate(TODAY, variant=variant).counterparties}
    assert set(RECORDS) <= ids  # получатели клиентов обоих учебных банков
    assert level_of(records_for(unp_of("cp_promsnab"), TODAY)) == "yellow"
    assert all(cp.unp.startswith("99") for cp in generate(TODAY).counterparties if cp.unp)  # все УНП вымышлены
