"""docs/18-tz-day.md — инструкция для человека, который не программист. Она не расходится с тем, что есть в проекте:
команды запускаются, файлы на месте, настройки существуют, примеры описаний проходят проверку заготовки.
"""

from __future__ import annotations

import ast
import re
import shlex
from pathlib import Path

import pytest
import yaml

from apps.common.settings import Settings
from scripts import new_bank_adapter, new_operation, pack, setup

ROOT = new_operation.ROOT
GUIDE = ROOT / "docs" / "18-tz-day.md"
TEXT = GUIDE.read_text(encoding="utf-8")
BLOCKS = re.findall(r"```(\w+)\n(.*?)```", TEXT, re.DOTALL)
YAML_BLOCKS = [yaml.safe_load(body) for lang, body in BLOCKS if lang == "yaml"]
# Команды: целые строки в блоках PowerShell и всё, что набрано в обратных кавычках.
LINES = [s.strip() for lang, body in BLOCKS if lang == "powershell" for s in body.splitlines()]
LINES += re.findall(r"`([^`\n]+)`", TEXT)
SCRIPT_RX = re.compile(r"(?:py|\.venv\\Scripts\\python\.exe) scripts\\(\w+)\.py ?(.*)$")
COMMANDS = sorted({(m.group(1), m.group(2).strip()) for s in LINES if (m := SCRIPT_RX.match(s))})


def section(number: int) -> str:
    found = re.search(rf"^## {number}\. .*?(?=^## |\Z)", TEXT, re.MULTILINE | re.DOTALL)
    assert found, f"нет раздела {number}"
    return found.group(0)


def test_sections_are_where_the_code_points() -> None:
    """Заготовка переходника, архив и тесты моделей ссылаются на разделы по номеру."""
    for number, title in ((2, "Добавить операцию"), (3, "Подключить их API"), (4, "Сменить модель"),
                          (5, "Чем проверить"), (6, "Запуск на другом компьютере"), (7, "Сайт на сервере"),
                          (8, "Вопросы организаторам")):  # fmt: skip
        assert section(number).startswith(f"## {number}. {title}")
    for where in ("scripts/new_bank_adapter.py", "scripts/pack.py", "scripts/new_operation.py"):
        assert "docs/18-tz-day.md" in (ROOT / where).read_text(encoding="utf-8")


@pytest.mark.parametrize(("script", "args"), COMMANDS)
def test_command_exists_and_its_options_too(script: str, args: str) -> None:
    assert (ROOT / "scripts" / f"{script}.py").is_file(), script
    filled = [re.sub(r"^<.*>$", "x_y", a) for a in shlex.split(args.replace("\\", "/"))]
    if script == "new_operation":
        given = new_operation.parser().parse_args(filled)
        if getattr(given, "spec", None) and "ready_ops" in str(given.spec):
            assert (ROOT / given.spec).is_file(), given.spec
    elif script == "new_bank_adapter":
        new_bank_adapter.parser().parse_args(filled)
    else:
        source = (ROOT / "scripts" / f"{script}.py").read_text(encoding="utf-8")
        for option in (a for a in filled if a.startswith("--")):
            assert f'"{option}"' in source, f"{script}.py {option}"


def test_commands_cover_the_whole_task() -> None:
    said = {f"{script} {args.split(' ')[0]}".strip() for script, args in COMMANDS}
    assert {"new_operation create", "new_operation check", "new_operation remove", "new_operation list",
            "new_operation demo", "new_bank_adapter show", "new_bank_adapter create", "new_bank_adapter check",
            "new_bank_adapter demo", "pack --check", "setup", "setup --no-node", "check", "release_check",
            "reset_demo", "opmap", "dev --check"} <= said  # fmt: skip


@pytest.mark.parametrize("values", YAML_BLOCKS, ids=lambda v: str(v.get("name")))
def test_example_in_the_guide_is_accepted(values: dict) -> None:
    from apps.agent.tools.registry import build_registry

    spec = new_operation.spec_from(values)
    if build_registry().get(spec.name) is not None:
        pytest.skip("пример из инструкции уже создан")
    new_operation.validate(spec, ROOT)
    tree, notes = new_operation.plan_create(spec, ROOT)
    ast.parse(tree.read(spec.op_file))
    assert notes == []


