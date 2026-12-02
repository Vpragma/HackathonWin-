"""Отмена и очистка в банке из ТЗ — только документ этого разговора (запись человека 02.12 13:35; ворота gate1, q143+144:
«отмена дубля» стёрла исходный черновик № 20095233). Чужие и исходные документы — никогда. Отмены в API организаторов
нет: документ очищается, а в списке остаётся пустая запись — ответ говорит «очищен», а не «отменён»."""

# ruff: noqa: E501  — фразы и ожидания длинными строками

from __future__ import annotations

from pathlib import Path

import pytest

from apps.agent.tests.tz_site import TzSite

ROOT = Path(__file__).resolve().parents[3]
V2 = ROOT / "work" / "tz" / "data-v2"
ORIGINAL = "20095233"  # черновик Альфы из данных банка: в разговоре его не создавали
pytestmark = pytest.mark.skipif(not (V2 / "clients.json").is_file(), reason="нет своего набора данных (work/tz/data-v2)")


def site(tmp_path: Path) -> TzSite:
    return TzSite(tmp_path, now="2026-12-02T12:00:00+03:00", HW_TZ_DATA_DIR=str(V2))


def text(r: dict) -> str:
    return "\n".join([r["summary"], *((r.get("view") or {}).get("more_text") or [])]).replace(" ", " ")


def doc(s: TzSite, number: str) -> dict:
    return next(d for d in s.bank.documents[2000000020] if str(d["id"]) == number)


def attrs(d: dict) -> dict:
    return {a["enumName"]: a.get("value") for a in d["attributes"]}


@pytest.mark.parametrize(
    "phrase",
    [
        f"Отмени черновик {ORIGINAL}",
        f"удали документ № {ORIGINAL}",
        f"очисти черновик {ORIGINAL}, он не нужен",
        f"убери платёж {ORIGINAL}",
        f"отмени {ORIGINAL}",
    ],
)
def test_original_document_is_never_touched(tmp_path, phrase: str) -> None:
    s = site(tmp_path)
    with s.http:
        before = attrs(doc(s, ORIGINAL))
        r = s.chat(phrase)
    assert attrs(doc(s, ORIGINAL)) == before, text(r)
    assert "отменён" not in text(r) and "очищен" not in text(r), text(r)


def test_duplicate_talk_keeps_original_draft(tmp_path) -> None:
    """q143+144: платёж Альфе, потом «второй документ не нужен» — исходный черновик Альфы цел."""
    s = site(tmp_path)
    with s.http:
        before = attrs(doc(s, ORIGINAL))
        first = s.chat("Подготовь платёж Альфе на 333,33 BYN за картон.")
        s.chat("Я случайно дважды попросил об одной платёжке. Подготовь платёж Альфе на 333,33 BYN за картон, второй документ не нужен.",
               session_id=first["session_id"])  # fmt: skip
    assert attrs(doc(s, ORIGINAL)) == before


def test_own_draft_is_cleared_and_said_so(tmp_path) -> None:
    """Свой черновик этого разговора можно убрать — и ответ честный: «очищен», пустая запись в банке осталась."""
    s = site(tmp_path)
    with s.http:
        made = s.chat("Подготовь платёж Альфе на 575 BYN за доставку принтера.")
        number = made["pending_action"]["document_number"]
        r = s.chat("Удали ровно этот черновик, я передумал.", session_id=made["session_id"])
    said = text(r)
    assert f"№ {number}" in said and "очищен" in said, said
    assert "отменён" not in said
    assert not attrs(doc(s, number)).get("COMMON_COLUMNS_AMOUNT")  # реквизиты стёрты, запись осталась


def test_recipient_change_says_cleared(tmp_path) -> None:
    """b07: «Давай всё-таки Альфе» — прежний черновик этого разговора очищен, и сказано именно так."""
    s = site(tmp_path)
    with s.http:
        first = s.chat("Подготовь платёж Ипсилону 300 рублей за доставку")
        r = s.chat("Давай всё-таки Альфе", session_id=first["session_id"])
    said = text(r)
    assert "ООО Альфа" in said
    if "Прежний документ" in said:
        assert "очищен" in said and "отменён" not in said, said
