"""Полная проверка идёт частями одновременно: части — разбиение списка тестов, ни один файл не потерян и не повторён."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

import scripts.check as check
from scripts.check import Checker, StepResult

ROOT = check.ROOT


def checker(monkeypatch: pytest.MonkeyPatch, jobs: int = 6) -> Checker:
    monkeypatch.setattr(check, "JOBS", jobs)
    zone = SimpleNamespace(name="all", ignores=lambda path: [])
    c = object.__new__(Checker)
    c.zone, c.results, c._later, c._lock, c.verbose = zone, [], None, threading.Lock(), False  # type: ignore[assignment]
    return c


def test_parts_cover_every_test_file_once(monkeypatch: pytest.MonkeyPatch) -> None:
    parts = checker(monkeypatch).pytest_parts(["apps/agent", "tests"])
    agent = [f for name, files in parts if "apps/agent" in name for f in files]
    assert len(agent) == len(set(agent))
    assert set(agent) == {f.relative_to(ROOT).as_posix() for f in (ROOT / "apps/agent").rglob("test_*.py")}
    assert ("pytest · tests", ["tests"]) in parts and len(parts) == check.SHARDED["apps/agent"] + 1


def test_one_job_runs_whole_directories(monkeypatch: pytest.MonkeyPatch) -> None:
    assert checker(monkeypatch, jobs=1).pytest_parts(["apps/agent"]) == [("pytest · apps/agent", ["apps/agent"])]


def test_steps_together_are_all_run_and_all_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    c = checker(monkeypatch)

    def step(name: str, status: str) -> StepResult:
        time.sleep(0.01)
        return StepResult(status, name, "")  # type: ignore[arg-type]

    with c.together():
        for n in range(8):
            c.timed(f"s{n}", lambda n=n: step(f"s{n}", "FAIL" if n == 3 else "OK"))
        assert c.results == []
    assert {r.name for r in c.results} == {f"s{n}" for n in range(8)}
    assert [r.name for r in c.results if r.status == "FAIL"] == ["s3"]


def test_broken_step_is_a_failure_not_a_silence(monkeypatch: pytest.MonkeyPatch) -> None:
    c = checker(monkeypatch)

    def broken() -> StepResult:
        raise RuntimeError("упал")

    with c.together():
        c.timed("сломанный", broken)
    assert [(r.name, r.status) for r in c.results] == [("сломанный", "FAIL")]
