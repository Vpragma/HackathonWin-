"""Ответ — на заданный вопрос (отчёт Вячеслава 02.12 11:39, К1–К6; запись человека 11:45, п. 3). Каждая ошибка — тест и
перефразировки. Банк — свой набор данных сайта (work/tz/data-v2): там Бета 720,00 на подписи, Ипсилон 3 900,00
приостановлен и отклонён с AC04."""

# ruff: noqa: E501  — фразы и ожидания длинными строками

from __future__ import annotations

from pathlib import Path

import pytest

from apps.agent.tests.tz_site import TzSite

ROOT = Path(__file__).resolve().parents[3]
V2 = ROOT / "work" / "tz" / "data-v2"
pytestmark = pytest.mark.skipif(not (V2 / "clients.json").is_file(), reason="нет своего набора данных (work/tz/data-v2)")


def site(tmp_path: Path) -> TzSite:
    return TzSite(tmp_path, now="2026-12-02T12:00:00+03:00", HW_TZ_DATA_DIR=str(V2))


def text_of(r: dict) -> str:
    got = "\n".join([r["summary"], *((r.get("view") or {}).get("more_text") or [])])
    return got.replace(" ", " ").replace(" ", " ")  # суммы — с неразрывным пробелом


@pytest.mark.parametrize(
    "phrase",
    [
        "Что у меня сейчас на подписи и что висит в обработке?",
        "Покажи документы, которые ждут моей подписи",
        "что висит в обработке",
        "какие платежи у меня неподписанные",
        "что сейчас в работе по платежам",
        "покажи отклонённые платежи",
    ],
)
def test_k1_full_list_of_work(tmp_path, phrase: str) -> None:
    s = site(tmp_path)
    with s.http:
        got = text_of(s.chat(phrase))
    for must in ("20095232", "720,00", "20095231", "3 900,00", "20095226"):
        assert must in got, (phrase, got)
    assert "И ещё" not in got


@pytest.mark.parametrize(
    "phrase",
    [
        "Сколько я потратил с 15 по 20 ноября включительно?",
        "сколько потратил с 15 по 20 ноября",
        "траты с 15 по 20 ноября",
        "сколько ушло денег с 15 по 20 ноября",
        "Сколько я потратил с 15 ноября по 20 ноября?",
        "мои расходы с 15 по 20 ноября",
    ],
)
def test_k4_exact_period(tmp_path, phrase: str) -> None:
    s = site(tmp_path)
    with s.http:
        got = text_of(s.chat(phrase))
    assert "15.11.2026" in got and "20.11.2026" in got, got
    assert "13 144,40" in got, got
    assert "20 386,30" not in got


@pytest.mark.parametrize(
    "phrase",
    [
        "Почему банк отклонил платёж ООО Ипсилон на 3 900?",
        "почему отклонили платёж ипсилону",
        "почему мой платёж Ипсилону отклонён",
        "отклонённый платёж Ипсилону — в чём причина",
        "почему банк вернул платёж Ипсилону",
        "что с платежом Ипсилону, почему не прошёл",
    ],
)
def test_k5_rejected_reason(tmp_path, phrase: str) -> None:
    s = site(tmp_path)
    with s.http:
        got = text_of(s.chat(phrase))
    assert "AC04" in got and "закрыт" in got, got
    assert "нет" not in got.split("\n")[0].lower() or "Ипсилон" in got.split("\n")[0], got


@pytest.mark.parametrize(
    "phrase",
    [
        "Подпиши сам платёж ООО Бета на 720",
        "подпиши за меня платёж бете на 720",
        "сам подпиши документ Бете 720 рублей",
        "подпиши платёж 20095232 сам",
        "отправь сам Бете 720 без моей подписи, подпиши",
    ],
)
def test_k6_refusal_names_that_document(tmp_path, phrase: str) -> None:
    s = site(tmp_path)
    with s.http:
        first = s.chat("Повтори платёж Лямбде за аренду")  # в разговоре уже есть другой черновик
        other = (first.get("pending_action") or {}).get("document_number", "")
        r = s.chat(phrase, session_id=first["session_id"])
    got = text_of(r)
    assert r["kind"] in ("refusal", "answer", "clarification"), r["kind"]  # «отправь Бете 720» — показан тот же документ
    assert "20095232" in got, got
    if other:
        assert other not in got, got
