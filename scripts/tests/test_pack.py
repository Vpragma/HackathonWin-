"""scripts/pack.py: в архиве для другого компьютера есть всё для запуска, нет ключей, данных, журналов и снимков."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from scripts import pack

FAKE_KEY = "sk-ant-" + "q7" * 20
needs_git = pytest.mark.skipif(not (pack.ROOT / ".git").exists(), reason="архив собирается из git")


def test_leaks_finds_env_and_keys(tmp_path):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(".env", "AGENT_CLAUDE_API_KEY=x")
        zf.writestr("apps/agent/config.py", f'KEY = "{FAKE_KEY}"')
        zf.writestr("data/demo/mockbank/bank.sqlite", "x")
        zf.writestr("apps/web/dist/index.html", "<html></html>")
    problems = pack.leaks(archive)
    assert any(p.startswith(".env:") for p in problems)
    assert any("config.py" in p for p in problems)
    assert any(p.startswith("data/") for p in problems)
    assert not any("index.html" in p for p in problems)
    assert all(FAKE_KEY not in p for p in problems)


@pytest.mark.parametrize(
    ("name", "raw"),
    [
        ("docs/notes.md", f"ключ {FAKE_KEY}".encode()),
        ("demo/photo.jpg", b"\xff\xd8\x00" + FAKE_KEY.encode() + b"\x00"),
        ("work/HUMAN.md", b"AGENT_GIGACHAT_AUTH_KEY=Zm9vYmFyYmF6cXV4\n"),
        ("deploy/site.txt", b"line\nset HW_TELEGRAM_TOKEN=12345678901234\r\n"),
        ("START.md", b"HW_PASSWORD_ADMIN=correct-horse\n"),
    ],
)
def test_secrets_are_found_everywhere_and_never_shown(name, raw):
    """Ключ ищется и в картинках; вписанное значение настройки — тоже находка. В сообщении значения нет."""
    found = pack.secrets_in(name, raw)
    assert len(found) == 1 and found[0].startswith(f"{name}:")
    for value in (FAKE_KEY, "Zm9vYmFyYmF6cXV4", "12345678901234", "correct-horse"):
        assert value not in found[0]


@pytest.mark.parametrize(
    ("name", "raw"),
    [
        (".env.sample", b"AGENT_CLAUDE_API_KEY=\nHW_TELEGRAM_TOKEN=\n"),
        ("scripts/check.py", b'KEY = re.compile(r"sk-ant-[A-Za-z0-9_\\-]{16,}")'),
        ("docs/18-tz-day.md", "AGENT_GIGACHAT_AUTH_KEY=<ключ>\n".encode()),
        ("apps/agent/tests/test_x.py", b'load_settings(AGENT_CLAUDE_API_KEY="sk-test-not-real")'),
    ],
)
def test_samples_and_search_patterns_are_not_secrets(name, raw):
    assert pack.secrets_in(name, raw) == []


def test_forbidden_and_heavy_names():
    bad = """.env a/.env .env.prod data/x apps/web/node_modules/a.js .venv/x logs/a x/.cache/y apps/a/__pycache__/m.pyc
             data.sqlite x/bank.db logs.log .claude/settings.local.json"""
    for name in bad.split():
        assert pack.forbidden(name), name
    for name in ".env.sample apps/common/data.py docs/data.md demo/replay/x.jsonl apps/web/dist/index.html".split():
        assert not pack.forbidden(name), name
    assert pack.heavy("work/design-v4/r1/a.png") and pack.heavy("evals/reports/latest.json")
    assert not pack.heavy("work/STATUS.md") and not pack.heavy("evals/run.py") and not pack.heavy("demo/invoices/a.pdf")


def test_unpack_stays_inside_the_folder(tmp_path):
    archive = tmp_path / "slip.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../outside.txt", "x")
    with pytest.raises(ValueError, match="выходит из папки"):
        pack.unpack(archive, tmp_path / "in")
    assert not (tmp_path / "outside.txt").exists()


def test_composition_names_what_is_missing_and_what_is_extra(tmp_path):
    (tmp_path / "start.bat").write_bytes(b"@echo off\n")
    (tmp_path / "apps").mkdir()
    (tmp_path / "apps" / "x.py").write_text('ROOT = "D:/HackathonWin/apps"\n', encoding="utf-8")
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "a.txt").write_text("x", encoding="utf-8")
    problems = pack.composition(tmp_path, web=True)
    assert "нет scripts/setup.py" in problems and "нет собранного интерфейса apps/web/dist" in problems
    assert "лишнее: logs/a.txt" in problems
    assert any(p.startswith("start.bat:") for p in problems)
    assert any(p.startswith("apps/x.py: вписан путь этого компьютера") for p in problems)


@needs_git
@pytest.mark.timeout(180)
def test_archive_has_all_to_run_and_nothing_extra(tmp_path, capsys):
    """Настоящий архив с последнего коммита: распаковка, состав, секреты, «всё ли есть для установки»."""
    out = tmp_path / "release.zip"
    assert pack.main(["--no-web", "--out", str(out)]) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1] == "PACK=OK"
    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
        run = zf.read("RUN.txt")
    assert {"start.bat", "scripts/dev.py", "scripts/serve.py", "requirements.txt", ".env.sample"} <= names
    assert not any(pack.forbidden(n) or pack.heavy(n) for n in names)
    assert b"py scripts\\setup.py" in run and b"\r\n" in run
    assert pack.leaks(out) == []
    clean = tmp_path / "clean"
    clean.mkdir()
    assert pack.verify(out, web=False, tests=False, where=clean), capsys.readouterr().out
    shown = capsys.readouterr().out
    assert "[ OK ] состав" in shown and "[ OK ] секреты" in shown and "[FAIL]" not in shown
    assert "[ OK ] запуск из этой папки — банки, реестры, помощник и интерфейс отвечают" in shown
    assert list(clean.iterdir()) == [], "распакованная папка убрана за собой"


@needs_git
def test_pack_has_code_and_built_web_without_secrets(tmp_path, capsys):
    if not (pack.ROOT / "apps" / "web" / "dist" / "index.html").is_file():
        pytest.skip("интерфейс ещё не собран")
    out = tmp_path / "release.zip"
    assert pack.main(["--no-build", "--out", str(out)]) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1] == "PACK=OK"
    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert {"start.bat", "scripts/dev.py", "scripts/serve.py", "requirements.txt", "apps/web/dist/index.html"} <= names
    assert not any(pack.forbidden(n) for n in names)
    assert pack.leaks(out) == []


@needs_git
@pytest.mark.slow
@pytest.mark.timeout(1800)
def test_core_tests_pass_from_the_unpacked_folder(tmp_path, capsys):
    """Переезд по-настоящему: архив распакован в чистую папку, тесты ядра идут оттуда на общем .venv."""
    out = tmp_path / "release.zip"
    assert pack.main(["--no-web", "--out", str(out)]) == 0
    assert pack.verify(out, web=False), capsys.readouterr().out
    assert "[ OK ] тесты ядра из распакованной папки" in capsys.readouterr().out


@needs_git
@pytest.mark.timeout(180)
def test_archive_that_does_not_start_is_refused(tmp_path, capsys):
    """Проверка распаковкой ловит и то, чего не видно по списку файлов: сервис не поднимается."""
    out = tmp_path / "release.zip"
    assert pack.main(["--no-web", "--out", str(out)]) == 0
    broken = tmp_path / "broken.zip"
    with zipfile.ZipFile(out) as src, zipfile.ZipFile(broken, "w") as dst:
        for info in src.infolist():
            text = src.read(info)
            dst.writestr(info, b"raise SystemExit('broken')\n" if info.filename == "apps/registry/app.py" else text)
    capsys.readouterr()
    assert not pack.verify(broken, web=False, tests=False)
    assert "[FAIL] запуск из этой папки" in capsys.readouterr().out


def test_verify_reports_a_broken_archive(tmp_path, capsys):
    path = Path(tmp_path / "broken.zip")
    path.write_bytes(b"not a zip")
    assert pack.main(["--verify", str(path)]) == 1
    assert capsys.readouterr().out.strip().endswith("PACK=FAIL")
