"""scripts/pack.py: в архиве для сервера есть код и собранный интерфейс, нет ключей и данных."""

from __future__ import annotations

import zipfile

import pytest

from scripts import pack


def test_leaks_finds_env_and_keys(tmp_path):
    archive = tmp_path / "bad.zip"
    fake = "sk-ant-" + "q7" * 20
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(".env", "AGENT_CLAUDE_API_KEY=x")
        zf.writestr("apps/agent/config.py", f'KEY = "{fake}"')
        zf.writestr("data/demo/mockbank/bank.sqlite", "x")
        zf.writestr("apps/web/dist/index.html", "<html></html>")
    problems = pack.leaks(archive)
    assert any(p.startswith(".env:") for p in problems)
    assert any("config.py" in p for p in problems)
    assert any(p.startswith("data/") for p in problems)
    assert not any("index.html" in p for p in problems)
    assert all(fake not in p for p in problems)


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
