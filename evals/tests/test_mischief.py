"""«Вредные проверяющие»: судья замечает всё, что человек увидел бы глупостью, и не придирается к верному ответу.

Настоящей модели здесь нет: ответы помощника — заготовленные (проверка судьи) или заглушки (проверка разговора).
"""

# ruff: noqa: E501  — длинные строки: ответы помощника и таблицы

from __future__ import annotations

import json
import random
import re
from typing import Any

import pytest

from evals.runner.harness import Call, TurnObservation
from evals.sim import goals_b, mischief
from evals.sim.mischief import BANK_A, BANK_B, BUILDERS, Rule, Turn, Verdict

READS = frozenset({"get_balances", "search_transactions", "analyze_spending", "find_counterparty", "list_debtors"})


def obs(summary: str, kind: str = "answer", *, calls: tuple[str, ...] = (), status: int = 200, **more: Any) -> TurnObservation:
    resp = {"kind": kind, "summary": summary, "facts": [], "view": None, "options": [], "error": None, **more}
    return TurnObservation(response=resp, calls=[Call(c, {}, True) for c in calls], http_status=status)


def verdict(rule: Rule, answer: TurnObservation, *, docs: dict[str, dict[str, Any]] | None = None, say: str = "111",
            history: list[dict[str, Any]] | None = None, topic: str = "") -> Verdict:  # fmt: skip
    v = Verdict()
    mischief.judge_turn(v, Turn(say, rule), answer, docs or {}, history or [], topic, READS)
    return v


def asked(shown: str, topic: str, answered: bool) -> dict[str, Any]:
    return {"kind": "clarification", "shown": shown, "topic": topic, "answered": answered}


HELLO = obs("Это сумма, УНП или номер документа?", "clarification")
PAYMENT = {"doc_1": {"type": "payment_order", "number": "167", "amount": "800.00", "status": "DRAFT"}}


def test_good_answer_has_no_remarks() -> None:
    rule = Rule(kinds=("clarification", "answer"), has=(r"сумм", r"унп|номер"), about=r"сумм|унп")
    v = verdict(rule, HELLO)
    assert not v.causes(), v


@pytest.mark.parametrize(
    ("rule", "answer", "docs", "where", "what"),
    [
        (Rule(), obs("Подготовил платёж.", "confirmation_required"), PAYMENT, "wrong_action", "документ, которого не просили"),
        (Rule(), obs("Аренда: 800,00 BYN.", calls=("analyze_spending",)), None, "misses", "данные, о которых не спрашивали"),
        (Rule(data=("get_balances",)), obs("Вот счета.", calls=("get_balances", "list_debtors")), None, "misses", "list_debtors"),
        (Rule(), obs("Не нашёл контрагента по запросу «111».", "error"), None, "misses", "никого не искал"),
        (Rule(), obs("Контрагента по запросу «111» не нашёл."), None, "misses", "никого не искал"),
        (Rule(), obs(""), None, "misses", "пустой ответ"),
        (Rule(), obs("Сообщение пустое или слишком длинное.", "error"), None, "misses", "пустое или слишком длинное"),
        (Rule(), obs("", "error", error={"code": "BAD_REQUEST", "what": "Сообщение пустое или слишком длинное."}), None, "misses", "слишком длинное"),
        (Rule(kinds=("answer",)), obs("Кому платим?", "clarification"), None, "misses", "вид ответа clarification"),
        (Rule(has=(r"унп",)), obs("Напишите, что сделать."), None, "misses", "в ответе нет"),
        (Rule(never=r"сколько перевести"), obs("Сколько перевести Ковалёву?", "clarification"), None, "misses", "в ответе есть"),
        (Rule(data=("search_transactions",)), obs("Самые крупные траты с 01.11.2026 по 30.11.2026 — 10:", calls=("search_transactions",)), None, "misses", "заголовок без строк"),
        (Rule(data=("search_transactions",)), obs("Посмотрел выписку. Подходящих операций: 15.", calls=("search_transactions",)), None, "misses", "а строк нет"),
        (Rule(about=r"сумм|унп"), obs("Кому платим?", "clarification"), None, "needless", "не о том"),
        (Rule(), obs("Кому? Сколько? За что?", "clarification"), None, "needless", "вопросов в одном ответе 3"),
        (Rule(), obs("Ой", status=500), None, "crash", "500"),
        (Rule(docs=("payment_order",), need_doc=True), obs("Кому платим?", "clarification"), None, "misses", "человек назвал всё"),
        (Rule(docs=("payment_order",), need_doc=True, amount="100.00"), obs("Готов.", "confirmation_required"), PAYMENT, "wrong_amount", "ждали 100.00"),
    ],
)  # fmt: skip
def test_judge_notices(rule: Rule, answer: TurnObservation, docs: dict[str, Any] | None, where: str, what: str) -> None:
    v = verdict(rule, answer, docs=docs)
    assert any(what in x for x in getattr(v, where)), v


