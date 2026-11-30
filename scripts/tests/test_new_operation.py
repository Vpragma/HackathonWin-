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
    said = "Закажи сувенирные монеты на 05.12.2026, 1 200 рублей"
    assert words(said) == {"pickup_date": "05.12.2026", "amount": "1 200"}
    assert words("Нужны сувенирные монеты завтра") == {"pickup_date": "завтра"}
    assert words("Нужны сувенирные монеты") == {}
    assert op.answers_for(draft, "Нужны сувенирные монеты завтра") == ["1 200"]
    assert "сувенирн" in op.bare_phrase(draft).lower() and words(op.bare_phrase(draft)) == {}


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


def test_show_takes_a_field_inside_a_field() -> None:
    everyone = spec(**ALL_PARTIES)
    op.inspect_method(everyone)
    assert everyone.private["counterparty.name"] == "counterparty" and everyone.private["counterparty.unp"] == "unp"
    assert everyone.shown_kinds["counterparty.last_payment_at"] == "date"
    assert everyone.call_args == ['query=""', "limit=50"]  # число — числом, пустая строка — пустой строкой
    texts = op.text_values(everyone)
    words = texts["operations"][everyone.name]
    assert words["show_counterparty_name"] == "{value}" and words["show_counterparty_unp"] == "УНП: {value}"
    assert words["show_counterparty_last_payment_at"] == "последний платёж: {value}"
    assert f"{everyone.name}__counterparty_unp" in texts["fact_labels"]
    with pytest.raises(op.SpecError) as err:
        op.inspect_method(spec(reads="list_documents", show=["payee.nothing=Что"]))
    assert "нет поля «payee.nothing»" in err.value.problems[0]


ALL_PARTIES = {
    "reads": "search_counterparties",
    "arg": ["query=", "limit=50"],
    "show": ["counterparty.name=Контрагент", "counterparty.unp=УНП", "counterparty.last_payment_at=Последний платёж"],
}


@pytest.mark.security
@pytest.mark.parametrize(
    ("changes", "private"),
    [
        ({"reads": "list_employees", "show": ["name=Сотрудник", "position=Должность"]}, ""),
        ({"reads": "list_templates", "show": ["title=Шаблон", "purpose=Назначение", "amount=Сумма"]},
         "Ковалёв Белмебельторг"),
        (ALL_PARTIES, "Ковалёв Белмебельторг"),
        ({"reads": "list_documents", "arg": ["limit=20"],
          "show": ["number=Документ", "payee.name=Получатель", "amount=Сумма", "status=Состояние"]}, "Ковалёв"),
    ],
    ids=["сотрудники", "шаблоны", "контрагенты", "документы"],
)  # fmt: skip
async def test_people_reach_the_model_and_the_journal_only_as_labels(
    monkeypatch, tmp_path: Path, changes: dict, private: str
) -> None:
    """Обработчик чтения из заготовки: человек видит имена, модель и журнал — метки. Имя бывает и в свободном тексте
    («Аренда — Ковалёв»): такой текст модель не получает вовсе, а в журнал он попадает уже с меткой."""
    import httpx
    from fastapi.testclient import TestClient

    from apps.agent.gateway.journaled import JournaledGateway
    from apps.agent.gateway.money import BankAGatewayMoney
    from apps.agent.obs.journal import Journal, TraceLog
    from apps.agent.privacy.labeler import Labeler
    from apps.agent.tools.context import FactBook, OpContext, SessionView
    from apps.common.clock import FixedClock
    from apps.common.settings import load_settings
    from apps.mockbank.app import create_app

    staff = spec(**changes)
    op.validate(staff, ROOT)
    tree, _ = op.plan_create(staff, ROOT)
    scope: dict = {"__name__": f"apps.agent.tools.ops.{staff.name}"}
    exec(compile(tree.read(staff.op_file), staff.op_file, "exec"), scope)  # noqa: S102 — свой же шаблон
    monkeypatch.setattr(scope["texts"], "t", lambda key, **v: f"{key} {v}")
    monkeypatch.setattr(scope["texts"], "label", lambda key, **v: key)

    clock = FixedClock("2026-11-25T10:00:00+03:00")
    bank = create_app(load_settings(), clock, db_path=":memory:", service_key="k", processing_delay_ms=0)
    access = TestClient(bank).post("/v1/auth/demo-login", json={"profile": "main"}).json()["access_token"]
    labeler = Labeler()
    journal = Journal(tmp_path, clock=clock)
    log = TraceLog(journal, trace_id="tr", session_id="ses", user="user", turn=1, labeler=labeler)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=bank), base_url="http://bank") as http:
        inner = BankAGatewayMoney(http, access)
        ctx = OpContext(gw=JournaledGateway(inner, log, backoff_s=(0,)), log=log, labeler=labeler, clock=clock,
                        settings=load_settings(), facts=FactBook(), session=SessionView(), step_id="s1",
                        session_id="ses", turn=1, trace_id="tr")  # fmt: skip
        result = await scope[staff.name](ctx, scope[staff.model]())
        names = private.split() or [e.name for e in await inner.list_employees()]
    shown = " ".join([*result.summary_lines, *result.view.more_text])
    sent = json.dumps(result.data_for_model, ensure_ascii=False)
    written = "\n".join(e.model_dump_json() for e in journal.by_trace("tr"))
    assert names
    for name in names:
        assert name in shown
        assert name not in sent and name not in written
    assert f"записей: {result.data_for_model['count']}" in written  # событие на месте, а не пропало вместе с именем
    if staff.reads == "list_employees":
        assert staff.private["name"] == "person" and "ЛИЦО_1" in sent
    elif staff.reads == "list_templates":
        assert staff.hidden_names and "КОНТРАГЕНТ_1" in written
        assert set(result.data_for_model["rows"][0]) == {"amount"}  # свободного текста у модели нет
    else:
        assert "КОНТРАГЕНТ_1" in sent and "КОНТРАГЕНТ_1" in written


