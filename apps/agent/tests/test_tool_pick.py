"""Отбор операций чтения под реплику (пункт 8.6): основные чтения всегда есть, названные — добавляются, неясная
реплика и продолжение разговора — все операции. Сама польза меряется прогоном корпуса «до и после»."""

from __future__ import annotations

from apps.agent.core.tool_pick import ALWAYS, pick_read_ops
from apps.agent.tools.registry import build_registry
from apps.common.operations import RiskClass

READ = {op.name for op in build_registry().enabled() if op.risk is RiskClass.READ}


def test_core_reads_always_present_and_named_added() -> None:
    picked = pick_read_ops("какой курс доллара сегодня в банке", READ, follow_up=False)
    assert ALWAYS <= picked and "get_fx_rates" in picked
    assert len(picked) < len(READ) // 2


def test_unclear_or_follow_up_gets_everything() -> None:
    assert pick_read_ops("а долларов?", READ, follow_up=False) == READ  # коротко — неясно
    assert pick_read_ops("какой курс доллара сегодня в банке", READ, follow_up=True) == READ
    assert pick_read_ops("сделай мне что-нибудь полезное пожалуйста", READ, follow_up=False) == READ


def test_every_picked_name_is_a_real_read_operation() -> None:
    from apps.agent.core.tool_pick import GROUPS

    for _rx, ops in GROUPS:
        assert ops <= READ, ops - READ
    assert ALWAYS <= READ


def test_paper_order_is_offered_by_its_words() -> None:
    for message in (
        "заплати ковалёву сто рублей и распечатай платёжку",
        "нужна плацёжка на паперы для бухгалтера",
        "дай платёжку в pdf по ковалёву",
    ):
        assert "get_payment_order_pdf" in pick_read_ops(message, READ, follow_up=False), message
    assert "get_payment_order_pdf" not in pick_read_ops("какой курс доллара сегодня в банке", READ, follow_up=False)
