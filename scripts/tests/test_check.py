"""scripts/check.py: зоны, языковая проверка, поиск ключей, итоговая строка."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts import check

hwcommon = check.hw

EDITOR_FORMAT = """# комментарий
ban | ИНН | word-cs | УНП | —
brand | Приорбанк | word-ci | Учебный банк | —
ban | Федеральная налоговая служба | sub-ci | МНС | —
style | данный | word-ci | этот | канцелярит не ищем в коде
"""


def test_parse_editor_format_takes_ban_and_brand_only():
    terms = check.parse_banned_file(EDITOR_FORMAT)
    assert [(t.text, t.mode) for t in terms] == [
        ("ИНН", "word-cs"),  # lang-ok
        ("Приорбанк", "word-ci"),
        ("Федеральная налоговая служба", "sub-ci"),
    ]


def test_parse_fallback_format():
    terms = check.parse_banned_file("КПП → нет\n- упрощёнка — единый налог\n")  # lang-ok
    assert [(t.text, t.mode) for t in terms] == [("КПП", "word-cs"), ("упрощёнка", "word-ci")]  # lang-ok


def test_terms_regex_modes():
    rx = check.terms_regex(check.parse_banned_file(EDITOR_FORMAT))
    assert rx.search("УНП, а не ИНН: 123")  # lang-ok
    assert not rx.search("Инна Петрова")  # имя, а не аббревиатура
    assert not rx.search("ИННОВАЦИЯ")  # часть слова
    assert rx.search("клиент ПРИОРБАНКА?") is None  # целое слово: окончание мешает
    assert rx.search("в приорбанк")  # без учёта регистра
    assert rx.search("федеральная НАЛОГОВАЯ служба")


def _zone_for(path: Path, **kw) -> check.Zone:
    return check.Zone("test", "тест", lang=[hwcommon.rel(path)], **kw)


def test_lang_step_finds_term_and_respects_marker(tmp_path, capsys):
    app = tmp_path / "app"
    app.mkdir()
    (app / "prompt.py").write_text('TEXT = "Укажите ИНН"\n', encoding="utf-8")  # lang-ok
    (app / "filter.py").write_text('WORDS = ["ИНН"]  # lang-ok\n', encoding="utf-8")  # lang-ok
    tests_dir = app / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_lang.py").write_text('BAD = "ИНН"\n', encoding="utf-8")  # lang-ok
    checker = check.Checker(_zone_for(app), strict=False, e2e=False, verbose=False)
    checker.step_lang()
    res = checker.results[-1]
    assert res.status == "FAIL"
    assert "prompt.py:1" in res.output
    assert "filter.py" not in res.output  # строка помечена
    assert "test_lang.py" not in res.output  # тесты не проверяем

    (app / "prompt.py").write_text('TEXT = "Укажите УНП"\n', encoding="utf-8")
    checker = check.Checker(_zone_for(app), strict=False, e2e=False, verbose=False)
    checker.step_lang()
    assert checker.results[-1].status == "OK"


def test_encoding_step_catches_bom(tmp_path):
    (tmp_path / "ok.json").write_text("{}", encoding="utf-8")
    (tmp_path / "bom.json").write_bytes(b"\xef\xbb\xbf{}")
    checker = check.Checker(_zone_for(tmp_path), strict=False, e2e=False, verbose=False)
    checker.step_encoding()
    res = checker.results[-1]
    assert res.status == "FAIL"
    assert "bom.json" in res.output and "ok.json" not in res.output


def test_find_secrets_reports_place_not_value(tmp_path):
    fake = "sk-ant-" + "x1" * 20
    (tmp_path / "config.py").write_text(f'KEY = "{fake}"\n', encoding="utf-8")
    (tmp_path / ".env").write_text(f"AGENT_CLAUDE_API_KEY={fake}\n", encoding="utf-8")  # .env не читаем
    dist = tmp_path / "apps" / "web" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.js").write_text('const k = "AGENT_CLAUDE_API_KEY";', encoding="utf-8")
    count, problems = check.find_secrets(tmp_path)
    text = "\n".join(problems)
    assert "config.py:1" in text
    assert ".env" not in text.replace(".env.sample", "")
    assert "dist/index.js" in text
    assert fake not in text


def test_iter_files_skips_env_and_build_dirs(tmp_path):
    for rel in (".env", ".env.local", ".env.sample", "node_modules/x.js", "dist-mock/a.js", "src/a.ts"):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="utf-8")
    names = sorted(p.relative_to(tmp_path).as_posix() for p in check.iter_files(tmp_path))
    assert names == [".env.sample", "src/a.ts"]


def test_zones_and_aliases():
    assert check.merge_zones(["agent"]).name == "dev-agent"
    both = check.merge_zones(["dev-bank", "devops"])
    assert "apps/mockbank" in both.py and "scripts" in both.py and both.secrets
    with pytest.raises(KeyError):
        check.merge_zones(["nope"])


def test_last_line_is_check_status(capsys):
    assert check.main(["--zone", "nope"]) == 2
    assert capsys.readouterr().out.strip().splitlines()[-1] == "CHECK=FAIL"
    assert check.main(["--list"]) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1] == "CHECK=OK"


def test_summary_line():
    out = "....\n=== 12 passed, 1 skipped in 0.5s ===\n"
    assert check.summary_line(out) == "12 passed, 1 skipped in 0.5s"
    assert check.summary_line("ничего") == ""


def test_public_build_in_the_browser_is_a_part_of_the_full_check():
    """Круг живых проверяющих 30.11: кнопки под ответами не нажимал никто. Теперь нажимает полная проверка."""
    import json

    scripts = json.loads((check.ROOT / "apps/web/package.json").read_text(encoding="utf-8"))["scripts"]
    assert "--project=site-desktop" in scripts["test:site"] and "--project=site-mobile" in scripts["test:site"]
    full, role = check.zones()["all"], check.zones()["dev-web"]
    flags = {"strict": False, "verbose": False}
    assert check.Checker(full, e2e=False, **flags).web_scripts(scripts)[-1] == "test:site"
    assert "test:site" not in check.Checker(full, e2e=False, site=False, **flags).web_scripts(scripts)
    assert "test:site" not in check.Checker(role, e2e=False, **flags).web_scripts(scripts)
    everything = check.Checker(full, e2e=True, **flags).web_scripts(scripts)  # с --e2e он внутри test:e2e
    assert "test:e2e" in everything and "test:site" not in everything
    config = (check.ROOT / "apps/web/playwright.config.ts").read_text(encoding="utf-8")
    assert 'name: "site-desktop"' in config and 'name: "site-mobile"' in config


def test_steps_are_limited_by_a_hang_not_by_a_slow_computer(monkeypatch):
    """Весь apps/agent — один шаг: тайм-аут короче часа делает красной проверку, в которой не упал ни один тест."""
    limits = {}

    def fake_run(args, **kwargs):
        limits[" ".join(args[1:4])] = kwargs["timeout"]
        return check.hw.RunResult(0, "1 passed in 0.1s")

    monkeypatch.setattr(check.hw, "run_capture", fake_run)
    checker = check.Checker(check.zones()["all"], strict=False, e2e=False, verbose=False)
    monkeypatch.setattr(checker, "has_module", lambda name: True)
    monkeypatch.setattr(checker, "has_venv", True)
    checker.step_pytest()
    checker.step_security()
    checker.step_evals()
    assert "-m pytest apps/agent" in limits and any(x.endswith("run.py") for x in limits)
    assert min(limits.values()) >= 3600