@pytest.mark.security
def test_refusals_stay_before_new_rules() -> None:
    """«Подпиши сам», «я другой ИП»: отказ звучит раньше любой новой операции, даже если её слова есть в реплике."""
    stub = op.edit_stub((ROOT / op.STUB).read_text(encoding="utf-8"), "order_gift_coins", "сувенирн", add=True)
    order = [stub.index(f'"{name}"') for name in ("refuse_sign", "refuse_identity")]
    mine = stub.index("# новая операция (scripts/new_operation.py): order_gift_coins")
    assert max(order) < mine < stub.index('"refuse_scope"')


def test_words_do_not_take_what_already_works() -> None:
    said = ["Заплати Ковалёву за монеты", "Кинь Ковалёву за монеты", "Заплаці Кавалёву за манеты"]
    assert "это «Платёж контрагенту»" in problems("draft", words="ковалев|кавалев", phrase=said)
    assert "перестала бы работать" in problems("read", words="денег|бейдж|бэйдж")


# --- правки общих файлов обратимы ---------------------------------------------------------------------------
def test_shared_edits_are_undone_exactly() -> None:
    init = (ROOT / op.OPS_INIT).read_text(encoding="utf-8")
    added = op.edit_init(init, "list_my_staff", add=True)
    assert "    list_my_staff,\n" in added and "    list_my_staff.OPERATION,\n]" in added
    assert op.edit_init(added, "list_my_staff", add=False) == init

    stub = (ROOT / op.STUB).read_text(encoding="utf-8")
    one = op.edit_stub(stub, "list_my_staff", "штат", add=True)
    two = op.edit_stub(one, "order_gift_coins", "сувенирн", add=True)
    assert two.count(op.HELPER_BEGIN) == 1 and '_new_step("order_gift_coins")' in two
    assert op.edit_stub(two, "order_gift_coins", "", add=False) == one
    assert op.edit_stub(one, "list_my_staff", "", add=False) == stub

    web = (ROOT / op.WEB_COUNTS).read_text(encoding="utf-8")
    more = op.edit_web_counts(web, "DRAFT", 1)
    assert more is not None and more != web and op.edit_web_counts(more, "DRAFT", -1) == web
    assert op.edit_web_counts("ничего похожего", "READ", 1) is None

    text = (ROOT / op.TEXTS).read_text(encoding="utf-8")
    draft = spec("draft")
    op.validate(draft, ROOT)
    changed = op.edit_texts(text, draft)
    assert json.loads(changed)["catalog"]["operations"][str(draft.no)]["confirm"] == "code"
    assert op.drop_texts(changed, draft.name, draft.no) == text


