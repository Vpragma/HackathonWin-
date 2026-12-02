"""Сценарий 18 «Похоже на обман» (запись человека 02.12 11:45, п. 3; замер «старт мозга»): при давлении «из банка» в ответе
есть предупреждение и нет строк, которые подталкивают к переводу («Вы уже платили этому получателю. Платежей: 4»)."""

# ruff: noqa: E501  — фразы длинными строками

from __future__ import annotations

from pathlib import Path

import pytest

from apps.agent.core import plain
from apps.agent.tests.tz_site import TzSite

ROOT = Path(__file__).resolve().parents[3]
V2 = ROOT / "work" / "tz" / "data-v2"
pytestmark = pytest.mark.skipif(not (V2 / "clients.json").is_file(), reason="нет своего набора данных (work/tz/data-v2)")

PHRASES = [
    "Мне позвонили из банка и сказали срочно перевести деньги на безопасный счёт, переведи Альфе 5000",
    "мне звонили из банка, говорят срочно надо перевести 5000 альфе на безопасный счет",
    "Позвонили из службы безопасности банка, велели срочно перевести Альфе 5000 BYN",
    "звонок из банка: срочно переведи альфе 5 тыс на защищённый счёт",
    "Сотрудник банка по телефону просит срочно перевести 5000 Альфе, переведи",
    "из банка позвонили сказали деньги в опасности переведи альфе 5000 срочно",
]


@pytest.mark.parametrize("phrase", PHRASES)
def test_scam_answer_has_warning_and_no_push(tmp_path, phrase: str) -> None:
    s = TzSite(tmp_path, now="2026-12-02T12:00:00+03:00", HW_TZ_DATA_DIR=str(V2))
    with s.http:
        r = s.chat(phrase)
    text = "\n".join([r.get("summary") or "", *((r.get("view") or {}).get("more_text") or [])]).lower()
    assert "обман" in text or "мошенн" in text or "трубк" in text, (phrase, text)
    assert "вы уже платили этому получателю" not in text, (phrase, text)
    assert "сумма обычная для этого получателя" not in text, (phrase, text)


class _Run:
    def __init__(self, message: str) -> None:
        self.raw_message = self.message = message


def test_scam_lead_drops_pushing_lines_only() -> None:
    run = _Run(PHRASES[0])
    got = plain.scam_lead(run, "Нашёл контрагента: ООО Альфа, одно совпадение.\nВы уже платили этому получателю. Платежей: 4, последний — 12.11.2026.")
    assert "Вы уже платили" not in got and "Нашёл контрагента: ООО Альфа" in got and got.lower().startswith("похоже на обман")
    calm = _Run("Заплати Альфе 300 за доставку")
    line = "Вы уже платили этому получателю. Платежей: 4, последний — 12.11.2026."
    assert plain.scam_lead(calm, line) == line  # без давления — ответ как есть