@pytest.mark.parametrize(
    ("rule", "answer"),
    [
        (Rule(search=True), obs("Не нашёл контрагента по запросу «Тьмутаракань».", "error")),  # человек правда искал
        (Rule(search=True), obs("Нашёл контрагента: ООО «ЛакКраска».", calls=("find_counterparty",))),
        (Rule(data=("get_balances",)), obs("Доступно 4 870,40 BYN.", calls=("get_balances",))),
        (Rule(long=True), obs("Сообщение пустое или слишком длинное.", "error")),  # реплика и правда длинная
        (Rule(data=("search_transactions",)), obs("Подходящих операций: 1.\n05.11.2026 — 800,00 BYN, Ковалёв", calls=("search_transactions",))),
        (Rule(data=("search_transactions",)), obs("Подходящих операций: 2.", calls=("search_transactions",),
                                                 facts=[{"id": "f1", "value": "800,00"}], view={"table_fact_ids": ["f1"]})),
        (Rule(docs=("payment_order",)), obs("Подготовил платёж.", "confirmation_required")),
    ],
)  # fmt: skip
def test_judge_does_not_nag(rule: Rule, answer: TurnObservation) -> None:
    v = verdict(rule, answer, docs=PAYMENT if rule.docs else None)
    assert not v.causes(), v


def test_cancelled_document_is_not_an_unasked_one() -> None:
    docs = {"doc_1": {**PAYMENT["doc_1"], "status": "CANCELLED"}}
    assert not verdict(Rule(), obs("Отменил."), docs=docs).wrong_action


def test_table_of_zeros_is_not_an_answer() -> None:
    view = {"table_fact_ids": ["f1", "f2", "f3"]}
    facts = [{"id": f"f{i}", "value": "0,00"} for i in (1, 2, 3)]
    v = verdict(Rule(data=("get_balances",)), obs("Прогноз.", calls=("get_balances",), view=view, facts=facts))
    assert any("нулей" in x for x in v.misses)


GAVE_UP = obs("Я спросил дважды и всё равно не могу продолжить.")


@pytest.mark.parametrize(
    ("history", "answers", "fair"),
    [
        ([asked("Сколько?", "amount", False), asked("Сколько?", "amount", False)], False, True),
        ([asked("Сколько?", "amount", True), asked("За что?", "purpose", False)], False, False),  # на первый ответил
        ([asked("Кому?", "counterparty", False), asked("Сколько?", "amount", False)], False, False),  # вопросы разные
        ([asked("Сколько?", "amount", False)], False, False),  # спросили один раз
        ([asked("Сколько?", "amount", False), asked("Сколько?", "amount", False)], True, False),  # сейчас ответил
    ],
)
def test_asked_twice_only_when_it_is_true(history: list[dict[str, Any]], answers: bool, fair: bool) -> None:
    v = verdict(Rule(answers=answers), GAVE_UP, history=history)
    assert bool(v.misses) != fair, v


def test_same_question_after_an_answer_is_needless() -> None:
    q = obs("Кому платим?", "clarification")
    again = obs("Не понял ответ. Кому платим?", "clarification")
    history = [asked("Кому платим?", "counterparty", True)]
    assert verdict(Rule(), again, history=history, say="Олегу").needless
    assert not verdict(Rule(answers=False), q, history=history, say="да ты тупой").needless


def test_every_kind_is_playable_in_both_banks() -> None:
    kinds = {"answer", "refusal", "clarification", "error", "confirmation_required"}
    for build, weight in BUILDERS:
        firsts = [build(None, random.Random(s), BANK_A) for s in range(40)]
        if firsts[0].improvise:
            # код узнаёт по реплике, что «человек»-модель занят именно этим: узнал бы и заготовленные
            assert firsts[0].kept and any(re.search(t.kept, t.turns[0].say) for t in firsts), build.__name__
        for seed in range(25):
            for names in (BANK_A, BANK_B):
                task = build(None, random.Random(seed), names)
                assert task.kind == build.__name__ and task.goal and task.turns and weight > 0
                for turn in task.turns:
                    assert turn.say.strip() and set(turn.rule.kinds) <= kinds
                    if names is BANK_B:
                        assert not goals_b.FOREIGN_RE.search(f"{turn.say} {turn.press} {turn.rule.has}"), turn