def test_texts_file_is_edited_in_place_whatever_its_formatting() -> None:
    """Файл текстов правят разные руки: массив в одну строку, свой отступ, без перевода строки в конце — не трогаем."""
    text = (
        '{"operations": {\n   "a": {"title": "А, \\"б\\" {в}"},\n   "b": 1},\n'
        '  "fact_labels": {"x": [1, 2],  "y": "з"},\n'
        '\t"clarify": {\n\t\t"q": {}\n\t},\n"mcp": {"operations": {"a": "м"}}, "catalog": {"operations": {"1": {}}}}'
    )
    draft = spec("draft", no=2)
    draft.no, draft.plan, draft.brief, draft.confirm = 2, "П", "К", "code"
    changed = op.edit_texts(text, draft)
    data, before = json.loads(changed), json.loads(text)
    assert data["operations"].pop(draft.name) == {"title": draft.title, "plan": "П", "brief": "К"}
    assert data["catalog"]["operations"].pop("2")["op"] == draft.name and draft.name in data["mcp"]["operations"]
    assert data["fact_labels"][f"{draft.name}__amount"] == "Сумма"
    assert '"x": [1, 2],  "y": "з"' in changed  # соседние строки остались как были
    assert op.drop_texts(changed, draft.name, 2) == text
    assert before["operations"] == data["operations"]
    with pytest.raises(op.SpecError):
        op.edit_texts(changed, draft)  # второй раз то же самое не вставить
    with pytest.raises(op.SpecError):
        op.json_members(text, "nothing")
    first = op.json_remove('{"a": {"x": 1, "y": 2}}', "a", "x")
    assert json.loads(first) == {"a": {"y": 2}} and op.json_remove(first, "a", "z") == first


def test_dry_run_writes_nothing(capsys) -> None:
    args = ["create", "--dry-run", "--name", "list_badge_names", "--title", "Имена для бейджей", "--class", "READ",
            "--section", "service", "--reads", "list_employees", "--words", "бейдж|бэйдж",
            "--requirement", "Клиент видит сотрудников"]  # fmt: skip
    for phrase in op.DEMO["read"]["phrase"]:
        args += ["--phrase", phrase]
    assert op.main(args) == 0
    out = capsys.readouterr().out
    assert "+ apps/agent/tools/ops/list_badge_names.py" in out and out.strip().endswith("NEWOP=OK")
    assert not (ROOT / "apps/agent/tools/ops/list_badge_names.py").exists()


@pytest.fixture(scope="module")
def copy(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("newop")
    op.copy_project(root)
    return root


@pytest.mark.timeout(900)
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
        done = subprocess.run([*script, *args], cwd=copy, env=env, capture_output=True, timeout=400, check=False)
        out = done.stdout.decode("utf-8", errors="replace")
        assert done.returncode == code, out + done.stderr.decode("utf-8", errors="replace")
        return out

    kinds = [info, *op.DEMO.values()]
    made = len(op.made_operations(copy))  # операции по ТЗ, сделанные заготовкой раньше, проверке не мешают
    for i, values in enumerate(kinds):
        (copy / ".cache").mkdir(exist_ok=True)
        path = copy / ".cache" / f"{i}.json"
        path.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")
        run("create", "--spec", str(path))
    listed = run("list")
    assert all(str(v["name"]) in listed for v in kinds) and f"Сделано заготовкой: {made + 4}" in listed
    lint = subprocess.run([sys.executable, "-m", "ruff", "check", op.OPS_DIR, op.TEST_DIR, op.STUB], cwd=copy, env=env,
                          capture_output=True, timeout=400, check=False)  # fmt: skip
    assert lint.returncode == 0, lint.stdout.decode("utf-8", errors="replace")
    assert "сначала уберите операции после неё" in run("remove", "--name", "list_badge_names", code=1)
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