def test_examples_show_both_classes() -> None:
    assert sorted(v["class"] for v in YAML_BLOCKS) == ["DRAFT", "READ"]


def test_every_ready_operation_is_in_the_guide_with_a_working_phrase() -> None:
    table = dict(re.findall(r"\| `(\w+)\.yaml` \| «([^»]+)» \|", section(2)))
    ready = new_operation.ready_specs()
    assert set(table) == set(ready)
    for stem, phrase in table.items():
        assert re.search(str(ready[stem]["words"]), new_operation.spoken(phrase)), (stem, phrase)
    for stem, confirm in re.findall(r"\| `(\w+)\.yaml` \| «[^»]+» \| (\S+) \|", section(2)):
        spec = new_operation.spec_from(ready[stem])
        expected = "чтение" if spec.risk == "READ" else "кнопкой" if spec.document == "request" else "кодом"
        assert confirm == expected, stem


def test_settings_in_the_guide_exist() -> None:
    known = {str(f.validation_alias) for f in Settings.model_fields.values()}
    sample = (ROOT / ".env.sample").read_text(encoding="utf-8")
    for name in sorted(set(re.findall(r"\bAGENT_[A-Z_]+", TEXT))):
        assert name in known, name
    for name in ("AGENT_LLM_PROVIDER", "AGENT_OPENAI_COMPAT_URL", "AGENT_OPENAI_COMPAT_MODEL",
                 "AGENT_OPENAI_COMPAT_KEY", "AGENT_GIGACHAT_AUTH_KEY", "AGENT_GIGACHAT_SCOPE",
                 "AGENT_GIGACHAT_CA_BUNDLE"):  # fmt: skip
        assert name in TEXT and name in sample, name
    from apps.agent.gateway.tests import sample_bank

    source = Path(sample_bank.__file__).read_text(encoding="utf-8")
    for name in sorted(set(re.findall(r"\bHW_ADAPTER_[A-Z_]+", TEXT))):
        assert f'"{name}"' in source, name


def test_model_section_is_honest() -> None:
    models = section(4)
    assert "Живого прогона GigaChat и локальной модели **не было" in models
    for word in ("вход", "вызов операции", "ответ", "ошибки", "тайм-аут", "превышение"):
        assert word in models, word


def test_files_named_in_the_guide_exist() -> None:
    """Пути в обратных кавычках — настоящие; те, что появятся в день ТЗ, перечислены здесь."""
    future = {"work/tz/api.yaml", "work/my_op.yaml", "apps/agent/gateway/bank_tz.py"}
    for raw in re.findall(r"`([^`\n]+)`", TEXT):
        path = raw.replace("\\", "/")
        if not re.fullmatch(r"(?:apps|docs|scripts|work|evals|texts)/[\w./-]+", path) or path in future:
            continue
        assert (ROOT / path).exists(), raw


def test_moving_section_matches_setup_and_pack() -> None:
    moving = section(6)
    assert f"Python {setup.MIN_PYTHON[0]}.{setup.MIN_PYTHON[1]}" in moving
    assert str(setup.MIN_NODE) in moving and "Add python.exe to PATH" in moving
    assert "docs/18-tz-day.md, раздел 6" in Path(pack.__file__).read_text(encoding="utf-8")
    for step in ("SETUP=OK", "start.bat", "--replay", "PACK=OK", "DEV=OK", "http://localhost:5173"):
        assert step in moving, step


def test_site_section_is_one_phrase_with_a_link() -> None:
    body = section(7).split("\n", 1)[1].strip()
    assert "work/STATUS.md" in body and body.count(".") <= 2 and len(body) < 300


def test_no_secrets_and_no_foreign_terms() -> None:
    assert pack.secrets_in("docs/18-tz-day.md", GUIDE.read_bytes()) == []
    import check

    banned = check.terms_regex(check.banned_terms()[0])
    assert not banned.findall(TEXT)
    for path in sorted((ROOT / "scripts" / "ready_ops").glob("*.yaml")):
        assert not banned.findall(path.read_text(encoding="utf-8")), path.name
