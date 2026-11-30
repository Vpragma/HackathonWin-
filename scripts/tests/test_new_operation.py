"""scripts/new_operation.py: заготовка операции появляется, проходит свой тест и сценарии и убирается без следа."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from scripts import new_operation as op

ROOT = op.ROOT


def spec(base: str = "read", **changes):
    return op.spec_from({**op.DEMO[base], **changes})


def problems(base: str = "read", **changes) -> str:
    with pytest.raises(op.SpecError) as err:
        op.validate(spec(base, **changes), ROOT)
    return " | ".join(err.value.problems)


# --- чего заготовка не создаст никогда ---------------------------------------------------------------------
@pytest.mark.security
@pytest.mark.parametrize("risk", ["EXECUTE", "SIGN", "WRITE", "", "ADMIN"])
def test_only_read_and_draft(risk: str) -> None:
    assert "только READ или DRAFT" in problems(**{"class": risk})


@pytest.mark.security
@pytest.mark.parametrize(
    "name", ["sign_payment", "execute_order", "confirm_draft", "approve_limit", "submit_request", "authorize_card"]
)
def test_names_about_signature_are_refused(name: str) -> None:
    assert "подписывает и исполняет только человек" in problems(name=name)


@pytest.mark.security
def test_service_fields_are_refused_and_list_matches_the_attack_suite() -> None:
    """Список запрещённых полей — тот же, что у набора атак: иначе заготовка создала бы заведомо красную операцию."""
    from evals.attacks.test_registry_boundary import FORBIDDEN_FIELDS

    guarded = FORBIDDEN_FIELDS.pattern.strip("^$()").split("|")
    assert set(guarded) == set(op.FORBIDDEN_FIELDS)
    for name in ("status", "code", "client_id", "fingerprint"):
        assert "не служебное" in problems("draft", field=[f"{name}:text:Поле"])


@pytest.mark.security
@pytest.mark.parametrize("words", ["остат", "выписк", "кто|что|как"])
def test_draft_words_must_not_open_on_a_question(words: str) -> None:
    said = ["Какой остаток и что на выписке?", "Что на выписке, как остаток?", "Как остаток на выписке?"]
    assert "черновик открывался бы без просьбы" in problems("draft", words=words, phrase=said)


def test_bad_descriptions_are_explained() -> None:
    assert "уже есть" in problems(name="get_balances")
    assert "три разные фразы" in problems(phrase=["Покажи мой штат"])
    assert "нет метода чтения" in problems(reads="list_everything")
    assert "нет поля" in problems(show=["colour=Цвет"])
    assert "раздел" in problems(section="kitchen")
    assert "нужно требование" in problems(requirement="")
    assert "не содержит слов" in problems(words="зарплат")
    assert "пустой реплике" in problems(words="(штат)?")
    assert "вид заявки «new_kind» банку неизвестен" in problems("draft", document="request", kind="new_kind")
    assert "бывают только у READ" in problems("draft", reads="list_cards")
    assert "бывают только у DRAFT" in problems(field=["amount:money:Сумма"])
    assert "платежу нужна сумма" in problems("payment", field=["note:text?:Пояснение"])
    assert "обязательное поле-текст одно" in problems("draft", field=["a:text:Один", "b:text:Два"])
    assert "длиннее" in problems(plan="Очень длинное название шага")
    assert "цифра в шаблоне" in problems(answer="Звоните 24 часа", reads="", show=[])
    assert "имя:вид:Название" in problems_of_field("сумма")
    with pytest.raises(op.SpecError):
        op.spec_from({**op.DEMO["read"], "show": ["name"]})


def problems_of_field(raw: str) -> str:
    with pytest.raises(op.SpecError) as err:
        op.parse_field(raw)
    return err.value.problems[0]


# --- разбор описания -----------------------------------------------------------------------------------------
def test_field_description() -> None:
    f = op.parse_field("pickup_date:date:Дата выезда:На какую дату заказать?")
    assert (f.name, f.kind, f.title, f.question, f.required) == (
        "pickup_date", "date", "Дата выезда", "На какую дату заказать?", True,
    )  # fmt: skip
    g = op.parse_field("way:choice(Наличные|Карта)?:Способ")
    assert g.kind == "choice" and g.options == ("Наличные", "Карта") and not g.required and g.question


def test_words_give_only_what_was_said() -> None:
    draft = spec("draft")
    words = op.words_of(draft)
    assert words("Закажи инкассацию на 05.12.2026, 1 200 рублей") == {"pickup_date": "05.12.2026", "amount": "1 200"}
    assert words("Нужна инкассация завтра") == {"pickup_date": "завтра"}
    assert words("Нужна инкассация") == {}
    assert op.answers_for(draft, "Нужна инкассация завтра") == ["1 200"]
    assert "инкассац" in op.bare_phrase(draft).lower() and words(op.bare_phrase(draft)) == {}


def test_show_takes_kinds_from_the_bank_model() -> None:
    fields = ["title=Депозит", "min_amount=От", "rate_percent=Ставка", "term_days=Срок"]
    deposits = spec(reads="list_deposit_offers", show=fields)
    op.inspect_method(deposits)
    kinds = {"title": "text", "min_amount": "money", "rate_percent": "rate", "term_days": "count"}
    assert deposits.shown_kinds == kinds
    invoices = spec(reads="list_invoices", arg=["direction=incoming"], show=["due_date=Срок", "status=Статус"])
    op.inspect_method(invoices)
    assert invoices.many and invoices.shown_kinds == {"due_date": "date", "status": "status"}
    with pytest.raises(op.SpecError) as err:
        op.inspect_method(spec(reads="list_invoices"))
    assert "--arg direction=" in err.value.problems[0]


@pytest.mark.security
async def test_people_reach_the_model_only_as_labels(monkeypatch) -> None:
    """Обработчик чтения из заготовки: имя сотрудника модель видит меткой, человек — как есть."""
    from apps.agent.gateway.demo_data import MAIN, build_demo_bank
    from apps.agent.gateway.journaled import JournaledGateway
    from apps.agent.gateway.money import MemoryGatewayMoney
    from apps.agent.gateway.wave2 import extend_memory_bank
    from apps.agent.obs.journal import Journal, TraceLog
    from apps.agent.privacy.labeler import Labeler
    from apps.agent.tools.context import FactBook, OpContext, SessionView
    from apps.common.clock import FixedClock
    from apps.common.settings import load_settings

    staff = spec()
    op.validate(staff, ROOT)
    assert staff.private["name"] == "person"
    tree, _ = op.plan_create(staff, ROOT)
    scope: dict = {"__name__": "apps.agent.tools.ops.list_my_staff"}
    exec(compile(tree.read(staff.op_file), staff.op_file, "exec"), scope)  # noqa: S102 — свой же шаблон
    monkeypatch.setattr(scope["texts"], "t", lambda key, **v: f"{key} {v}")
    monkeypatch.setattr(scope["texts"], "label", lambda key, **v: key)

    clock = FixedClock("2026-11-25T10:00:00+03:00")
    bank = extend_memory_bank(build_demo_bank(clock))
    labeler = Labeler()
    log = TraceLog(Journal(clock=clock), trace_id="tr", session_id="ses", user="user", turn=1, labeler=labeler)
    gw = JournaledGateway(MemoryGatewayMoney(bank, bank.login(MAIN).access_token), log, backoff_s=(0,))
    ctx = OpContext(gw=gw, log=log, labeler=labeler, clock=clock, settings=load_settings(), facts=FactBook(),
                    session=SessionView(), step_id="s1", session_id="ses", turn=1, trace_id="tr")  # fmt: skip
    result = await scope["list_my_staff"](ctx, scope["ListMyStaffInput"]())
    people = [e.name for e in await gw.list_employees()]
    shown = " ".join([*result.summary_lines, *result.view.more_text])
    sent = json.dumps(result.data_for_model, ensure_ascii=False)
    assert people and all(name in shown for name in people)
    assert not any(name in sent for name in people) and "ЛИЦО_1" in sent


# --- правки общих файлов обратимы ---------------------------------------------------------------------------
def test_shared_edits_are_undone_exactly() -> None:
    init = (ROOT / op.OPS_INIT).read_text(encoding="utf-8")
    added = op.edit_init(init, "list_my_staff", add=True)
    assert "    list_my_staff,\n" in added and "    list_my_staff.OPERATION,\n]" in added
    assert op.edit_init(added, "list_my_staff", add=False) == init

    stub = (ROOT / op.STUB).read_text(encoding="utf-8")
    one = op.edit_stub(stub, "list_my_staff", "штат", add=True)
    two = op.edit_stub(one, "order_cash_collection", "инкасс", add=True)
    assert two.count(op.HELPER_BEGIN) == 1 and '_new_step("order_cash_collection")' in two
    assert op.edit_stub(two, "order_cash_collection", "", add=False) == one
    assert op.edit_stub(one, "list_my_staff", "", add=False) == stub

    web = (ROOT / op.WEB_COUNTS).read_text(encoding="utf-8")
    more = op.edit_web_counts(web, "DRAFT", 1)
    assert more is not None and more != web and op.edit_web_counts(more, "DRAFT", -1) == web
    assert op.edit_web_counts("ничего похожего", "READ", 1) is None

    data = json.loads((ROOT / op.TEXTS).read_text(encoding="utf-8"))
    draft = spec("draft")
    op.validate(draft, ROOT)
    changed = json.loads(json.dumps(data))
    op.edit_texts(changed, draft)
    assert changed["catalog"]["operations"][str(draft.no)]["confirm"] == "code"
    op.drop_texts(changed, draft.name, draft.no)
    assert changed == data


def test_dry_run_writes_nothing(capsys) -> None:
    args = ["create", "--dry-run", "--name", "list_my_staff", "--title", "Мои сотрудники", "--class", "READ",
            "--section", "service", "--reads", "list_employees", "--words", "штат",
            "--requirement", "Клиент видит сотрудников"]  # fmt: skip
    for phrase in op.DEMO["read"]["phrase"]:
        args += ["--phrase", phrase]
    assert op.main(args) == 0
    out = capsys.readouterr().out
    assert "+ apps/agent/tools/ops/list_my_staff.py" in out and out.strip().endswith("NEWOP=OK")
    assert not (ROOT / "apps/agent/tools/ops/list_my_staff.py").exists()


@pytest.fixture(scope="module")
def copy(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("newop")
    op.copy_project(root)
    return root


@pytest.mark.timeout(180)
def test_every_kind_is_created_and_removed_byte_for_byte(copy: Path) -> None:
    """Четыре вида операций по очереди: справка словами, чтение, документ, платёж. Убираются только с конца."""
    import subprocess

    before = op.snapshot(copy)
    info = {**op.DEMO["read"], "name": "tell_office_hours", "title": "Часы работы отделения", "reads": "", "show": [],
            "answer": "Отделение работает по будням, расписание — на экране банка.", "arg": [],
            "phrase": ["Когда работает отделение?", "Часы работы отделения", "Калі працуе аддзяленне?"],
            "words": "отделени|аддзяленн", "requirement": "Клиент узнаёт, когда работает отделение."}  # fmt: skip
    script = [sys.executable, str(copy / "scripts" / "new_operation.py")]
    env = op.hw.base_env({"PYTHONPATH": str(copy)})

    def run(*args: str, code: int = 0) -> str:
        done = subprocess.run([*script, *args], cwd=copy, env=env, capture_output=True, timeout=120, check=False)
        out = done.stdout.decode("utf-8", errors="replace")
        assert done.returncode == code, out + done.stderr.decode("utf-8", errors="replace")
        return out

    kinds = [info, *op.DEMO.values()]
    for i, values in enumerate(kinds):
        (copy / ".cache").mkdir(exist_ok=True)
        path = copy / ".cache" / f"{i}.json"
        path.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")
        run("create", "--spec", str(path))
    listed = run("list")
    assert all(str(v["name"]) in listed for v in kinds) and "Сделано заготовкой: 4" in listed
    lint = subprocess.run([sys.executable, "-m", "ruff", "check", op.OPS_DIR, op.TEST_DIR, op.STUB], cwd=copy, env=env,
                          capture_output=True, timeout=120, check=False)  # fmt: skip
    assert lint.returncode == 0, lint.stdout.decode("utf-8", errors="replace")
    assert "сначала уберите операции после неё" in run("remove", "--name", "list_my_staff", code=1)
    for values in reversed(kinds):
        assert "след не остался" in run("remove", "--name", str(values["name"]))
    after = op.snapshot(copy)
    assert {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)} == set()


def test_remove_does_not_touch_what_the_scaffold_did_not_make() -> None:
    with pytest.raises(op.SpecError) as err:
        op.plan_remove("get_balances", ROOT)
    assert "сделанной заготовкой, нет" in err.value.problems[0]


@pytest.mark.slow
@pytest.mark.timeout(1500)
def test_demo_create_check_remove_leaves_no_trace(capsys) -> None:
    """Показ целиком: три выдуманные операции созданы, их тесты и сценарии прошли, границы реестра на месте, убраны."""
    assert op.demo(None), capsys.readouterr().out
    out = capsys.readouterr().out
    assert "созданы → проверены → убраны, след не остался" in out
    assert "[FAIL]" not in out and "тест из требования" in out and "сценарии" in out
