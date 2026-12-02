"""Управление банком через помощника (запись 02.12 07:40, Б; work/tz/ASSISTANT-MAP.md): «открыть раздел» — одна фраза
и действие интерфейса `view.link_url`; помощник ничего не меняет, документов не создаёт."""

# ruff: noqa: E501

from __future__ import annotations

import pytest

from apps.agent.tests.tz_site import TzSite
from apps.common.settings import ROOT

CASES = [
    ("Скинь реквизиты счёта", "/tz/requisites/BY", "Реквизиты счёта …"),
    ("поделись реквизитами", "/tz/requisites/BY", "Поделиться"),
    ("Выписка за ноябрь", "/tz/statement/BY", "за 01.11.2026–30.11.2026"),
    ("Покажи выписку за месяц", "/tz/statement/BY", "Выписка по счёту"),
    ("Скрой счёт 0020", "/tz/accounts", "«Сохранить»"),
    ("Какой счёт у меня любимый?", "/tz/accounts", "настройке счетов"),
    ("Покажи профиль организации", "/tz/profile", "Профиль организации"),
    ("Что ты сегодня сделал?", "/tz/actions", "журнале действий"),
    ("Реквизиты банка", "/tz/bank", "Реквизиты банка"),
    ("До скольки принимают платежи?", "/tz/bank-day", "круглосуточно"),
    ("Как защищены мои данные?", "/tz/privacy", "что уходит в ИИ"),
    ("Какие платежи отклонены?", "/tz/documents?tab=rejected", "«Отказанные»"),
    ("Скачай платёж 20095193 в ISO 20022", "/tz/documents/20095193", "ISO 20022"),
    ("Удали черновик 20095193", "/tz/documents/20095193", "такого запроса в API нет"),
]


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    made = TzSite(tmp_path_factory.mktemp("open"), now="2026-12-02T10:00:00+03:00", HW_TZ_DATA_DIR=str(ROOT / "work" / "tz" / "data-v2"))
    with made.http:
        yield made


def docs(site: TzSite) -> int:
    return sum(len(d) for d in site.bank.documents.values())


@pytest.mark.parametrize(("said", "link", "words"), CASES)
def test_open_section(site, said, link, words):
    before = docs(site)
    r = site.chat(said)
    text = (r["summary"] or "").replace(" ", " ").replace("\xa0", " ")
    assert r["kind"] == "answer" and {s["operation"] for s in r["steps"]} == {"tz_open"}, (said, r["steps"], text)
    assert (r.get("view") or {}).get("link_url", "").startswith(link), r.get("view")
    assert words in text, text
    assert docs(site) == before and not r["pending_action"]  # ничего не создано и не изменено
