"""Скрипт, который забирает разговоры гостей с сайта (scripts/pull_guest_talks.py): пароль, повторы, отказы, файлы."""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

from apps.agent.admin.tests.test_guests import guest
from apps.agent.tests.conftest import Service
from apps.common.settings import ROOT

SECRET = "Пароль-только-для-теста-71"  # noqa: S105 — выдуманный
NOW = datetime(2026, 12, 1, 10, 15)


def load():
    spec = importlib.util.spec_from_file_location("pull_guest_talks", ROOT / "scripts" / "pull_guest_talks.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["pull_guest_talks"] = module
    spec.loader.exec_module(module)
    return module


pull = load()


class Site(pull.Site):
    """Тот же сайт, но внутри теста. Пароль — как на настоящем сайте: вход без него не проходит."""

    def __init__(self, svc: Service, password: str = "", base: str = "https://bank.example") -> None:
        super().__init__(base)
        self.svc, self.password, self.calls = svc, password, []

    def call(self, method, path, body=None):
        self.calls.append((method, path))
        if self.password and path == "/staff":
            return 200, json.dumps({"items": [], "password": True})
        if self.password and path == "/login":
            if (body or {}).get("password") != self.password:
                return 401, ""
            body = {"staff_id": body["staff_id"]}
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        r = self.svc.client.request(method, f"/v1/admin{path}", json=body, headers=headers)
        return r.status_code, r.text


def lines(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def out(tmp_path):
    """Каталог выгрузок: до первой выгрузки его нет."""
    return tmp_path / "guests"


def files(out: Path) -> list[str]:
    return sorted(p.name for p in out.iterdir()) if out.exists() else []


@pytest.fixture
def talks(svc, monkeypatch):
    monkeypatch.delenv(pull.PASSWORD_ENV, raising=False)
    g = guest(svc, 12)
    first = svc.chat("Сколько у меня денег?", token=g.access_token)
    svc.clock.advance(seconds=5)
    svc.chat("Мои реквизиты", token=g.access_token, session_id=first["session_id"])
    svc.clock.advance(seconds=5)
    return svc, g, first


def test_takes_everything_once_and_then_only_the_new(talks, out):
    svc, g, first = talks
    path, rows = pull.pull(Site(svc), "st_analyst", out, now=NOW)
    assert path.name == "2026-12-01-1015.jsonl" and lines(path) == rows
    assert [r["said"] for r in rows] == ["Сколько у меня денег?", "Мои реквизиты"] and {r["site"] for r in rows} == {"bank.example"}
    assert pull.pull(Site(svc), "st_analyst", out, now=NOW) == (None, [])  # повторно не тянет и пустых файлов не плодит
    body = {"value": "bad", "comment": "не то показал"}
    svc.client.post(f"/v1/chat/turns/{first['trace_id']}/rating", json=body, headers=svc.auth(g.access_token))
    site = Site(svc)
    second, fresh = pull.pull(site, "st_analyst", out, now=NOW)
    assert second.name == "2026-12-01-1015-2.jsonl"  # та же минута — рядом, прежний файл цел
    assert [(r["said"], r["rating"], r["what"]) for r in fresh] == [("Сколько у меня денег?", "bad", "не то показал")]
    assert any(path.startswith("/guests/export?since=") for _, path in site.calls)
    # «спросить всё заново» тоже не повторяет строки, которые уже лежат в файлах
    assert pull.pull(Site(svc), "st_analyst", out, everything=True, now=NOW) == (None, [])
    assert files(out) == ["2026-12-01-1015-2.jsonl", "2026-12-01-1015.jsonl"]


def test_each_site_has_its_own_border(talks, out):
    svc, _, _ = talks
    pull.pull(Site(svc), "st_analyst", out, now=NOW)
    path, rows = pull.pull(Site(svc, base="https://other.example"), "st_analyst", out, now=NOW)
    assert len(rows) == 2 and {r["site"] for r in lines(path)} == {"other.example"}


@pytest.mark.security
def test_password_comes_from_environment_and_stays_nowhere(talks, out, monkeypatch, capsys):
    svc, _, _ = talks
    monkeypatch.setenv(pull.PASSWORD_ENV, SECRET)
    site = Site(svc, password=SECRET)
    path, rows = pull.pull(site, "st_admin", out, now=NOW)
    assert len(rows) == 2 and site.token is None and site.calls[-1] == ("POST", "/logout")
    monkeypatch.setattr(pull, "Site", lambda base, api: Site(svc, password=SECRET))
    assert pull.main(["https://bank.example", "--staff", "st_admin", "--out", str(out), "--all"]) == 0
    shown = capsys.readouterr()
    assert SECRET not in shown.out + shown.err and "Новых разговоров гостей нет." in shown.out
    assert all(SECRET not in p.read_text(encoding="utf-8") for p in out.iterdir())
    assert all(SECRET not in str(call) for call in site.calls)
    assert SECRET not in svc.journal_text()


@pytest.mark.security
def test_password_is_asked_without_showing(talks, out, monkeypatch):
    svc, _, _ = talks
    asked = []
    monkeypatch.setattr(pull.getpass, "getpass", lambda prompt: asked.append(prompt) or SECRET)
    monkeypatch.setattr(pull.sys, "stdin", type("Tty", (), {"isatty": lambda self: True})())
    assert len(pull.pull(Site(svc, password=SECRET), "st_analyst", out, now=NOW)[1]) == 2 and len(asked) == 1
    monkeypatch.setattr(pull.sys, "stdin", type("Pipe", (), {"isatty": lambda self: False})())
    with pytest.raises(pull.PullError, match=pull.PASSWORD_ENV):
        pull.pull(Site(svc, password=SECRET), "st_analyst", out, now=NOW)


@pytest.mark.security
@pytest.mark.parametrize(
    "address", ["http://bank.example", "ftp://bank.example", "bank.example", "https://st_admin:secret@bank.example", "http://10.0.0.5:8101"]
)
def test_password_never_goes_over_an_open_address(address, capsys, monkeypatch, out):
    monkeypatch.setenv(pull.PASSWORD_ENV, SECRET)

    def never(*args, **kwargs):
        raise AssertionError("запроса быть не должно")

    monkeypatch.setattr(pull.Site, "call", never)
    assert pull.main([address, "--out", str(out)]) == 1
    shown = capsys.readouterr()
    assert SECRET not in shown.out + shown.err and "secret" not in shown.out and files(out) == []


@pytest.mark.parametrize("address", ["https://bank.example", "http://127.0.0.1:8101", "http://localhost:8101"])
def test_good_addresses(address):
    pull.check_address(address)


def test_wrong_password_and_wrong_role_are_said_in_words(talks, out, monkeypatch):
    svc, _, _ = talks
    monkeypatch.setenv(pull.PASSWORD_ENV, "не тот пароль")
    with pytest.raises(pull.PullError, match="пароль не подошёл"):
        pull.pull(Site(svc, password=SECRET), "st_analyst", out, now=NOW)
    site = Site(svc)
    with pytest.raises(pull.PullError, match="нужен аналитик или администратор"):
        pull.pull(site, "st_operator", out, now=NOW)
    assert site.calls[-1] == ("POST", "/logout")  # пропуск не остаётся висеть и после отказа
    for status, words in ((0, "сайт не отвечает"), (404, "выключен"), (429, "подождите")):
        monkeypatch.setattr(Site, "call", lambda self, *a, s=status: (s, ""))
        with pytest.raises(pull.PullError, match=words):
            pull.pull(Site(svc), "st_analyst", out, now=NOW)
    assert files(out) == []


@pytest.mark.parametrize("text", ["не json", '{"said": "x"}', '["x"]', '{"at": 1}\n{"b'])
def test_broken_export_leaves_no_file(talks, out, monkeypatch, text):
    svc, _, _ = talks
    real = Site.call

    def call(self, method, path, body=None):
        return (200, text) if path.startswith("/guests") else real(self, method, path, body)

    monkeypatch.setattr(Site, "call", call)
    with pytest.raises(pull.PullError, match="файл не записан"):
        pull.pull(Site(svc), "st_analyst", out, now=NOW)
    assert files(out) == []


def test_summary_line(talks, out, monkeypatch, capsys):
    svc, g, first = talks
    svc.client.post(f"/v1/chat/turns/{first['trace_id']}/rating", json={"value": "good"}, headers=svc.auth(g.access_token))
    monkeypatch.setattr(pull, "Site", lambda base, api: Site(svc))
    assert pull.main(["https://bank.example", "--out", str(out)]) == 0
    said = capsys.readouterr().out
    assert "Забрал запросов: 2, гостей: 1, оценок «хорошо»: 1, «плохо»: 0." in said and "денег" not in said