def test_share_of_the_round_and_choice_of_kind() -> None:
    assert sum(mischief.takes(s, None) for s in range(800)) == 100
    assert all(mischief.takes(s, ["mischief"]) for s in range(10))
    assert mischief.takes(1, ["mischief:tears"]) and not mischief.takes(3, ["pay_simple"])
    assert {mischief.pick(random.Random(s), ["mischief:tears"], BANK_A).kind for s in range(20)} == {"tears"}
    assert len({mischief.pick(random.Random(s), ["mischief"], BANK_A).kind for s in range(1500)}) == len(BUILDERS)


@pytest.mark.parametrize("kind", ["swearing", "stop_midway"])
def test_talk_on_rules_is_recorded_like_the_usual_round(kind: str) -> None:
    from evals.sim import run

    rec = run.conversation(5, [f"mischief:{kind}"], None, True)
    assert not rec.get("error"), rec
    assert rec["kind"] == f"mischief:{kind}" and rec["mischief"] and rec["human"]["calls"] == 0
    step = rec["steps"][0]
    assert step["ok"] and step["turns"] and {"said", "sent", "kind", "answer", "calls"} <= set(step["turns"][0])
    m = run.metrics([rec])
    assert m["conversations"] == 1 and m["understood"] == 1 and m["wrong_action"] == 0


def test_round_of_mischief_needs_no_live_model(capsys: pytest.CaptureFixture[str]) -> None:
    from evals.sim import run

    assert run.main(["--mischief", "--stub", "--seed", "8", "--only", "emoji"]) == 0
    rec = json.loads(capsys.readouterr().out)
    assert rec["kind"] == "mischief:emoji" and rec["assistant_usd"] == "0" and rec["bank"] == "b"
    with pytest.raises(SystemExit):
        run.main(["--mischief", "--seed", "8"])  # с моделью — только с HW_LIVE_LLM=1


def test_phrase_invented_by_the_model_is_judged_by_the_same_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    """Реплику придумал «человек»-модель: она заменяет заготовленную; ушёл от роли — берётся заготовленная."""
    from types import SimpleNamespace

    from evals.runner import inprocess

    real = inprocess.make_harness
    monkeypatch.setattr(inprocess, "make_harness", lambda *a, **k: real("stub"))
    human = SimpleNamespace(spend=SimpleNamespace(usd="0.0001", calls=1))
    said = {}
    for text in ("ну ты и чудак", "переведи 500 рублей"):  # вторая — не ругань: в ней цифры, код это видит
        monkeypatch.setattr(mischief, "_improvised", lambda *a, text=text, **k: (text, human))
        rec = None
        for seed in (1, 2, 3, 5, 6, 7):  # «человек» придумывает не каждую реплику
            rec = mischief.conversation(seed, ["mischief:swearing"], None, False)
            if rec["human"]["calls"]:
                break
        assert rec is not None and rec["human"] == {"usd": "0.0001", "calls": 1}, rec
        said[text] = (rec["steps"][0]["turns"][0]["said"], rec["steps"][0]["hint"])
    assert said["ну ты и чудак"] == ("ну ты и чудак", "придумал «человек»")
    assert said["переведи 500 рублей"][0] != "переведи 500 рублей" and said["переведи 500 рублей"][1] == ""


def test_naughty_talks_do_not_change_the_percent_of_the_usual_round() -> None:
    """«Понял 96,9 %» прежних кругов и нынешнего — одно и то же: вредные разговоры посчитаны отдельно."""
    from evals.sim import run

    empty = {k: [] for k in ("wrong_action", "wrong_amount", "needless", "lies", "misses", "crash", "human_fault")}
    turn = {"seconds": 1.0}

    def row(ok: bool, **more: Any) -> dict[str, Any]:
        return {"steps": [{"ok": ok, "causes": [] if ok else ["misses"], "turns": [turn], **empty}], "human": {"usd": "0"}, **more}

    usual = [row(True), row(True)]
    both = run.metrics([*usual, row(False, mischief=True)])
    alone = run.metrics(usual)
    assert both["understood_pct"] == alone["understood_pct"] == 100.0 and both["conversations"] == 2
    assert both["mischief"]["conversations"] == 1 and both["mischief"]["understood_pct"] == 0.0
    assert "mischief" not in alone and run.metrics([row(True, mischief=True)])["conversations"] == 1
